# Neighbour queries in the bindings Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `ObjectRule.neighbours(...)` declares an `object.neighbours` stage by name, and `ihc_scoring.py` records, per cell, the cells (or the cells of one class) within `--neighbour-radius-um`, documented and tested, on a wheel built from library dab7f5a.

**Architecture:** The builder is a third static method on `ObjectRule` in `slideio_processor/stages.py`, checking and packing parameters as `threshold_classes` and `score` do. The example gains one stage definition built by `neighbours_stage(radius_px, label)`, declared after the score stage only when a radius is given, and a summary line; the CSV export carries the new columns unchanged. Tests cover the builder, the catalog, the parser, the definitions and an end-to-end ring slide whose three cells lie 150 px apart.

**Tech Stack:** Python 3.12 (conda env `processor`), pytest, the slideio-processor wheel built from the submodule, PIL for test slides.

**Spec:** `docs/superpowers/specs/2026-12-31-neighbours-example-design.md` (this repo); library: `extern/slideio-processor/docs/algorithms/neighbours.md` at dab7f5a.

## Global Constraints

- Builder signature, exactly: `ObjectRule.neighbours(radius_px, *, layer="", label="", labelled_by="", class_measurement="class", prefix="neighbours") -> ObjectRule`, rule name `object.neighbours`. `radiusPx` is sent as a float; `prefix` and `classMeasurement` always; `layer`, `label`, `labelledBy` only when not empty (checked with `_rule_text` even when empty, like `source` in `threshold_classes`).
- `radius_px`: a bool or a non-`numbers.Real` raises `TypeError("ObjectRule: parameter 'radiusPx' must be a number, got <_describe(value)>")`; a non-finite value raises `InvalidArgumentError` through `_rule_parameter`'s existing text (`ObjectRule: parameter 'radiusPx' holds a non-finite number, got ...`); a value `<= 0` raises `InvalidArgumentError(f"ObjectRule: parameter 'radiusPx' must be positive, got {value!r}")`. No other range check: the library refuses the rest when the stage runs.
- `registered_rules()` returns `["object.neighbours", "object.score", "object.threshold_classes"]` (name order); `describe("object.neighbours")["parameters"]["properties"]` has exactly `{"radiusPx", "layer", "label", "labelledBy", "classMeasurement", "prefix"}`.
- Example constants and names: `NEIGHBOURS = "neighbours"`; options `--neighbour-radius-um` (type `_positive`, default `None`) and `--neighbour-class` (`choices=CLASSES`, default `None`); `neighbours_stage(radius_px, label)` returns `StageDefinition(NEIGHBOURS, selects_objects=ObjectQuery(layer=CELLS), depends_on=(CLASSIFY,) if label else (), object_rule=ObjectRule.neighbours(radius_px, label=label or "", labelled_by=CLASSIFY if label else ""))`; the radius in pixels is `args.neighbour_radius_um / pixel_um`, not rounded; the definition is appended after `score_stage(...)` only when a radius is given.
- Parser error, exact text: `--neighbour-class applies only with --neighbour-radius-um (micrometres)`, raised by `check_neighbours(args, parser)` called from `main` after `check_membrane`.
- Summary line after the scores, before the exports: `neighbours: mean {m:.2f} within {R:g} um` with the mean from `ws.summarise(layer=CELLS, measurement="neighbours.count", statistics=("mean",), asserted_by=NEIGHBOURS)` (as built: `ws.summary` does not see asserted measurements) and `R = args.neighbour_radius_um`; with no cell print `neighbours: no cells` instead. Nothing printed without a radius.
- As built: the CSV columns of asserted measurements carry the stage prefix, `neighbours/neighbours.count`, `.touching`, `.distance.um`, `.centroidDistance.um`; the export writes the distances in micrometres only, so there are no pixel distance columns (the bare `neighbours.*` columns exist and are empty, as `ki67.*` in `tissue.csv`). Without a radius, when the workspace holds a `neighbours` stage that is stale, the script prints to stderr `neighbours stage is stale: its figures in cells.csv are outdated or missing; pass --neighbour-radius-um to refresh them` (a cells re-run discards the old figures with the old cells, so the text covers both cases).
- The default run is unchanged: without `--neighbour-radius-um` no stage `neighbours` is declared, and every existing test in `tests/test_example_ihc_scoring.py` passes unchanged.
- Submodule `extern/slideio-processor` pinned to `dab7f5a5c824490c7c7495fe7bdb0b39965b80f5`; `scripts/check_pins.py` passes.
- Documents: short declarative sentences, no em-dashes, every statement true of the code and of the library at dab7f5a.
- Build and test, Git Bash, the interpreter `C:/Users/Stanislav/anaconda3/envs/processor/python.exe` called by path (conda activation fails in this shell): `SLIDEIO_INSTALL_DIR=D:/Projects/slideio/slideio-processor/build/slideio-install/release python build_deps.py` once (skip if `build/deps.json` exists), `python -m pip wheel . --no-deps -w dist`, `python -m pip install --no-deps --force-reinstall dist/slideio_processor-0.1.0-*.whl`, then from an empty directory outside the checkout `python -m pytest -q -p no:cacheprovider <repo>/tests/<file>`. One build or test process at a time on this machine. Example and test edits need no rebuild.
- Commit by explicit paths only; never `git add -A`. The untracked `scripts/*_ex*.sh` and `scripts/tissue_svs_small.sh` belong to the user and are never staged.

