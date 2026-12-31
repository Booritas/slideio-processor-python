# The membrane compartment in `ihc_scoring.py` Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `ihc_scoring.py` offers `--compartment membrane`, `--membrane-width-um` and `--membrane-threshold`, records `membrane.completeness`, documented and tested, on a wheel built from library 586a04f.

**Architecture:** The example passes operation parameters by name through `PipelineSpec.add`, so no binding code changes. The cells stage builder gains two keyword arguments (width in pixels, threshold) and sends `membraneWidthPx`, `membranePlane=1`, `membraneThreshold` only when a width is given. The pixel conversion and the 32 px refusal live in one function called from `main` once the pixel size is known. Tests check the parser, the stage dictionary, the conversion and an end-to-end slide with a full and a half DAB ring.

**Tech Stack:** Python 3.12 (conda env `processor`), pytest, the slideio-processor wheel built from the submodule, PIL for test slides.

**Spec:** `docs/superpowers/specs/2026-12-31-membrane-example-design.md` (this repo); library: `extern/slideio-processor/docs/algorithms/cell-expansion.md` §7.1 at 586a04f.

## Global Constraints

- The default run is byte-identical to today's: without `--membrane-width-um` no `membraneWidthPx`, `membranePlane` or `membraneThreshold` key reaches `segment.expand_cells` (the whole-dict test `test_distance_growth_definitions_unchanged` must still pass unchanged).
- With a width the stage gets exactly `membraneWidthPx=<int>`, `membranePlane=1`, `membraneThreshold=<float>`.
- `COMPARTMENTS = ("nucleus", "cytoplasm", "cell", "membrane")`; the classify rule stays `f"{compartment}.plane.1.mean"`.
- `--membrane-width-um`: parsed by `_positive`. Conversion `membrane_width_px(width_um, pixel_um) = max(1, round(width_um / pixel_um))`; over 32 the script exits through `parser.error` with the text `--membrane-width-um {width_um:g} is {n} px at {pixel_um:g} um per pixel; the limit is 32 px`.
- `--membrane-threshold`: parsed by a finite-number parser whose message names DAB optical density (`must be finite, in DAB optical density, got <text>`; not `_ceiling`, whose message says hematoxylin), `default=None`; the stage receives `0.15` when a width is set and no threshold given (`DEFAULT_MEMBRANE_THRESHOLD = 0.15`, a constant, not `--cutoffs[0]`).
- Parser errors, exact texts: `--membrane-width-um is required with --compartment membrane (micrometres)`; `--membrane-threshold applies only with --membrane-width-um (DAB optical density)`.
- Submodule `extern/slideio-processor` pinned to `586a04f26743a56c299916eb39635b4108076ccd`; `scripts/check_pins.py` passes.
- Documents: short declarative sentences, no em-dashes, every statement true of the code and the library at 586a04f.
- Build and test, Git Bash, conda env `processor` (not `slideio`): `SLIDEIO_INSTALL_DIR=D:/Projects/slideio/slideio-processor/build/slideio-install/release python build_deps.py` once (skip if `build/deps.json` exists), `python -m pip wheel . --no-deps -w dist`, `python -m pip install --no-deps --force-reinstall dist/slideio_processor-0.1.0-*.whl`, then from an empty directory outside the checkout `python -m pytest <repo>/tests/test_example_ihc_scoring.py -v`. One build or test process at a time on this machine.
- Commit by explicit paths only; never `git add -A`. The untracked `scripts/*_ex*.sh` and `scripts/tissue_svs_small.sh` belong to the user and are never staged.

## Review Focus

1. A width given at a slide whose pixel size resolves to the 0.25 µm fallback: 1 µm becomes 4 px; a 10 µm width becomes 40 px and must be refused with both numbers (Task 1 test `test_membrane_width_px`).
2. `--membrane-threshold 0.15` given explicitly without a width must be refused, while the default must be silently absent (Task 1 parser tests).
3. A cell whose band holds no DAB at all: `membrane.completeness` is 0, not empty; a cell with no holding sector would be empty, which a 2 px band around a 6 px nucleus never is (Task 2 end-to-end asserts 0 for the plain nucleus).
4. A width change with the same cut-offs re-runs `cells`, `classify` and `score`, and `tissue` and `nuclei` stay up to date; new cut-offs with a width still re-run only `classify` and `score` (Task 2 `test_width_change_reruns_the_cells_stage`).
5. `--compartment membrane` must grade `membrane.plane.1.mean`: the classify stage's rule string (Task 1 `test_membrane_compartment_grades_the_band`).

