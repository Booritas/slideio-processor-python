# Phase 0 bindings Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Expose the library's phase 0 features in Python: the operation catalog as JSON
descriptions (Python operations included), the workspace summary, the `Cancelled` status with
stored outcome and counters, import stages (GeoJSON and label mask) with their counters and the
per-run path override, and the GeoJSON ROI reader.

**Architecture:** Every new native call is a thin reader of a library text or row, converted
to Python with the GIL held and run with it released, as the modules do today. The Python
layer parses the library's JSON (`describeAll`, `describeWorkspace`, stored counters) into
dicts and extends the existing dataclasses (`StageInfo`, `StageDefinition`, `StageRunResult`,
`StageResult`) by appending fields. The Python operation factory gains the three
description hooks (`description`, `parameterCount`, `parameterAt`), answered from the class
snapshot, which now carries one `ParameterDescriptor` per declared parameter.

**Tech Stack:** Python 3.12, pybind11, C++17, pytest, Pillow and NumPy in the tests;
library submodule `extern/slideio-processor` at 52b7c33.

**Spec:** `extern/slideio-processor/docs/superpowers/specs/2026-12-26-phase0-mcp-foundations-design.md`
(§7 "Bindings"; §6.1 to §6.6 for what each feature does). The library delivered it in plans
`2026-12-26-phase0-store-and-descriptions.md` and `2026-12-26-phase0-operations-and-imports.md`
in `extern/slideio-processor/docs/superpowers/plans/`.

## Global Constraints

- Branch `feat/phase0-bindings`; the submodule moves to 52b7c33 in Task 1 and stays there.
  The nested SlideIO pin is unchanged (the submodule's `extern/slideio` did not move between
  bce5087 and 52b7c33), so `scripts/check_pins.py` needs no change.
- Build and test as CLAUDE.md says. The test command used by every task ("**the suite**"):
  ```
  export SLIDEIO_INSTALL_DIR=D:/Projects/slideio/slideio-processor/build/slideio-install/release
  PY=/c/Users/Stanislav/anaconda3/envs/processor/python.exe
  cd /d/Projects/slideio/slideio-processor-python && $PY build_deps.py && rm -f dist/slideio_processor-0.1.0-*.whl \
    && $PY -m pip wheel . --no-deps -w dist && $PY -m pip install --no-deps --force-reinstall --no-cache-dir dist/slideio_processor-0.1.0-*.whl
  mkdir -p "$TEMP/p0b_t" && cd "$TEMP/p0b_t" && $PY -m pytest /d/Projects/slideio/slideio-processor-python/tests -q
  ```
  The package is not installed editable: **always rebuild** before running tests. Run one
  build or suite at a time.
- Messages: `Workspace: ...`, `StageDefinition: ...`, `PipelineSpec: ...`, `SlideRun: ...`
  and `operation '<name>': class <Qualname>: ...` prefixes, values as `repr`, as the modules
  do today. Arguments are validated before native calls.
- GIL: Python objects are converted with the GIL held; every call that reaches the catalog,
  the store, the workspace or a run runs with it released (CLAUDE.md "GIL rule"). No
  `OperationFactory` method touches Python.
- Existing outputs unchanged: new dataclass fields are appended after the last existing one,
  and every existing test keeps passing except where this plan says a status changes from
  `FAILED` to `CANCELLED`.
- Names, not ids: every public call takes and returns layer, stage and raster names.
- The library's JSON is passed through, not re-shaped: `catalog()`, `describe()` and
  `Workspace.describe()` return `json.loads` of the library text, keys as the library spells
  them (`camelCase`).
- Nothing is persisted or cached in Python: a description or summary is read from the
  library on every call.

## Review Focus

1. A workspace opened read-only while another process runs a stage: `Workspace.describe()`
   returns, with that stage `Running` and `counters` null, never an error. Task 4 tests it
   with a second, read-only `Workspace` over a workspace whose stage is blocked in a Python
   operation.
2. A `StageDefinition` with both a pipeline and `imports_file`: refused in Python before the
   native call, naming both. Task 5 tests it.
3. `label_values` keyed by a bool, a float, or a value outside int64, or mapping to `""`:
   refused with the key in the message. Task 5 tests it.
4. `SlideRun.import_path()` called while a run of the object is in progress: refused
   (`InvalidArgumentError`), since the library's `SlideRun` is thread-confined. Task 6 tests it.
5. A Python operation declared with `Parameter(choices=...)` whose default is not among the
   choices, or with a range on a `str`/`bool`: refused at class definition, naming the key.
   Task 3 tests it.

---

### Task 1: Pin 52b7c33; `StageStatus.CANCELLED`; outcome and counters on `StageInfo`

**Files:**
- Modify: `extern/slideio-processor` (submodule pointer), `slideio_processor/stages.py`
  (`StageStatus`, `StageInfo`, `_info`), `src/stages.cpp` (`StageRow`, `stageRow`,
  `_stage_info`), `CLAUDE.md` (one line under "Workspaces and results")
- Test: `tests/test_stages.py`, `tests/test_run_stage.py`

**Interfaces:**
- Consumes: library `StageStatus::Cancelled` (value 4), `Store::stageStates()` giving
  `StageStateReader::outcome(StageId)` and `counters(StageId)` (`const char*`, copy at once).
- Produces: `StageStatus.CANCELLED = 4`; `StageInfo.outcome: str` and
  `StageInfo.counters: Optional[dict]` appended after `record`; the native `_stage_info` row
  gains `outcome` (str) and `counters` (str, "" when none) after `record`.

- [ ] **Step 1: Move the submodule and rebuild**

```bash
cd /d/Projects/slideio/slideio-processor-python && git checkout -b feat/phase0-bindings
git -C extern/slideio-processor fetch origin && git -C extern/slideio-processor checkout 52b7c33
git -C extern/slideio-processor submodule update --init --recursive
git add extern/slideio-processor && git commit -m "pin slideio-processor 52b7c33: phase 0 store v3, descriptions, imports, measure.intensity"
```

Run the suite. Expected: every test passes except those asserting `StageStatus.FAILED`
after a cancellation (`tests/test_run_stage.py` lines 158 and 532 today): they now see
status 4, which `StageStatus(4)` refuses with `ValueError`. Note the failing test names.

- [ ] **Step 2: Write the failing tests**

In `tests/test_run_stage.py`, change the two assertions `ws.stage("python").status is
StageStatus.FAILED` that follow a `CancelledError` cause to `StageStatus.CANCELLED`, and add
to each: `assert ws.stage("python").outcome == "cancelled"` and
`assert ws.stage("python").counters is None`. In `test_run_stage_cancelled` (pre-cancelled
token), replace `is not StageStatus.COMPLETE` with `is StageStatus.CANCELLED`. Leave
`test_python_operation_failure_is_the_cause` at `FAILED` and add
`assert "boom" in ws.stage("python").outcome` and `assert ws.stage("python").counters is None`.
The two tests that cancel from another thread while a Python operation blocks (lines 140
to 160 and 505 to 535) are the verification the spec asks for that `run_stage` releases the
GIL for its duration: keep them, with the status change above.

In `tests/test_stages.py` add:

