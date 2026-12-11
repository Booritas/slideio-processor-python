# Nucleus refinement example Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `examples/nucleus_segmentation.py --refine` splits clumped nuclei and removes
non-nuclei with `segment.refine_objects`, reports what changed and shows it on the overlay.

**Architecture:** With `--refine` (brightfield only) today's nuclei chain writes primitive
layer `nuclei_raw`; after it runs, the script reads the median raw area and declares stage
`nuclei` as `segment.refine_objects` over `nuclei_raw` with two query bindings (`junk`,
`clumps`) and two `RefineAction`s. Without `--refine` the script is unchanged.

**Tech Stack:** Python 3.12, slideio 2.11.1, the installed slideio-processor wheel (main
daa3b23), NumPy, Pillow, pytest.

**Spec:** `docs/superpowers/specs/2026-12-11-nucleus-refinement-example-design.md`

## Global Constraints

- Branch `feat/nucleus-refinement-example`. No package or native change: example, its test
  file and its manual only.
- Tests run from `$TEMP/mrs_t` against the installed wheel (no rebuild needed):
  `cd "$TEMP/mrs_t" && /c/Users/Stanislav/anaconda3/envs/processor/python.exe -m pytest /d/Projects/slideio/slideio-processor-python/tests/test_example_nucleus_segmentation.py -q`
  ("**the example tests**"); the full suite (`.../tests -q`) before the last commit.
- Without `--refine` every output is byte-for-byte today's (stage names, layers, files,
  printed lines). Existing tests must pass unchanged.
- Defaults: `--clump-area-factor` 1.8 (> 1), `--junk-hematoxylin` 0.40 (≥ 0; 0 = rule off),
  `--neck-ratio` 0.85 (0 to 1). These three without `--refine`, or `--refine` in fluorescence
  mode, exit 2 via `parser.error` naming the option.
- Refinement parameters, r = the nucleus radius in pixels as `nuclei_parameters` derives it:
  `maximumObjectSizePx = min(4096, ceil(6 r))`, `oversizeObjects="Keep"`,
  `minimumAreaPx` = the raw stage's, `measurements="Area,Perimeter"`;
  clumps chain `pixel.distance_weight(maximumDistancePx=ceil(r))` →
  `segment.watershed(minimumMarkerDistancePx=max(1, round(0.4 r)), maximumMarkerSpacingPx=ceil(6 r), unreachedForeground="Drop")`,
  `minimum_piece_area_px=round(0.3 × median)`, `maximum_neck_ratio=--neck-ratio`.
  Junk action first. Raw watershed measurements `"Area,Perimeter,Shape,PlaneMean"`.
- Printed line: `refinement: <raw> raw -> <refined> nuclei: <removed> removed, <added> added by splits, <kept> kept whole, <oversize> oversize`,
  added = refined − (raw − removed).
- Data protection: test images are synthetic; the spike uses a public MoNuSeg crop; nothing
  from a slide is committed.

## Review Focus

1. Re-running with the same options: every stage reports up to date (the median is stable, so
   the refinement declaration is unchanged) — Task 3 test.
2. Turning `--refine` off after a refined run: `nuclei` goes back to today's chain and the
   exports are today's — Task 3 test.
3. A region with no raw nuclei: the refinement stage runs, prints `0 raw -> 0 nuclei`, no crash
   on an empty median — Task 3 test.
4. `--junk-hematoxylin 0`: no junk action and no `junk` binding (a selection that is never
   used is not declared) — Task 3 test.
5. The overlay with `--refine` draws raw (red) under refined (green) — Task 4 test checks red
   pixels exist where a removed object was.

---

### Task 1: Spike — which plane mean is the hematoxylin

**Files:** none committed; script in the session scratchpad.

- [ ] **Step 1:** Run today's brightfield chain (as `nuclei_stage` builds it, measurements
  `"Area,Perimeter,Shape,PlaneMean"`) on a MoNuSeg crop from
  `D:/Projects/slideio/images/images/analysis/nucleus-segmenation/MoNuSeg/` with
  `--pixel-size-um 0.25`, into a primitive layer. Print the `plane.<i>.mean` names and, for a
  few objects, their values beside the mean hematoxylin computed in NumPy from
  `pixel.stain_deconvolution` + blur over the object's mask (or by comparing to plausible
  optical density ranges: hematoxylin 0.2–1.5, distance in pixels 1–r).
- [ ] **Step 2:** Ledger a ruling: the measurement name the junk rule bounds
  (`JUNK_MEASUREMENT` constant), or "none carries it: junk rule dropped" (then Task 2 drops
  `--junk-hematoxylin` and Task 3 the junk action; report it to the owner at the end).
  Also note the raw median area and whether the clump split on that crop looks right.

### Task 2: Options

**Files:**
- Modify: `examples/nucleus_segmentation.py` (`build_parser`, the checks at the top of `main`)
- Test: `tests/test_example_nucleus_segmentation.py`

