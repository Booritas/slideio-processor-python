# Propagation growth in `ihc_scoring.py` Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `ihc_scoring.py` offers `--cell-growth {distance,propagation}` and `--cell-intensity-weight`, documented and measured, on a wheel built from library a196cce.

**Architecture:** `cells_stage` gains two keyword arguments and adds `growth="Propagation"` and `intensityWeight` to `segment.expand_cells` only in propagation mode, so the default stage is byte-identical. The parser validates the pair (weight required with propagation, refused with distance) with argparse errors. A new synthetic slide makes the two modes differ by construction: a nucleus near the tissue edge and two nuclei either side of a white line.

**Tech Stack:** Python 3.12 (conda env `processor`), pybind11 wheel built by `./build.sh`, pytest, Pillow for the synthetic slides.

**Spec:** `docs/superpowers/specs/2026-12-30-cell-propagation-example-design.md` (this repo); library: `extern/slideio-processor/docs/algorithms/cell-propagation.md` at a196cce.

## Global Constraints

- Branch `feat/cell-propagation-example` from bindings main 09178c2. Python: `C:/Users/Stanislav/anaconda3/envs/processor/python.exe`. Build after the pin: `export SLIDEIO_INSTALL_DIR=D:/Projects/slideio/slideio-processor/build/slideio-install/release; ./build.sh --python C:/Users/Stanislav/anaconda3/envs/processor/python.exe --skip-deps`, then `C:/Users/Stanislav/anaconda3/envs/processor/python.exe -m pip install --no-deps --force-reinstall --no-cache-dir dist/slideio_processor-0.1.0-cp312-cp312-win_amd64.whl`. Tests run from `D:/Projects/slideio/sp-pytest-run`: `C:/Users/Stanislav/anaconda3/envs/processor/python.exe -m pytest D:/Projects/slideio/slideio-processor-python/tests -q -p no:cacheprovider` (add `-k ihc` for the example's file). One build or test run at a time.
- Submodule `extern/slideio-processor` pinned to cb33890 (Task 1 pinned a196cce; cb33890 adds the seed-step amendment: a step out of a nucleus costs only its length).
- The path reads plane 0, hematoxylin optical density; the weight's unit is pixels per unit of hematoxylin optical density; finite and not negative. Required with `propagation`, refused with `distance`, both as `parser.error` messages naming the unit.
- `--cell-growth distance` (default): the `segment.expand_cells` parameters carry neither `growth` nor `intensityWeight`; every existing test passes unchanged.
- Every figure written in the manual is measured on the synthetic slides of the tests and labelled synthetic; no real-slide claim; no unmeasured default.
- Commit by explicit paths; never stage `scripts/*_ex*.sh`; never push, merge or switch away from the branch. All code is AI-generated and human-reviewed before merge (the user), so say so in reports; do not claim merge readiness.

## Review Focus

- `--cell-intensity-weight 0` with propagation: accepted (octagonal path distance), not refused as "missing". Pinned in Task 1.
- `--cell-intensity-weight nan` or `inf`: refused by the type function. Pinned in Task 1.
- A workspace run in distance mode, then re-run in propagation mode: `cells`, `classify`, `score` run again, `tissue` and `nuclei` are up to date. Pinned in Task 2.
- `ihc_pipeline.json` records `growth` and `intensityWeight` in propagation mode and neither in distance mode. Pinned in Task 2.
- A weight so large that no cell grows: the run still completes, the compartments are the nuclei (`cytoplasm.area` 0 means no `cytoplasm.plane.1.mean`), and `--compartment cytoplasm` then classifies nothing. The manual's troubleshooting row covers it; pinned in Task 2 by the large-weight run's `cytoplasm.area` of the edge nucleus being 0 or small as measured.

---

### Task 1: Pin a196cce; the two options; the stage keys; parser and definition tests

**Files:**
- Modify: `extern/slideio-processor` (submodule pointer), `examples/ihc_scoring.py` (`cells_stage`, `build_parser`, `main`, module docstring), `tests/test_example_ihc_scoring.py`

**Interfaces:**
- Produces: `cells_stage(roi, pixel_um, cell_radius_um, max_nucleus_size_um, growth="distance", intensity_weight=None) -> StageDefinition`; `GROWTH_MODES = ("distance", "propagation")`; `_weight(text) -> float` (argparse type: finite, ≥ 0); `check_growth(args, parser)` calling `parser.error` for the two refusals; a `parse` fixture in the test file like the nucleus tests' one.

- [ ] **Step 1: Pin.** `cd extern/slideio-processor && git fetch origin && git checkout a196cce && cd ../..`; `git add extern/slideio-processor`; `git diff --cached --submodule` shows `059d476..a196cce`. Build and install the wheel (Global Constraints). Check: `python -c "import slideio_processor as sp; print(sp.describe('segment.expand_cells'))"` (or the catalog call the other tests use) mentions `growth`.

- [ ] **Step 2: Failing tests** in `tests/test_example_ihc_scoring.py` (add a `parse` fixture: `example.build_parser().parse_args(["slide.svs", "--workspace", "ws", "--out", "out", *argv])`):

```python
def _expand_cells(example, args, pixel_um=1.0):
    stage = example.cells_stage(None, pixel_um, args.cell_radius_um, 15.0,
                                args.cell_growth, args.cell_intensity_weight)
    return dict(stage.pipeline.operations)["segment.expand_cells"]

def test_distance_growth_definitions_unchanged(example, parse):
    p = _expand_cells(example, parse())
    assert "growth" not in p and "intensityWeight" not in p
    assert p["radiusPx"] == 3 and p["nuclei"] == "nuclei"

def test_propagation_carries_the_weight(example, parse):
    p = _expand_cells(example, parse("--cell-growth", "propagation", "--cell-intensity-weight", "40"))
    assert p["growth"] == "Propagation" and p["intensityWeight"] == 40.0
    p = _expand_cells(example, parse("--cell-growth", "propagation", "--cell-intensity-weight", "0"))
    assert p["intensityWeight"] == 0.0

@pytest.mark.parametrize("argv, message", [
    (["--cell-growth", "propagation"], "--cell-intensity-weight is required"),
    (["--cell-intensity-weight", "40"], "only with --cell-growth propagation"),
    (["--cell-growth", "propagation", "--cell-intensity-weight", "-1"], "not negative"),
    (["--cell-growth", "propagation", "--cell-intensity-weight", "nan"], "finite"),
    (["--cell-growth", "sideways"], "invalid choice"),
])
def test_growth_options_refused(example, capsys, argv, message):
    with pytest.raises(SystemExit) as e:
        example.main(["slide.svs", "--workspace", "ws", "--out", "out", *argv])
    assert e.value.code == 2 and message in capsys.readouterr().err
```
(`example.main` must reach the check before opening the slide: put `check_growth` right after `parse_args`.)

- [ ] **Step 3: Run** `-k "growth or propagation"`: fail (unknown option / signature).

- [ ] **Step 4: Implement.** `GROWTH_MODES`; `--cell-growth` with `choices=GROWTH_MODES, default="distance"`, help "how a cell grows from its nucleus: distance, to --cell-radius-um in every direction, or propagation, the cheapest path over the hematoxylin plane, which stops at pale gaps (default %(default)s; propagation needs --cell-intensity-weight)"; `--cell-intensity-weight` with `type=_weight`, help "propagation only: pixels per unit of hematoxylin optical density; about radius / (2 x contrast) in pixels and optical density; higher stops sooner at a pale line". `_weight`: float, finite, ≥ 0, else `ArgumentTypeError` ("must be finite and not negative, in pixels per unit of hematoxylin optical density"). `check_growth(args, parser)`: propagation without weight → `parser.error("--cell-intensity-weight is required with --cell-growth propagation (pixels per unit of hematoxylin optical density)")`; weight with distance → `parser.error("--cell-intensity-weight applies only with --cell-growth propagation")`. `cells_stage`: build the parameter dict, then `if growth == "propagation": parameters.update(growth="Propagation", intensityWeight=intensity_weight)`. `main` passes `args.cell_growth, args.cell_intensity_weight`. Docstring: one line under `cells` naming the mode.

- [ ] **Step 5: Run** the whole `-k ihc` file: all pass, including the six existing tests.

- [ ] **Step 6: Commit** `git add extern/slideio-processor examples/ihc_scoring.py tests/test_example_ihc_scoring.py` → `feat(example): --cell-growth propagation with --cell-intensity-weight in ihc_scoring.py; pin a196cce`.

### Task 2: End-to-end tests where the two modes differ

**Files:**
- Modify: `tests/test_example_ihc_scoring.py` (fixture `gap_slide`, four tests)

**Interfaces:**
- Consumes: Task 1's options. Produces: measured figures for Task 3 (write them in the test comments: areas and bounding boxes per mode and weight, and the hematoxylin optical density of the tissue colour).

- [ ] **Step 1: Fixture `gap_slide(tmp_path)`**: a 600×600 RGB PNG, white, tissue (240, 190, 215) from (50, 50) to (549, 549), blue (70, 40, 120) discs of radius 6 at: A = (60, 150), 4 px inside the left tissue edge; B = (300, 400) and C = (326, 400), with a white vertical line two pixels wide at x = 312..313 from y = 380 to 420 between them. Run everything at `--pixel-size-um 1.0 --cell-radius-um 12`. Measure the tissue colour's hematoxylin optical density h (run `pixel.stain_deconvolution` through the library on a 1-pixel image, or read `cytoplasm.plane.0.mean` of a distance-mode cell far from any gap) and write it in the fixture docstring. Expected by construction: in distance mode A's cell reaches x = 42, 8 px into the white (`boundingBox.x` 42), and B and C meet at x = 313; in propagation with a weight above 12 / h a step into the white costs more than the radius, so A's cell stops at x = 50 (`boundingBox.x` 50) and neither B nor C crosses the line (B's `boundingBox.x + width` ≤ 312, C's `boundingBox.x` ≥ 314).

- [ ] **Step 2: Tests** (read `cells.csv` with `csv.DictReader`, skipping `#` lines; find each cell by its `centroid` columns or by the GeoJSON feature nearest the nucleus centre):

```python
def test_distance_growth_reaches_into_the_white(example, gap_slide, tmp_path): ...  # A: boundingBox.x == 42; B and C meet at 313 (B's right edge 313, C's left 314, or as measured and explained)
def test_propagation_stops_at_the_edge_and_the_line(example, gap_slide, tmp_path): ...  # weight W = round(2 * 12 / h) and weight 1000: A's boundingBox.x == 50; B/C as in Step 1; cytoplasm.area of A smaller than in distance mode by the measured count
def test_propagation_rule_weight(example, gap_slide, tmp_path): ...  # weight round(12 / (2 * h)), the manual's rule with contrast h: pin what it does to A (measured), with a comment
def test_mode_change_reruns_the_cells_stage(example, gap_slide, tmp_path, capsys): ...  # distance run, then propagation: "stage tissue: up to date", "stage nuclei: up to date", no "stage cells: up to date"; ihc_pipeline.json's cells stage has growth and intensityWeight; after a distance run again, neither
```
Pin every measured count, area and box with a one-line comment on how it was measured. If a construction expectation does not hold, find out why before changing the number, and say so in the report.

- [ ] **Step 3: Run** `-k ihc`: pass.

- [ ] **Step 4: Commit** `git add tests/test_example_ihc_scoring.py` → `test(example): propagation stops at the tissue edge and a white line where distance growth crosses them; rerun on mode change`.

### Task 3: Re-pin cb33890, re-measure, manual and README

**Files:**
- Modify: `extern/slideio-processor` (submodule pointer), `tests/test_example_ihc_scoring.py` (re-measured pins; the blue test), `examples/ihc_scoring.py` (help text), `examples/ihc_scoring.md` (§3.2 row, new §3.4, §6 table, §7 table, §8 table), `README.md` (the example's line)

- [ ] **Step 0: Re-pin and re-measure.** `cd extern/slideio-processor && git fetch origin && git checkout cb33890 && cd ../..`; `git add extern/slideio-processor`; rebuild and install the wheel (Global Constraints). Library main cb33890 changed the rule: a step whose origin is a nucleus pixel costs only its length, so a dark (blue, 0.92) nucleus now grows like a brown one, and where a nucleus touches a gap the crossing costs about w · contrast (use up to R / contrast there). Run `-k ihc`: the blue-collapse test must now fail; rewrite it as `test_blue_nuclei_grow_like_brown_ones` (same slide, the blue nuclei's `cytoplasm.area` and boxes equal the brown ones' at weights 117 and 469, or as measured and explained). Re-measure every pinned figure of the gap tests (A's edge stop at 234/469/1000 and B/C at 312/314 should hold; check 117); give old → new in the commit message. Update the two help texts in `examples/ihc_scoring.py` if they state the first-step charge or a nucleus-contrast bound (no longer applies). Commit `git add extern/slideio-processor tests/test_example_ihc_scoring.py [examples/ihc_scoring.py]` → `test(example): pin cb33890; blue nuclei grow like brown ones; re-measured propagation figures`.

- [ ] **Step 1: Manual.** (Figures from Step 0's re-measurement, not Task 2's report.) §3.2 `cells` row: "... grows each nucleus by `--cell-radius-um`, by distance or, with `--cell-growth propagation`, along the cheapest path over the hematoxylin plane ...". New §3.4 "Growth mode (`--cell-growth`, `--cell-intensity-weight`)" after §3.3, in the voice of `nucleus_segmentation.md` §6.5: what each mode does; what the path reads (hematoxylin, so unstained gaps, lumina and the tissue edge stop a cell, and the border between two nuclei falls on the palest line between them); the weight's unit and the rule w ≈ R / (2 · contrast) with R the radius in pixels and contrast the hematoxylin optical-density difference between cytoplasm and gap; that stopping a cell at its radius is the radius's job; that a very large weight pins the cell to its nucleus where the cytoplasm varies (its own nucleus's stain never does, since the step out of a nucleus costs only its length), so `--compartment cytoplasm` then has little to read; that where a nucleus touches a gap, up to twice the rule weight is needed; the measured figures from Task 2 (a table: mode, weight, A's left edge, A's `cytoplasm.area`, B/C border), labelled synthetic and noise-free, tissue optical density h; the command line. §6 table: row `--cell-growth`, `--cell-intensity-weight` → `cells`, `classify`, `score`. §7 table: "A cell reaches into unstained tissue or across a gap" → `--cell-growth propagation` with a weight from §3.4; "Cells barely larger than their nuclei in propagation mode" → weight too large. §8 table: the two rows (default `distance`; weight "required with propagation"). Check every `--cell-radius-um` mention still holds.

- [ ] **Step 2: README.** The `ihc_scoring.py` entry names the growth mode in a few words.

- [ ] **Step 3: Check** `python examples/ihc_scoring.py --help` prints both options and matches §8. Run `-k ihc` once more.

- [ ] **Step 4: Commit** `git add README.md examples/ihc_scoring.md` → `docs(example): --cell-growth propagation in the manual and the README, with measured figures`.

### Task 4: Re-pin 0b035b1; `--cell-intensity-ceiling`; the soft edge rescued; manual and README

**Files:**
- Modify: `extern/slideio-processor` (submodule pointer), `examples/ihc_scoring.py` (option, `cells_stage`, `check_growth`, help, docstring), `tests/test_example_ihc_scoring.py`, `examples/ihc_scoring.md` (§3.4, §6, §7, §8), `README.md`

**Interfaces:**
- Consumes: `cells_stage(roi, pixel_um, cell_radius_um, max_nucleus_size_um, growth="distance", intensity_weight=None)`, `check_growth(args, parser)`, `_weight(text)`, the `gap_slide` fixture and `_gap_picture(path, nucleus, blur=0)` from Tasks 1-3.
- Produces: `cells_stage(..., intensity_ceiling=None)` adding `intensityCeiling=<value>` to the `segment.expand_cells` parameters only when `growth == "propagation"` and the ceiling is not None; `--cell-intensity-ceiling FLOAT` with type `_ceiling` (finite, any sign; `nan`, `inf`, `-inf` refused by the type function with a message naming the unit "hematoxylin optical density"); `check_growth` refuses `--cell-intensity-ceiling` with `--cell-growth distance` by `parser.error`, message naming the unit.

- [ ] **Step 0: Re-pin and rebuild.** `cd extern/slideio-processor && git fetch origin && git checkout 0b035b1 && cd ../..`; `git add extern/slideio-processor`; rebuild and install the wheel (Global Constraints). Run `-k ihc`: all 22 must still pass (the ceiling is absent by default; results unchanged).

- [ ] **Step 1: Failing tests.** In `tests/test_example_ihc_scoring.py`:
  - `test_distance_growth_definitions_unchanged`: the whole-dict assertion already proves no `intensityCeiling` key; add `"intensityCeiling" not in` the propagation definitions when the ceiling is not given (extend `test_propagation_carries_the_weight` or add `test_propagation_without_ceiling_omits_the_key`).
  - `test_propagation_carries_the_ceiling`: `--cell-growth propagation --cell-intensity-weight 117 --cell-intensity-ceiling 0.051` → the `segment.expand_cells` parameters hold `growth == "Propagation"`, `intensityWeight == 117.0`, `intensityCeiling == 0.051`.
  - Extend the parametrized `test_growth_options_refused` with: `--cell-growth distance --cell-intensity-ceiling 0.05` (message names "hematoxylin optical density" and "propagation"); `--cell-growth propagation --cell-intensity-weight 117 --cell-intensity-ceiling nan`; `... --cell-intensity-ceiling inf`; `... --cell-intensity-ceiling -inf` (each refused by the type function).
  - Rewrite `test_propagation_keeps_a_soft_edged_blue_nucleus_near_its_outline` as `test_ceiling_rescues_the_soft_edged_blue_nucleus`: the blurred blue slide, weight 117, **with** `--cell-intensity-ceiling` at the tissue's hematoxylin 0.051 (or at the measured `cytoplasm.plane.0.mean` of the distance run on that slide; say which and why in the test's docstring): A's `cytoplasm.area` is within a few percent of the brown nucleus's 665 (pin the measured value, explain any difference in a comment: the blur also softens the tissue edge), B's right edge 312 and C's left edge 314. Keep a second case **without** the ceiling pinning the collapse (the current 60/52 assertions), so the test shows both.
  - `test_ceiling_leaves_the_gap_charged`: the brown gap slide, weight 117, ceiling 0.051: results identical to the no-ceiling run of `test_propagation_rule_weight` (A left 49, cytoplasm 665, B right 312, C left 314), since no sample on that slide is above the ceiling except the brown nuclei's own, which the seed step already frees.
  Run `-k ihc`: the new tests fail (unknown option).

- [ ] **Step 2: Implement.** `_ceiling(text)`: float, finite, else `argparse.ArgumentTypeError` naming "hematoxylin optical density". `--cell-intensity-ceiling` (type `_ceiling`, default None, metavar like the weight's); help: "with propagation: hematoxylin optical density above which denser stain costs no more along the path; set it at the cytoplasm's typical value (cytoplasm.plane.0.mean of a distance run) so that a dark or soft-edged nucleus does not hold its cell back; no effect on paler gaps". `check_growth`: with `distance` and a ceiling given → `parser.error("--cell-intensity-ceiling applies only with --cell-growth propagation (hematoxylin optical density)")` or similar. `cells_stage(..., intensity_ceiling=None)` adds `intensityCeiling` in propagation mode when not None; pass `args.cell_intensity_ceiling` at the call site. Docstring line 11-13: one clause on the ceiling. Update the weight's help text and the growth help if they state the soft-edge limit as unconditional.

- [ ] **Step 3: Run** `-k ihc` → all pass; measure the figures for the manual (soft-edge slide: distance; propagation 117 without ceiling; 117 with ceiling 0.051; 469 with ceiling; also 117 with the ceiling on the sharp blue slide and on the brown slide, to state that the ceiling changes nothing there). Record old → new in the commit message.

- [ ] **Step 4: Commit** `git add extern/slideio-processor examples/ihc_scoring.py tests/test_example_ihc_scoring.py` → `feat(example): pin 0b035b1; --cell-intensity-ceiling rescues soft-edged dark nuclei`.

- [ ] **Step 5: Manual.** §3.4: the mode list's `propagation` bullet mentions the ceiling in a clause; the command line example adds `--cell-intensity-ceiling 0.05` with a note it only shows the syntax; a new bold paragraph **`--cell-intensity-ceiling`** after the weight's bullets: unit, what it does (for the path cost a sample above it counts as the ceiling; stain denser than the cytoplasm never charges a step; paler gaps still do; blocking of non-finite pixels unaffected), how to set it (the cytoplasm's typical hematoxylin from `cytoplasm.plane.0.mean` of a distance run; a rough value, the ring can hold glass and nucleus edge; too low a ceiling and the gaps stop charging too: at or below the gap's value the weight does nothing), and that without it nothing changes. Rewrite **Dark nuclei** so that the soft-edge limit is stated and then answered by the ceiling, dropping "use `distance`" as the only way out. Extend the soft-edge table with the ceiling column(s) from Step 3's measurement. **How to choose**: add a step between 3 and 5: "If negative (blue) cells have lost most of their cytoplasm and positive cells have not, set `--cell-intensity-ceiling` at the cytoplasm's hematoxylin from step 2 and re-run"; step 5's fallback to `distance` stays for the case where no setting does both. §6: the row gains `--cell-intensity-ceiling`. §7: the "cells barely larger than their nuclei" row names the ceiling for dark or soft-edged nuclei, the weight for the rest. §8: a row for the ceiling (optional with propagation, refused with distance, hematoxylin optical density).

- [ ] **Step 6: README** line: mention the ceiling only if the line already lists the weight; otherwise leave it.

- [ ] **Step 7: Check** `python examples/ihc_scoring.py --help` matches §8; `-k ihc` once more. **Commit** `git add examples/ihc_scoring.md [README.md]` → `docs(example): --cell-intensity-ceiling in the manual; the soft edge measured with and without it`.
