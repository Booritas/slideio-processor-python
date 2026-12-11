# Bindings for object refinement — design

**Date:** 2026-12-11. **Size:** a project. **Branch:** `feat/refine-objects-bindings`
from `main` (dabdff5; submodule `extern/slideio-processor` at library `main` eb267f8, which
has `segment.refine_objects`, `pixel.distance_weight` and the `PlaneMean` kind).
**Library design:** `extern/slideio-processor/docs/superpowers/specs/2026-12-10-object-refinement-design.md`
(§5.1, §6, §7 and the bindings follow-up in §10).

## 1. Intent

The library can now refine a layer's objects: `segment.refine_objects` revisits objects
picked by an `ObjectQuery` and splits, replaces or removes each one with a chain of catalog
operations. From Python the operation cannot be used in practice: an object is picked
through a stage binding read *through a query*, and the bindings only take a layer name.
The run's new counts (removed, kept whole, oversize objects) are not reported either, nor is
the watershed's dropped-pixel count. The owner wants the bindings done first; an example of
nucleus detection with refinement follows as its own piece of work.

## 2. Goals, non-goals, anti-goals

**Goals**

- `StageDefinition.reads_layers_as_raster` accepts an `ObjectQuery` in place of a layer
  name, passed to the library's `readsLayerAsRaster(binding, query, content)` overload.
- `StageRunResult` (from `Workspace.run_stage`) and `StageResult` (from `SlideRun.run`)
  report `dropped_pixels`, `removed_objects`, `kept_whole_objects` and `oversize_objects`.
- A `RefineAction` class that spells one entry of the operation's `actions` JSON, and
  `PipelineSpec.add` turning a list of them into that JSON (approach A, chosen by the owner).
- A query-bound stage survives `PipelineFile.from_workspace` → JSON → `SlideRun` on another
  workspace, selecting the same objects.
- README and CLAUDE.md name the new pieces.

**Non-goals**

- The nucleus refinement example (next piece of work, built on this one).
- Query filters the Python `ObjectQuery` does not have today (`labelFilter`, `attachment`).
- Typed wrappers for other operations' parameters.
- Reading a query back from a declared stage as an `ObjectQuery`: `StageInfo.record` already
  holds it as JSON.

**Anti-goals**

- A query binding that silently selects every object of the layer (a dropped filter, a
  `pipeline.json` that loses the query): the operation would then refine everything.
- A change to the output of any existing call: an unfiltered layer name stays exactly as it
  is, records stay byte-identical.

## 3. Approaches for writing actions (the owner picked A)

- **A (picked).** `RefineAction(select, operations=[(name, params), ...],
  minimum_piece_area_px=0, maximum_neck_ratio=1.0)`; `PipelineSpec.add(...,
  actions=[RefineAction(...), ...])` spells the JSON string. Errors in an action show at
  `add()`, naming the action's index; discoverable from `help(RefineAction)`.
- **B.** A function `refine_actions([...]) -> str` only. Simpler; the caller must know to
  call it.
- **C.** No helper; callers `json.dumps` by hand. Least code; a misspelt key fails only when
  the stage runs.

## 4. Design

### 4.1 Selection by query

- An entry of `reads_layers_as_raster` is `(layer, content)` where `layer` is a name **or** an
  `ObjectQuery`. A query must have `layer` set; `limit` set or `include_in_flight=True` is an
  `InvalidArgumentError` naming the binding, raised in `StageDefinition.__post_init__`
  (the library refuses the same, but the Python message names the binding before any
  native call). Every other filter (stage, label, intersecting, within with its predicate,
  at_least, at_most) passes as given. A plain name keeps today's normalised form; the stored
  mapping value is `(str | ObjectQuery, LayerRasterContent)`.
- Native: `_declare_stage` takes, per entry, `(binding, layer, content, query)` with `query`
  `None` or the `ObjectQuery._native()` tuple. The query is built by the existing
  `queryArgsOf` / `buildQuery` of `src/objects.cpp`, moved to a shared internal header so
  `src/stages.cpp` can call them (with the GIL released, as today). A query names its layer,
  so `layer` is the query's layer for such entries.
- Names resolve at declaration as for queries today: an unknown layer, stage or label is
  an `InvalidArgumentError` naming it. A measurement name nobody records yet is accepted
  (the library's rule: it selects nothing until a stage records it).
- `pipeline.json`: the library stores the query in the stage record's
  `readsLayersAsRaster[i]["query"]`, and a pipeline file keeps the record verbatim, so no
  code change is expected. A test proves it: a file taken from a workspace with a query
  binding, run by `SlideRun` on a fresh workspace, refines the same objects as the
  workspace run.

### 4.2 Counts

- `StageRunResult` gains, after `truncated_objects`: `dropped_pixels`, `removed_objects`,
  `kept_whole_objects`, `oversize_objects` (ints, from `StageRunner::droppedPixels()`,
  `removedObjects()`, `keptWholeObjects()`, `oversizeObjects()`).
- `StageResult` gains the same four, after `truncated_objects`, from
  `SlideRunResult::stageDroppedPixels(i)` and its three siblings.
- New fields go last, so positional unpacking of the existing fields is unchanged. Docstrings
  say what each counts, in the library's words (dropped pixels: watershed pixels no marker
  reached; removed: selected objects an action removed; kept whole: split refused by the
  neck test or pieces absorbed into one; oversize: raw objects larger than
  `maximumObjectSizePx`, kept or left out).

