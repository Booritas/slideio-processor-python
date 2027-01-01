# Density Bindings Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The Python package builds against library main 45a4a81 and offers `ObjectRule.density`, a working object stage with `writes_raster`, `Workspace.read_raster`, and the IHC example's `--density`.

**Architecture:** The submodule moves first and the wheel is rebuilt; the factory and the read-back are added where their siblings live (`stages.py`'s `ObjectRule`, `workspace.py`'s `Workspace` with one new native method in `src/workspace.cpp`); the example and the README follow.

**Tech Stack:** pybind11, C++17, Python 3, numpy, pytest.

**Spec:** `docs/superpowers/specs/2027-01-01-density-bindings-design.md`

## Global Constraints

- Interpreter `C:/Users/Stanislav/anaconda3/envs/processor/python.exe`; wheel: `./build.sh --python <that python> --skip-deps` from Git Bash at the repository root, then `<python> -m pip install --no-deps --force-reinstall --no-cache-dir dist/<wheel>`; tests from `D:/Projects/slideio/sp-pytest-run` with `<python> -m pytest <repo>/tests -q -p no:cacheprovider` (create that directory if absent). One build or test run at a time on the host.
- The refusal texts and rules of the design §6.2 and §6.4 verbatim; `rect` scene-relative, default `(0, 0, width, height)`; rounding as §6.4; samples nearest at `scale` pixels per sample; refusal above `memory_ceiling_bytes` before allocating.
- No library change. The bindings keep no traceability document: none to update.
- Commit by explicit paths; never `git add -A`; never stage the user's untracked `scripts/*_ex*.sh` scripts.

## Review Focus

1. A `rect` partly outside the scene reads 0 outside the raster's extent and keeps the rounded `rect` (Task 3 test `read_raster_outside_the_scene_reads_zero`).
2. A raster with several planes returns `(planes, rows, cols)` (Task 3: the test uses a 3-plane raster if the test operation support offers one, else declares one plane and asserts the 2-D shape and documents the 3-D rule untested in the report).
3. `cell_size_um` with no pixel size known is refused by the library at the gate, surfaced with its text (Task 2 test).
4. `read_raster` on a read-only workspace works (Task 3 test opens read-only).
5. The IHC example without `--density` declares no density stage and exports no `density.tif` (Task 4 test).

---

### Task 1: The pin and the wheel

**Files:**
- Modify: `extern/slideio-processor` (submodule pointer → 45a4a81), `README.md` (only if it names the library commit; check with `grep -n "d726c83\|library commit\|pinned" README.md`).

