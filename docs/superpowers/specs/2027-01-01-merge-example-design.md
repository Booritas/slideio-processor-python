# Object merging in the Python bindings and the nucleus example (short design)

Date 2027-01-01. Follows the library's roadmap 2.3 (object merging in
`segment.refine_objects`, library main d726c83: `docs/algorithms/object-merging.md`, SDS 06,
UR-SEG-18) as the relate follow-up (`2026-12-31-relate-example-design.md`) followed 2.2.

## Intent

Let Python users ask a refine action to merge the objects it owns that lie within a distance
of each other with stain continuing between them, read how many objects merging took away,
and show it in `nucleus_segmentation.py`: with `--refine`, the raw nuclei the watershed cut
into fragments are glued back into one nucleus. User decisions: the example merges only among
small raw nuclei (below a fraction of the median area), never among normal neighbours, since
the continuity test alone cannot tell a true fragment from two close nuclei in dense tissue;
the merge is opt-in behind an option, so the default `--refine` run and its outputs stay as
they are.

## Approaches

- Two optional fields on `RefineAction`, spelled only when set (chosen): the JSON of every
  existing action stays byte-identical, so pipeline files, equality and the library's own
  writer agree.
- Always spelling `mergeDistancePx: -1`: rejected, it changes every stored action's text.
- A separate `MergeAction` class: rejected, merging is a setting of an action in the library.
- In the example, merging among all non-clump raw nuclei: rejected by the user (small ones
  only); a third selection binding costs one query.

## The parts

1. **The pin.** `extern/slideio-processor` to d726c83 (the merge keys, the merged count). One
   commit, `build: pin slideio-processor d726c83 (object merging)`, as 69cf3d6 did for relate.
   Needs a wheel rebuild.

