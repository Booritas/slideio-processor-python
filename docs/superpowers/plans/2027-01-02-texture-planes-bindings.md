# Bindings for `pixel.texture` Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Pin the library at 5f3455c, prove `pixel.texture` from Python with a catalog test and a stored-raster stage test, and document it in the README.

**Architecture:** No Python or C++ change in the bindings: a stage names the catalog operation in its `PipelineSpec` and stores its planes through `writes_raster` into a six-plane float32 raster; the tests read the raster back with `read_raster`.

**Tech Stack:** pybind11 bindings, pytest, NumPy; the library submodule at `extern/slideio-processor`.

**Spec:** `docs/superpowers/specs/2027-01-02-texture-planes-bindings-design.md`

## Global Constraints

- Interpreter `C:/Users/Stanislav/anaconda3/envs/processor/python.exe` (call it `PY`). Wheel: `./build.sh --python "$PY" --skip-deps` from the repository root in Git Bash (minutes), then `"$PY" -m pip install --force-reinstall --no-deps dist/*.whl`. Tests run from `D:/Projects/slideio/sp-pytest-run`: `"$PY" -m pytest D:/Projects/slideio/slideio-processor-python/tests -q -p no:cacheprovider` (full suite 839 passed, 1 skipped after this plan); a single file by path. One build or test process at a time.
- Commit by explicit paths on the branch `feat/texture-planes-bindings` (from main 9a7d2f1). Never stage the untracked `scripts/mrs_ex1.sh`, `scripts/mrs_ex2.sh`, `scripts/nucs_ex1.sh`..`scripts/nucs_ex4.sh`, `scripts/tissue_ex1.sh`..`scripts/tissue_ex3.sh`, `scripts/tissue_svs_small.sh`. Never `git add -A`.
- The library's facts (from `extern/slideio-processor/docs/algorithms/texture-planes.md` after the pin bump): default `features` `"haralick.contrast,haralick.inverseDifferenceMoment,haralick.angularSecondMoment,haralick.entropy,entropy,localStdDev"`; planes come in canonical order, so the default six are angular second moment, contrast, inverse difference moment, Haralick entropy, entropy, local standard deviation, and a flat window reads (1, 0, 1, 0, 0, 0); `levels` 8, `distancesPx` "1", `windowPx` 15; float input without `rangeMin`/`rangeMax` is refused at the first tile with the message `pixel.texture: Float32 input needs the parameters 'rangeMin' and 'rangeMax'`; the words `haralick`/`lbp` select all thirteen statistics and all ten bins, so `haralick,lbp` is 13·D + 10 planes; the full set of 13·D + 12 needs `haralick,lbp,entropy,localStdDev`.
- The nuclei fixture slide (`tests/conftest.py`): 600×600 RGB, white background, nine dark discs of radius 40 centred at (100 + 200i, 100 + 200j).

## Review Focus