## Review Focus

1. A radius under one pixel (`ObjectRule.neighbours(0.5)`) is accepted and sent as `0.5`: on an integer lattice only touching cells can then count, which is a legitimate "touching" query (Task 1 `test_neighbours_rule_to_dict`).
2. `--neighbour-class strong` on a slide with no strong cell: every count is 0 and `cells.csv` has no `neighbours.distance` column, not a column of empty fields and not an error (Task 2 `test_neighbour_class_nobody_has_gives_zeros`).
3. A class change re-runs only `neighbours`; new cut-offs re-run `neighbours` only when a class is set (Task 2 `test_neighbour_class_change_reruns_only_the_stage`).
4. An int radius (`ObjectRule.neighbours(10)`) reaches the library as the float `10.0`, so an int and a float spell the same stage and do not make it stale (Task 1 `test_neighbours_rule_to_dict`).
5. A run without the radius after a run with one keeps the stage and its filled columns (Task 2 `test_removing_the_radius_keeps_the_columns`).

---

### Task 1: Pin dab7f5a; the builder; builder and catalog tests

**Files:**
- Modify: `extern/slideio-processor` (submodule pointer)
- Modify: `slideio_processor/stages.py` (`ObjectRule.neighbours`, after `score`)
- Modify: `tests/test_catalog.py` (`test_registered_rules_names_the_two_rules` and a describe test)
- Modify: `tests/test_object_stages.py`

**Interfaces:**
- Produces: `ObjectRule.neighbours(radius_px, *, layer="", label="", labelled_by="", class_measurement="class", prefix="neighbours") -> ObjectRule` as the Global Constraints state.

- [ ] **Step 1: Move the pin and rebuild**

```bash
cd extern/slideio-processor && git fetch origin && git checkout dab7f5a5c824490c7c7495fe7bdb0b39965b80f5 && cd ../..
python scripts/check_pins.py
python -m pip wheel . --no-deps -w dist && python -m pip install --no-deps --force-reinstall dist/slideio_processor-0.1.0-*.whl
```
If the fetch does not find dab7f5a, the library is not pushed yet: `git -C extern/slideio-processor fetch /d/Projects/slideio/slideio-processor main` and check out the hash from that fetch; say so in the report.

- [ ] **Step 2: Write the failing tests**

In `tests/test_catalog.py` rename the rules test to `test_registered_rules_names_the_three_rules` asserting the list from the Global Constraints, and add `test_describe_the_neighbours_rule` asserting `kind == "objectRule"` and the property set.

In `tests/test_object_stages.py`:

