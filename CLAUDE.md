# slideio-processor-python

Python bindings (pybind11) for the C++ library slideio-processor, which is the submodule
`extern/slideio-processor`. Package `slideio-processor`, import name `slideio_processor`,
native module `slideio_processor_native` in `slideio_processor/_libs/`.

## Build and test (Windows, conda env `slideio`, Visual Studio 17 2022 x64)

```
$env:SLIDEIO_INSTALL_DIR='D:/Projects/slideio/slideio-processor/build/slideio-install/release'
python build_deps.py
python -m pip wheel . --no-deps -w dist
python -m pip install --no-deps --force-reinstall dist/slideio_processor-0.1.0-*.whl
cd <an empty directory outside the checkout>; python -m pytest <repo>/tests -v
```

- `./build.sh` (Git Bash, Linux, macOS) runs `build_deps.py` once and builds one wheel per
  Python: every 3.9–3.15 it finds, or only `--python 3.12` (repeatable; a version or an
  interpreter path). `--test-helpers`, `--skip-deps`, `-o <dir>`; see `./build.sh --help`.
  `setup.py` keeps one CMake tree per interpreter (`build/cmake-cpython-312`, ...).
- `build_deps.py` prepares SlideIO and the Conan dependencies and writes `build/deps.json`.
  Without `SLIDEIO_INSTALL_DIR` it builds SlideIO from the nested submodule into
  `build/slideio-install` (slow). `setup.py` fails until `build/deps.json` exists.
- The `slideio` wheel the package pins (2.11.1) must be installed first; it is not on PyPI.
  Get it from `Booritas/slideio-dist`, branch `2.11.1`, folder `2.11.1/<platform>/`.
- **Tests run against the installed wheel, from a directory outside the checkout**, so
  `import slideio_processor` never resolves to the source tree. Avoid `%TEMP%` itself if it
  holds stray `.py` files that shadow the standard library.

## Pins and CI

- `python scripts/check_pins.py` checks that the `slideio==X.Y.Z` pin in `pyproject.toml`
  equals `SLIDEIO_VERSION` of the nested SlideIO (`extern/slideio-processor/extern/slideio`);
  `--online` also checks that `Booritas/slideio-dist` has branch `X.Y.Z` and that its last
  commit is no older than the nested SlideIO submodule commit (the wheels are republished
  under the same version when SlideIO master moves; the `vX.Y.Z` tag may lag behind).
