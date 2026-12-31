# Neighbour queries in the bindings (roadmap 2.1, bindings follow-up) — short design

Date 2026-12-31. Bindings only. The library side is on main dab7f5a
(`docs/superpowers/specs/2026-12-31-neighbour-queries-design.md` there, and
`docs/algorithms/neighbours.md`).

## Intent

Library main dab7f5a adds the object rule `object.neighbours`: for each selected object, the
objects of a pool layer within a radius, measured edge to edge, as `<prefix>.count`,
`<prefix>.touching`, `<prefix>.distance` and `<prefix>.centroidDistance` (level-0 pixels, with
`.um` twins when the workspace knows its pixel size). The pool may be narrowed to one class of
a `threshold_classes` stage. The bindings should let a user declare such a stage by name, and
the IHC example should show the question it answers: how many positive cells lie around each
cell.

The user decided (2026-12-31): the example is `ihc_scoring.py` extended with an option, not a
new script.

## Approaches considered

**Where the example lives.**

1. **`ihc_scoring.py` with `--neighbour-radius-um` (chosen).** The script already has the
   cells, the classifier with its four classes and the CSV export of the cells; the stage is
   one more definition after the classifier, and its columns appear in `cells.csv` with the
   rest.
2. A new `neighbour_analysis.py` over a workspace: would redo segmentation and classification
   or depend on the IHC script's layer names.

**What the stage counts.** All cells within the radius by default; with `--neighbour-class
<class>` only the cells the classifier put in that class. My call: the prefix stays
`neighbours` either way, so a change of class or radius replaces the one stage and re-runs it
and nothing else, as `--cutoffs` does for the classifier.

## What is built

**Builder** in `slideio_processor/stages.py`:

```python
ObjectRule.neighbours(radius_px, *, layer="", label="", labelled_by="",
                      class_measurement="class", prefix="neighbours")
```

`radius_px` is an int or float (not a bool), finite and positive, sent as `radiusPx` as a
float; the strings are checked like the other builders' parameters. `radiusPx`, `prefix` and
`classMeasurement` are always sent; `layer`, `label` and `labelledBy` only when not empty, as
`threshold_classes` sends `source`. The library does the pairing checks (`label` with
`labelledBy`, the classifier's class list) when the stage runs. `registered_rules()` lists
three rules after the pin moves.

**Example** `examples/ihc_scoring.py`:

- `--neighbour-radius-um R` (positive, finite): declares a stage `neighbours` selecting the
  cells with `ObjectRule.neighbours(R / pixel_um, ...)`, after the classifier. The radius is
  the exact quotient, not rounded: the rule takes a real.
- `--neighbour-class C` (choices: the four classes): the pool is the cells of class `C` of the
  classify stage (`label=C, labelled_by="classify"`, `depends_on=("classify",)`). Refused
  without a radius, as `--membrane-threshold` is without a width.
- Without the radius no stage is declared; a workspace that had one keeps the stage. It keeps the
  measurements until a run with a radius replaces them or the cells stage runs again. As
  built: when that kept stage is stale (its classifier or the cells ran again), the script
  warns on stderr that its figures in `cells.csv` are outdated or missing, since the API cannot
  remove a stage; a cells re-run discards the old figures with the old cells.
- As built: the CSV names the columns with the stage prefix, `neighbours/neighbours.count`
  and so on, as it does for `classify/class`.
- The summary prints `neighbours: mean <m> within <R> um` from
  `ws.summarise(layer=CELLS, measurement="neighbours.count", statistics=("mean",),
  asserted_by="neighbours")`, after the scores (as built: `ws.summary` does not see asserted
  measurements).
- `cells.csv` carries the columns through the existing export; nothing else changes.

**Tests**: builder unit tests in `tests/test_object_stages.py` (to_dict with and without the
filter, refusals of a bool, a negative, a non-finite radius and a non-string label); the
catalog test lists three rules; example tests on the ring slide (three cells 150 px apart,
centres at x = 150, 300 and 450, each about 35 px wide): at a radius of 120 px each outer cell
has one neighbour and the middle two, touching 0, nearest distance about 115 px; with
`--compartment membrane --membrane-width-um 3` the classes are moderate, weak and negative,
so `--neighbour-class weak` gives counts 1, 0 and 1, and `--neighbour-class strong` gives 0
everywhere with no distance columns filled; a parse test that the definitions carry the keys;
the refusal of a class without a radius.

**Documents**: README (the rule in the list of rules, the two options in the example's
paragraph), `examples/ihc_scoring.md` (§3.2 the stage, a new §3.6 "Neighbours", §4 the
columns, §8 the options), the submodule pinned to dab7f5a.

## Constraints

- The submodule pin needs library main dab7f5a pushed before the bindings CI can fetch it.
- One build or test process at a time on the host; the wheel is rebuilt once for the pin.
- No PHI: the test slides are drawn.