- [ ] **Step 1:** `git -C extern/slideio-processor fetch origin && git -C extern/slideio-processor checkout 45a4a81` (the submodule's remote is the library repository; if the fetch fails, `git -C extern/slideio-processor remote -v` and use the personal remote `github.com-personal:Booritas/slideio-processor.git`). `git -C extern/slideio-processor log --oneline -1` shows `45a4a81`.
- [ ] **Step 2:** `<python> scripts/check_pins.py` (or however `tests/test_check_pins.py` drives it) passes: the nested SlideIO pin is unchanged.
- [ ] **Step 3:** rebuild and reinstall the wheel (Global Constraints); run the full test suite; expected: all pass (the previous count was 501 passed / 1 skipped or more).
- [ ] **Step 4:** `<python> -c "from slideio_processor import registered_rules; print(registered_rules())"` lists `object.density`.
- [ ] **Step 5: Commit** `git add extern/slideio-processor` (and README.md if changed); `git commit -m "build: library pin 45a4a81 (density rasters, SlideRun raster check, one writer per raster)"`.

---

### Task 2: `ObjectRule.density` and the object stage that writes it

**Files:**
- Modify: `slideio_processor/stages.py` (`ObjectRule`, after `relate` ~629-657; the docstring of the class lists the rules), `README.md` (the "Rules" bullet under "Object stages" ~448-470 gains the density rule)
- Test: `tests/test_object_stages.py`

**Interfaces:**
- Produces: `ObjectRule.density(*, cell_size_um=0.0, cell_size_px=0, statistic="count", measurement="", asserted_by="") -> ObjectRule` with the docstring of design §6.2; parameters `cellSizeUm` (float, ≥ 0), `cellSizePx` (int, ≥ 0), `statistic` ∈ {"Count","Density","Sum","Mean"} from the lower-case input (refusal: `InvalidArgumentError("ObjectRule.density: statistic must be one of 'count', 'density', 'sum', 'mean', got {value!r}")`), `measurement`, `assertedBy` (texts through `_rule_text`). A negative size: `InvalidArgumentError("ObjectRule.density: cell_size_px must be 0 or above, got -1")` (same shape for `cell_size_um`); a non-number: `TypeError` naming the argument; bools refused as `_rule_int` does.
- Consumes: `_rule_text`, `_rule_int`, `_rule_real` (stages.py ~496-520) as patterns only (their checks differ: see the design).

- [ ] **Step 1: Write the failing tests** in `tests/test_object_stages.py`:

```python
def test_density_rule_to_dict():
    rule = ObjectRule.density(cell_size_um=100.0, statistic="density")
    assert rule.to_dict() == {"name": "object.density", "parameters": {
        "cellSizeUm": 100.0, "cellSizePx": 0, "statistic": "Density", "measurement": "", "assertedBy": ""}}
    rule = ObjectRule.density(cell_size_px=200, statistic="mean", measurement="area", asserted_by="measure")
    assert rule.to_dict()["parameters"] == {"cellSizeUm": 0.0, "cellSizePx": 200, "statistic": "Mean",
                                            "measurement": "area", "assertedBy": "measure"}

@pytest.mark.parametrize("kwargs, error, named", [
    ({"cell_size_px": -1}, InvalidArgumentError, "cell_size_px must be 0 or above, got -1"),
    ({"cell_size_um": -0.5}, InvalidArgumentError, "cell_size_um must be 0 or above, got -0.5"),
    ({"statistic": "max"}, InvalidArgumentError, "statistic must be one of 'count', 'density', 'sum', 'mean', got 'max'"),
    ({"cell_size_px": 2.5}, TypeError, "cell_size_px"),
    ({"cell_size_px": True}, TypeError, "cell_size_px"),
])
def test_density_rule_arguments_are_checked(kwargs, error, named): ...   # as test_rule_arguments_are_checked does

def test_density_stage_writes_its_raster(nuclei_workspace):
    ws = nuclei_workspace
    ws.declare_raster("density", "float64")
    ws.declare_stage(StageDefinition("density", selects_objects=ObjectQuery(layer="nuclei"),
                                     object_rule=ObjectRule.density(cell_size_px=200), writes_raster="density"))
    result = ws.run_stage("density")
    assert result.objects_annotated == 9
    assert [r for r in ws.rasters if r.name == "density"][0].populated
    record = [s for s in ws.describe()["stages"] if s["name"] == "density"][0]["record"]
    assert record["writesRaster"] == "density"     # adjust to describe()'s actual shape: read it once

def test_density_stage_without_writes_raster_is_refused(nuclei_workspace):
    # The run's gate: "<rule> writes a raster, which the stage does not declare with writesRaster"
    ws = nuclei_workspace
    ws.declare_stage(StageDefinition("density", selects_objects=ObjectQuery(layer="nuclei"),
                                     object_rule=ObjectRule.density(cell_size_px=200)))
    with pytest.raises(StageError, match="does not declare with writesRaster"):
        ws.run_stage("density")

def test_density_in_um_needs_a_pixel_size(nuclei_workspace):
    # blob_slide has no pixel size: the rule's validate refuses; the text names the pixel size.
    ws = nuclei_workspace
    ws.declare_raster("density", "float64")
    ws.declare_stage(StageDefinition("density", selects_objects=ObjectQuery(layer="nuclei"),
                                     object_rule=ObjectRule.density(cell_size_um=2000.0), writes_raster="density"))
    with pytest.raises(StageError, match="pixel size"):
        ws.run_stage("density")
```

(The `StageError` type and the exact library texts: read `slideio_processor/errors.py` and the library's `src/workspace/rules/density.cpp` refusal strings once; adjust the `match` to the real text, keeping the assertion specific.)

- [ ] **Step 2:** run `-k density`; expected: the factory tests fail with `AttributeError`, the stage tests fail likewise.
- [ ] **Step 3: Implement** the factory; README bullet.
- [ ] **Step 4:** run `tests/test_object_stages.py`; all pass. No wheel rebuild is needed (Python only).
- [ ] **Step 5: Commit** `git add slideio_processor/stages.py tests/test_object_stages.py README.md`; `git commit -m "feat: ObjectRule.density; an object stage writes its raster"`.

---

### Task 3: `Workspace.read_raster`

**Files:**
- Modify: `src/workspace.cpp` (a `read_raster` method on the native handle, next to `rasters` ~291), `slideio_processor/workspace.py` (`RasterBlock` dataclass next to `Raster` ~55; `read_raster` method after `declare_raster` ~405), `slideio_processor/__init__.py` (export `RasterBlock`), `README.md` (the "No raster read-back" bullet ~272 becomes the read-back's description; the "Declarations" bullet mentions one writer per raster)
- Test: `tests/test_workspace.py` (or a new `tests/test_read_raster.py`, the builder's choice)

**Interfaces:**
- Produces (native): `handle.read_raster(name: str, x: int, y: int, width: int, height: int) -> (numpy array (planes, rows, cols), x0, y0, w, h, scale)`; the Python wrapper reshapes to 2-D for one plane and builds `RasterBlock(samples, (x0, y0, w, h), scale)`. Default `rect=None` → `(0, 0, width, height)` of the scene, taken on the native side from the scene's width and height only (a comment names the scene-relative ruling).
- Native steps: find the raster (`rasters.find(name, id)`, else `refuse("the workspace has no raster '" + name + "'")`); `isPopulated` else `refuse("the raster '" + name + "' has not been written")`; `s = rasters.writtenScale(id)`; rounding per design §6.4; `bytes = rows * cols * planes * itemsize`; ceiling `self.configuration().memoryCeilingBytes()` → `refuse("reading the raster '<n>' needs <bytes> bytes; the memory ceiling is <ceiling> bytes")` when above; allocate `py::array_t<T>` of the raster's type with shape `(planes, rows, cols)` (dispatch on `planeType` with the package's existing numpy-name mapping); `BlockPlane` per plane pointing into the array (row stride `cols * itemsize`), `BlockView(cols, rows, Rect64{x0, y0, w, h}, 0, planes, count)`; `sourceFor(id)->fillTile(view)` under `py::gil_scoped_release`.
- Consumes: `RasterRegistry::{find, isPopulated, writtenScale, sourceFor, planeType, planeCount}` (`storage/raster_store.hpp`), `BlockView`/`BlockPlane` (`core/block_view.hpp`), `Workspace::configuration()` (`workspace/workspace.hpp:494`), `_geometry.rect` for the Python-side `rect` parsing, `dataTypeOf`/`numpyName` in `src/workspace.cpp`.

- [ ] **Step 1: Write the failing tests** (the density stage as Task 2 declares it, `cell_size_px=200` gives a 3 × 3 grid of ones over the nine blobs; `cell_size_px=400` gives `[[4, 2], [2, 1]]`):

```python
def test_read_raster_returns_the_density_grid(nuclei_workspace): # cell 200: samples == ones((3,3)) float64; rect == (0,0,600,600); scale == 200.0
def test_read_raster_of_partial_cells(nuclei_workspace):          # cell 400: samples == [[4,2],[2,1]]; rect == (0,0,800,800) (rounded outward to whole cells); scale == 400.0
def test_read_raster_rect_rounds_outward(nuclei_workspace):       # cell 200, rect=(150,150,100,100): rect == (0,0,400,400); samples shape (2,2), all ones
def test_read_raster_outside_the_scene_reads_zero(nuclei_workspace):  # cell 200, rect=(400,400,600,600): rect (400,400,600,600); samples shape (3,3): [[1,0,0],[0,0,0],[0,0,0]]
def test_read_raster_is_exact_for_an_operation_raster(seam_slide, tmp_path):  # the Grey operation of tests/test_operation_raster.py writes "grey" float32 at level 0 (see test_raster_matches_numpy ~50-66): read_raster("grey").samples equals the same expected array; scale == 1.0; rect == (0,0,2200,400)
def test_read_raster_refusals(nuclei_workspace):                  # unknown name → InvalidArgumentError "has no raster 'ghost'"; declared-unpopulated → "has not been written"; bad rect → the _geometry.rect message
def test_read_raster_above_the_memory_ceiling_is_refused(blob_slide, tmp_path):  # a workspace with Configuration(memory_ceiling_bytes=16) (open it read-only after the stage ran in a normal one, or create with that configuration): read_raster → InvalidArgumentError matching "needs 72 bytes; the memory ceiling is 16 bytes"
def test_read_raster_on_a_read_only_workspace(nuclei_workspace):  # close, open_read_only, read the grid
```

- [ ] **Step 2:** run `-k read_raster`; expected: `AttributeError` on every test.
- [ ] **Step 3: Implement** native and Python sides; README bullets.
- [ ] **Step 4:** rebuild and reinstall the wheel; run `tests/test_workspace.py tests/test_object_stages.py tests/test_operation_raster.py` (or the new file); all pass.
- [ ] **Step 5: Commit** `git add src/workspace.cpp slideio_processor/workspace.py slideio_processor/__init__.py tests/<test file> README.md`; `git commit -m "feat: Workspace.read_raster returns a raster on its own grid with its rectangle and scale"`.

---

### Task 4: The IHC example's `--density`, the docstring, the design's As built

**Files:**
- Modify: `examples/ihc_scoring.py` (a `density_stage(cell_size_um)` next to `relate_stage` ~155; `--density UM` option ~258-280 with `_positive`; the stage declared and `ExportSpec.raster_tiff("density.tif", "density")` added ~385 and ~461 when given; `ws.declare_raster("density", "float64")` where layers are declared), `examples/ihc_scoring.md` (a §3.8 "Density (`--density`)" and the option in §8 and the output in §4), `slideio_processor/pipeline_file.py` (`from_workspace` docstring: the refusal of two stages writing one raster and the way out: redeclare one stage under its own name with another raster, or none when its rule or pipeline writes none, in a writable workspace), `docs/superpowers/specs/2027-01-01-density-bindings-design.md` (`## As built`: whatever departed, plus "no test slide has a scene with a non-zero origin: the default rectangle's origin is pinned by a code comment and the default-rect assertion only")
- Test: `tests/test_example_ihc_scoring.py` (how the example is driven in tests: read it once; add a case with `--density 2000` on the synthetic slide asserting `density.tif` exists and, opened with slideio, has one sample per cell and a positive total; and that without `--density` no `density.tif` is written)

- [ ] **Step 1: Write the failing tests**; run `-k density`; expected: the `--density` option is unknown.
- [ ] **Step 2: Implement** the example, its markdown, the docstring, the As built.
- [ ] **Step 3:** run `tests/test_example_ihc_scoring.py tests/test_pipeline_file.py`; all pass; then the full suite once.
- [ ] **Step 4: Commit** `git add examples/ihc_scoring.py examples/ihc_scoring.md tests/test_example_ihc_scoring.py slideio_processor/pipeline_file.py docs/superpowers/specs/2027-01-01-density-bindings-design.md`; `git commit -m "feat: ihc_scoring --density writes density.tif; from_workspace's one-writer note; design As built"`.
