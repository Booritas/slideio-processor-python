# Multiresolution Segmentation Example Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `examples/multiresolution_segmentation.py`, a scale sweep of the library's new
`segment.multiresolution` operation that writes one layer and one GeoJSON/CSV pair per scale
and a side-by-side overlay.

**Architecture:** One script in the style of `examples/tissue_detection.py`: argparse, one
workspace, one stage `mrs_<tag>` writing layer `regions_<tag>` per scale, exports through
`Workspace.export`, one `PipelineFile`. No binding change: the operation is added to a
`PipelineSpec` by name. Tests import the script by path, as
`tests/test_example_tissue_detection.py` does, and run against the installed wheel.

**Tech Stack:** Python 3.9+, slideio 2.11.1, slideio_processor (this repo), numpy, Pillow,
pytest.

**Spec:** `docs/superpowers/specs/2026-12-06-multiresolution-example-design.md`

## Global Constraints

- Python `main` already pins `extern/slideio-processor` at 3d574c4
  (`feat/multiresolution-segmentation`, commit 359ed1e, not pushed). Work on branch
  `feat/multiresolution-example` cut from that `main`; do not move the submodule.
- Operation name `segment.multiresolution`; parameter names exactly `scale`,
  `colourWeight`, `compactnessWeight`, `minimumRegionSizePx`. Every other parameter stays at
  the operation's default (the seed scale is derived by the operation).
- Defaults: `--scale 20,50,100`, `--colour-weight 0.9`, `--compactness-weight 0.5`,
  `--minimum-region-px 0`, `--scene 0`, `--level 0`, `--roi` none (whole scene),
  `--workspace` `<out>/workspace`.
