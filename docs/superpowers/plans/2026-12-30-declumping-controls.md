# Declumping Controls Implementation Plan (bindings)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Expose the nucleus example's two declumping controls, the blur sigma and the marker distance, as options with today's values as defaults, and measure and document what they do.

**Architecture:** `nuclei_parameters` takes the marker distance from `args` when given; `BLUR_SIGMA` becomes the parsed `args.blur_sigma_px` wherever a `pixel.gaussian_blur` is added or a halo computed from it. Everything downstream (opening radius, local_maxima distance, halos, tile) follows the existing formulas. A throwaway measurement script produces the table the manual and the library note quote.

**Tech Stack:** Python 3.12, argparse, pytest; conda env `C:/Users/Stanislav/anaconda3/envs/processor/python.exe`; wheel at library 059d476 already installed (no library change, no rebuild).

**Spec:** `docs/superpowers/specs/2026-12-30-declumping-controls-design.md`

## Global Constraints

- Defaults byte-identical to today: `--blur-sigma-px` default 1.0; `--marker-distance-um` default none → `max(1, int(0.6 * radius))`.
- `--marker-distance-um VALUE` → `marker_distance = max(1, int(value / pixel_um))`; `--blur-sigma-px` must be > 0 and finite; `--marker-distance-um` must be > 0 and finite; refusals through `argparse.ArgumentTypeError`, messages `--blur-sigma-px must be greater than 0` and `--marker-distance-um must be greater than 0` (non-numbers and non-finite: the existing `not a number` / `must be a finite number` style of `_seed_floor`).
- Both options accepted in both seed modes and in fluorescence; the refinement stage's marker distance (0.4 r) untouched.
- Tests from `D:/Projects/slideio/sp-pytest-run` with `-q -p no:cacheprovider`; the example's tests via `-k nucleus`. One test run at a time on the host.
- Commit by explicit paths; never stage `scripts/*_ex*.sh` or anything untracked you did not create.
- The measurement script lives in the scratchpad, never in the repo; only its table is copied into the manual and the task report.
- Human review before merge: every report says so.

## Review Focus

1. A blur sigma so large that the halo and tile exceed the context budget: `tile_size_px` already caps; the test `test_tile_keeps_the_grown_tile_within_the_context_budget` covers the formula, Task 1 adds a case with sigma 8.
2. A marker distance wider than the radius makes the opening radius ≥ radius + 1 and the mask loses whole nuclei: documented in the manual; Task 2's measurement shows the count falling at 1.0 × radius if it does.
3. `--marker-distance-um` smaller than one pixel: clamps to 1 (the existing `max(1, …)`); a unit test pins it.
4. A workspace created with the defaults and re-run with an option: the stage definitions differ, so the stages re-run (existing behaviour); the end-to-end test asserts the pipeline file carries the new value.
5. `--blur-sigma-px` in blob mode changes the blob seeds stage's halo (`3 + ceil(3 sigma)` term) and the nuclei stage's: `test_stage_halos_by_mode` gains a parametrised case.

---

### Task 1: The two options and their plumbing

**Files:**
- Modify: `examples/nucleus_segmentation.py` (`BLUR_SIGMA` uses at lines ~273-275, 455-470, 490-495, 558-570; `nuclei_parameters` 278-320; `build_parser` 780-876)
- Test: `tests/test_example_nucleus_segmentation.py`

**Interfaces:**
- Produces: `args.blur_sigma_px: float` (default 1.0), `args.marker_distance_um: Optional[float]` (default None); `nuclei_parameters(pixel_um, args, mode)["marker_distance"]` honours the option; `chain_head(roi, mode, channel, sigma)` or an equivalent: every `pixel.gaussian_blur` the example adds takes `args.blur_sigma_px`; `mask_halo_px`, `chain_halo_px`, `blob_nuclei_halo_px`, `seed_parameters` use it in place of `BLUR_SIGMA`.

- [ ] **Step 1: Write the failing tests**

