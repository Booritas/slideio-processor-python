# Texture Bindings Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The library's `measure.texture` reachable, proven and documented from the Python bindings.

**Architecture:** No Python code change: a stage names the catalog operation in its `PipelineSpec`, binds the measured layer as an `OBJECT_ANCHOR` raster and annotates it. The submodule pin moves to the library commit that has the operation; two tests prove the catalog entry and a run; the README says how.

**Tech Stack:** Python 3.12 (conda env `processor`), pytest, the native module built by `./build.sh`.

**Spec:** `docs/superpowers/specs/2027-01-02-texture-bindings-design.md`

## Global Constraints

- Library pin: `extern/slideio-processor` at e7eb7b7; `python scripts/check_pins.py` exits 0.
- The catalog entry of `measure.texture` has exactly the nine properties `objects`, `features`, `levels`, `rangeMin`, `rangeMax`, `distancesPx`, `windowPx`, `maximumObjectSizePx`, `prefix`; defaults `"Haralick,LocalBinaryPatterns,Entropy,LocalStdDev"`, 8, `"1"`, 5, 256, `""`; `rangeMin` and `rangeMax` without a default.
- Measurement names `texture.<p>.haralick.<d>.<stat>`, `texture.<p>.lbp.<0..9>`, `texture.<p>.entropy`, `texture.<p>.localStdDev`, after `<prefix>.` when a prefix is set.
- Wheel: `./build.sh --python C:/Users/Stanislav/anaconda3/envs/processor/python.exe --skip-deps`, then `<py> -m pip install --no-deps --force-reinstall --no-cache-dir dist/<wheel>`; tests from `D:/Projects/slideio/sp-pytest-run` with `<py> -m pytest D:/Projects/slideio/slideio-processor-python/tests -q -p no:cacheprovider` (834 passed, 1 skipped before this plan). One build or test run at a time.
- Commit by explicit paths; never stage the user's untracked `scripts/*_ex*.sh` and `scripts/tissue_svs_small.sh`.

## Review Focus