- A bad option value exits 2 with a message naming the option (an argparse `type=`
  function raising `argparse.ArgumentTypeError`, as the CLI's `--pixel-size-um`).
- A run the library refuses (any `slideio_processor.ProcessorError` from declaring or
  running a scale's stage) ends the script with `SystemExit("scale <tag>: <library message>")`
  — exit status 1, no continuing to the next scale.
- Stages run in the order the scales were given.
- Tests run from a directory outside the checkout, against the installed wheel (CLAUDE.md).

## Review Focus

- The same scale twice (`20,20` or `20,20.0`): two stages with one name. Expected: exit 2
  naming the duplicate. Test in Task 1.
- Re-running into the same workspace with other scales: earlier layers stay in the
  workspace. Expected: the run succeeds and writes exactly the files of the scales given now.
  Test in Task 1.
- A one-channel (greyscale) image: expected to run (the operation weights bands equally) and
  the overlay to draw on grey. Test in Task 2.
- A malformed `--roi` (`10,20,30`): expected exit 2 naming `--roi`. Test in Task 1.
- An ROI larger than the scene or a level the scene lacks: the library refuses; expected exit
  with `scale <tag>: ...`, not a traceback. Test in Task 1 (the level case).

---

### Task 1: The sweep — stages, runs, exports, printed summary

**Files:**
- Create: `examples/multiresolution_segmentation.py`
- Test: `tests/test_example_multiresolution.py`

**Interfaces:**
- Produces (module-level, used by Task 2 and the tests):
  - `parse_scales(text: str) -> list[float]` — argparse type. Comma list of finite numbers
    above 0, order kept; refuses an empty item, a non-number, 0, a negative, NaN, inf, and two
    scales with the same tag. Message names `--scale` and the bad item.
  - `parse_roi(text: str) -> tuple[int, int, int, int]` — argparse type, `x,y,width,height`
    level-0 pixels, width and height above 0; message names `--roi`.
  - `scale_tag(scale: float) -> str` — `format(scale, "g")` with `.` replaced by `_`
    (`20.0 -> "20"`, `12.5 -> "12_5"`); `parse_scales` refuses a scale whose tag contains
    `e` (exponent form), naming `--scale`.
  - `stage_definition(scale, level, roi, colour_weight, compactness_weight, minimum_region_px)
    -> StageDefinition` — stage `f"mrs_{tag}"`, writes `(f"regions_{tag}",)`, spec
    `PipelineSpec(analysis_level=level, roi=roi).add("segment.multiresolution", scale=...,
    colourWeight=..., compactnessWeight=..., minimumRegionSizePx=...)`;
    `minimumRegionSizePx` passed only when above 0.
  - `main(argv=None) -> None`.
- Consumes: `Workspace.create/open`, `declare_layer`, `declare_stage`, `run_stage`,
  `summary`, `export`, `ExportSpec.geojson/csv`, `PipelineFile.from_workspace(ws).add_export`
  — used exactly as in `examples/tissue_detection.py:291-336` (open when the workspace
  directory exists and is not empty, else create).

Behaviour of `main`, per scale in order: declare layer, declare stage, `run_stage` with
`tissue_detection.print_progress`'s style of progress on stderr, then print
`scale <tag>: <count> regions, mean area <mean:,.0f> px` (just `0 regions` when the layer is
empty; read the count and `area` from `ws.summary(layer=...)` as `tissue_detection.py:314-318`
does). After all scales: one `ws.export` with `regions_<tag>.geojson` and `regions_<tag>.csv`
for every scale, and `<out>/pipeline.json` from `PipelineFile.from_workspace(ws)` with the same
exports added.

**Ruling against the design:** one `pipeline.json` instead of `pipeline_<scale>.json`:
`PipelineFile.from_workspace` takes every stage of the workspace, so a per-scale file would
need stages filtered out of its JSON by hand. Re-running it with the CLI repeats the whole
sweep.

- [ ] **Step 0: Branch, build and install the wheel at the pinned submodule**

```
git switch -c feat/multiresolution-example
$env:SLIDEIO_INSTALL_DIR='D:/Projects/slideio/slideio-processor/build/slideio-install/release'
python build_deps.py
python -m pip wheel . --no-deps -w dist
python -m pip install --no-deps --force-reinstall dist/slideio_processor-0.1.0-*.whl
```
Check: from an empty directory outside the checkout,
`python -c "from slideio_processor import PipelineSpec; PipelineSpec().add('segment.multiresolution', scale=50.0)"`
exits 0. If the operation is unknown at run time the wheel was built from an older library:
stop and report.

- [ ] **Step 1: Write the failing tests** in `tests/test_example_multiresolution.py`

Fixtures: `example` (module loaded by path, as in `test_example_tissue_detection.py:11-16`)
and `blocks(tmp_path)` — a 512×512 RGB PNG, a 4×4 grid of flat blocks in 16 distinct colours
plus Gaussian noise σ = 8 from `numpy.random.default_rng(0)`, clipped to uint8. Helper
`_argv(path, tmp_path, *extra)` → `[str(path), "--out", str(tmp_path / "out"), *extra]`.

```python
def test_sweep_writes_every_scale(example, blocks, tmp_path, capsys):
    example.main(_argv(blocks, tmp_path, "--scale", "10,50,200"))
    out = tmp_path / "out"
    for tag in ("10", "50", "200"):
        assert (out / f"regions_{tag}.geojson").is_file()
        assert (out / f"regions_{tag}.csv").is_file()
    assert (out / "pipeline.json").is_file()
    assert (out / "workspace").is_dir()

def test_larger_scale_gives_fewer_regions(example, blocks, tmp_path, capsys):
    example.main(_argv(blocks, tmp_path, "--scale", "10,50,200"))
    counts = [_feature_count(tmp_path / "out" / f"regions_{t}.geojson") for t in ("10", "50", "200")]
    assert counts[0] >= counts[1] >= counts[2]
    assert counts[2] < counts[0]
    printed = capsys.readouterr().out
    assert f"scale 10: {counts[0]} regions" in printed

@pytest.mark.parametrize("value", ["", "abc", "0", "-5", "nan", "inf", "20,,50", "20,20", "20,20.0", "1e7"])
def test_bad_scale_exits_2(example, blocks, tmp_path, capsys, value):
    with pytest.raises(SystemExit) as exc:
        example.main(_argv(blocks, tmp_path, f"--scale={value}"))
    assert exc.value.code == 2
    assert "--scale" in capsys.readouterr().err

def test_bad_roi_exits_2(example, blocks, tmp_path, capsys):
    with pytest.raises(SystemExit) as exc:
        example.main(_argv(blocks, tmp_path, "--roi", "10,20,30"))
    assert exc.value.code == 2
    assert "--roi" in capsys.readouterr().err

def test_library_refusal_names_the_scale(example, blocks, tmp_path):
    with pytest.raises(SystemExit) as exc:
        example.main(_argv(blocks, tmp_path, "--scale", "50", "--level", "5"))
    assert str(exc.value.code).startswith("scale 50: ")

def test_rerun_with_other_scales(example, blocks, tmp_path, capsys):
    example.main(_argv(blocks, tmp_path, "--scale", "10,50"))
    for f in (tmp_path / "out").glob("regions_*"):
        f.unlink()
    example.main(_argv(blocks, tmp_path, "--scale", "200"))
    names = sorted(f.name for f in (tmp_path / "out").glob("regions_*"))
    assert names == ["regions_200.csv", "regions_200.geojson"]

def test_scale_tag(example):
    assert example.scale_tag(20.0) == "20"
    assert example.scale_tag(12.5) == "12_5"
```
(`_feature_count` reads `len(json.load(f)["features"])`.) If `--level 5` turns out to be refused
by Python before the library sees it, keep the assertion on the `scale 50: ` prefix by
wrapping that refusal the same way.

- [ ] **Step 2: Run them to see them fail**

Run (outside the checkout): `python -m pytest <repo>/tests/test_example_multiresolution.py -v`
Expected: errors loading the missing script.

- [ ] **Step 3: Write `examples/multiresolution_segmentation.py`**

Module docstring in `tissue_detection.py`'s shape: what the script does, the files it
writes, a sentence that "multiresolution" is the literature's name (Baatz & Schäpe region
merging at one analysis level, not pyramid levels), what `scale` does, an example command
line, and the note that slide paths end up in logs and exports. Copy `_DRIVERS`/`driver_for`
and `--driver` from `tissue_detection.py` rather than importing it (each example stands
alone). Implement the Interfaces above.

- [ ] **Step 4: Run the tests to see them pass**

Same command. Expected: all pass. Also run the whole suite once; expected unchanged
otherwise.

- [ ] **Step 5: Try it on a PanNuke tile**

`python examples/multiresolution_segmentation.py D:/Projects/slideio/images/images/analysis/nucleus-segmenation/PanNuke/1-1033.png --out <scratch>/mrs`
Expected: three `scale ...: N regions` lines with N falling; note the counts in the report.

- [ ] **Step 6: Commit**

```
git add examples/multiresolution_segmentation.py tests/test_example_multiresolution.py
git commit -m "examples: multiresolution_segmentation sweeps segment.multiresolution over scales"
```

### Task 2: Overlay and manual

**Files:**
- Modify: `examples/multiresolution_segmentation.py`
- Create: `examples/multiresolution_segmentation.md`
- Test: `tests/test_example_multiresolution.py`

**Interfaces:**
- Consumes: Task 1's `scale_tag`, `main`, the `regions_<tag>.geojson` exports.
- Produces: `save_scales_overlay(scene, roi, scales, out_dir, panel_width=512) -> str`
  returning the path of `<out>/scales.png`.

The image: the ROI (the whole scene when none) read with
`scene.read_block(rect=roi, size=(w, 0))`, `w = min(panel_width, roi width)`, converted to RGB
(a one-channel block as grey; more than three channels: the first three). One panel per scale,
left to right in the order given, a 24 px caption band above each with
`scale <tag>: <count> regions` drawn with Pillow's default font; region outer rings drawn in
one colour, holes skipped. GeoJSON coordinates are level-0 pixels: panel point =
`((x - roi_x) * k, (y - roi_y) * k)`, `k = w / roi_width`. Polygon and MultiPolygon both.
`main` calls it after the exports, always (Pillow is already a test dependency), and prints
`wrote <path>`.

- [ ] **Step 1: Write the failing tests**

```python
def test_overlay_has_one_panel_per_scale(example, blocks, tmp_path, capsys):
    from PIL import Image
    example.main(_argv(blocks, tmp_path, "--scale", "10,50,200"))
    image = Image.open(tmp_path / "out" / "scales.png")
    assert image.size == (3 * 512, 512 + 24)

def test_overlay_follows_the_roi(example, blocks, tmp_path, capsys):
    from PIL import Image
    example.main(_argv(blocks, tmp_path, "--scale", "50", "--roi", "0,0,256,128"))
    assert Image.open(tmp_path / "out" / "scales.png").size == (256, 128 + 24)

def test_greyscale_image_runs(example, tmp_path, capsys):
    # the blocks fixture converted to "L"
    ...
    example.main(_argv(grey_path, tmp_path, "--scale", "50"))
    assert (tmp_path / "out" / "scales.png").is_file()
```

- [ ] **Step 2: Run them to see them fail**

Expected: `scales.png` missing.

- [ ] **Step 3: Implement `save_scales_overlay` and call it from `main`**

- [ ] **Step 4: Run the tests to see them pass**, then the whole suite.

- [ ] **Step 5: Look at the PanNuke overlay**

Re-run Task 1 Step 5's command and open `<scratch>/mrs/scales.png`: outlines must sit on
the tile's structures, coarser to the right.

- [ ] **Step 6: Write `examples/multiresolution_segmentation.md`**

In `nucleus_segmentation.md`'s manner, short: what the operation is (one paragraph, citing
Baatz & Schäpe 2000), the options with defaults, the outputs, how to read the overlay and
pick a scale, that the seed scale is derived from the memory ceiling and is not reported to
Python yet, that a level too large for the memory ceiling is refused before the run, and
importing a `regions_<tag>.geojson` into slideio-view (File > Import Annotations...).

- [ ] **Step 7: Commit**

```
git add examples/multiresolution_segmentation.py examples/multiresolution_segmentation.md tests/test_example_multiresolution.py
git commit -m "examples: multiresolution_segmentation draws the scales side by side; manual"
```