---

### Task 1: Pin 586a04f; the options; the stage keys; parser, conversion and definition tests

**Files:**
- Modify: `extern/slideio-processor` (submodule pointer)
- Modify: `examples/ihc_scoring.py` (`COMPARTMENTS`, `cells_stage`, new `membrane_width_px`, `DEFAULT_MEMBRANE_THRESHOLD`, `check_growth` or a new `check_membrane`, `build_parser`, `main`)
- Test: `tests/test_example_ihc_scoring.py`

**Interfaces:**
- Consumes: the library at 586a04f: `segment.expand_cells` parameters `membraneWidthPx` (int 1..32), `membranePlane` (int 0..2), `membraneThreshold` (finite double).
- Produces: `cells_stage(roi, pixel_um, cell_radius_um, max_nucleus_size_um, growth="distance", intensity_weight=None, intensity_ceiling=None, membrane_width_px=None, membrane_threshold=None)`; `membrane_width_px(width_um, pixel_um) -> int` (raises `ValueError` with the exact text of the Global Constraints when over 32; `main` turns it into `parser.error`); `check_membrane(args, parser)`; `DEFAULT_MEMBRANE_THRESHOLD = 0.15`; `COMPARTMENTS` with `membrane`.

- [ ] **Step 1: Pin the submodule.** `cd extern/slideio-processor && git checkout 586a04f26743a56c299916eb39635b4108076ccd`, then `python scripts/check_pins.py` from the repo root passes.

- [ ] **Step 2: Write the failing tests** in `tests/test_example_ihc_scoring.py`, next to the propagation tests. Extend `_expand_cells` to pass `membrane_width_px` and `membrane_threshold` keyword arguments with defaults `None` so the existing calls stand. Keep `test_distance_growth_definitions_unchanged` byte-for-byte.

```python
def test_membrane_width_carries_the_three_keys(example, parse):
    args = parse("--membrane-width-um", "1")
    p = _expand_cells(example, args, membrane_width_px=4, membrane_threshold=args.membrane_threshold)
    assert p["membraneWidthPx"] == 4 and p["membranePlane"] == 1
    assert p["membraneThreshold"] == 0.15  # the default, not --cutoffs[0]
    args = parse("--membrane-width-um", "1", "--membrane-threshold", "0.3", "--cutoffs", "0.2,0.4,0.7")
    p = _expand_cells(example, args, membrane_width_px=4, membrane_threshold=args.membrane_threshold)
    assert p["membraneThreshold"] == 0.3


def test_no_width_sends_no_membrane_key(example, parse):
    p = _expand_cells(example, parse())
    assert not {"membraneWidthPx", "membranePlane", "membraneThreshold"} & p.keys()


def test_membrane_width_px(example):
    assert example.membrane_width_px(1.0, 0.25) == 4
    assert example.membrane_width_px(0.1, 1.0) == 1     # never below 1
    assert example.membrane_width_px(8.0, 0.25) == 32   # the limit itself passes
    with pytest.raises(ValueError, match=r"--membrane-width-um 10 is 40 px at 0\.25 um per pixel; the limit is 32 px"):
        example.membrane_width_px(10.0, 0.25)


def test_membrane_compartment_grades_the_band(example):
    stage = example.classify_stage("membrane", [0.15, 0.4, 0.7])
    assert "membrane.plane.1.mean" in repr(stage.object_rule) or stage.object_rule.measurement == "membrane.plane.1.mean"
```

(The implementer picks whichever assertion the `ObjectRule` object supports; the existing tests show how the rule is inspected, if at all. If neither is available, assert through `_argv` end to end in Task 2 instead and drop this test.)

Parser refusals, added to the existing parametrized refusal test or a new one:

```python
@pytest.mark.parametrize("argv, message", [
    (["--compartment", "membrane"],
     "--membrane-width-um is required with --compartment membrane (micrometres)"),
    (["--membrane-threshold", "0.15"],
     "--membrane-threshold applies only with --membrane-width-um (DAB optical density)"),
    (["--membrane-width-um", "0"], "must be positive and finite"),
    (["--membrane-width-um", "nan"], "must be positive and finite"),
])
def test_membrane_options_refused(example, parse, capsys, argv, message):
    with pytest.raises(SystemExit):
        parse(*argv)
    assert message in capsys.readouterr().err
```