```python
def test_declumping_defaults(parse):
    args = parse()
    assert args.blur_sigma_px == 1.0 and args.marker_distance_um is None

@pytest.mark.parametrize("option,value,message", [
    ("--blur-sigma-px", "0", "--blur-sigma-px must be greater than 0"),
    ("--blur-sigma-px", "-1", "--blur-sigma-px must be greater than 0"),
    ("--blur-sigma-px", "nan", "must be a finite number"),
    ("--marker-distance-um", "0", "--marker-distance-um must be greater than 0"),
    ("--marker-distance-um", "inf", "must be a finite number"),
    ("--marker-distance-um", "x", "not a number"),
])
def test_declumping_option_ranges(parse, capsys, option, value, message):
    with pytest.raises(SystemExit):
        parse(option, value)
    assert message in capsys.readouterr().err

def test_marker_distance_option_sets_the_pixel_distance(example, parse):
    # 0.25 um/px, diameter 3 um: r = 6, default int(0.6 * 6) = 3.
    assert example.nuclei_parameters(0.25, parse(), "brightfield")["marker_distance"] == 3
    p = example.nuclei_parameters(0.25, parse("--marker-distance-um", "1.5"), "brightfield")
    assert p["marker_distance"] == 6 and p["opening_radius"] == 7
    assert example.nuclei_parameters(0.25, parse("--marker-distance-um", "0.1"), "brightfield")["marker_distance"] == 1

def test_blur_sigma_option_reaches_every_blur_and_halo(example, parse):
    args = parse("--blur-sigma-px", "2.5")
    for stage in (example.nuclei_stage(None, 0.25, args, "brightfield", None, _FIXED),
                  example.mask_stage(None, 0.25, args, "brightfield", None, _FIXED),
                  example.seeds_stage(None, 0.25, args, "brightfield", None)):
        blurs = [p for n, p in stage.pipeline.operations if n == "pixel.gaussian_blur"]
        assert blurs and all(p == {"sigma": 2.5} for p in blurs)
    assert example.chain_halo_px(0.25, args, "brightfield", _FIXED) == example.chain_halo_px(0.25, parse(), "brightfield", _FIXED) + (8 - 3)
    assert example.seed_parameters(0.25, args, "brightfield")["halo"] == 8 + math.ceil(3 * 0.7 * 6) + 3

def test_marker_distance_option_reaches_both_seed_modes(example, parse):
    args = parse("--marker-distance-um", "1.5", "--seeds", "blob")
    nuclei = example.nuclei_stage(None, 0.25, args, "brightfield", None, _FIXED, seeds=example.SEEDS)
    ws = dict(nuclei.pipeline.operations)["segment.watershed"]
    assert ws["minimumMarkerDistancePx"] == 6
    seeds = dict(example.seeds_stage(None, 0.25, args, "brightfield", None).pipeline.operations)
    assert seeds["segment.local_maxima"]["minimumDistancePx"] == 6
    assert example.seed_parameters(0.25, args, "brightfield")["minimum_distance"] == 6
```

Add to `test_tile_keeps_the_grown_tile_within_the_context_budget` (or a sibling) a case where the chain halo is computed with `--blur-sigma-px 8` and the tile still fits `MAX_CONTEXT_PX`. Keep `test_distance_mode_definitions_unchanged`, `test_blob_definitions_*` and `test_stage_halos_by_mode` passing unchanged: they are the byte-identical proof. Adjust the `nuclei_stage` keyword name to the real one (read the signature at line 611).

- [ ] **Step 2: Run the tests to verify they fail**

Run (from `D:/Projects/slideio/sp-pytest-run`): `C:/Users/Stanislav/anaconda3/envs/processor/python.exe -m pytest D:/Projects/slideio/slideio-processor-python/tests/test_example_nucleus_segmentation.py -q -p no:cacheprovider -k "declumping or marker_distance_option or blur_sigma_option"`
Expected: FAIL (unrecognised arguments / attribute errors).

- [ ] **Step 3: Implement**

