# The membrane compartment in `ihc_scoring.py` (roadmap 1.5, bindings follow-up) — short design

Date 2026-12-31. Bindings only. The library side is on main 586a04f
(`docs/superpowers/specs/2026-12-31-membrane-compartment-design.md` there, and
`docs/algorithms/cell-expansion.md` §7.1).

## Intent

Library main 586a04f gives `segment.expand_cells` an optional membrane compartment. With
`membraneWidthPx` the pixels of a cell within that width of its edge are the **membrane** and
the rest outside the nucleus the **cytoplasm**; the cell records `membrane.area` and
`membrane.plane.<i>.mean`. With `membranePlane` and `membraneThreshold` it also records
`membrane.completeness`: the share of the 36 sectors of 10° around the nucleus whose mean of
that plane reaches the threshold. The IHC example should let a user grade a membrane marker on
the band and see the completeness of each cell's ring in `cells.csv`.

The user decided (2026-12-31): completeness is **recorded only**. The grade stays the mean DAB
of the chosen compartment through the three cut-offs. A grade that combines the ring's
completeness with its intensity (HER2-style) needs an object rule over two measurements, which
the classify stage does not have; it is a roadmap candidate, not part of this change.

## Approaches considered

**How the width is given.**

1. **`--membrane-width-um`, converted to pixels like the radius (chosen).** The script speaks
   micrometres everywhere (`--cell-radius-um`, `--nucleus-diameter-um`); a membrane is about
   0.5 to 1 µm thick, so a user can read the value off the slide. `max(1, round(um / pixel_um))`
   as for the radius; a result over the library's limit of 32 px is refused by the script
   with both numbers in the message.
2. `--membrane-width-px`. Exact, but the only option in pixels. Rejected.

**When the membrane keys reach the stage.**

1. **Only with a width (chosen).** Without `--membrane-width-um` no membrane key reaches
   `segment.expand_cells`, so the cells stage of an existing workspace stays up to date and
   every number is as before (the library promises bit identity). With a width, the band is
   taken out of the cytoplasm, so `cytoplasm.*` change; the manual says so.
2. A default width. Rejected: it would change every user's cytoplasm numbers and re-run every
   workspace's cells stage.

**Where completeness gets its threshold.**

1. **`--membrane-threshold`, default 0.15, independent of `--cutoffs` (chosen).** Completeness
   is recorded whenever a width is set, with the default negative-versus-weak DAB value. A fixed
   default keeps the cells stage's parameters free of the cut-offs, so "other cut-offs re-run
   only `classify` and `score`" (manual §6) stays true with a membrane width.
2. The first cut-off. Natural, but then new cut-offs re-run the cells stage, minutes on a whole
   slide, for a column that is not graded. Rejected.
3. No default: completeness only when asked. Rejected: the user wants it recorded.

## What is built

`examples/ihc_scoring.py`:

- `COMPARTMENTS` gains `membrane`; `--compartment membrane` grades `membrane.plane.1.mean`
  with the same `--cutoffs`. It requires `--membrane-width-um` (argparse error otherwise).
- `--membrane-width-um FLOAT`, positive and finite (the `_positive` parser). Allowed with any
  compartment: it records the membrane and shrinks the cytoplasm by the band. Converted after
  the pixel size is known: `membrane_width_px(width_um, pixel_um)` returns
  `max(1, round(width_um / pixel_um))`; over 32 the script exits with
  `--membrane-width-um <w> is <n> px at <p> um per pixel; the limit is 32 px`.
- `--membrane-threshold FLOAT`, finite, default `0.15`: the DAB optical density a sector's
  mean must reach to count as stained. Refused without `--membrane-width-um` when given
  explicitly (so a stray value is not silently ignored); the default is simply not sent.
- With a width the cells stage gets `membraneWidthPx=<n>`, `membranePlane=1` (DAB) and
  `membraneThreshold=<t>`; without one, none of the three keys.
- `cells.csv` carries `membrane.area`, `membrane.plane.0.mean`, `membrane.plane.1.mean` and
  `membrane.completeness` (empty for a cell without a holding sector) through the existing
  export; no export change.
- Help text, module docstring and the printed summary name the option in one line each.

`examples/ihc_scoring.md`: §3.3 gains the membrane and what it does to the cytoplasm; a new
§3.5 "Membrane (`--membrane-width-um`)": the band rule in one paragraph, completeness and its
threshold, how to choose the width (the membrane's thickness on the slide, 2 to 4 px at
0.25 µm) and that the grade does not use completeness; §6 keeps its claim about cut-offs
because of the fixed default; §8 rows for the two options and the `membrane` value; the
`classify` row of §3.2. `README.md`: the example's line names the membrane.

`tests/test_example_ihc_scoring.py`: parser refusals (membrane compartment without a width;
an explicit threshold without a width; a non-positive width); the whole-dict assertion of the
default stage unchanged; the three keys with a width; `membrane_width_px` at 0.25 and 1 µm and
the 32 px refusal; an end-to-end slide with a nucleus inside a full DAB ring and one inside a
half ring: completeness 1 and about one half, pinned to the measured values, the band's area
and the cytoplasm shrunk by it; a width change re-runs `cells`, `classify` and `score` only;
`extern/slideio-processor` pinned to 586a04f.

## Constraints

- No binding code changes: the parameters travel by name through `PipelineSpec.add`.
- The default run is byte-identical to today's: no new key without a width.
- The library's rules are not re-stated as the script's: the script converts and refuses only
  what the user could not read from the library's message (the pixel conversion).
- Documents keep the manual's voice: short declarative sentences, no em-dashes.