### 4.3 `RefineAction`

In `slideio_processor/stages.py`, exported from the package.

```python
@dataclasses.dataclass(frozen=True)
class RefineAction:
    select: str                                   # a reads_layers_as_raster binding
    operations: Tuple[Tuple[str, Mapping], ...] = ()   # (catalog name, parameters); empty removes
    minimum_piece_area_px: int = 0                # >= 0, analysis-level pixels
    maximum_neck_ratio: float = 1.0               # 0..1, finite
```

- `__post_init__` checks: `select` a non-empty str; each operation a `(str, mapping)` pair
  with a non-empty name and parameters converted by `PipelineSpec`'s own `_parameter`
  (same value types as `add`); `minimum_piece_area_px` an int (not bool), at least 0;
  `maximum_neck_ratio` a real number (not bool) from 0 to 1, NaN refused. Errors are
  `TypeError` / `InvalidArgumentError` starting `RefineAction: ` and naming the field.
- `to_dict()` gives the library's spelling: `{"select", "operations": [{"name",
  "parameters"}...], "minimumPieceAreaPx", "maximumNeckRatio"}`, every key written.
- `PipelineSpec.add`: a parameter value that is a non-empty list or tuple whose items are
  all `RefineAction` becomes the JSON text of `[a.to_dict() ...]`; a list mixing
  `RefineAction` with anything else is a `TypeError` naming the key and the index of the
  first item that is not one. An empty list or tuple given as `segment.refine_objects`'
  `actions` is stored as `"[]"` (amended 2026-12-11: a list would fail when the stage runs);
  for other operations an empty list keeps today's meaning (an empty number list). A JSON string passed directly
  still works. The stored spec holds the string, so `operations` and `to_json()` show the
  string.

### 4.4 Documentation

- README, Workspaces section: a short refinement paragraph with the stage of library §7 in
  Python (`reads_layers_as_raster` with two queries, `RefineAction`s, the counts), the
  spellings `segment.refine_objects`, `pixel.distance_weight`, `PlaneMean`
  (`plane.<i>.mean`).
- CLAUDE.md, "Workspaces and results": the query entries, the shared query header, the
  counts.

## 5. Tests

- `tests/test_stages.py`: a query entry normalises and is kept; a query without layer, with
  limit, with include_in_flight each refused naming the binding; a non-query non-str value
  refused; `RefineAction` validation (each field, bool refused, NaN ratio, empty select);
  `add(actions=[...])` gives the expected JSON text; mixed list refused naming the index.
- `tests/test_run_stage.py` (or a new `tests/test_refine_objects.py`): on a synthetic image
  of separate discs and touching pairs of discs, a watershed stage writes a primitive layer
  with `measurements="Area,Perimeter,Shape,PlaneMean"`; a refine stage with a selection
  query on area splits the pairs. Asserts: the refined layer has more objects than the
  selected count would leave unsplit; `removed_objects` counts a removal action's objects;
  `kept_whole_objects` and `oversize_objects` are reported (an oversize case by a small
  `maximumObjectSizePx`); `edges_asserted` > 0; an unknown stage name in the query refused
  at declaration naming it; an unfiltered name entry behaves exactly as before.
- `tests/test_slide_run.py`: the four counts on `StageResult`; the pipeline file round trip
  of §4.1 gives the same object count as the workspace run.
- The full suite stays green; tests run from outside the checkout against the installed
  wheel, as CLAUDE.md says.

## 6. Calls made after the builder check

- **Python operations in an action chain are refused.** A chain runs inside the library's
  `BlockChain` on worker threads, a path the GIL and exit-gate rules (CLAUDE.md, decisions 4
  and 9) were never checked against, and `PipelineFile.from_workspace` takes `requires`
  from `operationOrigins`, which would not list an operation named only inside `actions`.
  So `RefineAction` refuses an `Operation` subclass in `operations` (`TypeError`) and a
  name registered as a Python operation (`InvalidArgumentError` naming it and saying chains
  take catalog operations only). Supporting them is a later piece of work.
- **The round trip is promised for layer, measurement-bound and stage filters.** A `label`
  filter resolves against the new workspace's vocabulary and fails at declaration until
  some stage adds the label; `intersecting` and `within` are level-0 coordinates of the
  slide the file was made on. The README says both. The round-trip test uses an area bound.
- **A query is kept as given.** `ObjectQuery(layer="x")` with no other filter stays an
  `ObjectQuery` in the definition (equality and repr as given) and goes through the query
  overload; the library writes no `"query"` key for it, so its record equals the plain
  name's. Tests for the plain-name form assert today's behaviour on a name.
- `_declare_stage` converts the query tuples with the GIL held and releases it for the
  library calls, as the query functions in `src/objects.cpp` do.

## 7. Left to the builder

- The synthetic image, the exact parameters of the test stages and the counts asserted (as
  long as each count is shown to move).
- The name and location of the shared query header.
- Whether the refinement tests live in an existing file or a new one.
- README wording.
