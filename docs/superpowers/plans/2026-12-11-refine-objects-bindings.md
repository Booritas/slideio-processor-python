# Refine-objects bindings Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make `segment.refine_objects` usable from Python: query-bound layer rasters, the
run's refinement counts, and a `RefineAction` helper for the `actions` JSON.

**Architecture:** `StageDefinition.reads_layers_as_raster` accepts an `ObjectQuery`; the
native `_declare_stage` builds it with the query helpers moved out of `src/objects.cpp` and
calls the library's query overload. The four counts are read from `StageRunner` and
`SlideRunResult` into the existing result dataclasses. `RefineAction` is a frozen dataclass
in `stages.py`; `PipelineSpec.add` turns a list of them into the JSON text.

**Tech Stack:** Python 3.12, pybind11, C++17, pytest; library submodule at eb267f8.

**Spec:** `docs/superpowers/specs/2026-12-11-refine-objects-bindings-design.md` (library
design: `extern/slideio-processor/docs/superpowers/specs/2026-12-10-object-refinement-design.md`).

## Global Constraints

- Branch `feat/refine-objects-bindings`; submodule stays at eb267f8.
- Build and test as CLAUDE.md says. The test command used by every task ("**the suite**"):
  ```
  export SLIDEIO_INSTALL_DIR=D:/Projects/slideio/slideio-processor/build/slideio-install/release
  PY=/c/Users/Stanislav/anaconda3/envs/processor/python.exe
  cd /d/Projects/slideio/slideio-processor-python && $PY build_deps.py && rm -f dist/slideio_processor-0.1.0-*.whl \
    && $PY -m pip wheel . --no-deps -w dist && $PY -m pip install --no-deps --force-reinstall --no-cache-dir dist/slideio_processor-0.1.0-*.whl
  mkdir -p "$TEMP/mrs_t" && cd "$TEMP/mrs_t" && $PY -m pytest /d/Projects/slideio/slideio-processor-python/tests -q
  ```
  A Python-only change may skip the rebuild only if the package is installed editable — it
  is not, so **always rebuild** before running tests.
- Messages: `StageDefinition: ...`, `RefineAction: ...`, `PipelineSpec: ...` prefixes, values
  as `repr`, as the modules do today. Arguments validated before native calls.
- GIL: Python objects converted with the GIL held; every workspace/library call with it
  released (CLAUDE.md "Workspaces and results").
- Existing outputs unchanged: a plain layer name in `reads_layers_as_raster` takes today's
  path; new result fields go after `truncated_objects`.
- Python operations are refused in a `RefineAction` (design §6).
- The round trip is promised for layer, stage and measurement-bound filters only (design §6).

## Review Focus

1. A query whose `at_least`/`at_most` names a measurement no stage records yet: declaration
   succeeds, the binding selects nothing (library rule) — Task 1 tests it.
2. A query naming a stage declared *later* than the refining stage: refused at declaration
   naming the stage — Task 1 tests it.
3. `actions=[]` passed to `add`: keeps today's meaning (empty number list), not `"[]"` —
   Task 3 tests it, and the README tells callers to omit `actions` instead.
4. Re-declaring the same stage with the same query (equal `ObjectQuery`) is accepted as the
   same declaration; with a changed bound it is a different declaration — Task 1 tests it.
5. A `pipeline.json` round trip that drops the query would refine every object — Task 4's
   round-trip test compares refined object counts, not only success.

---

### Task 1: Query-bound layer rasters