```python
def test_stage_info_outcome_and_counters(nuclei_workspace):
    info = nuclei_workspace.stage("nuclei")
    assert info.status is StageStatus.COMPLETE
    assert info.outcome == ""
    assert isinstance(info.counters, dict)
    assert info.counters["objectsWritten"] == 9
    assert list(info.counters) == ["objectsWritten", "edgesAsserted", "derivedEdges", "truncatedObjects",
                                   "droppedPixels", "removedObjects", "keptWholeObjects", "oversizeObjects",
                                   "objectsImported", "labelsRegistered", "featuresSkipped"]


def test_pending_stage_has_no_outcome_or_counters(blob_slide, tmp_path):
    with Workspace.create(tmp_path / "ws", blob_slide) as ws:
        ws.declare_layer("nuclei")
        info = ws.declare_stage(nuclei_definition())
        assert info.status is StageStatus.PENDING
        assert info.outcome == ""
        assert info.counters is None


def test_stage_status_has_cancelled():
    assert StageStatus.CANCELLED == 4
    assert [s.name for s in StageStatus] == ["PENDING", "RUNNING", "COMPLETE", "FAILED", "CANCELLED"]
```

- [ ] **Step 3: Run them to verify they fail**

Run the suite. Expected: the new and changed tests fail (`AttributeError: outcome`,
`ValueError: 4 is not a valid StageStatus`); nothing else newly fails.

- [ ] **Step 4: Implement**

