# Object merging in the bindings and the nucleus example — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Expose the library's object merging (the two action keys and the merged count) to Python and show it in `nucleus_segmentation.py` behind `--merge-distance-um`.

**Architecture:** `RefineAction` gains two optional fields spelled only when set; `merged_objects` rides the flat stage-count tuples through `src/stages.cpp` and `src/slide_run.cpp` into `StageRunResult` and `StageResult`; the example adds a third selection binding and a chain-less merging action, both only when merging is on, and a figure in the refinement summary line.

**Tech Stack:** Python 3 package over pybind11; pytest; the library at `extern/slideio-processor` main d726c83 (`docs/algorithms/object-merging.md`).

**Spec:** `docs/superpowers/specs/2027-01-01-merge-example-design.md`

## Global Constraints

- Python interpreter by path: `C:/Users/Stanislav/anaconda3/envs/processor/python.exe` (no `conda activate`). Package or C++ edits need a wheel rebuild and reinstall from the checkout with `SLIDEIO_INSTALL_DIR` set to `D:/Projects/slideio/slideio-processor/build/slideio-install/release`: `python -m pip wheel . --no-deps -w dist` then `python -m pip install --no-deps --force-reinstall --no-cache-dir dist/slideio_processor-0.1.0-*.whl`; example and test edits need none. Run pytest from the empty directory `C:/Users/Stanislav/AppData/Local/Temp/claude/s/199631365178/scratchpad/pytest-run` with `-q -p no:cacheprovider` and the test file by absolute path. One build or test process at a time on the host.
- The submodule `extern/slideio-processor` is pinned at d726c83 (library main; `git -C extern/slideio-processor fetch origin && git -C extern/slideio-processor checkout d726c83`), committed alone as `build: pin slideio-processor d726c83 (object merging)`.
- `RefineAction` fields after `maximum_neck_ratio`: `merge_distance_px: Optional[int] = None`, `minimum_bridge_intensity_fraction: float = 0.0`. Refusals, in `__post_init__`: `merge_distance_px` a bool or not None and not an `numbers.Integral` → `TypeError("RefineAction: merge_distance_px must be an int or None, got {value!r}")`; outside 0..4096 → `InvalidArgumentError("RefineAction: merge_distance_px must be from 0 to 4096, got {value!r}")`; the fraction a bool or not a `numbers.Real` → `TypeError("RefineAction: minimum_bridge_intensity_fraction must be a number, got {value!r}")`; non-finite or outside 0..1 → `InvalidArgumentError("RefineAction: minimum_bridge_intensity_fraction must be from 0 to 1, got {value!r}")`; fraction above 0 with distance None or 0 → `InvalidArgumentError("RefineAction: minimum_bridge_intensity_fraction needs merge_distance_px of at least 1")`. Stored as `int` and `float`. `to_dict` adds `"mergeDistancePx"` only when the distance is not None and `"minimumBridgeIntensityFraction"` only when the fraction is above 0, after `"maximumNeckRatio"`; `_key` carries both values.
- `merged_objects: int` after `oversize_objects` in `StageRunResult` (`workspace.py`) and `StageResult` (`run.py`); `StageRunRow.mergedObjects` from `runner.mergedObjects()` and the tuple of `runStage` after `row.oversizeObjects` (`src/stages.cpp`); `result.stageMergedObjects(i)` after `stageOversizeObjects(i)` in `toPython` (`src/slide_run.cpp`); both tuple comment lines list it.
- Example: constants `FRAGMENTS = "fragments"`, `DEFAULT_MERGE_BRIDGE_FRACTION = 0.5`, `DEFAULT_FRAGMENT_AREA_FACTOR = 0.5`. Options, with `--refine` only: `--merge-distance-um` (`type=_positive_float("--merge-distance-um")`, default None), `--merge-bridge-fraction` (a new `_merge_bridge_fraction` in `_neck_ratio`'s shape, "must be from 0 to 1"), `--fragment-area-factor` (`type=_positive_float("--fragment-area-factor")`). `parse_args`: the three join the "applies only with --refine" loop; `--merge-bridge-fraction` or `--fragment-area-factor` without `--merge-distance-um` → `self.error("{option} needs --merge-distance-um")`; defaults filled after the clump factor's; with merging on, a fragment factor at or above the clump factor → `self.error("--fragment-area-factor must be below --clump-area-factor ({clump:g})")`.
- `refine_parameters` adds `"merge_distance"`: None when `args.merge_distance_um` is None, else `min(object_size, max(1, round(args.merge_distance_um / pixel_um)))`, and `"fragment_area"`: `args.fragment_area_factor * median_area_px`. `refine_stage`: with merging on, the raster `FRAGMENTS: (ObjectQuery(layer=RAW, at_most={"area": q["fragment_area"]}), anchor)` and the action `RefineAction(FRAGMENTS, merge_distance_px=q["merge_distance"], minimum_bridge_intensity_fraction=args.merge_bridge_fraction)` after `clumps`; without, the definition is unchanged. `refine_halo_px` adds `2 * q["merge_distance"] + 4` when merging is on. Summary line with merging on: `refinement: {raw} raw -> {refined} nuclei: {removed} removed, {merged} merged away, {added} added by splits, {kept} kept whole, {oversize} oversize` with `added = refined - (raw - removed - merged)`; without merging the existing line and formula.
- Commit by explicit paths only; never stage `scripts/mrs_ex1.sh`, `scripts/mrs_ex2.sh`, `scripts/nucs_ex1.sh`, `scripts/nucs_ex2.sh`, `scripts/nucs_ex3.sh` (the user's). All code is AI-generated; the user reviews the branch before any merge.

## Review Focus

1. A merge distance above the stage's `maximumObjectSizePx`: the library refuses with its own text; the Python check stops at 4096 (Task 1 `test_merge_distance_above_the_object_size_is_refused`).
2. A merging action with no operations keeps each group whole and never removes a group of one (Task 1 `test_merging_keeps_groups_whole`: the singles of the gapped slide survive).
3. `--merge-distance-um` so wide that its pixel distance exceeds the object size: the example caps it, so the stage still declares (Task 2 `test_merge_distance_is_capped_at_the_object_size`).
4. The refinement summary without merging is byte-identical to before (Task 3 keeps every pinned line of the clumped-slide tests unchanged and runs them).
5. The pipeline file of a merging run carries the fragments query and the action's keys, so a `SlideRun` from it merges the same (Task 3 `test_merge_pipeline_file`).

---

### Task 1: Pin d726c83; `RefineAction` merge keys; `merged_objects`

**Files:**
- Modify: `extern/slideio-processor` (submodule pointer), `slideio_processor/stages.py` (`RefineAction`, lines 134-195), `slideio_processor/workspace.py` (`StageRunResult`, lines 66-92), `slideio_processor/run.py` (`StageResult`, lines 60-88), `src/stages.cpp` (`StageRunRow` and `runStage`, lines 258-325), `src/slide_run.cpp` (`toPython` and the comment, lines 23-45), `CLAUDE.md` (the refinement paragraph, ~line 121), `README.md` (the refinement section, lines 386-410)
- Test: `tests/test_refine_objects.py`

**Interfaces:**
- Produces: `RefineAction(select, operations=(), minimum_piece_area_px=0, maximum_neck_ratio=1.0, merge_distance_px=None, minimum_bridge_intensity_fraction=0.0)`; `StageRunResult.merged_objects`, `StageResult.merged_objects`. Task 2 builds the action; Task 3 reads the count.

- [ ] **Step 1: Pin the submodule** (the fetch and checkout from Global Constraints), `git add extern/slideio-processor`, commit `build: pin slideio-processor d726c83 (object merging)`.
- [ ] **Step 2: Failing tests in `tests/test_refine_objects.py`** (module constants `_FRAGMENTS = ObjectQuery(layer="raw", at_most={"area": 600.0})`, `_GAPPED_PAIRS = 4`, `_GAPPED_SINGLES = 2`):
  - `test_merge_keys_to_dict`: `RefineAction("f").to_dict()` has neither key; `RefineAction("f", merge_distance_px=0).to_dict()["mergeDistancePx"] == 0` and no fraction key; `RefineAction("f", merge_distance_px=3, minimum_bridge_intensity_fraction=0.25).to_dict()` ends with `"mergeDistancePx": 3, "minimumBridgeIntensityFraction": 0.25`; `RefineAction("f") != RefineAction("f", merge_distance_px=0)` and their hashes differ.
  - `test_merge_key_refusals`, parametrised `(kwargs, error, text)`: `{"merge_distance_px": True}` TypeError "int or None"; `{"merge_distance_px": 2.5}` TypeError; `{"merge_distance_px": -1}` InvalidArgumentError "from 0 to 4096"; `{"merge_distance_px": 4097}` InvalidArgumentError; `{"minimum_bridge_intensity_fraction": "0.5"}` TypeError "must be a number"; `{"merge_distance_px": 1, "minimum_bridge_intensity_fraction": 1.5}` InvalidArgumentError "from 0 to 1"; `{"merge_distance_px": 1, "minimum_bridge_intensity_fraction": float("nan")}` InvalidArgumentError; `{"minimum_bridge_intensity_fraction": 0.5}` InvalidArgumentError "needs merge_distance_px of at least 1"; `{"merge_distance_px": 0, "minimum_bridge_intensity_fraction": 0.5}` the same.
  - Fixture `gapped_slide(tmp_path)`: a 512x512 RGB PNG, background (240, 240, 240), discs (40, 40, 40) of radius 12: two singles at (60, 60) and (120, 60); four pairs, centres (60 + 110 i, 200) and (92 + 110 i, 200) for i in 0..3 (32 px apart: an 8 px gap, Manhattan gap 7).
  - Helper `_merge(fraction, distance=8)`, a sibling of `_refine`: the same mask chain and `segment.refine_objects` parameters (`maximumObjectSizePx=64`, `oversizeObjects="Keep"`) with `actions=[RefineAction("fragments", merge_distance_px=distance, minimum_bridge_intensity_fraction=fraction)]`, and `reads_layers_as_raster={"all": ("raw", _ANCHOR), "fragments": (_FRAGMENTS, _ANCHOR)}`.
  - `test_merging_joins_gapped_pairs`: `_run(gapped_slide, tmp_path, _merge(0.0))` (adapt `_run`'s raw count assertion: take the expected raw count as a parameter, default `_SINGLES + _PAIRS + 1`): `count == _GAPPED_SINGLES + _GAPPED_PAIRS`, `result.merged_objects == _GAPPED_PAIRS`, `result.objects_written == count`, `result.removed_objects == 0`, `result.kept_whole_objects == 0`, `result.oversize_objects == 0`.
  - `test_merging_keeps_groups_whole`: the same run: `ws.count(layer="refined", at_most={"area": 600.0}) == _GAPPED_SINGLES` and `ws.count(layer="refined", at_least={"area": 800.0}) == _GAPPED_PAIRS` (a merged pair with its bridge is about 2 x 452 plus the bridge).
  - `test_bridge_fraction_refuses_an_empty_gap`: `_merge(0.5)`: the first plane is the threshold mask, 0 in the gap, so `count == _GAPPED_SINGLES + 2 * _GAPPED_PAIRS` and `result.merged_objects == 0`.
  - `test_merge_distance_above_the_object_size_is_refused`: `_merge(0.0, distance=100)` with `maximumObjectSizePx=64`: `pytest.raises((InvalidArgumentError, StageError), match="mergeDistancePx")` at `declare_stage` or `run_stage`, whichever the library uses (pin where in a comment).
  - `test_merged_count_in_a_slide_run`: as `test_pipeline_file_round_trip` with `_merge(0.0)` on the gapped slide: `stages["refined"].merged_objects == expected.merged_objects == _GAPPED_PAIRS`.
- [ ] **Step 3: Run** `python -m pytest <abs>/tests/test_refine_objects.py -q -p no:cacheprovider -k "merge or gapped or bridge"` → FAIL (unexpected keyword `merge_distance_px`).
- [ ] **Step 4: Implement** the fields, validation, `_key`, `to_dict` and the docstring sentences (the design's part 2) in `stages.py`; `merged_objects` in `workspace.py` and `run.py` with one docstring sentence each; `src/stages.cpp` and `src/slide_run.cpp` as Global Constraints say.
- [ ] **Step 5: Rebuild and reinstall the wheel; run the whole file** `python -m pytest <abs>/tests/test_refine_objects.py -q -p no:cacheprovider` → PASS, then `tests/test_run_stage.py`, `tests/test_slide_run.py`, `tests/test_stages.py` → PASS (the tuples grew by one).
- [ ] **Step 6: Docs**: CLAUDE.md's refinement paragraph lists `merged_objects` after `oversize_objects` and the two `RefineAction` fields; README: a "**Merging.**" bullet after "Actions" (the design's part 6) and `merged_objects` in "Counts"; the sample's print line gains `result.merged_objects`.
- [ ] **Step 7: Commit** `feat: RefineAction merge keys and the merged_objects count` (stages.py, workspace.py, run.py, src/stages.cpp, src/slide_run.cpp, tests/test_refine_objects.py, CLAUDE.md, README.md).

### Task 2: The example's options, parameters, stage and halo

**Files:**
- Modify: `examples/nucleus_segmentation.py` (constants ~line 200; `refine_parameters` 551-567; `refine_halo_px` 570-574; `refine_stage` 658-684; `_Parser.parse_args` 795-812; `build_parser` 912-919; the new `_merge_bridge_fraction` beside `_neck_ratio` 757)
- Test: `tests/test_example_nucleus_segmentation.py` (after the `--refine` parser tests, lines 407-445)

**Interfaces:**
- Consumes: `RefineAction(..., merge_distance_px, minimum_bridge_intensity_fraction)` from Task 1.
- Produces: `args.merge_distance_um`, `args.merge_bridge_fraction`, `args.fragment_area_factor`; `refine_parameters(...)["merge_distance"]`, `["fragment_area"]`; `refine_stage` with the fragments binding; `refine_halo_px` with merging. Task 3 runs them end to end.

- [ ] **Step 1: Failing parser and definition tests**:
  - `test_merge_defaults`: `parse("--refine")` has `merge_distance_um is None`, `merge_bridge_fraction == 0.5`, `fragment_area_factor == 0.5`; `parse("--refine", "--merge-distance-um", "1")` has `merge_distance_um == 1.0` and the same defaults.
  - Extend `test_refine_options_need_refine`'s parametrize with `("--merge-distance-um", "1")`, `("--merge-bridge-fraction", "0.3")`, `("--fragment-area-factor", "0.6")`.
  - `test_merge_options_need_merge_distance`, parametrised over `("--merge-bridge-fraction", "0.3")` and `("--fragment-area-factor", "0.6")`: `parse("--refine", option, value)` exits 2 with `option` and `--merge-distance-um` in stderr.
  - Extend `test_refine_option_ranges` with `("--merge-distance-um", "0")`, `("--merge-distance-um", "nan")`, `("--merge-bridge-fraction", "1.5")`, `("--merge-bridge-fraction", "-0.1")`, `("--fragment-area-factor", "0")` (each with `--merge-distance-um=1` added when the option is not that one: pass `extra` through a second parametrize or build the argv in the test).
  - `test_fragment_factor_must_be_below_the_clump_factor`: `parse("--refine", "--merge-distance-um", "1", "--fragment-area-factor", "1.8")` exits 2, stderr has "--fragment-area-factor" and "--clump-area-factor".
  - `test_refine_stage_with_merging`: `args = parse("--refine", "--merge-distance-um", "1", "--pixel-size-um", "0.25")`, `definition = example.refine_stage(None, 0.25, args, 1000.0)`: `set(definition.reads_layers_as_raster) == {"all", "clumps", "fragments"}`, the fragments query's `at_most == {"area": 500.0}`; `actions = json.loads(definition.pipeline.operations[-1][1]["actions"])`: two entries, the second `{"select": "fragments", "operations": [], "minimumPieceAreaPx": 0, "maximumNeckRatio": 1.0, "mergeDistancePx": 4, "minimumBridgeIntensityFraction": 0.5}`; with `parse("--refine", "--pixel-size-um", "0.25")` one action, two bindings, no `mergeDistancePx` in the text.
  - `test_merge_distance_is_capped_at_the_object_size`: `parse("--refine", "--merge-distance-um", "1000", "--pixel-size-um", "0.25")`: `example.refine_parameters(0.25, args, 1000.0)["merge_distance"] == example.refine_parameters(0.25, args, 1000.0)["object_size"]`.
  - `test_refine_halo_with_merging`: `example.refine_halo_px(0.25, merging_args) == example.refine_halo_px(0.25, plain_args) + 12` for `--merge-distance-um 1` (4 px: 2 x 4 + 4).
- [ ] **Step 2: Run** `python -m pytest <abs>/tests/test_example_nucleus_segmentation.py -q -p no:cacheprovider -k "merge or fragment"` → FAIL (unrecognized arguments).
- [ ] **Step 3: Implement** the constants, the type helper, the options (help texts: `--merge-distance-um` "with --refine: glue raw nuclei the watershed cut apart back together when they lie at most this far apart, edge to edge, and the stain continues between them (default: no merging)"; `--merge-bridge-fraction` "with --merge-distance-um: the blurred hematoxylin along the path between two fragments must be at least this fraction of the hematoxylin in the fragments beside it, 0 to 1 (default 0.5; 0 merges on distance alone)"; `--fragment-area-factor` "with --merge-distance-um: a raw nucleus at most this many times the median nucleus area is a fragment that may be merged (default 0.5; equal halves need 0.6 or more); must be below --clump-area-factor"), `parse_args`, `refine_parameters`, `refine_stage`, `refine_halo_px`, and the summary line in `main` (Global Constraints). Update `refine_stage`'s docstring with one sentence on the fragments.
- [ ] **Step 4: Run** the whole file → PASS (no rebuild needed).
- [ ] **Step 5: Commit** `feat: nucleus example merges fragments behind --merge-distance-um` (examples/nucleus_segmentation.py, tests/test_example_nucleus_segmentation.py).

### Task 3: End-to-end tests, the docstring manual

**Files:**
- Modify: `examples/nucleus_segmentation.py` (module docstring lines 30-39)
- Test: `tests/test_example_nucleus_segmentation.py` (after the `--refine` end-to-end tests, ~line 560)

**Interfaces:**
- Consumes: Task 2's options and Task 1's `merged_objects`.

- [ ] **Step 1: Failing end-to-end tests**:
  - Fixture `fragmented_slide(tmp_path)`: as `clumped_slide` (1200x1200, 72 dpi, the tissue square, disc colour (70, 40, 120)): nine singles of radius 18 at (150 + 120 i, 200) for i in 0..8; four pairs of radius-12 discs at (200 + 250 i, 600) and (200 + 250 i + 28, 600) for i in 0..3 (centres 28 px apart: a 4 px gap, Manhattan gap 3); the gap's pixels, the 4 x 24 column between each pair's discs, in a lighter purple (start at (170, 140, 200); the builder tunes it so that the raw stage keeps the discs apart and `--merge-bridge-fraction 0` merges while `1` does not; record the colour and the blurred hematoxylin ratio you observed in the fixture docstring).
  - `_merge_argv(slide, tmp_path, *extra)` = `_refine_argv(slide, tmp_path, "--refine", "--merge-distance-um", "1", *extra)`.
  - `test_merge_joins_fragments`: `example.main(_merge_argv(fragmented_slide, tmp_path, "--merge-bridge-fraction", "0"))`: the output has `refinement: 17 raw -> 13 nuclei: 0 removed, 4 merged away, 0 added by splits, 0 kept whole, 0 oversize`; `nuclei.geojson` 13 features, `nuclei_raw.geojson` 17.
  - `test_merge_bridge_fraction_keeps_fragments_apart`: `--merge-bridge-fraction 1`: `refinement: 17 raw -> 17 nuclei: 0 removed, 0 merged away, 0 added by splits, 0 kept whole, 0 oversize`.
  - `test_merge_default_fraction_merges_stained_gaps`: the default fraction (0.5) on the same slide: the line reads `4 merged away` (if the fixture's ratio lands below 0.5, lower the gap colour's lightness until it does, and keep `1` refusing).
  - `test_merge_pipeline_file`: after `test_merge_joins_fragments`'s run, the pipeline file's `nuclei` stage has two `readsLayersAsRaster` entries with a query; the one bound to `fragments` has `atMost == [{"name": "area", "value": approx(0.5 * median)}]` (median from the raw layer as `test_refine_pipeline_file` does); `SlideRun(PipelineFile.from_json(text), fragmented_slide, tmp_path / "ws2", tmp_path / "out2").run()` gives the `nuclei` stage `merged_objects == 4`.
  - `test_merge_rerun_is_up_to_date`: a second identical run prints `refinement: 17 raw -> 13 nuclei (up to date)`.
  - `test_refine_without_merging_is_unchanged`: run `_refine_argv(fragmented_slide, tmp_path, "--refine")`: `refinement: 17 raw -> 17 nuclei: 0 removed, 0 added by splits, 0 kept whole, 0 oversize` (no merged figure) and the pipeline file's `nuclei` stage has one query.
- [ ] **Step 2: Run** `-k "merge or fragment"` → FAIL (the fixture's counts or the line).
- [ ] **Step 3: Tune the fixture** until the tests pass; no production change is expected. If a count other than the merged figure differs from the lines above (a kept-whole or oversize figure from the library), report it rather than repin.
- [ ] **Step 4: Run the whole file** `python -m pytest <abs>/tests/test_example_nucleus_segmentation.py -q -p no:cacheprovider` → PASS, every clumped-slide line unchanged.
- [ ] **Step 5: Docstring**: the module docstring's `--refine` paragraph gains, after the neck-ratio sentence, "With --merge-distance-um (brightfield, with --refine) a raw nucleus at most --fragment-area-factor (0.5) times the median area is a fragment; two fragments at most that far apart, edge to edge, whose blurred hematoxylin along the path between them is at least --merge-bridge-fraction (0.5) of the hematoxylin beside it are merged into one nucleus (equal halves of a nucleus need --fragment-area-factor 0.6 or more)." and the printed block shows the merging form with `<m> merged away` and `added = refined - (raw - removed - merged)`. The opening line "one more with --refine" stays.
- [ ] **Step 6: Commit** `test: fragment merging end to end; the manual's --merge-distance-um paragraph` (examples/nucleus_segmentation.py, tests/test_example_nucleus_segmentation.py).