**Files:**
- Create: `src/queries.hpp`, `src/queries.cpp` (moved `QueryArgs`, `queryArgsOf`, `buildQuery`
  from `src/objects.cpp`; add the new `.cpp` to `CMakeLists.txt`'s native sources)
- Modify: `src/objects.cpp` (use the header), `src/stages.cpp` (`DefinitionNames`,
  `declareStage`, the `_declare_stage` binding), `slideio_processor/stages.py`
  (`StageDefinition.__post_init__`, `_declare`)
- Test: `tests/test_stages.py`

**Interfaces:**
- Produces: `StageDefinition.reads_layers_as_raster: Mapping[str, Tuple[str | ObjectQuery, LayerRasterContent]]`.
- Native: `_declare_stage(..., reads_layers_as_raster: list[tuple[str, str, int, tuple | None]], restrict_to_layer)`;
  for a query entry the second item is the query's layer and the fourth its `_native()` tuple.
- Shared C++: `QueryArgs queryArgsOf(const py::tuple&)` (GIL held),
  `sp::ObjectQuery buildQuery(sp::Workspace&, const QueryArgs&)` (GIL released), in an
  internal namespace in `src/queries.hpp`. `refuse` messages keep the `Workspace: ` prefix.

- [ ] **Step 1: Write the failing tests** in `tests/test_stages.py`:

```python
def test_query_entry_is_kept(): # ObjectQuery(layer="raw", at_least={"area": 50.0}) with ObjectAnchor
    d = StageDefinition("s", spec, writes_layers=("out",),
                        reads_layers_as_raster={"sel": (q, LayerRasterContent.ObjectAnchor)})
    assert d.reads_layers_as_raster["sel"] == (q, LayerRasterContent.ObjectAnchor)

@pytest.mark.parametrize("query", [ObjectQuery(at_least={"area": 1.0}),          # no layer
                                   ObjectQuery(layer="raw", limit=5),
                                   ObjectQuery(layer="raw", include_in_flight=True)])
def test_query_entry_refused(query):  # InvalidArgumentError, message contains "'sel'"

def test_query_entry_of_wrong_type_refused():  # (3.5, content) -> TypeError naming 'sel'

def test_declared_query_is_in_the_record(blob_slide, tmp_path):
    # workspace with layers "nuclei" and "out", stage nuclei_definition() run, then a stage
    # "sel" reading {"sel": (ObjectQuery(layer="nuclei", at_least={"area": 10.0}), ObjectAnchor)}
    # restricted to "nuclei", writing "out", pipeline nuclei_spec().
    # json.loads(info.record)["readsLayersAsRaster"][0]["query"] has atLeast {"area": 10.0}
    # A plain-name entry's record has no "query" key (today's form).

def test_query_with_unknown_stage_refused(...):  # ObjectQuery(layer="nuclei", stage="later")
    # -> InvalidArgumentError containing "'later'"

def test_query_with_unrecorded_measurement_is_accepted(...):  # at_least={"nothing.yet": 1}
    # declares fine; run_stage succeeds

def test_same_query_redeclared_is_same_declaration(...):
    # declare twice with equal queries: no error; with at_least area 11.0 instead: whatever
    # Workspace.declare_stage does today for a changed declaration (read test_workspace.py
    # for the existing changed-declaration test and assert the same outcome)
```

- [ ] **Step 2: Run them** (the suite, `-k query`). Expected: FAIL (`TypeError` on the query
  entry in `__post_init__`).
- [ ] **Step 3: Implement.** In `__post_init__`, an entry's first item is either a name
  (today's `_definition_name`) or an `ObjectQuery`: refuse `layer is None`, `limit is not
  None`, `include_in_flight` with `InvalidArgumentError(f"StageDefinition:
  reads_layers_as_raster[{binding!r}]: ...")`; anything else is the existing `TypeError`.
  `_declare` sends `(binding, q.layer, int(content), q._native())` or `(binding, name,
  int(content), None)`. Native: move the helpers; `declareStage` calls
  `readsLayerAsRaster(binding, buildQuery(...), content)` for a query entry; drop the
  whole-binding `Release()` guard on `_declare_stage` in favour of converting the query
  tuples first and releasing around the library calls.
- [ ] **Step 4: Run the suite.** Expected: all pass.
- [ ] **Step 5: Commit** `feat(stages): reads_layers_as_raster takes an ObjectQuery`.

### Task 2: Refinement and dropped-pixel counts

**Files:**
- Modify: `src/stages.cpp` (`StageRunRow`, `runStage`), `src/slide_run.cpp` (`toPython`),
  `slideio_processor/workspace.py` (`StageRunResult`), `slideio_processor/run.py`
  (`StageResult`)
- Test: `tests/test_run_stage.py`, `tests/test_slide_run.py`

**Interfaces:**
- Produces: `StageRunResult(name, rerun, objects_written, edges_asserted, truncated_objects,
  dropped_pixels, removed_objects, kept_whole_objects, oversize_objects)` and
  `StageResult(name, ran, objects_written, truncated_objects, dropped_pixels,
  removed_objects, kept_whole_objects, oversize_objects)`, all ints. Sources:
  `StageRunner::droppedPixels() / removedObjects() / keptWholeObjects() / oversizeObjects()`,
  `SlideRunResult::stageDroppedPixels(i)` and siblings.

- [ ] **Step 1: Failing tests.** `test_run_stage.py::test_counts_are_zero_without_refinement`:
  the `nuclei_workspace` stage re-run → the four fields are `0`.
  `test_run_stage.py::test_watershed_reports_dropped_pixels`: a stage `PipelineSpec()` with
  grey → `segment.watershed` (read `segment.hpp` for the planes it takes and a parameter
  set that leaves pixels unreached, e.g. a `minimumAreaPx`-free run where markers miss
  background-joined pixels; if no simple setup drops pixels, assert `dropped_pixels >= 0`
  and record a ruling) → `result.dropped_pixels > 0`.
  `test_slide_run.py::test_stage_result_has_the_counts`: a run of the existing file fixture →
  every `StageResult` has the four int fields.
- [ ] **Step 2: Run.** Expected: FAIL (`AttributeError`).
- [ ] **Step 3: Implement** the fields (docstrings in the library's words, design §4.2) and the
  native tuples; update the comments that spell the tuples.
- [ ] **Step 4: Run the suite.** Expected: all pass.
- [ ] **Step 5: Commit** `feat(results): stage results report dropped pixels and refinement counts`.

### Task 3: `RefineAction`

**Files:**
- Modify: `slideio_processor/stages.py` (`RefineAction`, `PipelineSpec.add`),
  `slideio_processor/operation.py` (a module set `_python_operation_names`, added to in
  `__init_subclass__` after `_register_python_operation` succeeds),
  `slideio_processor/__init__.py` (export `RefineAction`, add to `__all__`)
- Test: `tests/test_stages.py`

**Interfaces:**
- Produces: `RefineAction(select: str, operations: Sequence[Tuple[str, Mapping]] = (),
  minimum_piece_area_px: int = 0, maximum_neck_ratio: float = 1.0)`, frozen;
  `operations` normalised to a tuple of `(name, dict)` with values converted by `_parameter`;
  `to_dict() -> dict` with keys `select`, `operations` (list of `{"name", "parameters"}`),
  `minimumPieceAreaPx`, `maximumNeckRatio`.
- `PipelineSpec.add(name, actions=[RefineAction, ...])` stores
  `json.dumps([a.to_dict() for a in actions])` as the parameter's string.

- [ ] **Step 1: Failing tests:**

```python
def test_refine_action_spelling():
    a = RefineAction("clumps", operations=[("pixel.distance_weight", {"maximumDistancePx": 40}),
                                           ("segment.watershed", {"minimumMarkerDistancePx": 4})],
                     minimum_piece_area_px=30, maximum_neck_ratio=0.85)
    assert a.to_dict() == {"select": "clumps",
                           "operations": [{"name": "pixel.distance_weight", "parameters": {"maximumDistancePx": 40}},
                                          {"name": "segment.watershed", "parameters": {"minimumMarkerDistancePx": 4}}],
                           "minimumPieceAreaPx": 30, "maximumNeckRatio": 0.85}

def test_removal_action_has_no_operations():
    assert RefineAction("junk").to_dict() == {"select": "junk", "operations": [],
                                              "minimumPieceAreaPx": 0, "maximumNeckRatio": 1.0}

def test_add_spells_actions():
    spec = PipelineSpec().add("segment.refine_objects", auxiliaryName="all",
                              actions=[RefineAction("junk"), RefineAction("clumps")])
    params = spec.operations[0][1]
    assert json.loads(params["actions"]) == [RefineAction("junk").to_dict(), RefineAction("clumps").to_dict()]

def test_add_refuses_a_mixed_action_list():  # [RefineAction("a"), 3] -> TypeError naming 'actions' and index 1
def test_add_keeps_an_empty_list():          # actions=[] -> params["actions"] == []
def test_add_keeps_an_action_string():       # actions='[{"select": "a"}]' stored unchanged

@pytest.mark.parametrize("kwargs, error", [
    (dict(select=""), InvalidArgumentError), (dict(select=3), TypeError),
    (dict(select="a", operations=[("", {})]), InvalidArgumentError),
    (dict(select="a", operations=["pixel.threshold_fixed"]), TypeError),
    (dict(select="a", operations=[("x", {"k": object()})]), TypeError),
    (dict(select="a", minimum_piece_area_px=-1), InvalidArgumentError),
    (dict(select="a", minimum_piece_area_px=True), TypeError),
    (dict(select="a", maximum_neck_ratio=1.5), InvalidArgumentError),
    (dict(select="a", maximum_neck_ratio=float("nan")), InvalidArgumentError),
    (dict(select="a", maximum_neck_ratio=False), TypeError)])
def test_refine_action_refusals(kwargs, error):  # message starts "RefineAction: "

def test_refine_action_refuses_python_operations():
    # an Operation subclass in operations -> TypeError;
    # the name of a registered Python operation (define one in the test, as
    # tests/test_operation_declaration.py does) -> InvalidArgumentError containing the name
    # and "catalog operations"
```

- [ ] **Step 2: Run.** Expected: FAIL (`ImportError: RefineAction`).
- [ ] **Step 3: Implement** as the Interfaces say; `_parameter`'s messages say `PipelineSpec:`
  — wrap them in `RefineAction:` for an action's parameters.
- [ ] **Step 4: Run the suite.** Expected: all pass.
- [ ] **Step 5: Commit** `feat(stages): RefineAction spells segment.refine_objects actions`.

### Task 4: Refinement end to end

**Files:**
- Create: `tests/test_refine_objects.py`
- Modify: nothing in the package unless a test exposes a defect (then a ruling).

**Interfaces:**
- Consumes: Tasks 1–3.

The fixture `pairs_slide` (in the test file): a 512×512 white RGB PNG with dark discs of
radius 12: eight separate discs and four touching pairs (centres 20 px apart, so each pair
is one connected object with a neck), and one large disc of radius 60 for the oversize case.
Raw stage `raw`: grey → `pixel.threshold_fixed(value=128, direction="Below")` →
`segment.connected_components(measurements="Area,Perimeter,Shape,PlaneMean")`, writing
primitive layer `raw`. Refine stage `refined`: reads `{"all": ("raw", ObjectAnchor),
"clumps": (ObjectQuery(layer="raw", at_least={"area": A}, at_most={"area": B}),
ObjectAnchor)}` with A between one disc's and one pair's area and B below the large
disc's, restricted to `raw`, writes `refined`; pipeline: grey →
`pixel.threshold_fixed(128, Below)` → `segment.refine_objects(auxiliaryName="all",
maximumObjectSizePx=64, oversizeObjects="Keep", actions=[RefineAction("clumps",
operations=[("pixel.distance_weight", {...}), ("segment.watershed", {...})],
maximum_neck_ratio=0.85)])`. Read `segment.hpp` and `pixel.hpp` for the parameter
names and the planes each operation takes, and tune the chain so each pair splits; record
the values chosen as a ruling.

- [ ] **Step 1: Write the tests:**
  - `test_pairs_are_split`: `ws.count(layer="refined") == 8 + 4*2 + 1`; `run_stage("refined")`
    result `edges_asserted == ws.count(layer="refined")`, `oversize_objects == 1`,
    `removed_objects == 0`.
  - `test_removal_action`: actions `[RefineAction("clumps")]` → refined count `8 + 1`,
    `removed_objects == 4`.
  - `test_neck_test_keeps_pairs_whole`: `maximum_neck_ratio=0.0` → refined count `8 + 4 + 1`,
    `kept_whole_objects == 4`.
  - `test_oversize_drop`: `oversizeObjects="Drop"` → large disc absent, `oversize_objects == 1`.
  - `test_pipeline_file_round_trip`: `PipelineFile.from_workspace(ws)` → JSON → `SlideRun`
    on the same slide into a fresh workspace; its `StageResult` for `refined` has the same
    `objects_written` as the workspace run and `kept_whole_objects`/`removed_objects` equal.
  - `test_unfiltered_selection_selects_everything`: actions `[RefineAction("clumps")]` with
    the "clumps" binding given as the plain name `"raw"` → only the oversize disc is left
    (refined count 1, `removed_objects == 12`), against 4 removed through the query in
    `test_removal_action`: the query is what limits the selection.
- [ ] **Step 2: Run the suite.** Expected: pass; a failure here is either a tuning value
  (ruling) or a defect in Tasks 1–3 (fix with a failing test first).
- [ ] **Step 3: Commit** `test: segment.refine_objects end to end from Python`.

### Task 5: Documentation

**Files:**
- Modify: `README.md` (Workspaces section), `CLAUDE.md` ("Workspaces and results")

- [ ] **Step 1:** README: a "Refining objects" subsection: the two-stage layout of Task 4 in
  Python, what each `RefineAction` field means, that `actions` is omitted rather than `[]`,
  the four counts, the spellings `segment.refine_objects`, `pixel.distance_weight`,
  `PlaneMean` (`plane.<i>.mean`), and the limits of design §6 (no Python operations in a
  chain; label and geometric filters don't carry to another slide or workspace).
- [ ] **Step 2:** CLAUDE.md: `src/queries.hpp/.cpp` shared by objects and stages; query
  entries in `reads_layers_as_raster`; the result counts; `RefineAction` and
  `_python_operation_names`.
- [ ] **Step 3:** Run the suite. Expected: all pass.
- [ ] **Step 4: Commit** `docs: refinement in the README and CLAUDE.md`.