```python
def test_neighbours_rule_to_dict():
    assert ObjectRule.neighbours(10).to_dict() == {
        "name": "object.neighbours",
        "parameters": {"radiusPx": 10.0, "classMeasurement": "class", "prefix": "neighbours"}}
    assert ObjectRule.neighbours(10) == ObjectRule.neighbours(10.0)
    assert ObjectRule.neighbours(0.5).to_dict()["parameters"]["radiusPx"] == 0.5
    full = ObjectRule.neighbours(12.5, layer="lymphocytes", label="positive", labelled_by="classify",
                                 class_measurement="class", prefix="til")
    assert full.to_dict()["parameters"] == {
        "radiusPx": 12.5, "layer": "lymphocytes", "label": "positive", "labelledBy": "classify",
        "classMeasurement": "class", "prefix": "til"}


@pytest.mark.parametrize("build, error, named", [
    (lambda: ObjectRule.neighbours(True), TypeError, "True"),
    (lambda: ObjectRule.neighbours("10"), TypeError, "'10'"),
    (lambda: ObjectRule.neighbours(float("nan")), InvalidArgumentError, "non-finite"),
    (lambda: ObjectRule.neighbours(0), InvalidArgumentError, "must be positive, got 0"),
    (lambda: ObjectRule.neighbours(-1.5), InvalidArgumentError, "must be positive, got -1.5"),
    (lambda: ObjectRule.neighbours(10, label=5), TypeError, "5"),
    (lambda: ObjectRule.neighbours(10, prefix=None), TypeError, "None"),
])
def test_neighbours_rule_arguments_are_checked(build, error, named):
    with pytest.raises(error, match="^ObjectRule: ") as info:
        build()
    assert named in str(info.value)
```

- [ ] **Step 3: Run them to verify they fail**

Run from the empty directory: `python -m pytest -q -p no:cacheprovider <repo>/tests/test_catalog.py <repo>/tests/test_object_stages.py`. Expected: the catalog list test and the new tests fail (`AttributeError: ... neighbours`), the rest pass.

- [ ] **Step 4: Implement the builder**

In `slideio_processor/stages.py` add `_rule_real(key, value)` beside `_rule_int` (the TypeError text of the Global Constraints, then `_rule_parameter(key, value)` for the finite check, then the positivity check) and `ObjectRule.neighbours` after `score`, with a docstring of two sentences: what the rule records (`<prefix>.count`, `.touching`, `.distance`, `.centroidDistance`, the last two with `.um` twins when the pixel size is known) and that `label` needs `labelled_by`, a `threshold_classes` stage in the stage's `depends_on`, and a pool `layer` the stage's `reads_layers`.

- [ ] **Step 5: Run the two files and the whole suite**

Run the two files (all pass), then `python -m pytest -q -p no:cacheprovider <repo>/tests` once. Expected: everything passes but any test the pin changes, which the report names (none expected).

- [ ] **Step 6: Commit**

```bash
git add extern/slideio-processor slideio_processor/stages.py tests/test_catalog.py tests/test_object_stages.py
git commit -m "feat: ObjectRule.neighbours and the library pinned at dab7f5a"
```

---

### Task 2: The example options and stage; parser, definition and end-to-end tests

**Files:**
- Modify: `examples/ihc_scoring.py` (`NEIGHBOURS`, `neighbours_stage`, `check_neighbours`, `build_parser`, `main`)
- Modify: `tests/test_example_ihc_scoring.py`

**Interfaces:**
- Consumes: `ObjectRule.neighbours` from Task 1.
- Produces: `neighbours_stage(radius_px, label) -> StageDefinition`, `check_neighbours(args, parser)` as the Global Constraints state; `args.neighbour_radius_um`, `args.neighbour_class`.

- [ ] **Step 1: Write the failing tests**

Add to `tests/test_example_ihc_scoring.py`, after the membrane tests. Extend `_ring_cells` to read the neighbours columns the same way it reads the membrane's (`None` when the column is absent or the field empty): `"count": neighbours(row, "count")`, `"touching"`, `"distance"` (`neighbours.distance.um`; the pixel size is 1 um), `"centroid_distance"` (`neighbours.centroidDistance.um`).