2. **`RefineAction`** (`slideio_processor/stages.py`) gains `merge_distance_px: Optional[int]
   = None` and `minimum_bridge_intensity_fraction: float = 0.0` after `maximum_neck_ratio`.
   Validation in `__post_init__`, in the file's style: `merge_distance_px` None, or an int
   (a bool is a TypeError "RefineAction: merge_distance_px must be an int or None, got ...")
   from 0 to 4096 (`InvalidArgumentError` "RefineAction: merge_distance_px must be from 0 to
   4096, got ..."; 4096 is the library's largest `maximumObjectSizePx`, the library refuses a
   distance above the stage's own when the stage runs); `minimum_bridge_intensity_fraction` a
   number (TypeError "... must be a number, got ..."), finite, from 0 to 1 (`InvalidArgumentError`
   "... must be from 0 to 1, got ..."), and when above 0 needs a distance of at least 1
   (`InvalidArgumentError` "RefineAction: minimum_bridge_intensity_fraction needs
   merge_distance_px of at least 1"). `to_dict` adds `"mergeDistancePx"` only when the
   distance is not None and `"minimumBridgeIntensityFraction"` only when the fraction is
   above 0, which is how the library writes them; `_key` carries both. The docstring says what
   merging does in two sentences (the objects the action owns within the distance, Manhattan
   gap, with the first plane at least the fraction of the neighbouring object pixels along the
   straight path between them, become one object before the chain runs, and an action with a
   distance and no operations keeps the merged group whole instead of removing it) and points
   to the library's `docs/algorithms/object-merging.md`.

3. **`merged_objects`** after `oversize_objects` in `StageRunRow` and the tuple of
   `runStage` (`src/stages.cpp`, from `StageRunner::mergedObjects()`), in `src/slide_run.cpp`
   (from `SlideRunResult::stageMergedObjects(i)`), in `StageRunResult`
   (`slideio_processor/workspace.py`) and `StageResult` (`slideio_processor/run.py`) with one
   docstring sentence each: the objects merging took away, the sum over merged groups of the
   members less one; 0 for a stage without a merging action. The two tuple comment lines name
   it. CLAUDE.md's refinement paragraph lists it with the other counts.

4. **The example** (`examples/nucleus_segmentation.py`), with `--refine` only:
   - `--merge-distance-um` (positive finite float, default None: no merging): two fragments
     at most this far apart, edge to edge, are merged. `--merge-bridge-fraction` (0 to 1,
     default 0.5, `DEFAULT_MERGE_BRIDGE_FRACTION`): the blurred hematoxylin along the path
     between two fragments must be at least this fraction of the hematoxylin in the
     fragments beside the path, else they stay apart. `--fragment-area-factor` (positive,
     default 0.5, `DEFAULT_FRAGMENT_AREA_FACTOR`): a raw nucleus at most this many times the
     median raw area is a fragment. The parser refuses the three without `--refine` ("applies
     only with --refine", as for `--neck-ratio`) and the last two without `--merge-distance-um`
     ("--merge-bridge-fraction needs --merge-distance-um"); it fills the defaults as
     `parse_args` fills the neck ratio's. A fragment factor at or above the clump factor is
     refused ("--fragment-area-factor must be below --clump-area-factor"), so the two
     selections never overlap.
   - `refine_parameters` gains `"merge_distance"`: `min(object_size, max(1, round(um /
     pixel_um)))` when the option is set, else None; and `"fragment_area"`: the factor times
     the median.
   - `refine_stage`: a third binding `FRAGMENTS = "fragments"` in `reads_layers_as_raster`,
     `(ObjectQuery(layer=RAW, at_most={"area": q["fragment_area"]}), anchor)`, and a second
     action `RefineAction(FRAGMENTS, merge_distance_px=q["merge_distance"],
     minimum_bridge_intensity_fraction=args.merge_bridge_fraction)` with no operations (the
     library keeps a merging group whole), after the clumps action. Both only when merging is
     on; without it the stage is as today, query for query.
   - `refine_halo_px` adds `2 * merge_distance + 4` when merging is on (the library's halo of
     a merging action, `S + 2D + 4 + h`); the printed `refinement halo` follows.
   - The summary line, with merging on: `refinement: {raw} raw -> {refined} nuclei: {removed}
     removed, {merged} merged away, {added} added by splits, {kept} kept whole, {oversize}
     oversize`, where `added = refined - (raw - removed - merged)`; without merging the line is
     unchanged. The up-to-date line is unchanged.
   - The module docstring's `--refine` paragraph gets three lines on the options and the
     summary line's new figure; the "what is printed" block shows both forms.

5. **Tests.**
   - `tests/test_refine_objects.py`: `to_dict` of an action with and without the two keys
     (the old spelling byte-identical); the refusals above (one `parametrize`); equality and
     hash differ on each key; on the pairs slide a merging action over a new selection: a
     pair of discs drawn 2 px apart with a grey gap (hematoxylin about half the disc's) in a
     new fixture or the existing one extended, with `minimum_bridge_intensity_fraction=0.0`
     merged (`merged_objects == 1`, the count one lower) and with 0.9 not merged
     (`merged_objects == 0`); `SlideRun`'s `StageResult.merged_objects` equal to the
     workspace's in the pipeline-file round trip; a library refusal (distance above
     `maximumObjectSizePx`) surfacing at `run_stage` as a `StageError` with the library's text.
   - `tests/test_example_nucleus_segmentation.py`: parser tests (defaults, the three options
     refused without `--refine`, the two refused without `--merge-distance-um`, the ranges,
     the factor order); a `fragmented_slide` fixture (the clumped slide's tissue square and
     dpi, nine single discs of radius 18 px, which set the median at a single's area, about
     1018 px, plus four pairs of radius-12 discs, about 452 px each, so below half the median,
     a few pixels apart, the gap wide enough to stay background after the chain's blur of
     sigma 1 and filled with a lighter purple whose hematoxylin is between the threshold and
     the discs'; 17 raw nuclei, no clump); end to end with the default fragment factor and
     `--merge-distance-um` covering the gap (1 um is 4 px at the fixture's 0.25 um): with
     `--merge-bridge-fraction 0` the line reads `refinement: 17 raw -> 13 nuclei: 0 removed, 4
     merged away, 0 added by splits, 0 kept whole, 0 oversize` and `nuclei.geojson` has four
     fewer features than `nuclei_raw.geojson`; with `--merge-bridge-fraction 1` `0 merged
     away` and the counts equal; the pipeline file's
     refinement stage carries two queries, the fragments' `atMost` area at the factor times the
     median; `refine_halo_px` with and without merging pinned by formula (the library names
     the stage's halo only in a refusal).
   - `tests/test_check_pins.py` unchanged (it reads the submodule).

6. **Docs.** README: in the refinement section, one bullet "**Merging.**" after "Actions"
   (the two fields, the Manhattan distance, the bridge fraction, an empty chain keeps the group
   whole, `merged_objects`), and `merged_objects` in the "Counts" bullet; the sample's print
   line gains it. CLAUDE.md as in part 3. The example's docstring as in part 4. The design and
   plan are committed.

## My calls

- `merge_distance_px` is None when off, not -1: Python spelling; the JSON never carries -1.
- The Python range check stops at 4096; the per-stage bound is the library's.
- The example converts micrometres to pixels with `round`, at least 1, at most the object
  size, so a wide distance cannot make the library refuse the stage.
- The fragment binding and action exist only with merging on, so the default `--refine`
  pipeline file is unchanged.
- The summary line shows the merged figure only with merging on, keeping the pinned lines of
  the existing tests unchanged.
- The builder check asked whether 0.5 is the right default fragment factor, since a nucleus
  cut into equal halves gives pieces at that limit. User decision: 0.5 stays; it catches the
  unequal cuts a watershed usually makes and never reaches normal small nuclei; equal halves
  need `--fragment-area-factor 0.6` or more. The docstring's option line says so.

## Follow-ups

- The nucleus example's overlay does not mark merged groups; the derived-from edges (one per
  member) are not exported (library `ExportSpec`, as for relate's parents).

## Left to the builder

The gap colour of the fragment fixture (it must threshold as background under
`--hematoxylin-threshold 0.3`, keep the two discs apart through the blur, and carry some of
the discs' blurred hematoxylin along the path, so that fraction 0 merges and fraction 1 does
not); the library's exact refusal text for an over-long distance.

## As built

- A merge distance above the stage's `maximumObjectSizePx` is not refused at declare. It
  surfaces at `run_stage` as a `StageError` with the library's text.
- The fragment fixture's gap colour is (150, 115, 185). It merges up to a bridge fraction of
  about 0.60.
- The manual `examples/nucleus_segmentation.md` was missed by part 6 (Docs) and was updated in
  the fix wave after the final review.
- Touching fragments merge at every bridge fraction (the library tests intensity only across a
  gap). This is documented, with a test.