`stages.py`: add `CANCELLED = 4` to `StageStatus` with a docstring line "stopped by a
cancellation; blocks dependents and re-runs like FAILED". Add to `StageInfo` after `record`:
`outcome: str` ("" for a Complete or never-run stage, "cancelled" for a Cancelled one, the
error text for a Failed one) and `counters: Optional[dict]` (the stored counters of the
last completed run as the library's JSON object, `None` when none is recorded). `_info`
unpacks the two new row members; `counters = json.loads(text) if text else None`.

`src/stages.cpp`: `StageRow` gains `std::string outcome, counters;` filled in `stageRow`
from `workspace.store()->stageStates()` (copy the `const char*` results into the strings
while the GIL is released, as the rest of the row); `_stage_info` appends them to the tuple.

CLAUDE.md "Workspaces and results": add the line "`StageInfo` carries `outcome` and
`counters` (store v3); a cancelled run leaves `StageStatus.CANCELLED` with outcome
`"cancelled"`."

- [ ] **Step 5: Run the suite to verify it passes**

Expected: all tests pass.

- [ ] **Step 6: Commit**

```bash
git add slideio_processor/stages.py src/stages.cpp tests/test_stages.py tests/test_run_stage.py CLAUDE.md
git commit -m "feat: StageStatus.CANCELLED; StageInfo carries the stored outcome and counters"
```

---

### Task 2: `catalog()` and `describe(name)`

**Files:**
- Modify: `src/python_operation.cpp` (`bindOperations`: two new functions),
  `slideio_processor/operation.py` (`catalog`, `describe`), `slideio_processor/__init__.py`
  (exports and `__all__`)
- Test: `tests/test_catalog.py` (new)

**Interfaces:**
- Consumes: `OperationCatalog::instance().describeAll(buffer, capacity)` and
  `describe(name, buffer, capacity)` (length-query then fill, as `specJson` in
  `src/stages.cpp` does; a returned length not below the capacity means the text grew, so
  loop until it fits).
- Produces: native `_describe_all() -> str` and `_describe(name: str) -> str`, both
  `py::call_guard<py::gil_scoped_release>`; Python `catalog() -> list[dict]` and
  `describe(name) -> dict`, exported from the package.

- [ ] **Step 1: Write the failing tests**

```python
import json

import pytest
from slideio_processor import InvalidArgumentError, catalog, describe, registered_operations

_KEYS = ["name", "description", "arity", "supportedTypes", "requiresUniformTypes", "halo", "producesObjects",
         "isDeterministic", "origin", "correctnessReference", "complexityNote", "outputPlaneCount", "figuresFor",
         "parameters"]


def test_catalog_lists_every_registered_operation_in_order():
    entries = catalog()
    assert [e["name"] for e in entries] == registered_operations()
    for entry in entries:
        assert list(entry) == _KEYS
        schema = entry["parameters"]
        assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
        assert schema["type"] == "object"
        assert schema["additionalProperties"] is False
        assert isinstance(schema["properties"], dict)


def test_describe_one_builtin():
    entry = describe("segment.contours")
    assert entry == next(e for e in catalog() if e["name"] == "segment.contours")
    assert entry["producesObjects"] is True
    value_mode = entry["parameters"]["properties"]["valueMode"]
    assert value_mode["enum"] == ["Distinct", "Foreground"]
    assert value_mode["default"] == "Distinct"


def test_describe_unknown_name_refused():
    with pytest.raises(InvalidArgumentError, match="'no.such'"):
        describe("no.such")
    with pytest.raises(TypeError):
        describe(3)
    with pytest.raises(InvalidArgumentError):
        describe("")


def test_describe_is_plain_json():
    text = json.dumps(describe("pixel.threshold_fixed"))
    assert json.loads(text) == describe("pixel.threshold_fixed")
```

- [ ] **Step 2: Run them to verify they fail**

Run: the suite (or `pytest tests/test_catalog.py` from the test directory after a rebuild).
Expected: `ImportError: cannot import name 'catalog'`.

- [ ] **Step 3: Implement**

`src/python_operation.cpp`, in `bindOperations` next to `_catalog_names`: a helper
`std::string catalogText(const std::function<int32_t(char*, int32_t)>& write)` that queries
the length, allocates, fills, and repeats while the returned length is not below the
capacity; `_describe_all` and `_describe(name)` call it with `Release()`.

`operation.py`:

```python
def catalog() -> list:
    """Every operation in the library's catalog, built-in and Python, as the library describes
    it: a list of dicts in registered_operations() order, each with the keys name, description,
    arity, supportedTypes, requiresUniformTypes, halo, producesObjects, isDeterministic, origin,
    correctnessReference, complexityNote, outputPlaneCount, figuresFor and parameters (a JSON
    Schema of the parameter object). Read from the library on every call."""


def describe(name) -> dict:
    """The catalog() entry of one operation; InvalidArgumentError names an unknown name."""
```

`describe` validates `name` with `_text`-style checks (a non-str raises `TypeError`, an empty
name `InvalidArgumentError`) before the native call. `__init__.py` exports both.

- [ ] **Step 4: Run the suite to verify it passes**

- [ ] **Step 5: Commit**

```bash
git add src/python_operation.cpp slideio_processor/operation.py slideio_processor/__init__.py tests/test_catalog.py
git commit -m "feat: catalog() and describe() return the library's operation descriptions"
```

---

### Task 3: Python operations describe themselves

**Files:**
- Modify: `slideio_processor/operation.py` (`Parameter`, `_snapshot`, `Operation`
  docstring and `description` attribute, `stage_parameters`, `_instantiate`),
  `src/python_operation.cpp` (`Snapshot`, `toSnapshot`, `PythonOperationFactory::description/
  parameterCount/parameterAt`, `check`), `slideio_processor/__init__.py` (`Parameter`)
- Test: `tests/test_operation_declaration.py`, `tests/test_catalog.py`

**Interfaces:**
- Consumes: `ParameterDescriptor` static factories and builders
  (`include/slideio/processor/pipeline/parameter_descriptor.hpp`); the factory virtuals
  `description()`, `parameterCount()`, `parameterAt(int32_t)`.
- Produces: `Parameter(default, *, description="", unit="", minimum=None, maximum=None,
  choices=None)` (frozen dataclass in `operation.py`, exported); `Operation.description = ""`
  class attribute; the snapshot dict's `parameter_kinds` is replaced by `parameters`, a dict
  of `{key: {"kind", "default", "description", "unit", "minimum", "maximum", "choices"}}`
  (`minimum`/`maximum` are a number or `None`, `choices` a list of str or `None`); the
  snapshot also carries `"description"`.

- [ ] **Step 1: Write the failing tests**

In `tests/test_catalog.py`:

```python
def test_python_operation_describes_its_declarations():
    class Described(Operation):
        name = "test.catalog_described"
        version = "2"
        output = Output.RASTER
        description = "Scales a plane."
        parameters = {
            "scale": Parameter(1.5, description="Multiplier.", unit="", minimum=0.0, maximum=10.0),
            "offset": 2,
            "mode": Parameter("Add", choices=("Add", "Multiply"), description="How scale applies."),
            "flag": True,
            "weights": Parameter([1.0, 2.0], description="Per plane."),
            "label": "x",
        }

        def apply(self, tile, context):
            return tile.mean(axis=2, dtype=numpy.float32)

    entry = describe(Described.name)
    assert entry["description"] == "Scales a plane."
    assert entry["origin"].startswith(__name__ + ":")
    assert entry["producesObjects"] is False
    properties = entry["parameters"]["properties"]
    assert list(properties) == ["scale", "offset", "mode", "flag", "weights", "label"]
    assert properties["scale"] == {"type": "number", "default": 1.5, "minimum": 0, "maximum": 10,
                                   "description": "Multiplier."}
    assert properties["offset"] == {"type": "integer", "default": 2}
    assert properties["mode"] == {"type": "string", "enum": ["Add", "Multiply"], "default": "Add",
                                  "description": "How scale applies."}
    assert properties["flag"] == {"type": "boolean", "default": True}
    assert properties["weights"] == {"type": "array", "items": {"type": "number"}, "default": [1.0, 2.0],
                                     "description": "Per plane."}
    assert properties["label"] == {"type": "string", "default": "x"}
    assert "required" not in entry["parameters"]


def test_labels_operation_describes_target_layer():
    class Labels(Operation):
        name = "test.catalog_labels"
        version = "1"
        output = Output.LABELS

        def apply(self, tile, context):
            return numpy.zeros(tile.shape[:2], numpy.int32)

    properties = describe(Labels.name)["parameters"]["properties"]
    assert list(properties) == ["targetLayer"]
    assert properties["targetLayer"] == {"type": "string", "x-kind": "layerBinding", "default": ""}


def test_redefinition_changes_the_description():
    body = {"name": "test.catalog_redefined", "version": "1", "output": Output.RASTER,
            "apply": lambda self, tile, context: tile.mean(axis=2, dtype=numpy.float32)}
    type("First", (Operation,), dict(body, description="first"))
    assert describe("test.catalog_redefined")["description"] == "first"
    type("Second", (Operation,), dict(body, description="second", parameters={"k": 1}))
    entry = describe("test.catalog_redefined")
    assert entry["description"] == "second"
    assert list(entry["parameters"]["properties"]) == ["k"]
```

(`ParameterDescriptor::toJson` writes a Double parameter's bound as `0.0`; `0 == 0.0` in
Python, so the dict comparison holds either way.)

In `tests/test_operation_declaration.py` add to `_DECLARATION_CASES`:

```python
    "choice_default_not_a_choice": ({"parameters": {"m": Parameter("x", choices=("a", "b"))}}, "parameters"),
    "choices_on_int": ({"parameters": {"m": Parameter(1, choices=("a",))}}, "parameters"),
    "empty_choices": ({"parameters": {"m": Parameter("a", choices=())}}, "parameters"),
    "range_on_str": ({"parameters": {"m": Parameter("a", minimum=0)}}, "parameters"),
    "range_on_bool": ({"parameters": {"m": Parameter(True, maximum=1)}}, "parameters"),
    "default_below_minimum": ({"parameters": {"m": Parameter(1, minimum=2)}}, "parameters"),
    "minimum_above_maximum": ({"parameters": {"m": Parameter(5, minimum=6, maximum=4)}}, "parameters"),
    "non_finite_bound": ({"parameters": {"m": Parameter(1.0, maximum=float("inf"))}}, "parameters"),
    "nul_in_description": ({"parameters": {"m": Parameter(1, description="a\0b")}}, "parameters"),
    "description_not_str": ({"description": 3}, "description"),
```

and the tests:

```python
def test_stage_parameters_unwrap_parameter_defaults():
    class P(Operation):
        name = "test.declaration_parameter_defaults"
        version = "1"
        output = Output.RASTER
        parameters = {"a": Parameter(2, minimum=0), "b": 3.0}

        def apply(self, tile, context):
            return _mean(tile)

    assert P.stage_parameters(b=4.0) == {"a": 2, "b": 4.0, "version": "1"}


def test_out_of_range_value_refused_before_run(blob_slide, tmp_path):
    class R(Operation):
        name = "test.declaration_out_of_range"
        version = "1"
        output = Output.RASTER
        parameters = {"a": Parameter(2, minimum=0, maximum=5), "m": Parameter("x", choices=("x", "y"))}

        def apply(self, tile, context):
            return _mean(tile)

    for index, (values, key) in enumerate((({"a": 6}, "a"), ({"a": -1}, "a"), ({"m": "z"}, "m"))):
        run = _run(blob_slide, tmp_path, R.name, R.stage_parameters(**values), sub=f"case{index}")
        with pytest.raises(InvalidArgumentError, match=f"'{key}'"):
            run.run()
    _run(blob_slide, tmp_path, R.name, R.stage_parameters(a=5, m="y"), sub="ok").run()
```

- [ ] **Step 2: Run them to verify they fail**

Expected: `ImportError: cannot import name 'Parameter'`, and the declaration cases fail
because the dict defaults are refused as "must be a bool, int, ...".

- [ ] **Step 3: Implement the Python side**

`operation.py`:

```python
@dataclasses.dataclass(frozen=True)
class Parameter:
    """A declared parameter with its default and what describe() says about it: a one-sentence
    description, a unit ("px", "um"), a minimum and maximum (int or float defaults only,
    inclusive) and choices (str defaults only: the accepted spellings, the default among them).
    A bare default in `parameters` is the same as Parameter(default)."""

    default: object
    description: str = ""
    unit: str = ""
    minimum: Optional[float] = None
    maximum: Optional[float] = None
    choices: Optional[Tuple[str, ...]] = None
```

`_snapshot` accepts a `Parameter` or a bare value per key, derives the kind from the default
as today, and refuses (naming the key under "parameters"): a non-str `description`/`unit` or
one with NUL; `choices` on a non-str default, empty, with a non-str or NUL member, or without
the default among them; `minimum`/`maximum` on a non-numeric default (bool counts as
non-numeric), a bool or non-finite bound, a default outside the bounds, or
`minimum > maximum`. The snapshot dict's `parameter_kinds` becomes `parameters` (see
Interfaces) and gains `"description"` from the class attribute `description` (a str without
NUL; `""` default; another type refused naming `description`). `stage_parameters` and
`_instantiate` use a module helper `_defaults(cls)` that unwraps `Parameter` values.
`Operation.description = ""` joins the class attributes and the docstring lists it and
`Parameter`.