```python
def test_neighbours_stage_definition(example):
    stage = example.neighbours_stage(120.0, None)
    assert stage.depends_on == () and stage.selects_objects.layer == "cells"
    assert stage.object_rule.to_dict()["parameters"] == {
        "radiusPx": 120.0, "classMeasurement": "class", "prefix": "neighbours"}
    stage = example.neighbours_stage(120.0, "weak")
    assert stage.depends_on == ("classify",)
    assert stage.object_rule.parameters["label"] == "weak"
    assert stage.object_rule.parameters["labelledBy"] == "classify"


def test_neighbour_class_without_radius_refused(example, capsys):
    with pytest.raises(SystemExit) as e:
        example.main(["slide.svs", "--workspace", "ws", "--out", "out", "--neighbour-class", "weak"])
    assert e.value.code == 2
    assert "--neighbour-class applies only with --neighbour-radius-um (micrometres)" in capsys.readouterr().err


def test_neighbours_within_the_radius(example, ring_slide, tmp_path, capsys):
    # Three cells about 35 px wide with centres 150 px apart: the gap between two edges is about
    # 115 px. At a radius of 120 px the outer cells have one neighbour and the middle one two.
    cells = _ring_cells(example, ring_slide, tmp_path, "--neighbour-radius-um", "120")
    assert [cell["count"] for cell in cells.values()] == [1, 2, 1]
    assert [cell["touching"] for cell in cells.values()] == [0, 0, 0]
    assert [cell["distance"] for cell in cells.values()] == pytest.approx([115, 115, 115], abs=2)
    assert [cell["centroid_distance"] for cell in cells.values()] == pytest.approx([150, 150, 150], abs=0.5)
    assert "neighbours: mean 1.33 within 120 um" in capsys.readouterr().out
    # At 100 px nobody is within reach: counts 0, no distances.
    cells = _ring_cells(example, ring_slide, tmp_path, "--neighbour-radius-um", "100")
    assert [cell["count"] for cell in cells.values()] == [0, 0, 0]
    assert [cell["distance"] for cell in cells.values()] == [None, None, None]


def test_neighbour_class_counts_only_that_class(example, ring_slide, tmp_path):
    # With the membrane compartment the classes are moderate, weak and negative (see
    # test_membrane_compartment_grades_by_the_band): only B is weak.
    membrane = "--membrane-width-um", "3", "--compartment", "membrane", "--neighbour-radius-um", "120"
    cells = _ring_cells(example, ring_slide, tmp_path, *membrane, "--neighbour-class", "weak")
    assert [cell["class"] for cell in cells.values()] == ["moderate", "weak", "negative"]
    assert [cell["count"] for cell in cells.values()] == [1, 0, 1]
    assert [cell["distance"] for cell in cells.values()] == pytest.approx([115, None, 115], abs=2)


def test_neighbour_class_nobody_has_gives_zeros(example, ring_slide, tmp_path):
    membrane = "--membrane-width-um", "3", "--compartment", "membrane", "--neighbour-radius-um", "120"
    cells = _ring_cells(example, ring_slide, tmp_path, *membrane, "--neighbour-class", "strong")
    assert [cell["count"] for cell in cells.values()] == [0, 0, 0]
    assert "neighbours.distance" not in (tmp_path / "out" / "cells.csv").read_text(encoding="utf-8")


def test_neighbour_class_change_reruns_only_the_stage(example, ring_slide, tmp_path, capsys):
    def run(*more):
        capsys.readouterr()
        _ring_cells(example, ring_slide, tmp_path, *more)
        return capsys.readouterr().out.splitlines()

    membrane = "--membrane-width-um", "3", "--compartment", "membrane", "--neighbour-radius-um", "120"
    run(*membrane)
    lines = run(*membrane, "--neighbour-class", "weak")
    assert "stage score: up to date" in lines and "stage classify: up to date" in lines
    assert "stage neighbours: 0 objects written, 3 objects annotated" in lines
    # New cut-offs re-run the classifier, and the neighbours stage that depends on it.
    lines = run(*membrane, "--neighbour-class", "weak", "--cutoffs", "0.2,0.4,0.7")
    assert "stage classify: 0 objects written, 3 objects annotated" in lines
    assert "stage neighbours: 0 objects written, 3 objects annotated" in lines
    # Without a class the stage does not depend on the classifier: new cut-offs leave it alone.
    run(*membrane)
    lines = run(*membrane, "--cutoffs", "0.2,0.4,0.7")
    assert "stage classify: 0 objects written, 3 objects annotated" in lines
    assert "stage neighbours: up to date" in lines


def test_removing_the_radius_keeps_the_columns(example, ring_slide, tmp_path):
    _ring_cells(example, ring_slide, tmp_path, "--neighbour-radius-um", "120")
    cells = _ring_cells(example, ring_slide, tmp_path)
    assert [cell["count"] for cell in cells.values()] == [1, 2, 1]
```

- [ ] **Step 2: Run them to verify they fail**

Run `python -m pytest -q -p no:cacheprovider <repo>/tests/test_example_ihc_scoring.py -k neighbour`. Expected: all fail (no `neighbours_stage`, unknown option).

- [ ] **Step 3: Implement**

