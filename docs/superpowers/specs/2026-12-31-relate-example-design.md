# `object.relate` in the Python bindings and the IHC example (short design)

Date 2026-12-31. Follows the library's roadmap 2.2 (`object.relate`, library main 7e6dccc:
`docs/algorithms/relate.md`, SDS 06 §6.11) as the neighbours follow-up
(`2026-12-31-neighbours-example-design.md`) followed 2.1.

## Intent

Let Python users attach the objects of one layer to the regions of another and read the
signed distance to the region boundary, and show it in `ihc_scoring.py`: each cell attached
to its tissue region, with its distance to the tissue edge. User decisions: extend
`ihc_scoring.py` rather than write a new script (as for 2.1); the example's relate stage is
opt-in behind a flag, so the default run and its outputs stay as they are.

## Approaches

- Extend `ihc_scoring.py` (chosen): the rule, a flag, a summary line, a manual section; the
  example already has the tissue and cells layers in the right order (`cells` beneath
  `tissue`).
- A new script over imported QuPath regions (the own-label filter): shows more of the rule
  but needs a GeoJSON fixture and a second manual; deferred to a later example.
- Always-on relate stage in the example: rejected by the user (default output unchanged).

## The parts

1. **`ObjectRule.relate(regions, *, label="", labelled_by="", class_measurement="class",
   prefix="region", assign_parent=True, maximum_distance_px=None)`** in
   `slideio_processor/stages.py`, beside `neighbours`. `regions` is required text (`_rule_text`,
   the refusal names `parameter 'regions'`); `label` and `labelled_by` are sent only when
   non-empty, as in `neighbours`; `assign_parent` must be a `bool` (TypeError otherwise) and is
   always sent; `maximum_distance_px` None is left out, else `_rule_real` (TypeError for a bool
   or a non-number, `InvalidArgumentError` for a non-finite or non-positive value, "must be
   positive, got ..."). `to_dict` of `ObjectRule.relate("tissue")` is
   `{"name": "object.relate", "parameters": {"regions": "tissue", "classMeasurement": "class",
   "prefix": "region", "assignParent": True}}`. `registered_rules()` becomes
   `["object.neighbours", "object.relate", "object.score", "object.threshold_classes"]` (the
   catalog's order). The library refuses the rest (an undeclared regions layer, the selection's
   own layer, a non-ancestor with `assignParent`, `labelledBy` without `label`): the Python
   tests pin the refusal texts as they arrive.

2. **`ObjectQuery.attachment`** in `slideio_processor/objects.py`: a new
   `AttachmentFilter(enum.IntEnum)` with `ANY = 0`, `ATTACHED_ONLY = 1`, `UNATTACHED_ONLY = 2`
   (the library's `AttachmentFilter` values), a field `attachment: AttachmentFilter =
   AttachmentFilter.ANY` after `label`, validated like `within_predicate`
   (`InvalidArgumentError` "ObjectQuery: attachment must be an AttachmentFilter, got ...");
   in `__hash__` and `_native` (appended as an int, the tuple's eleventh entry). `QueryArgs`
   gains `attachment`, `queryArgsOf` reads it, `buildQuery` calls `q.attachment(...)` when not
   `Any` (`src/queries.hpp/.cpp`). `_FILTERS` picks the field up, so `ws.objects(attachment=
   AttachmentFilter.ATTACHED_ONLY)` and `ws.summary(...)` work as keywords. Exported from
   `slideio_processor/__init__.py` beside `SpatialPredicate`. Needs a wheel rebuild.

3. **The example**: `--tissue-distance` (store_true). With it a sixth or seventh stage
   `relate` (constant `RELATE = "relate"`), after `score`: `StageDefinition(RELATE,
   selects_objects=ObjectQuery(layer=CELLS), reads_layers=(TISSUE,),
   object_rule=ObjectRule.relate(TISSUE, prefix="tissue"))`. Every cell gets a parent edge to
   its tissue region (almost every cell: the cells were segmented inside the tissue, so
   `tissue.inside` is 1 and the distances positive, 0 at the edge; as built, a cell at the edge
   whose anchor pixel grew into the white has `tissue.inside` 0, a negative centroid distance
   and no parent, and the manual says so) and the measurements `tissue.inside`,
   `tissue.distance`, `tissue.centroidDistance` with `.um` twins; `cells.csv` carries them as
   `relate/tissue.*` (the distances as `.um` only, as for neighbours). The parent edges do not
   reach `cells.csv`: the workspace export writes `ColumnSchema::standard()`, whose parent
   columns are off, and `ExportSpec` has no switch for them (a library follow-up, §Follow-ups).
   The edges show in the summary instead: `ws.summarise(layer=CELLS, group_by="parent")`
   counts the cells per tissue region through the edges, and `ws.summarise(layer=CELLS,
   measurement="tissue.distance.um", statistics=("mean", "min"), asserted_by=RELATE,
   attachment=AttachmentFilter.ATTACHED_ONLY)` gives the distances of those same cells (as
   built: the line speaks of the attached cells throughout). One line: `tissue: {attached} cells in {regions} regions, distance to the edge
   mean {mean:.1f} um, nearest {min:.1f} um`, or `tissue: no cells` when nothing was measured. Without the flag, a stale kept `relate`
   stage warns on stderr as the neighbours one does: `relate stage is stale: its figures in
   cells.csv are outdated or missing; pass --tissue-distance to refresh them`. The pipeline
   file carries the stage. Manual `ihc_scoring.md`: a new §3.7 "Tissue distance
   (`--tissue-distance`)" (the parent edge, the signed distance and why it is positive here,
   the columns, `ws.summarise(group_by="parent")` as the way to count cells per tissue region
   through the edges, the staleness), the stage table, the outputs table (`cells.csv` row),
   the "what the stages write" paragraph (`relate` annotates and writes edges). README: one
   sentence on `ObjectRule.relate` and `ObjectQuery.attachment` beside the neighbours one.

4. **Tests**: `tests/test_catalog.py` (`to_dict`, the float type of `maximumDistancePx`, the
   argument refusals, `registered_rules()`); `tests/test_object_stages.py` (a relate stage over
   the blob workspace with a declared regions layer: the parent edges readable through
   `ws.objects(attachment=ATTACHED_ONLY)` and `summarise(group_by="parent")`, the three
   distances' signs, the library's refusal of the selection's own layer, `assign_parent=False`
   writing no edge); `tests/test_objects.py` (the attachment filter's validation and hash,
   `UNATTACHED_ONLY` on a layer without edges returning everything);
   `tests/test_example_ihc_scoring.py` (the stage definition; on the gap slide with
   `--tissue-distance`: three rows with `relate/tissue.inside` 1, `relate/tissue.distance.um`
   ≥ 0 and A's smaller than B's and C's (A sits 4 px inside the tissue edge), `summarise(group_by="parent")`
   giving one tissue region with the three cells, the summary line's shape; without the flag no
   `relate/` column; the stale warning after a run with the flag and one without).

## My calls

- `prefix="tissue"` in the example so the columns read `relate/tissue.distance.um`.
- The summary reports mean and nearest in micrometres; no histogram.
- `attachment` is a Python-side `IntEnum`, not three booleans, mirroring `SpatialPredicate`.
- The attachment filter is listed under `ObjectQuery`'s filters in the README and the
  docstring; `hasSpatialFilter`-style semantics are the library's.

## Follow-ups

- A `parent` switch on the CSV and GeoJSON exports (library `ExportSpec`, then
  `ExportSpec.csv(..., parent=True)` here), so `cells.csv` can carry `parent_id`.
- An example over imported QuPath regions with the own-label filter.

## Left to the builder

Exact refusal texts from the library; the test fixture choice between the gap and the ring
slide; the manual's wording.