- A raster declared with the wrong plane count (say 1) for a six-plane stage: the library refuses at the run; the README says to match the count (no test; the library's stage tests cover it).
- A float input without a range: refused at the run, not at declaration (Task 2 tests it).
- `read_raster` of a six-plane raster returns `(6, rows, cols)`, not `(rows, cols)` (Task 2 asserts the shape).
- The stage test must read a background pixel at least windowPx/2 + 1 = 8 pixels from every disc, and the edge pixel's window must hold both dark and white samples (Task 2's pixels: (200, 200) is about 101 px from the nearest disc edge; (140, 100) is the last dark column of the first disc's row).
- The README order of the default planes matches the library's canonical order, not the order of the `features` words (Task 3).

---

### Task 1: Pin bump and the catalog test

**Files:**
- Modify: `extern/slideio-processor` (submodule pointer → 5f3455c)
- Modify: `tests/test_catalog.py` (after `test_describe_the_texture_operation`, line 121)
- Commit: `docs/superpowers/specs/2027-01-02-texture-planes-bindings-design.md`, `docs/superpowers/plans/2027-01-02-texture-planes-bindings.md` (already on disk, untracked)

**Interfaces:**
- Consumes: `describe(name)` and `registered_operations()` as the neighbouring tests use them.
- Produces: the library at 5f3455c for Task 2's stage test.

- [ ] **Step 1: Bump the pin**

```bash
git -C extern/slideio-processor fetch -q origin main && git -C extern/slideio-processor checkout -q 5f3455c
git -C extern/slideio-processor log --oneline -1   # expect 5f3455c fix: pixel.texture: localStdDev ...
"$PY" scripts/check_pins.py                        # expect success (exit 0)
```

- [ ] **Step 2: Write the failing catalog test** after `test_describe_the_texture_operation`

```python
def test_describe_the_texture_planes_operation():
    entry = describe("pixel.texture")
    assert entry["kind"] == describe("pixel.gaussian_blur")["kind"]
    properties = entry["parameters"]["properties"]
    assert list(properties) == ["features", "levels", "rangeMin", "rangeMax", "distancesPx", "windowPx"]
    assert properties["features"]["default"] == ("haralick.contrast,haralick.inverseDifferenceMoment,"
                                                 "haralick.angularSecondMoment,haralick.entropy,entropy,localStdDev")
    assert properties["levels"]["default"] == 8
    assert properties["distancesPx"]["default"] == "1"
    assert properties["windowPx"]["default"] == 15
    assert "default" not in properties["rangeMin"] and "default" not in properties["rangeMax"]
    assert "pixel.texture" in registered_operations()
```

- [ ] **Step 3: Run it against the installed (old) wheel to see it fail**

Run (from `D:/Projects/slideio/sp-pytest-run`): `"$PY" -m pytest D:/Projects/slideio/slideio-processor-python/tests/test_catalog.py -q -p no:cacheprovider -k texture_planes`
Expected: FAIL (the old wheel has no `pixel.texture`).

- [ ] **Step 4: Build and install the wheel at the new pin**

Run: `./build.sh --python "$PY" --skip-deps` then `"$PY" -m pip install --force-reinstall --no-deps dist/*.whl`
Expected: the wheel installs.

- [ ] **Step 5: Run the catalog file**

Run: `"$PY" -m pytest D:/Projects/slideio/slideio-processor-python/tests/test_catalog.py -q -p no:cacheprovider`
Expected: all pass. If the property order or a default differs from Step 2, the library is the authority: correct the test and note it in the report.

- [ ] **Step 6: Commit**

```bash
git add extern/slideio-processor tests/test_catalog.py docs/superpowers/specs/2027-01-02-texture-planes-bindings-design.md docs/superpowers/plans/2027-01-02-texture-planes-bindings.md
git commit -m "feat: pin slideio-processor 5f3455c (pixel.texture); catalog test; the bindings design and plan"
```

### Task 2: The stored-planes stage test

**Files:**
- Modify: `tests/test_measure_stage.py` (append; update the module docstring to name both operations)

**Interfaces:**
- Consumes: `nuclei_workspace`, `PipelineSpec`, `StageDefinition`, `ws.declare_raster(name, dtype, planes=)`, `ws.read_raster(name)` → `RasterBlock` with `samples` `(planes, rows, cols)`, `UnsupportedDataTypeError` and `StageError` from `slideio_processor`.

- [ ] **Step 1: Write the failing tests** (append to `tests/test_measure_stage.py`; add `import numpy` and the two errors to the imports)

```python
def _planes_stage(with_range=True):
    texture = {"rangeMin": 0.0, "rangeMax": 255.0} if with_range else {}
    spec = (PipelineSpec()
            .add("pixel.colour_convert", **{"from": "Rgb", "to": "Grey"})
            .add("pixel.texture", **texture))
    return StageDefinition("planes", spec, writes_raster="texture")


def test_texture_planes_are_stored_and_read_back(nuclei_workspace):
    ws = nuclei_workspace
    ws.declare_raster("texture", "float32", planes=6)
    ws.declare_stage(_planes_stage())
    ws.run_stage("planes")
    block = ws.read_raster("texture")
    assert block.samples.shape == (6, 600, 600) and block.samples.dtype == numpy.float32
    # The default six planes in canonical order: angular second moment, contrast, inverse difference
    # moment, Haralick entropy, entropy, local standard deviation. (200, 200) is about 101 px from the
    # nearest disc edge, so its 15-px window is flat white.
    assert block.samples[:, 200, 200].tolist() == [1.0, 0.0, 1.0, 0.0, 0.0, 0.0]
    # (140, 100): the last dark column of the first disc's centre row; the window holds both tones.
    edge = block.samples[:, 100, 140]
    assert edge[1] > 0 and edge[5] > 0


def test_texture_planes_need_a_range_on_grey_input(nuclei_workspace):
    ws = nuclei_workspace
    ws.declare_raster("texture", "float32", planes=6)
    ws.declare_stage(_planes_stage(with_range=False))
    with pytest.raises((UnsupportedDataTypeError, StageError), match="Float32.*rangeMin.*rangeMax"):
        ws.run_stage("planes")
```

- [ ] **Step 2: Run the file**

Run: `"$PY" -m pytest D:/Projects/slideio/slideio-processor-python/tests/test_measure_stage.py -q -p no:cacheprovider`
Expected: the two new tests pass on the new wheel together with the existing one (3 passed). If the refusal surfaces as another exported error type, use that type and record it in the report; if `read_raster` indexes `[plane, row, col]` differently from the comment, the library's `RasterBlock` doc (README "Reading a raster") is the authority.

- [ ] **Step 3: Commit**

```bash
git add tests/test_measure_stage.py
git commit -m "test: pixel.texture planes stored by a stage and read back; the grey input needs a range"
```

### Task 3: README

**Files:**
- Modify: `README.md` (a bullet after the "Texture" bullet that ends at line 598)

- [ ] **Step 1: Write the bullet**, in the neighbours' register, saying: `pixel.texture` turns one grey plane into texture planes at every pixel of the analysis level and writes them into the stage's `writes_raster`; declare that raster `float32` with as many planes as `features` selects (`haralick` and `lbp` select whole families) (the default six: angular second moment, contrast, inverse difference moment, Haralick entropy, entropy and local standard deviation, in that order, which is the library's canonical order rather than the order of the words); `haralick` and `lbp` select whole families, 13 statistics per distance in `distancesPx` and 10 LBP bins; the window is `windowPx` (default 15, odd) and clips at the level edge; grey levels (`levels`, default 8) are quantised over `rangeMin`..`rangeMax`, which integer inputs default to their type range and float input must give, so a stage after `pixel.colour_convert` (which writes float32) sets `rangeMin=0, rangeMax=255`; the library's `docs/algorithms/texture-planes.md` has the formulas, plane order and limits.

- [ ] **Step 2: Run the full suite**

Run: `"$PY" -m pytest D:/Projects/slideio/slideio-processor-python/tests -q -p no:cacheprovider`
Expected: 839 passed, 1 skipped (836 + 3 new).

- [ ] **Step 3: Commit**

```bash
git add README.md
git commit -m "docs: README: pixel.texture planes, the raster's plane count and the range after a grey conversion"
```