In `examples/ihc_scoring.py`: `NEIGHBOURS` after `SCORE`; `neighbours_stage(radius_px, label)` after `score_stage`; `check_neighbours(args, parser)` after `check_membrane`; the two options after `--membrane-threshold` in `build_parser` (help texts: the radius "in micrometres, measured edge to edge, within which another cell counts as a neighbour; records neighbours.count, .touching, .distance and .centroidDistance per cell in cells.csv (default: no neighbours stage)"; the class "count only the cells of this class, as the classify stage grades them; refused without --neighbour-radius-um"); in `main` the call to `check_neighbours`, the appended definition and the summary line, as the Global Constraints state. Update the module docstring's list of stages if it names them.

- [ ] **Step 4: Run the whole example test file**

Run `python -m pytest -q -p no:cacheprovider <repo>/tests/test_example_ihc_scoring.py`. Expected: all pass, including every pre-existing test unchanged. If the distance figures differ from 115 by more than 2 px, derive the true figure from the exported polygons (cells.geojson), put it in the test with the derivation in a comment, and say so in the report.

- [ ] **Step 5: Commit**

```bash
git add examples/ihc_scoring.py tests/test_example_ihc_scoring.py
git commit -m "feat(example): --neighbour-radius-um and --neighbour-class in ihc_scoring.py"
```

---

### Task 3: Manual and README

**Files:**
- Modify: `examples/ihc_scoring.md` (§3.2, new §3.6, §4, §6, §8)
- Modify: `README.md` (the example's paragraph near line 82; the rules paragraph near line 440)

**Interfaces:**
- Consumes: the options, stage name, measurement names and the summary line of Task 2; the builder of Task 1.

- [ ] **Step 1: The manual**

- §3.2 table: a row `neighbours` after `score`: "`object.neighbours`, with `--neighbour-radius-um`: the cells within the radius of each cell, edge to edge, or with `--neighbour-class` only those of that class ([section 3.6](#36-neighbours---neighbour-radius-um---neighbour-class))".
- New §3.6 "Neighbours (`--neighbour-radius-um`, `--neighbour-class`)" after §3.5: a command example; what is recorded (the four columns, `.um` twins, the count and touching always and the distances only when a neighbour exists); that the radius is edge to edge from the cell outline, so a nucleus-to-nucleus distance is the radius plus two cell radii; that the class filter reads the `classify` stage's grade and a class nobody has gives zeros; the summary line and its "no cells" form. Point to the library's `docs/algorithms/neighbours.md` for the rule.
- §4: the `cells.csv` row names the `neighbours.*` columns when the option is set; the pipeline file row says "The five stages (six with `--neighbour-radius-um`)"; the console example gains, when a radius is set, the lines `stage neighbours: 0 objects written, 380 objects annotated` and `neighbours: mean 2.41 within 10 um` (marked illustrative like the rest).
- §6 table: `--neighbour-radius-um`, `--neighbour-class` → `neighbours`; the `--cutoffs`, `--compartment` row adds "and `neighbours` when `--neighbour-class` is set". A sentence after the table: removing the radius keeps the stage and its filled columns in the workspace.
- §8: two rows after `--membrane-threshold`: `--neighbour-radius-um` | none | "Radius in µm, edge to edge, within which a cell is a neighbour; positive; adds the `neighbours` stage ([section 3.6](#36-neighbours---neighbour-radius-um---neighbour-class))"; `--neighbour-class` | all cells | "One of `negative`, `weak`, `moderate`, `strong`: count only the cells of that class; refused without `--neighbour-radius-um`".

- [ ] **Step 2: The README**

- The example's paragraph: one sentence, "With `--neighbour-radius-um` it also counts, per cell, the cells (or with `--neighbour-class` the cells of one class) within that radius."
- The rules paragraph: after the `score` sentences, "`ObjectRule.neighbours` (`object.neighbours`) records, per selected object, the objects of a layer within `radius_px` of its outline: `<prefix>.count`, `.touching`, `.distance` and `.centroidDistance`, the distances with `.um` twins when the pixel size is known. `label` with `labelled_by` keeps only one class of a `threshold_classes` stage, which `depends_on` must list; a pool `layer` must be in `reads_layers`."

- [ ] **Step 3: Check and commit**

Read both files once against `examples/ihc_scoring.py` and `slideio_processor/stages.py` for every name, default and text. No tests.

```bash
git add examples/ihc_scoring.md README.md
git commit -m "docs: neighbours in ihc_scoring.md and the README"
```