- A stage that annotates a layer and writes none: `StageDefinition` must accept `annotates_layers` with a pipeline and no `writes_layers` (Task 2's test declares exactly that).
- The summary of a measurement no object carries (`correlation` on uniform discs): `measured` 0 and no mean, not an error (Task 2).
- The submodule checkout stale against the pin: `git submodule update` before the build (Task 1).

---

### Task 1: Pin and catalog test

**Files:**
- Modify: `extern/slideio-processor` (gitlink → e7eb7b7), `tests/test_catalog.py`

**Interfaces:**
- Produces: a wheel built from e7eb7b7 installed in the `processor` env (Task 2 runs against it).

- [ ] **Step 1: Write the failing test in `tests/test_catalog.py`** (after `test_describe_the_overlap_rule`)

```python
def test_describe_the_texture_operation():
    entry = describe("measure.texture")
    assert entry["kind"] == describe("measure.intensity")["kind"]
    properties = entry["parameters"]["properties"]
    assert list(properties) == ["objects", "features", "levels", "rangeMin", "rangeMax", "distancesPx",
                                "windowPx", "maximumObjectSizePx", "prefix"]
    assert properties["features"]["default"] == "Haralick,LocalBinaryPatterns,Entropy,LocalStdDev"
    assert properties["levels"]["default"] == 8
    assert properties["distancesPx"]["default"] == "1"
    assert properties["windowPx"]["default"] == 5
    assert properties["maximumObjectSizePx"]["default"] == 256
    assert properties["prefix"]["default"] == ""
    assert "default" not in properties["rangeMin"] and "default" not in properties["rangeMax"]
    assert "measure.texture" in registered_operations()
```
(If the catalog's JSON Schema lists properties in another order, compare as a set and say so in the report.)

- [ ] **Step 2: Run it to see it fail** against the installed wheel (built from 6b31f22, which has no `measure.texture`): from `D:/Projects/slideio/sp-pytest-run`, `<py> -m pytest D:/Projects/slideio/slideio-processor-python/tests/test_catalog.py -q -p no:cacheprovider`. Expected: the new test fails on `describe("measure.texture")`.

- [ ] **Step 3: Move the pin, build and install the wheel, run again**

```bash
git submodule update --init extern/slideio-processor
cd extern/slideio-processor && git fetch origin main && git checkout e7eb7b7 && cd ../..
python scripts/check_pins.py
./build.sh --python C:/Users/Stanislav/anaconda3/envs/processor/python.exe --skip-deps
C:/Users/Stanislav/anaconda3/envs/processor/python.exe -m pip install --no-deps --force-reinstall --no-cache-dir dist/<wheel>
```
Expected: check_pins exits 0; the wheel installs; the catalog tests all pass.

- [ ] **Step 4: Commit**

```bash
git add extern/slideio-processor tests/test_catalog.py
git commit -m "feat: pin the library at e7eb7b7 (measure.texture); the catalog describes it"
```

---

### Task 2: A texture stage from Python, and the README

**Files:**
- Create: `tests/test_measure_stage.py`
- Modify: `README.md` (beside the integrated-intensity bullet, ~line 578)

**Interfaces:**
- Consumes: the `nuclei_workspace` fixture (`tests/conftest.py`), `PipelineSpec`, `StageDefinition`, `LayerRasterContent.OBJECT_ANCHOR`, `Workspace.summarise(layer=, measurement=, statistics=, asserted_by=)`.

- [ ] **Step 1: Write the failing test**

```python
"""A measuring stage over an existing layer: measure.texture through the catalog."""
import pytest
from slideio_processor import LayerRasterContent, PipelineSpec, StageDefinition


def _texture_stage():
    spec = (PipelineSpec()
            .add("pixel.colour_convert", **{"from": "Rgb", "to": "Grey"})
            .add("measure.texture", objects="objects", maximumObjectSizePx=100, prefix="tex"))
    return StageDefinition("texture", spec, annotates_layers=("nuclei",),
                           reads_layers_as_raster={"objects": ("nuclei", LayerRasterContent.OBJECT_ANCHOR)})


def _figure(ws, name):
    return ws.summarise(layer="nuclei", measurement=f"tex.texture.0.{name}", statistics=("mean",),
                        asserted_by="texture")["groups"][0]


def test_texture_stage_measures_uniform_discs(nuclei_workspace):
    ws = nuclei_workspace
    ws.declare_stage(_texture_stage())
    ws.run_stage("texture")
    # Nine uniform discs: entropy 0, local std 0, every LBP pixel the all-ones pattern, no contrast.
    for name, value in [("entropy", 0.0), ("localStdDev", 0.0), ("lbp.8", 1.0), ("lbp.0", 0.0),
                        ("haralick.1.contrast", 0.0), ("haralick.1.angularSecondMoment", 1.0)]:
        figure = _figure(ws, name)
        assert figure["measured"] == 9, name
        assert figure["mean"] == pytest.approx(value, abs=1e-12), name
    undefined = _figure(ws, "haralick.1.correlation")
    assert undefined["measured"] == 0 and "mean" not in undefined
```
Check the `summarise` result's keys against an existing test (`tests/test_object_stages.py::_figure`) and adapt the key names (`measured`, `mean`) if they differ.

- [ ] **Step 2: Run it to see it fail** — `<py> -m pytest tests/test_measure_stage.py -q -p no:cacheprovider` from `D:/Projects/slideio/sp-pytest-run`: FAIL only if the stage declaration or the summary keys differ from the assumption; otherwise it passes at once against the Task 1 wheel (record which).

- [ ] **Step 3: Fix the test's assumptions until it passes**, without changing library or bindings code. If `StageDefinition` refuses a pipeline stage with `annotates_layers` and no `writes_layers`, stop and report NEEDS_CONTEXT with the message.

- [ ] **Step 4: README** — add a bullet beside the integrated-intensity one:

> - **Texture.** `measure.texture` measures texture under the objects of another layer, bound as an `OBJECT_ANCHOR` raster under the chain binding its `objects` parameter names, the stage annotating that layer: `texture.<p>.haralick.<d>.<stat>` (thirteen Haralick statistics per offset distance in `distancesPx`, the four directions averaged), `texture.<p>.lbp.<0..9>` (the rotation-invariant uniform pattern histogram), `texture.<p>.entropy` and `texture.<p>.localStdDev` (window `windowPx`), each after the `prefix`. Grey levels (`levels`, default 8) are quantised per object over its own range unless `rangeMin` and `rangeMax` are given. `features` selects the families. The library's `docs/algorithms/texture.md` has the formulas.

- [ ] **Step 5: Full suite** — from `D:/Projects/slideio/sp-pytest-run`: `<py> -m pytest D:/Projects/slideio/slideio-processor-python/tests -q -p no:cacheprovider`. Expected: 836 passed, 1 skipped (834 + the two new tests).

- [ ] **Step 6: Commit**

```bash
git add tests/test_measure_stage.py README.md
git commit -m "test: a measure.texture stage from Python over the nuclei fixture; README"
```