- [ ] **Step 4: Implement the native side**

`src/python_operation.cpp`: `Snapshot` gains `std::string description;` and
`std::vector<sp::ParameterDescriptor> descriptors;` (one per declared key, in the class's
dict order, plus for a LABELS class a trailing `layerBinding("targetLayer").defaultText("")`),
and keeps `kinds` for `check()`. `toSnapshot` builds each descriptor from the kind
(`integer`/`real`/`boolean`/`text`/`enumeration`/`realArray`), sets the default
(`defaultInt` etc.; the enumeration's spellings come from `choices`), then
`description`, `unit`, `minimum`, `maximum` when given. The factory overrides
`description()`, `parameterCount()` and `parameterAt()` from the current snapshot; a
snapshot is never freed (history), so a returned reference stays valid. `check()` gains,
after the kind check: an Int or Double value outside a declared bound, or an Enum value not
among the spellings, is refused as `"the stage parameter '<key>' is out of its declared
range"` / `"... is not one of its choices"` (keys, never values, as the comment says).

- [ ] **Step 5: Run the suite to verify it passes**

Also confirm `test_declaration_errors` still covers the old cases.

- [ ] **Step 6: Commit**

```bash
git add slideio_processor/operation.py slideio_processor/__init__.py src/python_operation.cpp tests/test_catalog.py tests/test_operation_declaration.py
git commit -m "feat: Python operations declare Parameter metadata and describe themselves in the catalog"
```

---

### Task 4: `Workspace.describe()`

**Files:**
- Modify: `src/workspace.cpp` (`_Workspace.describe`), `slideio_processor/workspace.py`
  (`describe`), `CLAUDE.md`
- Test: `tests/test_workspace.py`

**Interfaces:**
- Consumes: `describeWorkspace(Workspace&, char*, int32_t)` from
  `slideio/processor/run/workspace_summary.hpp` (length-query then fill; loop while the
  returned length is not below the capacity).
- Produces: native `_Workspace.describe() -> str` (GIL released); Python
  `Workspace.describe() -> dict`.

- [ ] **Step 1: Write the failing tests**

```python
def test_describe_reports_layers_stages_and_counters(nuclei_workspace):
    ws = nuclei_workspace
    summary = ws.describe()
    assert summary["summaryVersion"] == 1
    assert summary["workspacePath"] == ws.path
    assert summary["isReadOnly"] is False
    assert summary["slide"]["path"] == ws.slide_path
    assert summary["slide"]["sceneOpen"] is True
    assert summary["slide"]["width"] == 600
    layers = {layer["name"]: layer for layer in summary["layers"]}
    assert layers["nuclei"]["objectCount"] == 9
    assert layers["nuclei"]["writerStages"] == ["nuclei"]
    assert "Area" in layers["nuclei"]["declaredMeasurementKinds"]
    stage = summary["stages"][0]
    assert stage["name"] == "nuclei"
    assert stage["status"] == "Complete"
    assert stage["outcome"] == ""
    assert stage["counters"]["objectsWritten"] == 9
    assert isinstance(stage["record"], dict)
    assert "area" in summary["measurementNames"]


def test_describe_read_only_alongside_a_running_stage(blob_slide, tmp_path):
    started, release = threading.Event(), threading.Event()

    class Blocking(Operation):
        name = "test.describe_alongside"
        version = "1"
        output = Output.RASTER

        def apply(self, tile, context):
            started.set()
            release.wait(60)
            return tile.mean(axis=2, dtype=numpy.float32)

    with Workspace.create(tmp_path / "ws", blob_slide) as ws:
        ws.declare_raster("grey", "float32")
        ws.declare_stage(StageDefinition("python", PipelineSpec().add(Blocking), writes_raster="grey"))
        worker = threading.Thread(target=ws.run_stage, args=("python",))
        worker.start()
        try:
            assert started.wait(30)
            with pytest.raises(InvalidArgumentError, match="describe"):
                ws.describe()                       # the running object refuses
            with Workspace.open_read_only(tmp_path / "ws") as reader:
                summary = reader.describe()         # another object reads alongside
            assert summary["isReadOnly"] is True
            assert summary["stages"][0]["status"] == "Running"
            assert summary["stages"][0]["counters"] is None
        finally:
            release.set()
            worker.join(60)
        assert ws.describe()["stages"][0]["status"] == "Complete"


def test_describe_closed_refused(blob_slide, tmp_path):
    ws = Workspace.create(tmp_path / "ws", blob_slide)
    ws.close()
    with pytest.raises(IoError):
        ws.describe()
```

- [ ] **Step 2: Run them to verify they fail**

Expected: `AttributeError: 'Workspace' object has no attribute 'describe'`.

- [ ] **Step 3: Implement**

`src/workspace.cpp`: `.def("describe", ...)` reading the text as Task 2's helper does, with
`Release()`. `workspace.py`:

```python
def describe(self) -> dict:
    """What the workspace holds and the state of its stages, as the library's one JSON object
    parsed into a dict: summaryVersion, workspacePath, isReadOnly, slide, pixelSize, provenance,
    layers, rasters, stages (each with status, isStale, outcome, counters and record),
    vocabulary and measurementNames. Works on a read-only workspace and alongside a stage
    another process or object runs; a stage run or export of this object in progress raises
    InvalidArgumentError (the summary and a CSV export share a store snapshot)."""
    with self._mutation("describe the workspace") as handle:
        text = handle.describe()
    return json.loads(text)
```

(`_mutation` holds `_state` for the call, so neither `close()` nor a long call starts
meanwhile; the native call releases the GIL. `_mutation` does not require a writable
workspace.) The docstring of `Workspace` adds `describe` to the list of calls refused during
a long call. CLAUDE.md "Workspaces and results": one line on `describe()` running inside
`_mutation` and why.

- [ ] **Step 4: Run the suite to verify it passes**

- [ ] **Step 5: Commit**

```bash
git add src/workspace.cpp slideio_processor/workspace.py tests/test_workspace.py CLAUDE.md
git commit -m "feat: Workspace.describe() returns the library's workspace summary"
```

---

### Task 5: Import stages

**Files:**
- Modify: `slideio_processor/stages.py` (`ImportKind`, `ImportPolicy`, `StageDefinition`,
  `_declare`), `src/stages.cpp` (`DefinitionNames`, `declareStage`, `_declare_stage`,
  `StageRunRow`, `runStage`), `slideio_processor/workspace.py` (`StageRunResult`,
  `run_stage` docstring), `slideio_processor/__init__.py` (`ImportKind`, `ImportPolicy`)
- Create: `tests/support/imports.py` (`write_geojson`, `write_label_mask`)
- Test: `tests/test_import_stage.py` (new), `tests/test_stages.py`

**Interfaces:**
- Consumes: `StageDefinition::importsFile(ImportKind, const char*)`, `importPolicy(ImportPolicy)`,
  `labelValue(int64_t, const char*)`; `StageRunner::objectsImported()`, `labelsRegistered()`,
  `featuresSkipped()`; Task 1's `StageInfo.outcome`/`counters`.
- Produces: `ImportKind(IntEnum)`: `GEOJSON = 0`, `LABEL_MASK = 1`; `ImportPolicy(IntEnum)`:
  `STRICT = 0`, `PERMISSIVE = 1`; `StageDefinition` fields appended after
  `restrict_to_layer`: `imports_file: Optional[Tuple[ImportKind, str]] = None`
  (the path a str or `os.PathLike`, stored as `str`), `import_policy: ImportPolicy =
  ImportPolicy.STRICT`, `label_values: Mapping[int, str] = {}` (stored as a `MappingProxyType`
  of `int -> str`); `pipeline` becomes `Optional[PipelineSpec]`, `None` exactly when
  `imports_file` is set. Native `_declare_stage` gains, after `restrict_to_layer`:
  `import_kind: Optional[int]`, `import_path: Optional[str]`, `import_policy: int`,
  `label_values: list[tuple[int, str]]`, and its `spec` argument becomes
  `Optional[_PipelineSpec]`. `StageRunResult` gains `objects_imported`, `labels_registered`,
  `features_skipped` after `oversize_objects`; the `_run_stage` row too.

- [ ] **Step 1: Write the test support**

`tests/support/imports.py`:

```python
"""Writes the files import stages read: QuPath-shaped GeoJSON and single-channel label masks."""
import json

import numpy
from PIL import Image


def square(x, y, size=10, classification=None, measurements=None):
    """A Feature: the square [x, x+size) x [y, y+size); classification a QuPath class name."""
    ring = [[x, y], [x + size, y], [x + size, y + size], [x, y + size], [x, y]]
    properties = {}
    if classification is not None:
        properties["objectType"] = "annotation"
        properties["classification"] = {"name": classification, "color": [200, 0, 0]}
    for name, value in (measurements or {}).items():
        properties[f"measurements.{name}"] = value   # the importer reads "measurements.<name>" properties
    return {"type": "Feature", "geometry": {"type": "Polygon", "coordinates": [ring]}, "properties": properties}


def point_feature():
    """A Feature the importer skips: a Point."""
    return {"type": "Feature", "geometry": {"type": "Point", "coordinates": [5, 5]}, "properties": {}}


def write_geojson(path, features):
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"type": "FeatureCollection", "features": list(features)}, f)
    return path


def write_label_mask(path, values):
    """values: a (height, width) uint8 array, 0 background; written as an uncompressed
    single-channel TIFF."""
    Image.fromarray(numpy.ascontiguousarray(values, dtype=numpy.uint8), "L").save(path, compression=None)
    return path
```

- [ ] **Step 2: Write the failing tests**

`tests/test_import_stage.py` (a `cells_workspace` fixture: `Workspace.create` over
`blob_slide` with `declare_layer("cells")`, closed after the test; a helper
`geojson_definition(path, policy=ImportPolicy.STRICT)` returning
`StageDefinition("import", None, writes_layers=("cells",), imports_file=(ImportKind.GEOJSON, path),
import_policy=policy)`; `mask_definition(path, label_values={}, policy=...)` likewise with
`ImportKind.LABEL_MASK`):

```python
def test_geojson_import_runs_as_a_stage(cells_workspace, tmp_path):
    ws = cells_workspace
    path = write_geojson(tmp_path / "cells.geojson", [square(10, 10), square(50, 50, measurements={"score": 0.5}),
                                                      point_feature()])
    info = ws.declare_stage(geojson_definition(path))
    assert info.status is StageStatus.PENDING
    assert json.loads(info.record)["import"] == {"kind": "GeoJson", "path": str(path), "policy": "Strict",
                                                 "labelValues": {}}
    result = ws.run_stage("import")
    assert (result.objects_written, result.objects_imported, result.labels_registered, result.features_skipped) == (2, 2, 0, 1)
    assert result.rerun is False
    assert ws.count(layer="cells") == 2
    assert ws.stage("import").status is StageStatus.COMPLETE
    assert ws.stage("import").counters["objectsImported"] == 2
    assert ws.stage("import").counters["featuresSkipped"] == 1
    assert "score" in ws.measurement_names


def test_rerun_replaces_the_imported_objects(cells_workspace, tmp_path):
    ws = cells_workspace
    path = write_geojson(tmp_path / "cells.geojson", [square(10, 10)])
    ws.declare_stage(geojson_definition(path))
    ws.run_stage("import")
    write_geojson(path, [square(10, 10), square(30, 30), square(50, 50)])
    result = ws.run_stage("import")
    assert result.rerun is True
    assert result.objects_imported == 3
    assert ws.count(layer="cells") == 3


def test_strict_unknown_label_fails_naming_it(cells_workspace, tmp_path):
    ws = cells_workspace
    path = write_geojson(tmp_path / "cells.geojson", [square(10, 10, classification="Tumor")])
    ws.declare_stage(geojson_definition(path))
    with pytest.raises(StageError, match="Tumor") as info:
        ws.run_stage("import")
    assert ws.stage("import").status is StageStatus.FAILED
    assert "Tumor" in ws.stage("import").outcome
    assert ws.count(layer="cells") == 0


def test_permissive_registers_the_label(cells_workspace, tmp_path):
    ws = cells_workspace
    path = write_geojson(tmp_path / "cells.geojson", [square(10, 10, classification="Tumor"), square(30, 30)])
    ws.declare_stage(geojson_definition(path, ImportPolicy.PERMISSIVE))
    result = ws.run_stage("import")
    assert (result.objects_imported, result.labels_registered) == (2, 1)
    assert [v["name"] for v in ws.describe()["vocabulary"]] == ["Tumor"]
    assert next(ws.objects(layer="cells", label="Tumor")).label == "Tumor"


def test_missing_file_is_refused_and_the_status_unchanged(cells_workspace, tmp_path):
    ws = cells_workspace
    path = write_geojson(tmp_path / "cells.geojson", [square(10, 10)])
    ws.declare_stage(geojson_definition(path))
    ws.run_stage("import")
    os.remove(path)
    with pytest.raises(StageError, match="cells.geojson"):
        ws.run_stage("import")
    assert ws.stage("import").status is StageStatus.COMPLETE
    assert ws.count(layer="cells") == 1


def test_cancelled_import_leaves_nothing_and_cancelled(blob_slide, tmp_path):
    # Two objects a batch, as the library's test: the first progress report follows a
    # committed batch, and the cancellation it raises must still leave nothing.
    path = write_geojson(tmp_path / "cells.geojson", [square(10 + 50 * i, 10) for i in range(9)])
    c = Cancellation()
    with Workspace.create(tmp_path / "ws", blob_slide, configuration=Configuration(object_batch_size=2)) as ws:
        ws.declare_layer("cells")
        ws.declare_stage(geojson_definition(path))
        with pytest.raises(CancelledError, match="cells.geojson"):
            ws.run_stage("import", progress=lambda *args: c.cancel(), cancellation=c)
        assert ws.stage("import").status is StageStatus.CANCELLED
        assert ws.stage("import").outcome == "cancelled"
        assert ws.count(layer="cells") == 0


def test_label_mask_import_with_label_values(cells_workspace, tmp_path):
    ws = cells_workspace
    mask = numpy.zeros((600, 600), numpy.uint8)
    mask[10:25, 10:30] = 7
    mask[10:25, 30:42] = 100
    mask[150:192, 200:256] = 7
    path = write_label_mask(tmp_path / "mask.tif", mask)
    ws.declare_stage(mask_definition(path, {7: "Tumor", 100: "Stroma"}, ImportPolicy.PERMISSIVE))
    result = ws.run_stage("import")
    assert (result.objects_imported, result.labels_registered) == (3, 2)
    records = sorted(ws.objects(layer="cells"), key=lambda r: (r.bbox[1], r.bbox[0]))
    assert [r.bbox + (r.label,) for r in records] == [
        (10, 10, 20, 15, "Tumor"), (30, 10, 12, 15, "Stroma"), (200, 150, 56, 42, "Tumor")]
    assert [r.measurements["maskValue"] for r in records] == [7.0, 100.0, 7.0]
    assert json.loads(ws.stage("import").record)["import"]["labelValues"] == {"7": "Tumor", "100": "Stroma"}


def test_label_mask_of_another_size_is_refused_naming_the_levels(cells_workspace, tmp_path):
    ws = cells_workspace
    path = write_label_mask(tmp_path / "mask.tif", numpy.zeros((300, 300), numpy.uint8))
    ws.declare_stage(mask_definition(path))
    with pytest.raises(StageError, match="600 x 600"):   # refused before the run: names the levels' sizes
        ws.run_stage("import")
    assert ws.stage("import").status is StageStatus.PENDING


def test_dependent_stage_reads_the_imported_layer(cells_workspace, tmp_path):
    ws = cells_workspace
    path = write_geojson(tmp_path / "cells.geojson", [square(100, 100, size=60)])
    ws.declare_stage(geojson_definition(path))
    ws.declare_layer("nuclei", parent="cells")
    ws.declare_stage(StageDefinition("nuclei", nuclei_spec(), writes_layers=("nuclei",), restrict_to_layer="cells"))
    assert ws.stage("nuclei").blocker is RunBlocker.DEPENDENCY_INCOMPLETE
    ws.run_stage("import")
    assert ws.run_stage("nuclei").objects_written == 1
```

In `tests/test_stages.py` (definition checks, no workspace):

```python
_IMPORT_CASES = {
    "pipeline_and_import": (dict(pipeline=nuclei_spec(), imports_file=(ImportKind.GEOJSON, "a.geojson")), "imports_file"),
    "neither": (dict(pipeline=None), "pipeline"),
    "kind_not_enum": (dict(pipeline=None, imports_file=("GeoJson", "a.geojson")), "ImportKind"),
    "path_not_str": (dict(pipeline=None, imports_file=(ImportKind.GEOJSON, 3)), "path"),
    "empty_path": (dict(pipeline=None, imports_file=(ImportKind.GEOJSON, "")), "path"),
    "policy_not_enum": (dict(pipeline=None, imports_file=(ImportKind.GEOJSON, "a"), import_policy="Strict"), "import_policy"),
    "label_key_bool": (dict(pipeline=None, imports_file=(ImportKind.LABEL_MASK, "a"), label_values={True: "x"}), "label_values"),
    "label_key_float": (dict(pipeline=None, imports_file=(ImportKind.LABEL_MASK, "a"), label_values={1.5: "x"}), "label_values"),
    "label_key_huge": (dict(pipeline=None, imports_file=(ImportKind.LABEL_MASK, "a"), label_values={2**63: "x"}), "label_values"),
    "label_empty": (dict(pipeline=None, imports_file=(ImportKind.LABEL_MASK, "a"), label_values={1: ""}), "label_values"),
    "label_not_str": (dict(pipeline=None, imports_file=(ImportKind.LABEL_MASK, "a"), label_values={1: 2}), "label_values"),
}


@pytest.mark.parametrize("case", sorted(_IMPORT_CASES))
def test_import_definition_refused(case):
    changes, named = _IMPORT_CASES[case]
    with pytest.raises((TypeError, InvalidArgumentError), match="^StageDefinition: ") as info:
        StageDefinition("import", writes_layers=("cells",), **changes)
    assert named in str(info.value)


def test_import_definition_normalises(tmp_path):
    d = StageDefinition("import", None, writes_layers=("cells",),
                        imports_file=(ImportKind.LABEL_MASK, tmp_path / "m.tif"), label_values={2: "b", 1: "a"})
    assert d.pipeline is None
    assert d.imports_file == (ImportKind.LABEL_MASK, str(tmp_path / "m.tif"))
    assert d.import_policy is ImportPolicy.STRICT
    assert dict(d.label_values) == {1: "a", 2: "b"}


def test_geojson_import_with_label_values_refused_by_the_library(blob_slide, tmp_path):
    with Workspace.create(tmp_path / "ws", blob_slide) as ws:
        ws.declare_layer("cells")
        with pytest.raises(InvalidArgumentError):
            ws.declare_stage(StageDefinition("import", None, writes_layers=("cells",),
                                             imports_file=(ImportKind.GEOJSON, "a.geojson"), label_values={1: "a"}))
```

Also, in `tests/test_run_stage.py` and `tests/test_stages.py`, every construction of
`StageRunResult(...)` or assertion on its field count (if any) gains the three new fields.

- [ ] **Step 3: Run them to verify they fail**

Expected: `ImportError: cannot import name 'ImportKind'`.

- [ ] **Step 4: Implement the Python side**

`stages.py`: the two enums with one-line docstrings ("`GEOJSON`: a GeoJSON feature
collection, QuPath-shaped; `LABEL_MASK`: an image whose pixel values are object ids, 0
background, whose size matches a pyramid level exactly"; "`STRICT`: an unknown label fails
the stage; `PERMISSIVE`: registers it"). `StageDefinition.__post_init__`: `pipeline` may be
`None` only with `imports_file`, and `imports_file` only with `pipeline=None` (messages name
both fields); `imports_file` is a 2-tuple of an `ImportKind` and a path (`str`/`os.PathLike`,
through `_path_string`, non-empty); `import_policy` an `ImportPolicy`; `label_values` a
mapping whose keys are ints (not bool) in the int64 range and whose values are non-empty str
without NUL, stored sorted by key as a `MappingProxyType`. The docstring says an import
stage writes one layer and declares nothing else (the library refuses the rest at
`declare_stage`), that the path is part of the declaration (another path is a changed
stage) and that the file is opened only when the stage runs. `_declare` passes the new
arguments (`None`/`[]` for a pipeline stage; `spec=None` for an import stage).

`workspace.py`: `StageRunResult` gains the three fields with the docstring "the last
three come from an import stage: objects_imported the objects the file gave,
labels_registered the labels a Permissive import added to the vocabulary, features_skipped
the GeoJSON features without a supported geometry; 0 for a stage with a pipeline".
`run_stage` docstring: "An import stage reads its file instead of running a pipeline; a
missing or unreadable file raises StageError naming it and leaves the stage's status and
objects as they were."

- [ ] **Step 5: Implement the native side**

`src/stages.cpp`: `DefinitionNames` gains `std::optional<int32_t> importKind;
std::optional<std::string> importPath; int32_t importPolicy = 0;
std::vector<std::pair<int64_t, std::string>> labelValues;`. `declareStage` takes
`const sp::PipelineSpec*` (null for an import stage): it calls `definition.pipeline(*spec)`
only when given, and when `importKind` is set calls `importsFile(static_cast<ImportKind>(...),
path)`, `importPolicy(...)` and one `labelValue` per pair; the enum values are range-checked
as `contentOf` does. `_declare_stage` takes `std::optional<sp::PipelineSpec>` (pybind11 maps
`None`) and the four new arguments. `StageRunRow`/`runStage` read and return
`objectsImported`, `labelsRegistered`, `featuresSkipped` after `oversizeObjects`.

- [ ] **Step 6: Run the suite to verify it passes**

If `write_label_mask`'s TIFF is not opened by SlideIO's GDAL driver (a `StageError` naming
the mask on every mask test), switch the helper to `tests/support/tiled_tiff.py`'s writer
extended for one 8-bit channel (a `write_tiled_grey(path, pixels, tile=256)` sibling) and
say so in the report.

- [ ] **Step 7: Commit**

```bash
git add slideio_processor/stages.py slideio_processor/workspace.py slideio_processor/__init__.py src/stages.cpp tests/support/imports.py tests/test_import_stage.py tests/test_stages.py tests/test_run_stage.py
git commit -m "feat: import stages (GeoJSON, label mask) with policy, label values and the three import counters"
```

---

### Task 6: `SlideRun.import_path()`, `StageResult.objects_imported`, pipeline-file round trip

**Files:**
- Modify: `src/slide_run.cpp` (`_SlideRun.import_path`, `toPython`),
  `slideio_processor/run.py` (`SlideRun.import_path`, `StageResult`),
  `slideio_processor/pipeline_file.py` (docstring of `from_workspace`)
- Test: `tests/test_slide_run.py`, `tests/test_pipeline_file.py`

**Interfaces:**
- Consumes: `SlideRun::importPath(const char* stage, const char* path)`,
  `SlideRunResult::stageObjectsImported(int32_t)`; Task 5's definitions and support.
- Produces: `SlideRun.import_path(stage, path) -> SlideRun` (chains; refused with
  `InvalidArgumentError` while a run of the object is in progress); `StageResult` gains
  `objects_imported: int` after `oversize_objects`; the native stage tuple gains it last.

- [ ] **Step 1: Write the failing tests**

`tests/test_pipeline_file.py`:

```python
def test_import_stage_round_trips_through_the_file(blob_slide, tmp_path):
    path = write_geojson(tmp_path / "cells.geojson", [square(10, 10)])
    with Workspace.create(tmp_path / "ws", blob_slide) as ws:
        ws.declare_layer("cells")
        ws.declare_stage(StageDefinition("import", None, writes_layers=("cells",),
                                         imports_file=(ImportKind.GEOJSON, path), import_policy=ImportPolicy.PERMISSIVE))
        file = PipelineFile.from_workspace(ws)
    text = file.to_json()
    record = next(s for s in json.loads(text)["stages"] if s["stage"] == "import")
    assert record["stageRecordVersion"] == 2
    assert record["pipeline"] is None
    assert record["import"]["kind"] == "GeoJson"
    assert PipelineFile.from_json(text) == file
    assert file.stage_names == ["import"]
```

`tests/test_slide_run.py`:

```python
def test_import_path_overrides_the_file_for_one_run(blob_slide, tmp_path):
    first = write_geojson(tmp_path / "first.geojson", [square(10, 10)])
    second = write_geojson(tmp_path / "second.geojson", [square(10, 10), square(30, 30)])
    with Workspace.create(tmp_path / "ws", blob_slide) as ws:
        ws.declare_layer("cells")
        ws.declare_stage(StageDefinition("import", None, writes_layers=("cells",), imports_file=(ImportKind.GEOJSON, first)))
        file = PipelineFile.from_workspace(ws).add_export(ExportSpec.csv("cells.csv", "cells"))
    run = SlideRun(file, blob_slide, tmp_path / "run_ws", tmp_path / "out")
    assert run.import_path("import", second) is run
    result = run.run()
    stage = result.stages[0]
    assert (stage.name, stage.ran, stage.objects_written, stage.objects_imported) == ("import", True, 2, 2)
    with Workspace.open_read_only(tmp_path / "run_ws") as ws:
        assert json.loads(ws.stage("import").record)["import"]["path"] == str(second)


def test_import_path_refusals(blob_slide, three_stage_json, tmp_path):
    run = _run(blob_slide, tmp_path, three_stage_json)
    with pytest.raises(TypeError, match="^SlideRun: "):
        run.import_path(3, "a")
    with pytest.raises(InvalidArgumentError, match="^SlideRun: "):
        run.import_path("", "a")
    with pytest.raises(InvalidArgumentError, match="^SlideRun: "):
        run.import_path("tissue", "")
    run.import_path("tissue", tmp_path / "a.geojson")   # not checked here ...
    with pytest.raises(StageError, match="tissue"):       # ... but refused by run(): not an import stage
        run.run()
    assert not (tmp_path / "ws").exists()


def test_import_path_refused_during_a_run(blob_slide, tmp_path):
    started, release = threading.Event(), threading.Event()

    class Blocking(Operation):
        name = "test.slide_run_import_path_during_run"
        version = "1"
        output = Output.RASTER

        def apply(self, tile, context):
            started.set()
            release.wait(60)
            return tile.mean(axis=2, dtype=numpy.float32)

    text = one_stage_pipeline(Blocking.name, Blocking.stage_parameters(), writes_raster="r")
    run = SlideRun(PipelineFile.from_json(text), blob_slide, tmp_path / "ws", tmp_path / "out")
    worker = threading.Thread(target=run.run)
    worker.start()
    try:
        assert started.wait(30)
        with pytest.raises(InvalidArgumentError, match="in progress"):
            run.import_path("python", "x.geojson")
    finally:
        release.set()
        worker.join(60)
```

Every existing construction of `StageResult(...)` in the tests gains `objects_imported`.

- [ ] **Step 2: Run them to verify they fail**

Expected: `AttributeError: 'SlideRun' object has no attribute 'import_path'`.

- [ ] **Step 3: Implement**

`src/slide_run.cpp`: `.def("import_path", [](sp::SlideRun& self, const std::string& stage,
const std::string& path) { self.importPath(stage.c_str(), path.c_str()); }, ...)` (keeps the
GIL: the call copies two strings); `toPython` appends `stageObjectsImported(i)`.

`run.py`:

```python
def import_path(self, stage, path) -> "SlideRun":
    """Names the file an import stage reads in the next run, in place of the path the pipeline
    file carries; a path that differs from the workspace's record makes the stage and its
    dependents stale. stage is a stage name, path a str or os.PathLike. Checked by run(): a
    stage the file lacks or that imports no file raises StageError naming it, before anything
    is created. Refused while a run of this object is in progress. Returns self."""
```

It validates `stage` with `_text` (non-empty) and `path` with `_path_string` (non-empty),
then takes `self._lock` non-blocking as `run()` does (refusing with
`"SlideRun: a run of this object is in progress"`), calls the native method and releases
the lock. `StageResult` gains `objects_imported: int` with the Task 5 wording.
`PipelineFile.from_workspace` docstring: "An import stage is taken with the path the
workspace records; `SlideRun.import_path` replaces it for one run."

- [ ] **Step 4: Run the suite to verify it passes**

- [ ] **Step 5: Commit**

```bash
git add src/slide_run.cpp slideio_processor/run.py slideio_processor/pipeline_file.py tests/test_slide_run.py tests/test_pipeline_file.py
git commit -m "feat: SlideRun.import_path overrides an import stage's file; StageResult.objects_imported"
```

---

### Task 7: `Workspace.roi_from_geojson(path)`

**Files:**
- Modify: `src/workspace.cpp` (module function `_roi_from_geojson`),
  `slideio_processor/workspace.py` (static method)
- Test: `tests/test_workspace.py`

**Interfaces:**
- Consumes: `importRoiPolygon(const char* path)` from
  `slideio/processor/storage/geojson_import.hpp` (returns `Polygon`: `ringCount()`,
  `ringIsHole(r)`, `ringPointCount(r)`, `ringPoints(r, buffer, capacity)`; the conversion
  `src/objects.cpp` makes for record geometry).
- Produces: native `_roi_from_geojson(path: str) -> list[tuple[numpy int64 (n, 2), bool]]`
  (GIL released around the library call, arrays built after); Python
  `Workspace.roi_from_geojson(path) -> list`, a static method, exactly the form
  `PipelineSpec(polygon=...)` accepts.

- [ ] **Step 1: Write the failing tests**

```python
def test_roi_from_geojson_reads_the_first_polygon(blob_slide, tmp_path):
    # The top third of blob_slide (its first row of three discs, centred at y = 100 with radius
    # 40), with a hole in the white between the discs: no disc is cut.
    outer = [[0, 0], [600, 0], [600, 200], [0, 200], [0, 0]]
    hole = [[160, 20], [240, 20], [240, 40], [160, 40], [160, 20]]
    feature = {"type": "Feature", "properties": {},
               "geometry": {"type": "Polygon", "coordinates": [outer, hole]}}
    path = write_geojson(tmp_path / "roi.geojson", [point_feature(), feature])
    rings = Workspace.roi_from_geojson(path)
    assert [(points.shape, points.dtype, hole) for points, hole in rings] == [((4, 2), numpy.dtype("int64"), False),
                                                                             ((4, 2), numpy.dtype("int64"), True)]
    assert rings[0][0].tolist() == outer[:4]
    assert rings[1][0].tolist() == hole[:4]
    spec = (PipelineSpec(polygon=rings)
            .add("pixel.colour_convert", **{"from": "Rgb", "to": "Grey"})
            .add("pixel.threshold_fixed", value=128.0, direction="Below")
            .add("segment.connected_components"))
    with Workspace.create(tmp_path / "ws", blob_slide) as ws:
        ws.declare_layer("nuclei")
        ws.declare_stage(StageDefinition("nuclei", spec, writes_layers=("nuclei",)))
        assert ws.run_stage("nuclei").objects_written == 3


def test_roi_from_geojson_errors(tmp_path):
    path = write_geojson(tmp_path / "none.geojson", [point_feature()])
    with pytest.raises(InvalidArgumentError, match="no polygon"):
        Workspace.roi_from_geojson(path)
    with pytest.raises(IoError):
        Workspace.roi_from_geojson(tmp_path / "missing.geojson")
    with pytest.raises(TypeError, match="^Workspace: "):
        Workspace.roi_from_geojson(3)
```

- [ ] **Step 2: Run them to verify they fail**

Expected: `AttributeError: type object 'Workspace' has no attribute 'roi_from_geojson'`.

- [ ] **Step 3: Implement**

`src/workspace.cpp`: `m.def("_roi_from_geojson", ...)`: with the GIL released, call
`importRoiPolygon` and copy the rings into `std::vector<std::pair<std::vector<sp::Point64>,
bool>>`; then, GIL held, build the list of `(py::array_t<int64_t> (n, 2), bool)` as
`src/objects.cpp` does for geometry. `workspace.py`:

```python
@staticmethod
def roi_from_geojson(path) -> list:
    """The first polygon of a GeoJSON file (its first feature with a Polygon or MultiPolygon
    geometry; earlier features without one are skipped), as the rings PipelineSpec(polygon=...)
    takes: a list of (int64 array of shape (n, 2), hole) in level-0 pixels. InvalidArgumentError
    when the file holds no polygon or is not GeoJSON; IoError when it cannot be read."""
```

- [ ] **Step 4: Run the suite to verify it passes**

- [ ] **Step 5: Commit**

```bash
git add src/workspace.cpp slideio_processor/workspace.py tests/test_workspace.py
git commit -m "feat: Workspace.roi_from_geojson reads a GeoJSON polygon as a pipeline ROI"
```

---

### Task 8: Documentation

**Files:**
- Modify: `README.md`, `CLAUDE.md`

- [ ] **Step 1: README**

In "Python operations": a `Parameter` line in the example (`"threshold": Parameter(0.5,
description="Foreground above this fraction of 255.", minimum=0.0, maximum=1.0)`), a
`description = "..."` class attribute, and a bullet "**Describing operations.** `catalog()`
lists every operation as the library describes it, `describe(name)` one; the `parameters`
member is a JSON Schema. A Python class contributes its `description` and, per parameter,
what its `Parameter` declares; a value outside a declared range or not among the choices is
refused before the run."

In "Workspaces": a bullet "**Summary.** `ws.describe()` returns the library's JSON summary
(layers with counts and writer stages, rasters, stages with status, outcome, counters and
record, vocabulary, measurement names) as a dict; it works on a read-only workspace and
alongside a run by another process." A bullet on statuses: "`StageStatus.CANCELLED` after a
cancelled run, with `StageInfo.outcome == "cancelled"`; a failed stage's `outcome` is its
error text; `counters` holds the last completed run's counts." A subsection "### Importing
objects" with an example (GeoJSON import stage, a label mask with `label_values`,
`run_stage` and the three counters, `PipelineFile.from_workspace` plus
`SlideRun.import_path`), and `Workspace.roi_from_geojson` with
`PipelineSpec(polygon=...)`. Extend "Slide paths in logs and exports" with: "A pipeline
file, a stage record, `describe()` and import error messages carry the import file's path
as given. A tool that returns them to a user or to a language model should redact or
relativise the paths first; a mask or annotation file name often carries a case
identifier."

- [ ] **Step 2: CLAUDE.md**

Under "Python operations": the snapshot's `parameters` entries and that the factory answers
`description`/`parameterCount`/`parameterAt` from the snapshot (no Python). Under
"Workspaces and results": `describe()` (Task 4), import stages (`ImportKind`,
`ImportPolicy`, `imports_file`, `_declare_stage`'s four import arguments, the three counters),
`SlideRun.import_path` under the run lock, `roi_from_geojson`. Tests list gains
`test_catalog.py`, `test_import_stage.py` and `tests/support/imports.py`.

- [ ] **Step 3: Run the suite once more and commit**

```bash
git add README.md CLAUDE.md
git commit -m "docs: catalog descriptions, workspace summary, import stages and ROI from GeoJSON"
```