In `build_parser`: `--blur-sigma-px` (type `_positive_float("--blur-sigma-px")`, default 1.0, help "sigma of the smoothing before the threshold and the watershed, in pixels (default %(default)s); raise it when one nucleus is cut in two; more blur can remove small or pale-rimmed nuclei; reaches the mask, seeds and nuclei stages, not the refinement stage of --refine") and `--marker-distance-um` (same validator factory, default None, help "two peaks at or below this distance are one nucleus (default 0.6 x the nucleus radius); raise it a little when one nucleus gives two objects; lower it when touching nuclei with a neck between them stay one; raising it also widens the opening, which removes nuclei narrower than about twice this distance"). Write `_positive_float(name)` returning a validator that raises `ArgumentTypeError` with the messages in Global Constraints. In `nuclei_parameters`: `marker_distance = max(1, int(args.marker_distance_um / pixel_um)) if args.marker_distance_um is not None else max(1, int(0.6 * radius))`. Replace every use of `BLUR_SIGMA` by `args.blur_sigma_px` (thread `args` or the sigma where the function lacks it; keep `BLUR_SIGMA = 1.0` only as the parser default's source). Update the module docstring's option list and the comment block near line 455-470.

- [ ] **Step 4: Run the example's tests**

Run the Step 2 command with `-k nucleus`. Expected: all pass (previous count 97 plus the new tests).

- [ ] **Step 5: Commit**

```bash
git add examples/nucleus_segmentation.py tests/test_example_nucleus_segmentation.py
git commit -m "feat(example): --blur-sigma-px and --marker-distance-um expose the declumping controls; defaults unchanged"
```

### Task 2: Measurement and the manual

**Files:**
- Create (scratchpad only, not committed): a script running `example.main` over the grid.
- Modify: `examples/nucleus_segmentation.md` (§6.4 gets a sibling §6.5 "Declumping", §9 troubleshooting rows, §10 option reference), `README.md` (one clause in the example's bullet), `examples/nucleus_segmentation.py` (module docstring if the manual's advice needs a line there)
- Test: `tests/test_example_nucleus_segmentation.py`

**Interfaces:**
- Consumes: Task 1's options.

- [ ] **Step 1: Measure**

With the fixtures `touching_slide` and `clumped_slide` from the test file (build them from the fixture functions in a scratchpad script; pixel size as the tests assume, `--nucleus-diameter-um 5 --hematoxylin-threshold 0.3` for `touching_slide`, the clumped slide's own argv from `_refine_argv`), run both seed modes over blur sigma {0.5, 1, 2, 3} px and marker distance {0.4, 0.6, 0.8, 1.0} × radius (as `--marker-distance-um` = factor × 2.5 µm for r = 10 px at 0.25 µm), and record per run: object count, the pair areas from `_pair_areas` where applicable, dropped pixels (blob mode). Save the table as Markdown to `<workspace>/measurement.md` (the SDD workspace path is in your dispatch) and paste it into the report.

- [ ] **Step 2: Write the failing end-to-end tests**

From the table pick one blur value and one marker-distance value that change the distance-mode object count on `touching_slide` from the default (12), and pin them:

```python
def test_blur_sigma_changes_the_split(example, touching_slide, tmp_path):
    example.main(_distance_argv(touching_slide, tmp_path, "--blur-sigma-px", "<value>"))
    assert len(_features(tmp_path / "out" / "nuclei.geojson")) == <count>
    stages = _pipeline_stages(tmp_path)
    assert dict(stages["nuclei"]["pipeline"])["pixel.gaussian_blur"] == {"sigma": <value>}  # adapt to the file's shape

def test_marker_distance_changes_the_split(example, touching_slide, tmp_path):
    example.main(_distance_argv(touching_slide, tmp_path, "--marker-distance-um", "<value>"))
    assert len(_features(tmp_path / "out" / "nuclei.geojson")) == <count>
```

If no value in the grid changes the count on `touching_slide`, use `clumped_slide` and say so in the test's docstring. Read `_pipeline_stages` for the file's real shape before asserting on it.

- [ ] **Step 3: Run them to verify they fail** (before the pins are right they fail; after Step 1 they should pass at once, so the failing run here is `--blur-sigma-px` with a deliberately wrong count, then correct it). Expected: FAIL then PASS.

- [ ] **Step 4: The manual**

§6.5 "Declumping (`--blur-sigma-px`, `--marker-distance-um`)": what each does to the split count in one paragraph each; the coupling with the opening radius (`max(ceil(0.3 r), marker_distance + 1)`) and the blob seeds' suppression and halo; the measured table (condensed to counts per setting, both modes, with the fixture named and the sentence "synthetic, noise-free slides; no real slide was measured"); how to choose (defaults first; blur up one step when a nucleus is cut in two; distance up a little when one nucleus still gives two objects (it also widens the opening: nuclei narrower than about twice the distance are removed); a pair without a dip is `--seeds blob`'s or `--refine`'s case, see §6.3/§6.4; a wider distance can lose narrow nuclei through the opening). §9: a row "one nucleus comes out as two" → blur or distance; a row "narrow nuclei vanished after raising --marker-distance-um" → the opening. §10: the two options. README: extend the example's bullet with "with the blur and marker distance exposed for declumping". Run `-k nucleus` once more (docstring may have changed).

- [ ] **Step 5: Commit**

```bash
git add examples/nucleus_segmentation.md examples/nucleus_segmentation.py tests/test_example_nucleus_segmentation.py README.md
git commit -m "docs(example),test: declumping with the blur and the marker distance, measured on the synthetic fixtures"
```