- `.github/workflows/build.yml` builds the wheel with `SLIDEIO_PROCESSOR_PYTHON_TEST_HELPERS=1`
  on Windows (`windows-2022`), manylinux_2_28 x86_64 and macOS arm64 (`macos-15`, as the
  processor's own CI), runs the tests from outside the checkout and then
  `check_pins.py --online`. On Windows and macOS the Conan cache and `build/slideio-install`
  are cached, keyed on the submodule commits. The manylinux job runs everything in one
  `docker run` of `booritas/slideio-manylinux_2_28_x86_64:2.10.0`, as the processor's CI
  does: the bare pypa image lacks the -devel packages SlideIO's Conan graph needs. That image
  puts cp311 first on PATH, so the job puts cp312 first (the `slideio` wheel is cp312).
- `slideio` comes from `Booritas/slideio-dist` until the pinned version is on PyPI; then
  switch the workflow to `pip install slideio==<pin>`.
- A wheel rebuilt under the same version (the `slideio` wheel, or this package's) needs
  `--force-reinstall --no-cache-dir`, or pip keeps the copy it already has.

## D2: one SlideIO per process

- The wheel ships **no SlideIO library** and no MSVC runtime: `_libs/` holds exactly the
  native module, `slideio-processor-data` and `slideio-processor-engine`. SlideIO comes from
  the installed `slideio` package, `slideio/core/libs`.
- `slideio==2.11.1` is an exact pin. `_loader.load_native()` imports `slideio` first,
  compares `slideio.get_version()` with the version the wheel was built against and raises
  `ImportError` on a mismatch, then (Windows) calls `os.add_dll_directory(<slideio>/core/libs)`
  and keeps the handle for the life of the process.
- Linux run path `$ORIGIN:$ORIGIN/../../slideio/core/libs`, macOS
  `@loader_path;@loader_path/../../slideio/core/libs`, used in the build tree too.
- Nothing in CMake or `setup.py` may copy a SlideIO library into the build output or wheel.
  `tests/test_import.py::test_one_slideio_copy` checks every loaded SlideIO image.
- Built with `SLIDEIO_PROCESSOR_TEST_SEAMS=OFF`.

## Messages

Messages may carry paths and argument values (decision 2026-11-23: the software runs in a
secure environment). Argument validation still runs before native calls, so a bad argument gives
an InvalidArgumentError naming the value (repr) instead of pybind11's overload noise.

## Python operations

Code: `slideio_processor/operation.py` (`Operation`, registration, declarations, error
records), `src/python_operation.cpp` (factory and stand-in operations), `src/python_runtime.*`
(shared helpers), `slideio_processor/run.py` (`requires` import, cause chaining). Tests:
`tests/test_operation_*.py`; `tests/data/opmodule/sample_ops.py` is the `requires` fixture.

- GIL rules: no `OperationFactory` method touches Python (the factory answers from a C++
  snapshot of the class's declarations). A stand-in takes the GIL only around `__init__`,
  `apply`, array conversions and recording an error; it waits on the construction mutex and on
  the `max_concurrency` semaphore with the GIL released (mutex before GIL, never the reverse).
- Catalog: the snapshot's `parameters` holds, per key, `kind`, `default`, `description`,
  `unit`, `minimum`, `maximum` and `choices` (`operation._parameter_snapshot`, from a
  `Parameter` or a bare default). The factory answers `description`, `parameterCount` and
  `parameterAt` from that snapshot (no Python). `catalog()` and `describe()` parse the
  library's JSON. The factory answers `forEachParameter` from one snapshot, so a `describe()`
  never mixes two declarations' parameters.
- Decision 4: one Python instance per stand-in, built on its first tile.
- Decision 7: the cause is chained through a Python-side record list keyed by operation name
  (`_record_error`, `_take_errors`); `SlideRun.run` attaches the first record since its mark as
  `__cause__`. Concurrent runs of one operation in a process can cross-attach; documented.
- Decision 9: the factory keeps its class as a strong reference never released. Exit gate:
  an atexit handler, `closePython` (`src/python_runtime.cpp`), closes entry to Python; once it
  has run, stand-ins no longer enter Python and leak their instances. It waits, GIL released,
  for threads inside Python to leave.

## Workspaces and results

Code: `slideio_processor/workspace.py` (`Workspace`: create/open over a path or a
`slideio.Scene`, layers, rasters, stages, `run_stage`, queries, `export`),
`slideio_processor/configuration.py` (`Configuration`, `LogLevel`, `configure_logging`),
`slideio_processor/stages.py` (`PipelineSpec`, `StageDefinition`, `StageInfo`),
`slideio_processor/objects.py` (`ObjectQuery`, records, batches, DataFrames, summaries),
`slideio_processor/_runner.py` (`run_interruptibly`, `operation_causes`, shared with
`SlideRun`), `slideio_processor/_geometry.py`. Native: `src/configuration.cpp`,
`src/workspace.cpp`, `src/stages.cpp`, `src/objects.cpp`, `src/exports.cpp` (`_export`, through
the library's `writeExport`, the function `SlideRun`'s exports use), `src/progress.hpp/.cpp`
(`PythonProgress`, `raiseKept`, shared by runs, stage runs and exports). Tests:
`tests/test_configuration.py`, `test_logging.py`, `test_workspace.py`, `test_stages.py`,
`test_run_stage.py`, `test_objects.py`, `test_scene_handle.py`, `test_workspace_export.py`,
`test_catalog.py`, `test_import_stage.py`; `tests/support/workspaces.py`,
`tests/support/imports.py` (writes the GeoJSON files and label masks) and the
`nuclei_workspace` fixture.

- Object refinement (design `docs/superpowers/specs/2026-12-11-refine-objects-bindings-design.md`):
  a `reads_layers_as_raster` entry is `(layer name | ObjectQuery, LayerRasterContent)`; a query
  must set `layer` and neither `limit` nor `include_in_flight` (`stages._raster_query`). The
  query helpers `QueryArgs`, `queryArgsOf` (GIL held) and `buildQuery` (GIL released) live in
  `src/queries.hpp/.cpp`, shared by `src/objects.cpp` and `_declare_stage` in `src/stages.cpp`,
  which converts its entries with the GIL held and releases it for the library calls.
  `StageRunResult` and `StageResult` carry `dropped_pixels`, `removed_objects`,
  `kept_whole_objects`, `oversize_objects`, `merged_objects` after `truncated_objects`.
  `RefineAction` (`stages.py`) spells one `segment.refine_objects` action, its
  `merge_distance_px` and `minimum_bridge_intensity_fraction` spelled only when set;
  `PipelineSpec.add` stores a list of them as JSON text. It refuses Python operations, by class or by a name in
  `operation._python_operation_names` (filled by `Operation.__init_subclass__`). Tests:
  `tests/test_refine_objects.py`.
- Object stages: `StageDefinition(selects_objects=ObjectQuery, object_rule=ObjectRule)`, no
  `pipeline` (now defaulting to `None`) and no `imports_file`. `_declare_stage` takes the
  query tuple and `(name, [(key, value)])`; `ruleParametersOf` (`src/stages.cpp`, GIL held)
  picks the `OperationParameters` setter from the Python type (bool, int, float, str, list of
  numbers, list of strings), and another type is an `InternalError` because `ObjectRule`
  refuses it in Python. Python also refuses one of the two fields without the other, either
  with `pipeline` or `imports_file`, a selection without a layer, with `limit`,
  `include_in_flight` or a non-finite bound (`stages._stage_query`, shared with layer
  rasters), and a definition with no pipeline, import or rule. The library refuses the other
  declarations at declare and an unknown rule name at the run. Tests:
  `tests/test_object_stages.py`.
- Summaries: `Workspace.summarise` (the library's `Workspace::aggregate`) and
  `Workspace.score_summary` (the library's `Workspace::scoreSummary`, which refuses a `bins` or `class_measurement` that a `threshold_classes` classifier does not produce). Native code in
  `src/aggregates.cpp` (`_summarise`, `_score_summary`, `_layer_names`) resolves names and runs
  with the GIL released, and returns the library's JSON text. `slideio_processor/_aggregates.py`
  holds the argument checks and puts names back for ids: `assertedBy` gets the stage name given,
  a group key's `object.layer` the layer name. Tests: `tests/test_summarise.py`.
- `StageInfo` carries `outcome` and `counters` (store v3); a cancelled run leaves
  `StageStatus.CANCELLED` with outcome `"cancelled"`; a cancellation seen before the run starts
  changes nothing (the stage keeps its status).
- Import stages: `StageDefinition(pipeline=None, imports_file=(ImportKind, path),
  import_policy=ImportPolicy, label_values={value: label})`. `stages._declare` passes
  `_declare_stage` no spec and four import arguments (`import_kind`, `import_path`,
  `import_policy`, `label_values`). `StageRunResult` and `StageResult` carry `objects_imported`
  (the objects the file gave), `labels_registered` (the labels a permissive import added) and
  `features_skipped` (the GeoJSON features without a supported geometry or, for a label mask,
  the truncated objects).
- `SlideRun.import_path(stage, path)` takes the run lock without blocking, so it is refused
  during a run of the object. The override lasts for the life of the object; the stage name is
  checked by `run()`.
- `Workspace.roi_from_geojson(path)` (static) returns the rings `PipelineSpec(polygon=...)`
  takes (`_roi_from_geojson` in `src/workspace.cpp`).
- Names, not ids: every public call takes and returns layer, stage and raster names; the
  native layer resolves them and an unknown name raises `InvalidArgumentError` naming it.
- GIL rule: every native call that reaches the store, the workspace, a cursor, a stage run or an
  export runs with the GIL released (`py::gil_scoped_release` or
  `py::call_guard<py::gil_scoped_release>`); Python objects are converted before and after,
  with the GIL held. Waiting on a library lock with the GIL held can deadlock against a worker
  thread that logs through the Python sink.
- Long-call lock (decision 8): `run_stage` and `export` are the long calls, one per `Workspace`
  object at a time. `Workspace._state` guards `_closed` and `_running`; `_begin_long_call`
  re-checks closed under it, so `close()` and the start of a long call decide atomically, and
  `close()` during a long call raises `InvalidArgumentError`. Every declare, drop and
  `mark_stale` runs its native call inside `_exclusive()`, which holds `_state` and refuses
  with `InvalidArgumentError` while a long call runs (validate arguments before entering it:
  `_state` is not reentrant). Long calls run through `run_interruptibly` on a helper thread,
  so Ctrl-C cancels them; after the first Ctrl-C it waits for the call to finish, swallowing
  further Ctrl-Cs, so `_end_long_call` never runs under a live native call. Queries run
  alongside.
- `describe()` returns the library's `describeWorkspace` JSON parsed, not cached. It runs inside
  `_exclusive()` (no writable workspace needed): the summary's asserted-measurement-names read
  shares a store snapshot with a CSV export of the same `Workspace` object.
- Pixel size override: `pixel_size_um=` on `Workspace.create/open` and `SlideRun` (with
  `slide_pixel_size=True` on `SlideRun`; both is an `InvalidArgumentError`) is checked by
  `run._pixel_size` before the native call (bool, non-number, 0, negative, NaN, inf refused,
  message names `repr(value)`); the native layer picks the library's overload with or without
  the value. `Workspace.clear_pixel_size()` runs in `_exclusive()`, so a long call refuses it.
- A cursor keeps its native workspace alive; after `close()` its next fetch raises `IoError`.
- Log sink (decision 6): `configure_logging(python=True)` installs `PythonLogSink`
  (`src/configuration.cpp`), which enters Python only through the exit gate
  (`enterPython`/`leavePython`, `src/python_runtime.cpp`) and holds no Python object: once
  `closePython` has run at exit, it drops messages instead of taking the GIL.
- Exports: `Workspace.export` makes the out directory, writes each spec to
  `os.path.join(out, spec.file)` and raises `CancelledError("Workspace: the <kind> export was
  cancelled")` for a cancelled one, on the helper thread so a Ctrl-C chains from it (the library
  leaves no file of that export; earlier specs' files stay). `PythonProgress` enters Python
  through the exit gate, as the log sink does. `slide_id` defaults to `""`.