**Interfaces:**
- Produces: `args.refine: bool`, `args.clump_area_factor: float`,
  `args.junk_hematoxylin: float`, `args.neck_ratio: float`; constants `RAW = "nuclei_raw"`,
  `JUNK_MEASUREMENT` (Task 1's name).

- [ ] **Step 1: Failing tests:**
  - `test_refine_defaults(parse)`: `--refine` → `refine is True`, factor 1.8, junk 0.40, neck 0.85.
  - `test_refine_options_need_refine` (parametrized over the three options with a valid value)
    → `SystemExit` code 2, stderr names the option.
  - `test_refine_option_ranges` (parametrized: factor `1`, `0.5`, `nan`; junk `-0.1`, `inf`;
    neck `-0.1`, `1.5`, `nan`) → exit 2 naming the option.
  - `test_refine_refused_in_fluorescence(example, <a 1-channel slide fixture>, tmp_path)` →
    exit 2, message contains `--refine`.
- [ ] **Step 2:** Run the example tests. Expected: the new tests FAIL (unknown option).
- [ ] **Step 3:** Implement with argparse `type=` validators (follow the existing ones in the
  script if any; otherwise small functions raising `argparse.ArgumentTypeError`); the
  "needs --refine" and fluorescence checks via `parser.error` (main must have the parser:
  keep `build_parser()` and call `.error` on it).
- [ ] **Step 4:** Run the example tests. Expected: all pass.
- [ ] **Step 5: Commit** `examples: nucleus_segmentation --refine options`.

### Task 3: The refinement stage

**Files:**
- Modify: `examples/nucleus_segmentation.py` (`nuclei_stage` gains `layer` and
  `measurements` arguments; new `refine_stage`, `median_area`; `main`'s stage loop, summary
  and exports; `chain_halo_px`/tile use the larger halo)
- Test: `tests/test_example_nucleus_segmentation.py`

**Interfaces:**
- Produces:
  - `nuclei_stage(roi, pixel_um, args, mode, channel=None, threshold=None, *, layer=NUCLEI, measurements="Area,Perimeter") -> StageDefinition`; stage name equals `layer`.
  - `refine_stage(roi, pixel_um, args, median_area_px: float) -> StageDefinition` (stage and layer `nuclei`, restricted to `RAW`).
  - `refine_halo_px(pixel_um, args) -> int`.
  - `median_area(ws, layer) -> float` (0.0 when the layer is empty).
- Consumes: Task 2's args and constants.

The fixture `clumped_slide` (in the test file): a 1200×1200 RGB PNG at 72 dpi (so the script
assumes 0.25 µm) with a pink tissue square as `large_stained_slide`, eight separate dark
purple discs, four touching pairs the raw watershed leaves as one object, and three pale
purple discs (hematoxylin below 0.40 after deconvolution). The executor tunes the geometry
(disc radius, overlap, an intensity dip between pair members) and `--nucleus-diameter-um`
until the raw stage gives 8 + 4 + 3 objects; ledger the values as a ruling.

- [ ] **Step 1: Failing tests:**
  - `test_refine_splits_and_removes`: `main([... "--refine"])` → stdout has
    `refinement: 15 raw -> 16 nuclei: 3 removed, 4 added by splits` (adjust to Task 1's ruling
    if the junk rule is dropped); `nuclei.geojson` has 16 features; `nuclei_raw.geojson` 15.
  - `test_refine_rerun_is_up_to_date`: second identical run → every stage `up to date` and stdout has `refinement: 15 raw -> 16 nuclei (up to date)`.
  - `test_refine_off_restores_today`: refined run, then the same command without `--refine` →
    `nuclei.geojson` equals (feature count and coordinates) a fresh run without `--refine`
    in another workspace.
  - `test_refine_empty_region`: `--refine --roi` over a region with no nuclei → stdout has
    `refinement: 0 raw -> 0 nuclei`, exit normally.
  - `test_refine_without_junk_rule`: `--junk-hematoxylin 0` → the stage record of `nuclei`
    (`ws.stage("nuclei").record`) has no `junk` binding; the pale discs survive.
  - `test_refine_pipeline_file`: `nuclei_pipeline.json` has stages `tissue`, `nuclei_raw`,
    `nuclei`, and its `nuclei` stage's `readsLayersAsRaster` has a `query` with an `atLeast`
    `area` bound equal to 1.8 × the median.
- [ ] **Step 2:** Run the example tests. Expected: the new tests FAIL.
- [ ] **Step 3: Implement.** With `--refine`: declare `RAW` with `declare_primitive_layer`,
  run `tissue` then `nuclei_raw` (the raw `nuclei_stage(..., layer=RAW,
  measurements="Area,Perimeter,Shape,PlaneMean")`), compute `median_area(ws, RAW)` with
  `numpy.median` over `ws.batches(layer=RAW, measurements=["area"])`, then declare and run
  `refine_stage`. Print the refinement line from the `run_stage` result; when the stage is up
  to date, print `refinement: <raw> raw -> <refined> nuclei (up to date)` with the counts
  from `ws.summary` (the run's counts are not stored). Exports add
  `ExportSpec.geojson("nuclei_raw.geojson", RAW)` with `--refine`. Tile size from
  `max(chain_halo_px(...), refine_halo_px(...))`.
- [ ] **Step 4:** Run the example tests. Expected: all pass, existing ones unchanged.
- [ ] **Step 5: Commit** `examples: nucleus_segmentation --refine splits clumps and removes non-nuclei`.

### Task 4: Overlay and manual

**Files:**
- Modify: `examples/nucleus_segmentation.py` (`save_overlay` takes an optional
  `raw_geojson_path`, drawn first in red `(255, 0, 0)`), the module docstring (the third
  stage, the new options, `nuclei_raw.geojson`), `examples/nucleus_segmentation.md`
  (a "Refinement" section after §6, output table rows, the option reference, the fixed median
  in the pipeline file under §8)
- Test: `tests/test_example_nucleus_segmentation.py`

- [ ] **Step 1: Failing test** `test_refine_overlay_marks_removed_objects`: `--refine --roi
  <the clumped slide's tissue> --overlay` → `nuclei_overlay.png` has pure red pixels inside
  the bounding box of one pale disc and none of pure green there.
- [ ] **Step 2:** Run. Expected: FAIL (no red).
- [ ] **Step 3:** Implement; write the docs.
- [ ] **Step 4:** Run the full suite. Expected: all pass.
- [ ] **Step 5: Commit** `examples: nucleus_segmentation --refine overlay and manual`.