The over-32 refusal through `main`: a slide fixture with pixel size 1 µm (the gap slide has one) and `--membrane-width-um 40` exits with `SystemExit` and the error text `--membrane-width-um 40 is 40 px at 1 um per pixel; the limit is 32 px` in stderr, and no workspace is created (as `test_refuses_a_non_rgb_scene` checks).

- [ ] **Step 3: Run the tests to verify they fail.** From an empty directory outside the checkout: `python -m pytest <repo>/tests/test_example_ihc_scoring.py -k "membrane" -v`. Expected: FAIL (unknown option, missing attribute).

- [ ] **Step 4: Implement.** In `examples/ihc_scoring.py`: `COMPARTMENTS` gains `"membrane"`; `DEFAULT_MEMBRANE_THRESHOLD = 0.15`; `membrane_width_px(width_um, pixel_um)` per the Global Constraints; `cells_stage` gains `membrane_width_px=None, membrane_threshold=None` and, when `membrane_width_px is not None`, `parameters.update(membraneWidthPx=membrane_width_px, membranePlane=1, membraneThreshold=membrane_threshold if membrane_threshold is not None else DEFAULT_MEMBRANE_THRESHOLD)`; `check_membrane(args, parser)` with the two refusals, called where `check_growth` is; `build_parser` gains `--membrane-width-um` (`type=_positive`, help: the band's width in micrometres, about the membrane's thickness on the slide, 1 to 32 pixels after conversion; with it the cytoplasm excludes the band and `cells.csv` carries `membrane.*` and `membrane.completeness`) and `--membrane-threshold` (`type=_ceiling`, help: DAB optical density a sector's mean must reach to count the ring as stained there, default 0.15, used only with `--membrane-width-um`); the `--compartment` help lists `membrane`. In `main`, after the pixel size is resolved and before the stages are built: convert with `membrane_width_px`, catching `ValueError` into `parser.error(str(e))`, and pass the pixels and `args.membrane_threshold` to `cells_stage`. The module docstring's `cells` line names the band in half a sentence.

- [ ] **Step 5: Build the wheel and run the tests.** Build per the Global Constraints (one process at a time), then `python -m pytest <repo>/tests/test_example_ihc_scoring.py -v`. Expected: all pass, including the unchanged whole-dict test.

- [ ] **Step 6: Commit.**

```bash
git add extern/slideio-processor examples/ihc_scoring.py tests/test_example_ihc_scoring.py
git commit -m "feat(example): pin 586a04f; --compartment membrane, --membrane-width-um and --membrane-threshold record the band and its completeness"
```

### Task 2: End-to-end tests: a full ring, a half ring, a width change

**Files:**
- Test: `tests/test_example_ihc_scoring.py`

**Interfaces:**
- Consumes: Task 1's options; the gap-slide fixture pattern (`_gap_picture`, `_gap_cells`, `_argv`) for a new `ring_slide` fixture and `_ring_cells` reader.

- [ ] **Step 1: Write the fixture.** `ring_slide(tmp_path)`: a 600 x 600 RGB PNG like the gap slide (white, tissue square 50..549 at the gap slide's tissue colour, pixel size 1 µm, no white line) with three nuclei of radius 6 px in the gap slide's DAB brown at positions far enough apart that the cells never touch at `--cell-radius-um 12` (for example A (150, 300), B (300, 300), C (450, 300)). The cell radius counts from the nucleus's edge, so at radius 12 a cell reaches about 17 px from the centre and a 3 px band covers about radii 15 to 17. Around A a full ring of the same brown at radii 14 to 16 from the centre (in the band, separated from the nucleus by tissue); around B the same ring for y below the centre only (the upper half, 18 sectors); nothing around C. Task 1's implementer measured completeness 1, 0.5 and 0 for this geometry with `--cell-radius-um 12 --membrane-width-um 3`; the full ring graded `moderate` with the default cut-offs. Document the geometry in the docstring like `gap_slide` does.

- [ ] **Step 2: Write the failing tests.**

```python
def _ring_cells(example, slide, tmp_path, *more):
    """A, B and C by name: membrane columns of cells.csv as numbers; completeness None when empty."""
    ...  # as _gap_cells, reading nucleus.area, cytoplasm.area, membrane.area,
         # membrane.plane.1.mean and membrane.completeness ("" -> None)


def test_full_half_and_no_ring_completeness(example, ring_slide, tmp_path):
    plain = _ring_cells(example, ring_slide, tmp_path)  # without a width: no membrane columns, completeness None
    cells = _ring_cells(example, ring_slide, tmp_path, "--membrane-width-um", "3")  # _ring_cells passes --cell-radius-um 12
    assert cells["A"]["completeness"] == 1.0
    assert cells["C"]["completeness"] == 0.0            # a band with no DAB: 0, not empty
    assert 0.4 <= cells["B"]["completeness"] <= 0.6     # then pin the measured value exactly
    assert cells["A"]["membrane_dab"] > cells["B"]["membrane_dab"] > cells["C"]["membrane_dab"]
    # The band is taken out of the cytoplasm: nucleus + cytoplasm + membrane is the cell as before.
    for name in cells:
        assert cells[name]["nucleus"] + cells[name]["cytoplasm"] + cells[name]["membrane"] == plain[name]["nucleus"] + plain[name]["cytoplasm"]


def test_membrane_compartment_grades_by_the_band(example, ring_slide, tmp_path):
    # with the default cut-offs A (full ring) measured moderate, B lower, C negative; pin what is measured, read from cells.csv's class column
    ...


def test_width_change_reruns_the_cells_stage(example, ring_slide, tmp_path, capsys):
    # like test_mode_change_reruns_the_cells_stage: a width added re-runs cells, classify, score only and the
    # three keys appear in ihc_pipeline.json; new --cutoffs with the width re-run classify and score only;
    # removing the width restores the first run's cells exactly
    ...
```

The implementer runs the slide once, reads the measured values (B's completeness, the membrane areas, the DAB means) and pins them as exact numbers with a comment giving the geometry that explains each, as the gap tests do. The class column's name is whatever `cells.csv` already carries for the classify stage (see `test_counts_follow_the_stage`).

- [ ] **Step 3: Run the new tests to verify they fail** (`-k "ring or width_change"`), then **Step 4: make them pass** by pinning the measured values. No example code change is expected; if one is needed, it is a Task 1 defect: fix it in `examples/ihc_scoring.py` and say so in the report.

- [ ] **Step 5: Run the whole example test file.** Expected: all pass.

- [ ] **Step 6: Commit.**

```bash
git add tests/test_example_ihc_scoring.py
git commit -m "test(example): membrane completeness of a full, a half and no ring; a width change re-runs the cells stage only"
```

### Task 3: Manual and README

**Files:**
- Modify: `examples/ihc_scoring.md` (§3.2 `cells` and `classify` rows, §3.3, new §3.5, §6, §8), `README.md` (the example's line)

**Interfaces:**
- Consumes: Tasks 1 and 2: the option names, texts, defaults, the refusals, and the measured ring values for one worked example.

- [ ] **Step 1: Write §3.3 and §3.5.** §3.3 says the membrane is a fourth compartment with `--membrane-width-um`, the band of that width along the cell's edge, and that the cytoplasm then excludes it. §3.5 "Membrane (`--membrane-width-um`, `--membrane-threshold`)": the band rule in one paragraph (a cell pixel outside the nucleus within the width of any pixel not of the cell: a neighbour, the radius, a gap or hole; the band is the cell's rim, not a detected membrane); `membrane.completeness` in one paragraph (36 sectors of 10° around the nucleus, a sector counts as stained when its mean DAB reaches `--membrane-threshold`, the share of the sectors that hold band pixels; empty for a cell with none); the ring slide's three cells as the worked example with the pinned numbers; how to choose the width (the membrane's thickness on the slide, about 0.5 to 1 µm, 2 to 4 px at 0.25 µm; wider than the cytoplasm leaves none) and the threshold (between the band means of negative and positive cells; a ring at the threshold scores about one half); that the grade does not use completeness and why (one sentence; a combined rule is future work).
- [ ] **Step 2: Update the tables.** §3.2 `cells` row (membrane with a width) and `classify` row (`membrane` among the compartments); §8 rows: `--compartment` values, `--membrane-width-um` (none; the band's width in µm; 1 to 32 px after conversion; with it `cytoplasm.*` exclude the band), `--membrane-threshold` (0.15; DAB optical density for a stained sector; only with a width); §6 adds that `--membrane-width-um` and `--membrane-threshold` change the `cells` stage and the cut-offs still do not. `README.md`: the example's line names the membrane compartment and completeness in half a sentence.
- [ ] **Step 3: Check every number and name against the code** (option names, defaults, the 32 px limit, the error texts, the column names in `cells.csv`), and that `python examples/ihc_scoring.py --help` prints the options as §8 describes.
- [ ] **Step 4: Commit.**

```bash
git add examples/ihc_scoring.md README.md
git commit -m "docs(example): the membrane compartment and completeness in the manual and README"
```
