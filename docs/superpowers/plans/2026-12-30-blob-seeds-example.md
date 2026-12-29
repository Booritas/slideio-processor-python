# Blob seeding in the nucleus example Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `examples/nucleus_segmentation.py` gains `--seeds {distance,blob}` and `--seed-floor`; in blob mode the nuclei are seeded by `pixel.blob_response` maxima and cut at the intensity valleys, through three stages of existing operations; distance mode is byte-identical to today.

**Architecture:** The chain head (deconvolution or channel, blur) is factored out and shared by three stage builders: `mask_stage` (today's head through large-area removal, ending in `segment.connected_components`), `seeds_stage` (head, `pixel.blob_response`, `segment.local_maxima`) and the blob variant of `nuclei_stage` (head, `pixel.math` Multiply by the `mask` Membership raster, `segment.watershed` from the `seeds` ObjectAnchor raster, `unreachedForeground="Drop"`). The submodule pins library main 059d476, which holds both operations.

**Tech Stack:** Python 3.12 (conda env `processor`), pybind11 wheel built by `./build.sh`, pytest, Pillow and numpy for the synthetic slides.

**Spec:** `docs/superpowers/specs/2026-12-30-blob-seeds-example-design.md`; library `docs/superpowers/specs/2026-12-29-blob-seeding-design.md` §4.3 and §5 at 059d476.

## Global Constraints

- Branch `feat/blob-seeds-example` from bindings main 3b1fc6d. Python: `C:/Users/Stanislav/anaconda3/envs/processor/python.exe`. Build after the pin: `export SLIDEIO_INSTALL_DIR=D:/Projects/slideio/slideio-processor/build/slideio-install/release; ./build.sh --python C:/Users/Stanislav/anaconda3/envs/processor/python.exe --skip-deps`, then `C:/Users/Stanislav/anaconda3/envs/processor/python.exe -m pip install --no-deps --force-reinstall --no-cache-dir dist/slideio_processor-0.1.0-cp312-cp312-win_amd64.whl`. Tests run from `D:/Projects/slideio/sp-pytest-run`: `C:/Users/Stanislav/anaconda3/envs/processor/python.exe -m pytest D:/Projects/slideio/slideio-processor-python/tests -q -p no:cacheprovider` (add `-k nucleus` for the example's file). One build or test run at a time.
- Distance mode: the stage definitions `main` builds, the printed lines and the exports are unchanged from today (tests compare the operations lists).
- Layer names: `MASK = "nuclei_mask"`, `SEEDS = "nuclei_seeds"`; binding names in the nuclei stage: `"mask"` (`LayerRasterContent.MEMBERSHIP`) and `"seeds"` (`LayerRasterContent.OBJECT_ANCHOR`). Operation keys exactly: `pixel.blob_response`: `sigmaMinPx`, `sigmaMaxPx`, `scales`, `polarity="Bright"`; `segment.local_maxima`: `minimumDistancePx`, `minimumValue`; `pixel.math`: `operation="Multiply"`, `operand="Auxiliary"`, `auxiliaryName="mask"`, `outputType="Float32"`; `segment.watershed`: `markers="AuxiliaryRaster"`, `auxiliaryName="seeds"`, `unreachedForeground="Drop"`, plus today's `minimumMarkerDistancePx`, `maximumMarkerSpacingPx`, `minimumAreaPx`, `measurements`.
- Sizes (design table, **sigma_max amended 2026-12-30 by the user after the sizing spikes**): `sigma_min = 0.42 * r`, `sigma_max = 0.7 * r` (was `0.35 * L`) with `r = max(2.0, d / px / 2)` (today's `radius`) and `L = max(2 r, D / px)` (today's `largest`); `scales = 1 if round(sigma_min, 1) == round(sigma_max, 1) else 3`; `minimum_distance = marker_distance`; `minimum_value = args.seed_floor`. Halos: seeds `ceil(3 * BLUR_SIGMA) + ceil(3 * sigma_max) + marker_distance`; mask: today's chain halo without the distance and watershed terms; nuclei (blob): `ceil(3 * BLUR_SIGMA) + 2 * spacing + 1`.
- Refusals are the parser's, as the `--refine` options: `--seed-floor` without `--seeds blob` → `--seed-floor needs --seeds blob`; a negative value → `--seed-floor must not be negative`.
- Commit by explicit paths; never stage `scripts/*_ex*.sh`; never push, merge or switch away from the branch. All code is human-reviewed before merge (the user), so say so in reports; do not claim merge readiness.

## Review Focus

1. Distance mode byte-identical: `test_distance_mode_definitions_unchanged` compares the two definitions' `pipeline.operations()` lists and `reads_layers_as_raster` with a snapshot built by today's code path (Task 1).
2. A workspace reused across modes: a blob-mode run after a distance-mode run in the same workspace, and the reverse, gives the right count each time and a pipeline file with only that run's stages (Task 2, `test_seeds_mode_switch_in_one_workspace`).
3. Fluorescence with `--seeds blob`: the head is the nuclear channel with the blur, polarity Bright, and the definitions build (Task 1, `test_blob_definitions_fluorescence`); no end-to-end fluorescence run exists in the suite, so the unit test is the guard.
4. The tile size follows the widest of the three halos; the printed `tile:` line names all three (Task 1, `test_tile_follows_the_widest_halo`).
5. `--seed-floor` suppressing every seed: the nuclei stage writes 0 objects, the dropped-pixel count is printed and equals the mask area, and the exports still succeed with 0 nuclei (Task 2, `test_seed_floor_suppresses_all_seeds`).

---

### Task 1: Pin 059d476; the option, the sizes, the three stage builders, unit tests

**Files:**
- Modify: `extern/slideio-processor` (gitlink → 059d476), `examples/nucleus_segmentation.py` (constants ~164-172; `nuclei_parameters` ~263; `nuclei_stage` ~497; `chain_halo_px` ~428; `build_parser` ~659; `run_if_needed` ~745; `main` ~800-890; `without_raw_stage` ~561), `tests/test_example_nucleus_segmentation.py`.

**Interfaces:**
- Produces, in the example module: `MASK = "nuclei_mask"`, `SEEDS = "nuclei_seeds"`; `seed_parameters(pixel_um, args, mode) -> dict` with keys `sigma_min`, `sigma_max`, `scales`, `minimum_distance`, `minimum_value`, `halo` (the seeds chain's halo, the formula above); `chain_head(roi, mode, channel) -> PipelineSpec` (the `PipelineSpec(...)` with `pixel.stain_deconvolution` + `pixel.gaussian_blur` in brightfield, `pixel.gaussian_blur` on `channels=[channel]` in fluorescence, exactly today's); `mask_stage(roi, pixel_um, args, mode, channel, threshold) -> StageDefinition` (writes `MASK`, restrict `TISSUE`); `seeds_stage(roi, pixel_um, args, mode, channel) -> StageDefinition` (writes `SEEDS`, restrict `TISSUE`); `nuclei_stage(..., seeds="distance")` keeps its signature plus the keyword `seeds`; with `"blob"` it builds head → `pixel.math` → `segment.watershed` and `reads_layers_as_raster={"mask": (MASK, MEMBERSHIP), "seeds": (SEEDS, OBJECT_ANCHOR)}`. `chain_halo_px(pixel_um, args, mode, threshold)` unchanged for distance; new `mask_halo_px(pixel_um, args, mode, threshold)` and `blob_nuclei_halo_px(pixel_um, args, mode)`; `stage_halos(pixel_um, args, mode, threshold) -> dict` name → halo for the stages of the chosen mode. `run_if_needed` appends `, {dropped} pixels dropped` when `result.dropped_pixels`. `without_stages(pipeline, keep: set[str])` replaces `without_raw_stage` (keeps the stages and layers named; `RAW` dropped unless `--refine`, `MASK`/`SEEDS` dropped unless blob).

- [ ] **Step 1: Pin.** `cd extern/slideio-processor && git fetch origin && git checkout 059d476 && cd ../..`; `git add extern/slideio-processor`; confirm `git diff --cached --submodule` shows `a118b18..059d476`. Build and install the wheel (Global Constraints). `python -c "import slideio_processor as sp; print(sp.describe('pixel.blob_response').name, sp.describe('segment.local_maxima').name)"` prints both names (adjust to the catalog API if `describe` differs; `catalog()` lists them).
- [ ] **Step 2: Write the failing unit tests** in `tests/test_example_nucleus_segmentation.py` (use the `example` and `parse` fixtures; `parse` gives `args` for an argv):

```python
def test_seeds_defaults(parse):
    args = parse(["slide.png", "--workspace", "ws", "--out", "out"])
    assert args.seeds == "distance" and args.seed_floor is None

def test_seed_floor_needs_blob(example, blob_slide, tmp_path, capsys):
    with pytest.raises(SystemExit):
        example.main([str(blob_slide), "--workspace", str(tmp_path / "ws"), "--out", str(tmp_path / "out"),
                      "--seed-floor", "0.1"])
    assert "--seed-floor needs --seeds blob" in capsys.readouterr().err

def test_seed_floor_not_negative(parse, capsys):
    with pytest.raises(SystemExit):
        parse(["slide.png", "--workspace", "ws", "--out", "out", "--seeds", "blob", "--seed-floor", "-1"])
    assert "--seed-floor must not be negative" in capsys.readouterr().err

def test_seed_parameters_at_quarter_micron(example, parse):
    # d = 3 um, D = 15 um at 0.25 um: r = 6, L = 60 level pixels
    args = parse(["s.png", "--workspace", "ws", "--out", "out", "--seeds", "blob", "--seed-floor", "0.2"])
    s = example.seed_parameters(0.25, args, "brightfield")
    assert s["sigma_min"] == pytest.approx(2.52) and s["sigma_max"] == pytest.approx(21.0)
    assert s["scales"] == 3 and s["minimum_distance"] == 3 and s["minimum_value"] == 0.2
    assert s["halo"] == 3 + 63 + 3

def test_seed_parameters_one_scale_when_sigmas_meet(example, parse):
    # d = D = 4 um at 1 um: r = 2, L = 4: sigma_min 0.84, sigma_max 1.4 -> still 3; make them meet:
    args = parse(["s.png", "--workspace", "ws", "--out", "out", "--seeds", "blob",
                  "--nucleus-diameter-um", "4", "--max-nucleus-size-um", "4.8"])
    s = example.seed_parameters(1.0, args, "brightfield")
    assert s["scales"] == 1          # 0.42 * 2 = 0.84, 0.35 * 4.8 = 1.68 -> adjust D so round(.,1) equal; pin the values you find

def test_blob_definitions_brightfield(example, parse):
    args = parse(["s.png", "--workspace", "ws", "--out", "out", "--seeds", "blob"])
    threshold = ("pixel.threshold_fixed", {"value": 0.3, "direction": "Above"})
    mask = example.mask_stage(None, 0.25, args, "brightfield", None, threshold)
    seeds = example.seeds_stage(None, 0.25, args, "brightfield", None)
    nuclei = example.nuclei_stage(None, 0.25, args, "brightfield", None, threshold, seeds="blob")
    assert [n for n, _ in mask.pipeline.operations()] == [
        "pixel.stain_deconvolution", "pixel.gaussian_blur", "pixel.threshold_fixed", "pixel.fill_holes",
        "pixel.morph_open", "pixel.remove_large_objects", "segment.connected_components"]
    assert [n for n, _ in seeds.pipeline.operations()] == [
        "pixel.stain_deconvolution", "pixel.gaussian_blur", "pixel.blob_response", "segment.local_maxima"]
    blob = dict(seeds.pipeline.operations())["pixel.blob_response"]
    assert blob == {"sigmaMinPx": pytest.approx(2.52), "sigmaMaxPx": pytest.approx(21.0), "scales": 3, "polarity": "Bright"}
    ops = dict(nuclei.pipeline.operations())
    assert [n for n, _ in nuclei.pipeline.operations()] == [
        "pixel.stain_deconvolution", "pixel.gaussian_blur", "pixel.math", "segment.watershed"]
    assert ops["pixel.math"] == {"operation": "Multiply", "operand": "Auxiliary", "auxiliaryName": "mask", "outputType": "Float32"}
    assert ops["segment.watershed"]["markers"] == "AuxiliaryRaster"
    assert ops["segment.watershed"]["auxiliaryName"] == "seeds"
    assert ops["segment.watershed"]["unreachedForeground"] == "Drop"
    assert nuclei.reads_layers_as_raster == {"mask": (example.MASK, example.LayerRasterContent.MEMBERSHIP),
                                             "seeds": (example.SEEDS, example.LayerRasterContent.OBJECT_ANCHOR)}
    assert mask.restrict_to_layer == seeds.restrict_to_layer == nuclei.restrict_to_layer == example.TISSUE

def test_blob_definitions_fluorescence(example, parse):
    args = parse(["s.png", "--workspace", "ws", "--out", "out", "--mode", "fluorescence", "--seeds", "blob"])
    seeds = example.seeds_stage(None, 0.5, args, "fluorescence", 2)
    assert [n for n, _ in seeds.pipeline.operations()] == ["pixel.gaussian_blur", "pixel.blob_response", "segment.local_maxima"]
    assert seeds.pipeline.channels == [2]          # adjust to PipelineSpec's attribute name

def test_distance_mode_definitions_unchanged(example, parse):
    args = parse(["s.png", "--workspace", "ws", "--out", "out"])
    threshold = ("pixel.threshold_fixed", {"value": 0.3, "direction": "Above"})
    nuclei = example.nuclei_stage(None, 0.25, args, "brightfield", None, threshold)
    assert [n for n, _ in nuclei.pipeline.operations()] == [
        "pixel.stain_deconvolution", "pixel.gaussian_blur", "pixel.threshold_fixed", "pixel.fill_holes",
        "pixel.morph_open", "pixel.remove_large_objects", "pixel.distance_transform", "segment.watershed"]
    assert nuclei.reads_layers_as_raster in ({}, None)   # whichever today's definition holds
    assert "markers" not in dict(nuclei.pipeline.operations())["segment.watershed"]

def test_tile_follows_the_widest_halo(example, parse):
    args = parse(["s.png", "--workspace", "ws", "--out", "out", "--seeds", "blob"])
    threshold = ("pixel.threshold_fixed", {"value": 0.3, "direction": "Above"})
    halos = example.stage_halos(0.25, args, "brightfield", threshold)
    assert set(halos) == {example.MASK, example.SEEDS, example.NUCLEI}
    assert halos[example.SEEDS] == 69
    assert example.tile_size_px(max(halos.values())) == example.tile_size_px(halos[example.NUCLEI])  # the nuclei halo is the widest here: 3 + 2*60 + 1
```

Also extend `test_chain_halo_matches_the_library` (or add `test_blob_halos_match_the_library`) to check the seeds and blob-nuclei halos against the library the same way the existing test checks the distance chain.

- [ ] **Step 3: Run them to see them fail**: `... -m pytest <tests file> -q -p no:cacheprovider -k "seed or blob or distance_mode or widest"`; expected failures on the missing attributes and options.
- [ ] **Step 4: Implement** in `examples/nucleus_segmentation.py`: constants `MASK`, `SEEDS`; `seed_parameters`; `chain_head` factored out of `nuclei_stage` (byte-identical operations); `mask_stage`; `seeds_stage`; `nuclei_stage(..., seeds="distance")`; `mask_halo_px`, `blob_nuclei_halo_px`, `stage_halos`; parser options `--seeds` (choices, default `distance`) and `--seed-floor` (type a `_seed_floor` validator like `_neck_ratio`, default `None`); in `main`: the refusal `--seed-floor needs --seeds blob` through the parser as `--clump-area-factor` is refused without `--refine`; `floor = args.seed_floor or 0.0`; in blob mode `definitions = [tissue, mask, seeds, nuclei(seeds="blob")]`, `MASK` and `SEEDS` declared with `declare_layer`; the `tile:` line prints every stage halo (`tile: 902 px (halos: nuclei_mask 100, nuclei_seeds 69, nuclei 124 px)` in blob mode; today's text in distance mode); `run_if_needed` appends `, {n} pixels dropped` when `result.dropped_pixels`; `without_stages(pipeline, keep)` keeps the stages (and their layers) named, used for both `RAW` and the blob stages. Module docstring: one paragraph on `--seeds`.
- [ ] **Step 5: Run the example's tests** (`-k nucleus`): all pass, including every pre-existing one.
- [ ] **Step 6: Commit** `git add extern/slideio-processor examples/nucleus_segmentation.py tests/test_example_nucleus_segmentation.py` → `feat(example): --seeds blob seeds the nuclei from the blob response through mask, seeds and nuclei stages; pin 059d476`.

### Task 2: End-to-end tests on a slide of overlapping nuclei

**Files:**
- Modify: `tests/test_example_nucleus_segmentation.py` (new fixture and tests), `examples/nucleus_segmentation.py` only if a run reveals a defect.

**Interfaces:**
- Consumes: Task 1's option and stages; `_features(path)`; `capsys`; the 72 dpi trick (the script then assumes 0.25 µm per pixel).

- [ ] **Step 1: Fixture `touching_slide(tmp_path)`**: a 1200×1200 RGB PNG at 72 dpi, pink tissue square (240, 190, 215) from 50 to 1150; eight separate discs of radius 12 (row y = 200, x = 150 + 120 i) and four pairs (row y = 600, centres (200 + 250 i ± 7, 600)), each disc shaded: colour at distance ρ from its centre = `centre + (edge - centre) * (ρ / 12) ** 2` with `centre = (70, 40, 120)` and `edge` a lighter purple whose hematoxylin OD after deconvolution and blur still passes `--hematoxylin-threshold 0.3` (start at (140, 110, 170); if a distance-mode run gives other than 12 nuclei, darken the edge); in the overlap take the darker (smaller ρ) colour. Document the measured hematoxylin values in the fixture docstring.
- [ ] **Step 2: Tests** (argv helper `_seeds_argv(slide, tmp_path, *extra)` = `_refine_argv` plus `--seeds blob`):

```python
def test_distance_seeding_merges_the_pairs(example, touching_slide, tmp_path):
    example.main(_refine_argv(touching_slide, tmp_path))
    assert len(_features(tmp_path / "out" / "nuclei.geojson")) == 12

def test_blob_seeding_splits_the_pairs(example, touching_slide, tmp_path, capsys):
    example.main(_seeds_argv(touching_slide, tmp_path))
    printed = capsys.readouterr().out
    assert "stage nuclei_seeds: 16 objects written" in printed
    assert "16 nuclei" in printed
    features = _features(tmp_path / "out" / "nuclei.geojson")
    assert len(features) == 16
    pairs = [f for f in features if abs(f["geometry"]... centroid y - 600) < 20]   # the eight pair halves
    areas = sorted(a for a in <areas of pairs>)
    assert areas[0] > 0.3 * areas[-1]        # no sliver: the cut is at the valley, not 604/9
    pipeline = json.load(open(tmp_path / "out" / "nuclei_pipeline.json"))
    assert [s["stage"] for s in pipeline["stages"]] == ["tissue", "nuclei_mask", "nuclei_seeds", "nuclei"]

def test_seed_floor_suppresses_all_seeds(example, touching_slide, tmp_path, capsys):
    example.main(_seeds_argv(touching_slide, tmp_path, "--seed-floor", "1000"))
    printed = capsys.readouterr().out
    assert "stage nuclei_seeds: 0 objects written" in printed
    assert re.search(r"stage nuclei: 0 objects written.*, \d+ pixels dropped", printed)
    assert "0 nuclei" in printed
    assert _features(tmp_path / "out" / "nuclei.geojson") == []

def test_seeds_mode_switch_in_one_workspace(example, touching_slide, tmp_path, capsys):
    example.main(_seeds_argv(touching_slide, tmp_path))
    example.main(_refine_argv(touching_slide, tmp_path))          # distance, same workspace
    assert len(_features(tmp_path / "out" / "nuclei.geojson")) == 12
    pipeline = json.load(open(tmp_path / "out" / "nuclei_pipeline.json"))
    assert [s["stage"] for s in pipeline["stages"]] == ["tissue", "nuclei"]
    example.main(_seeds_argv(touching_slide, tmp_path))
    assert len(_features(tmp_path / "out" / "nuclei.geojson")) == 16

def test_blob_rerun_is_up_to_date(example, touching_slide, tmp_path, capsys):
    example.main(_seeds_argv(touching_slide, tmp_path)); capsys.readouterr()
    example.main(_seeds_argv(touching_slide, tmp_path))
    printed = capsys.readouterr().out
    for name in ("tissue", "nuclei_mask", "nuclei_seeds", "nuclei"):
        assert f"stage {name}: up to date" in printed

def test_blob_with_refine_runs(example, touching_slide, tmp_path, capsys):
    example.main(_seeds_argv(touching_slide, tmp_path, "--refine", "--neck-ratio", "1"))
    printed = capsys.readouterr().out
    assert "refinement: 16 raw -> " in printed      # pin the exact line you measure
```

Replace the sketches (centroid y, areas) with the GeoJSON fields `_features` gives (the existing refine tests show the shape). Pin every measured count and area band in the test with a one-line comment on how it was measured.
- [ ] **Step 3: Run** the new tests; fix fixture colours per Step 1 until distance gives 12 and blob 16; if blob gives slivers, report (do not change the rules).
- [ ] **Step 4: Full example test file** (`-k nucleus`) green, then the whole suite once.
- [ ] **Step 5: Commit** `git add tests/test_example_nucleus_segmentation.py [examples/nucleus_segmentation.py]` → `test(example): --seeds blob splits overlapping nuclei the distance seeding merges; floor, mode switch, rerun, refine`.

### Task 3: Documentation

**Files:**
- Modify: `README.md:65-77` (example bullet), `examples/nucleus_segmentation.md` (§3 "two stages" and chain table; §4 the `nuclei_pipeline.json` row; new §6.4 after §6.3; §7/§8 notes; §9 troubleshooting rows; §10 option table), `examples/nucleus_segmentation.py` module docstring if Task 1 left it short.

- [ ] **Step 1: README bullet**: after "distance transform, watershed)" add a sentence: `--seeds blob` seeds the watershed from the maxima of a scale-normalised blob response (`pixel.blob_response`, `segment.local_maxima`) and cuts touching nuclei at the intensity valley between them; `--seed-floor` suppresses weak maxima.
- [ ] **Step 2: Manual**: §3: "two stages" → "two stages (four with `--seeds blob`, see section 6.4)"; a second chain table "The chains with `--seeds blob`" listing the three stages' operations with one-line purposes (blob response: "the scale-normalised Laplacian of Gaussian, largest at a nucleus's centre at the scale matching its size"; local maxima: "one seed per suppressed maximum above `--seed-floor`"; `pixel.math`: "the blurred plane inside the mask, 0 outside"; watershed: "floods the masked plane from the seeds; a mask area no seed reaches is dropped and counted"). §4: the pipeline-file row says "(three with `--refine`, four with `--seeds blob`)". §6.4 "Blob seeding (`--seeds blob`)" in §6.3's style: when to use it (packed, touching nuclei whose staining dips between them; no gain on flat clumps), the three stages, the sizing rules table from the design, `--seed-floor` (units per mode, how to pick: start at 0, raise until texture seeds vanish; the seeds stage's object count is printed), the dropped-pixel line, that `--refine` may follow, the tile line with three halos. §9 rows: "Nuclei over-split with `--seeds blob`" → raise `--seed-floor` or `--nucleus-diameter-um`; "Nuclei missing with `--seeds blob`, `pixels dropped` printed" → lower `--seed-floor`. §10 rows for `--seeds` and `--seed-floor`.
- [ ] **Step 3: Commit** `git add README.md examples/nucleus_segmentation.md [examples/nucleus_segmentation.py]` → `docs(example): --seeds blob in the README and the manual`.
