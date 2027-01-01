"""The threshold choice of examples/nucleus_segmentation.py."""
import importlib.util
import json
import math
import os
import re

import pytest

_EXAMPLE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "examples", "nucleus_segmentation.py")


@pytest.fixture(scope="module")
def example():
    spec = importlib.util.spec_from_file_location("nucleus_segmentation_example", _EXAMPLE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def parse(example):
    parser = example.build_parser()

    def _parse(*argv):
        return parser.parse_args(["slide.svs", "--workspace", "ws", "--out", "out", *argv])
    return _parse


def test_default_brightfield_is_multi_otsu(example, parse):
    assert example.resolve_threshold(parse(), "brightfield", "uint8") == (
        "pixel.threshold_multi_otsu",
        {"classes": 3, "cut": 2, "direction": "Above", "histogramMinimum": 0.0,
         "histogramMaximum": 4.0, "binCount": 1024})


def test_value_selects_fixed(example, parse):
    args = parse("--hematoxylin-threshold", "0.9")
    assert example.resolve_threshold(args, "brightfield", "uint8") == (
        "pixel.threshold_fixed", {"value": 0.9, "direction": "Above"})


def test_value_with_other_method_refused(example, parse):
    args = parse("--hematoxylin-threshold", "0.9", "--threshold-method", "otsu")
    with pytest.raises(SystemExit, match="selects --threshold-method fixed, not otsu"):
        example.resolve_threshold(args, "brightfield", "uint8")


def test_fluorescence_default_is_adaptive(example, parse):
    operation, parameters = example.resolve_threshold(parse(), "fluorescence", "uint16")
    assert operation == "pixel.threshold_adaptive"
    assert parameters["offset"] == pytest.approx(-1310.7)
    assert parameters["method"] == "Mean"
    assert parameters["direction"] == "Above"


def test_fluorescence_histogram_method_has_range(example, parse):
    operation, parameters = example.resolve_threshold(
        parse("--threshold-method", "otsu"), "fluorescence", "uint8")
    assert operation == "pixel.threshold_otsu"
    assert parameters["histogramMinimum"] == 0.0
    assert parameters["histogramMaximum"] == 255.0
    assert parameters["binCount"] == 1024


def test_fluorescence_histogram_method_needs_known_type(example, parse):
    with pytest.raises(SystemExit, match="--threshold-method fixed or adaptive"):
        example.resolve_threshold(parse("--threshold-method", "otsu"), "fluorescence", "float32")


def test_fluorescence_fixed_needs_value(example, parse):
    with pytest.raises(SystemExit, match="needs a value in fluorescence"):
        example.resolve_threshold(parse("--threshold-method", "fixed"), "fluorescence", "uint8")


def test_percentile_default_75(example, parse):
    operation, parameters = example.resolve_threshold(
        parse("--threshold-method", "percentile"), "brightfield", "uint8")
    assert operation == "pixel.threshold_percentile"
    assert parameters["percentile"] == 75.0
    assert parameters["histogramMaximum"] == 4.0


def test_brightfield_adaptive_offset(example, parse):
    operation, parameters = example.resolve_threshold(
        parse("--threshold-method", "adaptive"), "brightfield", "uint8")
    assert operation == "pixel.threshold_adaptive"
    assert parameters["offset"] == pytest.approx(-0.2)
    assert parameters["blockSize"] % 2 == 1
    assert parameters["blockSize"] <= 1025


@pytest.mark.parametrize("argv, mode, message", [
    (["--threshold-value", "0.5", "--hematoxylin-threshold", "0.9"], "brightfield",
     "give --threshold-value or --hematoxylin-threshold, not both"),
    (["--threshold-value", "5", "--nuclear-threshold", "9"], "fluorescence",
     "give --threshold-value or --nuclear-threshold, not both"),
    (["--threshold-method", "otsu", "--threshold-offset", "0.1"], "brightfield",
     "an offset applies to --threshold-method adaptive, not otsu"),
    (["--threshold-offset", "0.1", "--threshold-method", "percentile"], "fluorescence",
     "an offset applies to --threshold-method adaptive, not percentile"),
    (["--threshold-offset", "0.1"], "brightfield", "pass --threshold-method adaptive"),
    (["--hematoxylin-threshold", "0.9", "--threshold-offset", "0.1"], "brightfield",
     r"drop the value \(--hematoxylin-threshold or --threshold-value\) or the offset"),
    (["--threshold-value", "5", "--threshold-offset", "1"], "fluorescence",
     r"drop the value \(--nuclear-threshold or --threshold-value\) or the offset"),
    (["--threshold-method", "multi-otsu", "--threshold-classes", "1"], "brightfield",
     "--threshold-classes must be 2 to 5, got 1"),
    (["--threshold-method", "multi-otsu", "--threshold-classes", "6"], "brightfield",
     "--threshold-classes must be 2 to 5, got 6"),
    (["--threshold-method", "multi-otsu", "--threshold-cut", "0"], "brightfield",
     r"--threshold-cut must be 1 to classes - 1 \(2\), got 0"),
    (["--threshold-method", "multi-otsu", "--threshold-classes", "4", "--threshold-cut", "4"],
     "brightfield", r"--threshold-cut must be 1 to classes - 1 \(3\), got 4"),
    (["--threshold-method", "percentile", "--threshold-percentile", "101"], "brightfield",
     "--threshold-percentile must be 0 to 100, got 101"),
    (["--threshold-method", "percentile", "--threshold-percentile", "-1"], "brightfield",
     "--threshold-percentile must be 0 to 100, got -1"),
    (["--nuclear-threshold", "5"], "brightfield",
     "--nuclear-threshold applies to --mode fluorescence only"),
    (["--hematoxylin-threshold", "0.3"], "fluorescence",
     "--hematoxylin-threshold applies to --mode brightfield only"),
    (["--nuclear-offset", "3", "--threshold-offset", "4"], "fluorescence",
     "give --threshold-offset or --nuclear-offset, not both"),
    (["--nuclear-offset", "3"], "brightfield", "--nuclear-offset applies to --mode fluorescence only"),
    (["--threshold-classes", "4"], "fluorescence",
     "--threshold-classes applies to --threshold-method multi-otsu, not adaptive"),
    (["--threshold-method", "otsu", "--threshold-classes", "4"], "brightfield",
     "--threshold-classes applies to --threshold-method multi-otsu, not otsu"),
    (["--threshold-method", "percentile", "--threshold-cut", "1"], "brightfield",
     "--threshold-cut applies to --threshold-method multi-otsu, not percentile"),
    (["--threshold-method", "multi-otsu", "--threshold-percentile", "60"], "brightfield",
     "--threshold-percentile applies to --threshold-method percentile, not multi-otsu"),
    (["--threshold-method", "adaptive", "--threshold-percentile", "60"], "fluorescence",
     "--threshold-percentile applies to --threshold-method percentile, not adaptive"),
])
def test_refusals(example, parse, argv, mode, message):
    with pytest.raises(SystemExit, match=message):
        example.resolve_threshold(parse(*argv), mode, "uint8")


def test_classes_cut_and_percentile_given(example, parse):
    _, multi = example.resolve_threshold(
        parse("--threshold-method", "multi-otsu", "--threshold-classes", "4", "--threshold-cut", "1"),
        "brightfield", "uint8")
    assert (multi["classes"], multi["cut"]) == (4, 1)
    _, pct = example.resolve_threshold(
        parse("--threshold-method", "percentile", "--threshold-percentile", "60"),
        "brightfield", "uint8")
    assert pct["percentile"] == 60.0


def test_describe_threshold(example, parse):
    threshold = example.resolve_threshold(parse(), "brightfield", "uint8")
    assert example.describe_threshold(*threshold) == "multi-otsu, 3 classes, cut 2"


@pytest.mark.parametrize("option, value, message", [
    ("--nuclear-threshold", "5", "use --hematoxylin-threshold or --threshold-value"),
    ("--nuclear-offset", "3", "use --threshold-offset"),
])
def test_main_brightfield_gives_the_specific_message(example, blob_slide, tmp_path, option, value,
                                                     message):
    argv = [str(blob_slide), "--workspace", str(tmp_path / "ws"), "--out", str(tmp_path / "out"),
            "--pixel-size-um", "1.0", option, value]
    with pytest.raises(SystemExit, match=message):
        example.main(argv)
    assert not (tmp_path / "ws").exists()


def test_main_brightfield_refuses_nuclear_channel(example, blob_slide, tmp_path):
    argv = [str(blob_slide), "--workspace", str(tmp_path / "ws"), "--out", str(tmp_path / "out"),
            "--nuclear-channel", "0"]
    with pytest.raises(SystemExit, match="--nuclear-channel applies to --mode fluorescence only"):
        example.main(argv)


@pytest.fixture
def stained_slide(tmp_path):
    """A 600x600 RGB PNG: white, with a pink 500x500 tissue square and 25 purple nuclei of
    radius 6 px (12 um at 1 um per pixel). blob_slide cannot serve: its grey discs have no
    saturation, so tissue detection (saturationThreshold 0.07) finds no tissue, and each is
    below the tissue stage's 0.05 mm2 minimum region at 1 um per pixel."""
    from PIL import Image, ImageDraw

    image = Image.new("RGB", (600, 600), (255, 255, 255))
    draw = ImageDraw.Draw(image)
    draw.rectangle((50, 50, 549, 549), fill=(240, 190, 215))
    for i in range(5):
        for j in range(5):
            cx, cy = 100 + 100 * i, 100 + 100 * j
            draw.ellipse((cx - 6, cy - 6, cx + 6, cy + 6), fill=(70, 40, 120))
    path = tmp_path / "stained.png"
    image.save(path)
    return path


@pytest.mark.parametrize("method", ["fixed", "otsu", "multi-otsu", "percentile", "adaptive"])
def test_runs_end_to_end_on_stained_slide(example, stained_slide, tmp_path, method):
    argv = [str(stained_slide), "--workspace", str(tmp_path / "ws"), "--out", str(tmp_path / "out"),
            "--pixel-size-um", "1.0", "--threshold-method", method]
    if method == "fixed":
        argv += ["--hematoxylin-threshold", "0.3"]
    if method == "percentile":
        # The nuclei are about 1% of the slide, so the default 75th percentile lies in the stroma.
        argv += ["--threshold-percentile", "99"]
    example.main(argv)
    with open(tmp_path / "out" / "nuclei.geojson", encoding="utf-8") as f:
        assert len(json.load(f)["features"]) == 25
    with open(tmp_path / "out" / "nuclei_pipeline.json", encoding="utf-8") as f:
        stages = {stage["stage"]: stage for stage in json.load(f)["stages"]}
    names = [op["name"] for op in stages["nuclei"]["pipeline"]["operations"]]
    expected = "pixel.threshold_" + method.replace("-", "_")
    assert names[2:3] == [expected]
    assert sum(name.startswith("pixel.threshold_") for name in names) == 1


@pytest.fixture
def calibrated_slide(stained_slide, tmp_path):
    """The stained slide as a TIFF at 25400 dpi, which the slide reports as 1 um per pixel."""
    from PIL import Image

    path = tmp_path / "calibrated.tif"
    Image.open(stained_slide).save(path, dpi=(25400, 25400))
    return path


def _csv_um2_and_areas(out, ws_path):
    """The CSV's area.um2 column and the stored pixel areas, each sorted."""
    from slideio_processor import Workspace

    with open(os.path.join(out, "nuclei.csv"), encoding="utf-8") as f:
        lines = [line for line in f.read().splitlines() if not line.startswith("#")]
    header = lines[0].split(",")
    um2 = sorted(float(line.split(",")[header.index("area.um2")]) for line in lines[1:])
    with Workspace.open_read_only(ws_path) as ws:
        areas = sorted(o.measurements["area"] for o in ws.objects(layer="nuclei"))
    return um2, areas


@pytest.fixture
def large_stained_slide(tmp_path):
    """A 72 dpi PNG (reported as 353 um per pixel, so the script assumes 0.25 um) with a
    1100x1100 px tissue square, above the tissue stage's 0.05 mm2 minimum at 0.25 um, and 16
    nuclei of radius 16 px (8 um)."""
    from PIL import Image, ImageDraw

    image = Image.new("RGB", (1200, 1200), (255, 255, 255))
    draw = ImageDraw.Draw(image)
    draw.rectangle((50, 50, 1149, 1149), fill=(240, 190, 215))
    for i in range(4):
        for j in range(4):
            cx, cy = 200 + 267 * i, 200 + 267 * j
            draw.ellipse((cx - 16, cy - 16, cx + 16, cy + 16), fill=(70, 40, 120))
    path = tmp_path / "large.png"
    image.save(path)
    return path


def test_override_passed_for_implausible_slide(example, large_stained_slide, tmp_path):
    from slideio_processor import Workspace

    ws_path, out = tmp_path / "ws", tmp_path / "out"
    example.main([str(large_stained_slide), "--workspace", str(ws_path), "--out", str(out)])
    um2, areas = _csv_um2_and_areas(out, ws_path)
    assert areas and len(um2) == len(areas)
    assert um2 == pytest.approx([area * 0.0625 for area in areas])
    with Workspace.open_read_only(ws_path) as ws:
        assert ws.pixel_size_overridden
        assert ws.pixel_size_um == pytest.approx(0.25)


def test_no_override_for_calibrated_slide(example, calibrated_slide, tmp_path):
    from slideio_processor import Workspace

    ws_path = tmp_path / "ws"
    example.main([str(calibrated_slide), "--workspace", str(ws_path), "--out", str(tmp_path / "out")])
    with Workspace.open_read_only(ws_path) as ws:
        assert not ws.pixel_size_overridden
        assert ws.pixel_size_um == pytest.approx(1.0)


def test_reused_workspace_drops_old_override(example, calibrated_slide, tmp_path, capsys):
    from slideio_processor import Workspace

    ws_path, out = tmp_path / "ws", tmp_path / "out"
    base = [str(calibrated_slide), "--workspace", str(ws_path), "--out", str(out)]
    example.main(base + ["--pixel-size-um", "0.5"])
    assert "pixel size: 0.5 um (override)" in capsys.readouterr().out
    with Workspace.open_read_only(ws_path) as ws:
        assert ws.pixel_size_overridden
    example.main(base)
    assert "pixel size: 1 um (from the slide)" in capsys.readouterr().out
    um2, areas = _csv_um2_and_areas(out, ws_path)
    assert areas and um2 == pytest.approx(areas)
    with Workspace.open_read_only(ws_path) as ws:
        assert not ws.pixel_size_overridden


def test_workspace_pixel_size_helper(example):
    class Scene:
        def __init__(self, resolution):
            self.resolution = resolution

    assert example.workspace_pixel_size(Scene((0.25e-6, 0.25e-6)), 0.25) is None
    assert example.workspace_pixel_size(Scene((0.25e-6, 0.25e-6)), 0.5) == 0.5
    assert example.workspace_pixel_size(Scene((0.0, 0.0)), 0.25) == 0.25         # uncalibrated
    assert example.workspace_pixel_size(Scene((0.25e-6, 0.5e-6)), 0.25) == 0.25  # x and y disagree
    assert example.workspace_pixel_size(Scene((0.25e-6, 0.25e-6)), None) is None


def test_chain_halo_matches_the_library(example, parse):
    """The failing case of 2026-12-06: 0.25 um pixels and a 55 um largest nucleus. The library
    reported a chain halo of 795 px per side (a 1000 px tile grown to 2590)."""
    args = parse("--pixel-size-um", "0.25", "--max-nucleus-size-um", "55",
                 "--threshold-method", "percentile")
    threshold = example.resolve_threshold(args, "brightfield", "uint8")
    assert example.chain_halo_px(0.25, args, "brightfield", threshold) == 795


def test_tile_keeps_the_grown_tile_within_the_context_budget(example):
    assert example.tile_size_px(235) == example.MAX_TILE_PX           # the default sizes at 0.25 um
    assert example.tile_size_px(795) + 2 * 795 <= example.MAX_CONTEXT_PX
    assert example.tile_size_px(795) == 458
    assert example.tile_size_px(10_000) == example.MIN_TILE_PX        # the library's check decides


def test_tile_follows_a_wide_blur(example, parse):
    """--blur-sigma-px 8 widens the 795 px halo of a 55 um largest nucleus by 24 - 3 px, and the
    tile shrinks to keep the grown side within the budget."""
    args = parse("--hematoxylin-threshold", "0.9", "--max-nucleus-size-um", "55", "--blur-sigma-px", "8")
    threshold = example.resolve_threshold(args, "brightfield", "uint8")
    halo = example.chain_halo_px(0.25, args, "brightfield", threshold)
    assert halo == 795 + 21
    assert example.tile_size_px(halo) == 458 - 2 * 21
    assert example.tile_size_px(halo) + 2 * halo <= example.MAX_CONTEXT_PX


def test_runs_with_a_wide_halo_on_a_large_tile(example, large_stained_slide, tmp_path):
    """A 55 um largest nucleus at 0.25 um gives a 795 px halo; on the slide's own 1200 px tile
    the watershed's working set would exceed the library's 2 GiB ceiling, so the script picks a
    smaller tile."""
    example.main([str(large_stained_slide), "--workspace", str(tmp_path / "ws"),
                  "--out", str(tmp_path / "out"), "--pixel-size-um", "0.25",
                  "--max-nucleus-size-um", "55"])
    with open(tmp_path / "out" / "nuclei.geojson", encoding="utf-8") as f:
        assert len(json.load(f)["features"]) == 16


def test_chain_halo_agrees_with_the_library_for_adaptive(example, large_stained_slide, tmp_path):
    """A 300 um largest nucleus at 0.25 um gives a halo too wide for the 256 px minimum tile,
    and the library's refusal names the grown side: 256 + 2 x 4737 (blur 3, adaptive window
    1025 // 2, hole 12, opening 2 x 4, large-area limit 1200, distance cap 601, watershed
    2 x 1200 + 1), which checks chain_halo_px against the library's own sum."""
    from slideio_processor.errors import StageError

    args = example.build_parser().parse_args(
        [str(large_stained_slide), "--workspace", str(tmp_path / "ws"), "--out", str(tmp_path / "out"),
         "--pixel-size-um", "0.25", "--max-nucleus-size-um", "300", "--threshold-method", "adaptive"])
    threshold = example.resolve_threshold(args, "brightfield", "uint8")
    assert example.chain_halo_px(0.25, args, "brightfield", threshold) == 4737
    with pytest.raises(StageError, match=r"256 x 256 level pixels \(9730 x 9730 with the chain's halo\)"):
        example.main([str(large_stained_slide), "--workspace", str(tmp_path / "ws"),
                      "--out", str(tmp_path / "out"), "--pixel-size-um", "0.25",
                      "--max-nucleus-size-um", "300", "--threshold-method", "adaptive"])


def test_tissue_minimum_is_capped_for_a_small_scene(example):
    assert example.tissue_minimum_px(0.25, 20000, 20000) == 800_000    # 0.05 mm2
    assert example.tissue_minimum_px(0.1, 256, 256) == 16_384           # a quarter of the patch


@pytest.fixture
def patch_slide(tmp_path):
    """A 256x256 RGB PNG as a PanNuke patch: pink tissue over the whole image and 4 purple
    nuclei of radius 12 px (6 um at 0.25 um)."""
    from PIL import Image, ImageDraw

    image = Image.new("RGB", (256, 256), (240, 190, 215))
    draw = ImageDraw.Draw(image)
    for cx, cy in ((64, 64), (192, 64), (64, 192), (192, 192)):
        draw.ellipse((cx - 12, cy - 12, cx + 12, cy + 12), fill=(70, 40, 120))
    path = tmp_path / "patch.png"
    image.save(path)
    return path


def test_runs_on_a_patch_smaller_than_the_tissue_minimum(example, patch_slide, tmp_path):
    """A 256 px patch holds far less than 0.05 mm2 at 0.25 um, so an uncapped minimum would
    leave the tissue layer empty and the nuclei stage with no tile to read."""
    example.main([str(patch_slide), "--workspace", str(tmp_path / "ws"), "--out", str(tmp_path / "out"),
                  "--pixel-size-um", "0.25", "--threshold-method", "otsu"])
    with open(tmp_path / "out" / "nuclei.geojson", encoding="utf-8") as f:
        assert len(json.load(f)["features"]) == 4


def test_says_so_when_no_tissue_is_found(example, blob_slide, tmp_path, capsys):
    """blob_slide's grey discs have no saturation, so the tissue stage finds nothing."""
    example.main([str(blob_slide), "--workspace", str(tmp_path / "ws"), "--out", str(tmp_path / "out"),
                  "--pixel-size-um", "0.25"])
    captured = capsys.readouterr()
    assert "no tissue found" in captured.err
    assert "0 nuclei" in captured.out


# --- --refine (design 2026-12-11-nucleus-refinement-example) ---

def test_refine_defaults(parse):
    args = parse("--refine")
    assert args.refine is True
    assert args.clump_area_factor == 1.8
    assert args.neck_ratio == 0.85
    assert parse().refine is False


@pytest.mark.parametrize("option, value", [
    ("--clump-area-factor", "2"), ("--neck-ratio", "0.5"), ("--merge-distance-um", "1"),
    ("--merge-bridge-fraction", "0.3"), ("--fragment-area-factor", "0.6")])
def test_refine_options_need_refine(example, blob_slide, tmp_path, capsys, option, value):
    argv = [str(blob_slide), "--workspace", str(tmp_path / "ws"), "--out", str(tmp_path / "out"), option, value]
    with pytest.raises(SystemExit) as exc:
        example.main(argv)
    assert exc.value.code == 2
    err = capsys.readouterr().err
    assert option in err and "--refine" in err and "unrecognized" not in err
    assert not (tmp_path / "ws").exists()


@pytest.mark.parametrize("option, value", [
    ("--clump-area-factor", "1"), ("--clump-area-factor", "0.5"), ("--clump-area-factor", "nan"),
    ("--clump-area-factor", "inf"), ("--neck-ratio", "-0.1"), ("--neck-ratio", "1.5"), ("--neck-ratio", "nan"),
    ("--merge-distance-um", "0"), ("--merge-distance-um", "nan"), ("--merge-bridge-fraction", "1.5"),
    ("--merge-bridge-fraction", "-0.1"), ("--fragment-area-factor", "0")])
def test_refine_option_ranges(parse, capsys, option, value):
    # The merging options are only accepted beside --merge-distance-um.
    merging = option in ("--merge-bridge-fraction", "--fragment-area-factor")
    extra = ["--merge-distance-um=1"] if merging else []
    with pytest.raises(SystemExit) as exc:
        parse("--refine", *extra, f"{option}={value}")
    assert exc.value.code == 2
    err = capsys.readouterr().err
    assert option in err and "unrecognized" not in err


def test_merge_defaults(parse):
    args = parse("--refine")
    assert args.merge_distance_um is None
    assert args.merge_bridge_fraction == 0.5
    assert args.fragment_area_factor == 0.5
    args = parse("--refine", "--merge-distance-um", "1")
    assert args.merge_distance_um == 1.0
    assert args.merge_bridge_fraction == 0.5
    assert args.fragment_area_factor == 0.5


@pytest.mark.parametrize("option, value", [("--merge-bridge-fraction", "0.3"), ("--fragment-area-factor", "0.6")])
def test_merge_options_need_merge_distance(parse, capsys, option, value):
    with pytest.raises(SystemExit) as exc:
        parse("--refine", option, value)
    assert exc.value.code == 2
    err = capsys.readouterr().err
    assert option in err and "--merge-distance-um" in err and "unrecognized" not in err


def test_fragment_factor_must_be_below_the_clump_factor(parse, capsys):
    with pytest.raises(SystemExit) as exc:
        parse("--refine", "--merge-distance-um", "1", "--fragment-area-factor", "1.8")
    assert exc.value.code == 2
    err = capsys.readouterr().err
    assert "--fragment-area-factor" in err and "--clump-area-factor" in err and "unrecognized" not in err


def test_refine_stage_with_merging(example, parse):
    args = parse("--refine", "--merge-distance-um", "1", "--pixel-size-um", "0.25")
    definition = example.refine_stage(None, 0.25, args, 1000.0)
    assert set(definition.reads_layers_as_raster) == {"all", "clumps", "fragments"}
    query, _ = definition.reads_layers_as_raster["fragments"]
    assert query.at_most == {"area": 500.0}
    actions = json.loads(definition.pipeline.operations[-1][1]["actions"])
    assert len(actions) == 2
    assert actions[1] == {"select": "fragments", "operations": [], "minimumPieceAreaPx": 0,
                          "maximumNeckRatio": 1.0, "mergeDistancePx": 4,
                          "minimumBridgeIntensityFraction": 0.5}

    plain = example.refine_stage(None, 0.25, parse("--refine", "--pixel-size-um", "0.25"), 1000.0)
    assert set(plain.reads_layers_as_raster) == {"all", "clumps"}
    text = plain.pipeline.operations[-1][1]["actions"]
    assert len(json.loads(text)) == 1
    assert "mergeDistancePx" not in text


def test_merge_distance_is_capped_at_the_object_size(example, parse):
    args = parse("--refine", "--merge-distance-um", "1000", "--pixel-size-um", "0.25")
    q = example.refine_parameters(0.25, args, 1000.0)
    assert q["merge_distance"] == q["object_size"]
    # The cap applies before rounding: a value whose pixel count overflows is the cap too.
    huge = parse("--refine", "--merge-distance-um", "1e308", "--pixel-size-um", "0.25")
    q = example.refine_parameters(0.25, huge, 1000.0)
    assert q["merge_distance"] == q["object_size"]


def test_refine_halo_with_merging(example, parse):
    merging = parse("--refine", "--merge-distance-um", "1")
    plain = parse("--refine")
    # 1 um is 4 px: twice the distance and 4.
    assert example.refine_halo_px(0.25, merging) == example.refine_halo_px(0.25, plain) + 12


def test_refine_refused_in_fluorescence(example, blob_slide, tmp_path):
    argv = [str(blob_slide), "--workspace", str(tmp_path / "ws"), "--out", str(tmp_path / "out"),
            "--mode", "fluorescence", "--refine"]
    with pytest.raises(SystemExit, match="--refine applies to --mode brightfield only"):
        example.main(argv)
    assert not (tmp_path / "ws").exists()


@pytest.fixture
def clumped_slide(tmp_path):
    """A 1200x1200 RGB PNG at 72 dpi (so the script assumes 0.25 um per pixel): a pink tissue
    square, eight separate purple discs of radius 12 px and four lines of three such discs
    with centres 10 px apart. The raw watershed (--nucleus-diameter-um 9) leaves each line as
    one object about 2.1 times a disc's area, so --refine selects it as a clump."""
    import numpy as np
    from PIL import Image

    size, radius = 1200, 12
    image = np.full((size, size, 3), 255.0)
    image[50:1150, 50:1150] = (240, 190, 215)
    yy, xx = np.mgrid[0:size, 0:size]
    inside = np.zeros((size, size), bool)
    centres = [(150 + 120 * i, 200) for i in range(8)]
    centres += [(200 + 250 * i + 10 * k, 600) for i in range(4) for k in range(3)]
    for cx, cy in centres:
        inside |= np.hypot(xx - cx, yy - cy) <= radius
    image[inside] = (70, 40, 120)
    path = tmp_path / "clumped.png"
    Image.fromarray(image.astype(np.uint8)).save(path, dpi=(72, 72))
    return path


def _refine_argv(slide, tmp_path, *extra, ws="ws", out="out"):
    return [str(slide), "--workspace", str(tmp_path / ws), "--out", str(tmp_path / out),
            "--nucleus-diameter-um", "9", "--hematoxylin-threshold", "0.3", *extra]


def _features(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)["features"]


def test_refine_splits_clumps(example, clumped_slide, tmp_path, capsys):
    example.main(_refine_argv(clumped_slide, tmp_path, "--refine", "--neck-ratio", "1"))
    printed = capsys.readouterr().out
    assert "refinement: 12 raw -> 20 nuclei: 0 removed, 8 added by splits, 0 kept whole, 0 oversize" in printed
    assert len(_features(tmp_path / "out" / "nuclei.geojson")) == 20
    assert len(_features(tmp_path / "out" / "nuclei_raw.geojson")) == 12


def test_refine_neck_test_keeps_clumps_whole(example, clumped_slide, tmp_path, capsys):
    example.main(_refine_argv(clumped_slide, tmp_path, "--refine"))
    printed = capsys.readouterr().out
    assert "refinement: 12 raw -> 12 nuclei: 0 removed, 0 added by splits, 4 kept whole, 0 oversize" in printed


def test_refine_rerun_is_up_to_date(example, clumped_slide, tmp_path, capsys):
    argv = _refine_argv(clumped_slide, tmp_path, "--refine", "--neck-ratio", "1")
    example.main(argv)
    capsys.readouterr()
    example.main(argv)
    printed = capsys.readouterr().out
    for stage in ("tissue", "nuclei_raw", "nuclei"):
        assert f"stage {stage}: up to date" in printed
    assert "refinement: 12 raw -> 20 nuclei (up to date)" in printed


def test_refine_off_restores_today(example, clumped_slide, tmp_path, capsys):
    example.main(_refine_argv(clumped_slide, tmp_path, "--refine", "--neck-ratio", "1"))
    example.main(_refine_argv(clumped_slide, tmp_path))
    example.main(_refine_argv(clumped_slide, tmp_path, ws="ws_plain", out="out_plain"))
    def shapes(path):
        # Ids are the workspace's own (the refined workspace declared nuclei_raw first).
        return [(f["geometry"], f["properties"]["measurements"]) for f in _features(path)]

    assert shapes(tmp_path / "out" / "nuclei.geojson") == shapes(tmp_path / "out_plain" / "nuclei.geojson")
    assert len(_features(tmp_path / "out_plain" / "nuclei.geojson")) == 12
    # The stage the refined run left in the workspace is not in the pipeline file.
    with open(tmp_path / "out" / "nuclei_pipeline.json", encoding="utf-8") as f:
        pipeline = json.load(f)
    assert [s["stage"] for s in pipeline["stages"]] == ["tissue", "nuclei"]
    assert "nuclei_raw" not in json.dumps(pipeline)


def test_refine_empty_region(example, clumped_slide, tmp_path, capsys):
    example.main(_refine_argv(clumped_slide, tmp_path, "--refine", "--roi", "100,900,200,200"))
    assert "refinement: 0 raw -> 0 nuclei" in capsys.readouterr().out


def test_refine_pipeline_file(example, clumped_slide, tmp_path, capsys):
    import numpy as np
    from slideio_processor import Workspace

    example.main(_refine_argv(clumped_slide, tmp_path, "--refine"))
    with open(tmp_path / "out" / "nuclei_pipeline.json", encoding="utf-8") as f:
        stages = json.load(f)["stages"]
    assert [s["stage"] for s in stages] == ["tissue", "nuclei_raw", "nuclei"]
    queries = [e["query"] for e in stages[2]["readsLayersAsRaster"] if "query" in e]
    assert len(queries) == 1
    with Workspace.open_read_only(tmp_path / "ws") as ws:
        median = float(np.median([o.measurements["area"] for o in ws.objects(layer="nuclei_raw")]))
    assert queries[0]["atLeast"] == [{"name": "area", "value": pytest.approx(1.8 * median)}]


def test_refine_overlay_shows_splits_and_raw_outlines(example, clumped_slide, tmp_path):
    import numpy as np
    import slideio
    from PIL import Image

    # Three single discs (centres x 150, 270, 390 at y 200) set the median; the first line
    # of three discs (centres (200, 600), (210, 600), (220, 600)) is the clump.
    roi = (100, 150, 320, 500)
    example.main(_refine_argv(clumped_slide, tmp_path, "--refine", "--neck-ratio", "1",
                              "--roi", ",".join(map(str, roi)), "--overlay"))
    out = tmp_path / "out"
    pixels = np.asarray(Image.open(out / "nuclei_overlay.png").convert("RGB"))
    green = np.all(pixels == (0, 255, 0), axis=-1)
    # The refined pieces' cut lines run across the line's middle rows, where the raw clump
    # has no outline.
    assert green[445:456, 102:108].any() and green[445:456, 112:118].any()

    # An outline only the raw layer has is drawn in red: add a square to the raw export.
    with open(out / "nuclei_raw.geojson", encoding="utf-8") as f:
        raw = json.load(f)
    square = [[[260, 560], [290, 560], [290, 590], [260, 590], [260, 560]]]
    raw["features"].append({"type": "Feature", "geometry": {"type": "Polygon", "coordinates": square},
                            "properties": {}})
    with open(tmp_path / "raw_plus.geojson", "w", encoding="utf-8") as f:
        json.dump(raw, f)
    scene = slideio.open_slide(str(clumped_slide), "GDAL").get_scene(0)
    example.save_overlay(scene, roi, out / "nuclei.geojson", tmp_path / "check.png",
                         raw_geojson_path=tmp_path / "raw_plus.geojson")
    pixels = np.asarray(Image.open(tmp_path / "check.png").convert("RGB"))
    red = np.all(pixels == (255, 0, 0), axis=-1)
    assert red[410:441, 160].all()          # the square's left side, x 260
    assert not red[440:461, 80:140].any()   # raw and refined outlines agree around the clump


# --- --merge-distance-um end to end (design 2027-01-01-merge-example) ---

@pytest.fixture
def fragmented_slide(tmp_path):
    """As clumped_slide (1200x1200, 72 dpi, the pink tissue square, discs of (70, 40, 120)):
    nine single discs of radius 18 px, which set the median area, and four pairs of discs of
    radius 12 px with centres 28 px apart: a 4 px gap, Manhattan gap 3. The strip left between
    each pair's discs (painted 5 px wide and 24 px high, then partly covered by them) is a
    lighter purple, (150, 115, 185): the raw stage thresholds it as background at
    --hematoxylin-threshold 0.3 and keeps the two discs apart. Along it the blurred
    hematoxylin is about 0.60 of that in the fragments beside the path (the largest
    --merge-bridge-fraction that still merges), so 0.5 merges and 1 does not."""
    import numpy as np
    from PIL import Image

    size = 1200
    image = np.full((size, size, 3), 255.0)
    image[50:1150, 50:1150] = (240, 190, 215)
    yy, xx = np.mgrid[0:size, 0:size]
    inside = np.zeros((size, size), bool)
    discs = [(150 + 120 * i, 200, 18) for i in range(9)]
    for i in range(4):
        x = 200 + 250 * i
        discs += [(x, 600, 12), (x + 28, 600, 12)]
        # Painted before the discs: only what lies between them stays this colour.
        image[588:612, x + 12:x + 17] = (150, 115, 185)
    for cx, cy, radius in discs:
        inside |= np.hypot(xx - cx, yy - cy) <= radius
    image[inside] = (70, 40, 120)
    path = tmp_path / "fragmented.png"
    Image.fromarray(image.astype(np.uint8)).save(path, dpi=(72, 72))
    return path


def _merge_argv(slide, tmp_path, *extra):
    return _refine_argv(slide, tmp_path, "--refine", "--merge-distance-um", "1", *extra)


_MERGED_LINE = ("refinement: 17 raw -> 13 nuclei: 0 removed, 4 merged away, 0 added by splits, "
                "0 kept whole, 0 oversize")


def test_merge_joins_fragments(example, fragmented_slide, tmp_path, capsys):
    example.main(_merge_argv(fragmented_slide, tmp_path, "--merge-bridge-fraction", "0"))
    assert _MERGED_LINE in capsys.readouterr().out
    assert len(_features(tmp_path / "out" / "nuclei.geojson")) == 13
    assert len(_features(tmp_path / "out" / "nuclei_raw.geojson")) == 17


def test_merge_bridge_fraction_keeps_fragments_apart(example, fragmented_slide, tmp_path, capsys):
    example.main(_merge_argv(fragmented_slide, tmp_path, "--merge-bridge-fraction", "1"))
    assert ("refinement: 17 raw -> 17 nuclei: 0 removed, 0 merged away, 0 added by splits, "
            "0 kept whole, 0 oversize") in capsys.readouterr().out


def test_merge_default_fraction_merges_stained_gaps(example, fragmented_slide, tmp_path, capsys):
    example.main(_merge_argv(fragmented_slide, tmp_path))
    assert _MERGED_LINE in capsys.readouterr().out


@pytest.fixture
def touching_fragments_slide(tmp_path):
    """As fragmented_slide, but each pair's radius-12 discs have centres 24 px apart, so they
    touch and there is no gap column: the raw watershed still cuts each pair in two (at 24 and
    25 px; at 26 px the discs no longer touch)."""
    import numpy as np
    from PIL import Image

    size = 1200
    image = np.full((size, size, 3), 255.0)
    image[50:1150, 50:1150] = (240, 190, 215)
    yy, xx = np.mgrid[0:size, 0:size]
    inside = np.zeros((size, size), bool)
    discs = [(150 + 120 * i, 200, 18) for i in range(9)]
    for i in range(4):
        x = 200 + 250 * i
        discs += [(x, 600, 12), (x + 24, 600, 12)]
    for cx, cy, radius in discs:
        inside |= np.hypot(xx - cx, yy - cy) <= radius
    image[inside] = (70, 40, 120)
    path = tmp_path / "touching.png"
    Image.fromarray(image.astype(np.uint8)).save(path, dpi=(72, 72))
    return path


def test_touching_fragments_merge_at_any_fraction(example, touching_fragments_slide, tmp_path, capsys):
    # Touching objects have no path between them, so the bridge fraction does not apply.
    example.main(_refine_argv(touching_fragments_slide, tmp_path, "--refine", "--merge-distance-um", "0.25",
                              "--merge-bridge-fraction", "1"))
    assert _MERGED_LINE in capsys.readouterr().out


def test_merge_pipeline_file(example, fragmented_slide, tmp_path, capsys):
    import numpy as np
    from slideio_processor import PipelineFile, SlideRun, Workspace

    example.main(_merge_argv(fragmented_slide, tmp_path, "--merge-bridge-fraction", "0"))
    with open(tmp_path / "out" / "nuclei_pipeline.json", encoding="utf-8") as f:
        text = f.read()
    stages = json.loads(text)["stages"]
    assert [s["stage"] for s in stages] == ["tissue", "nuclei_raw", "nuclei"]
    bound = {e["binding"]: e["query"] for e in stages[2]["readsLayersAsRaster"] if "query" in e}
    assert len(bound) == 2
    with Workspace.open_read_only(tmp_path / "ws") as ws:
        median = float(np.median([o.measurements["area"] for o in ws.objects(layer="nuclei_raw")]))
    assert bound["fragments"]["atMost"] == [{"name": "area", "value": pytest.approx(0.5 * median)}]

    results = SlideRun(PipelineFile.from_json(text), fragmented_slide, tmp_path / "ws2",
                       tmp_path / "out2").run()
    assert {s.name: s for s in results.stages}["nuclei"].merged_objects == 4


def test_merge_rerun_is_up_to_date(example, fragmented_slide, tmp_path, capsys):
    argv = _merge_argv(fragmented_slide, tmp_path)
    example.main(argv)
    capsys.readouterr()
    example.main(argv)
    assert "refinement: 17 raw -> 13 nuclei (up to date)" in capsys.readouterr().out


def test_refine_without_merging_is_unchanged(example, fragmented_slide, tmp_path, capsys):
    example.main(_refine_argv(fragmented_slide, tmp_path, "--refine"))
    assert ("refinement: 17 raw -> 17 nuclei: 0 removed, 0 added by splits, 0 kept whole, "
            "0 oversize") in capsys.readouterr().out
    with open(tmp_path / "out" / "nuclei_pipeline.json", encoding="utf-8") as f:
        stages = json.load(f)["stages"]
    assert len([e for e in stages[2]["readsLayersAsRaster"] if "query" in e]) == 1


@pytest.mark.parametrize("argv", [(), ("--nucleus-diameter-um", "9"), ("--max-nucleus-size-um", "30")])
def test_refine_object_size_covers_the_largest_nucleus(parse, example, argv):
    # A raw object can be as wide as the raw chain's spacing; a clump that wide is refined,
    # not passed through as oversize.
    args = parse("--refine", *argv)
    q = example.refine_parameters(0.25, args, 263.0)
    assert q["object_size"] >= example.nuclei_parameters(0.25, args)["spacing"]


@pytest.mark.parametrize("min_area", ["5", "10"])
def test_refine_piece_area_not_below_the_minimum_area(parse, example, min_area):
    # A piece below the stage's minimumAreaPx would be dropped, not merged back.
    args = parse("--refine", "--min-area-um2", min_area)
    q = example.refine_parameters(0.25, args, 263.0)
    assert q["minimum_piece_area"] >= q["minimum_area"]


# --- --seeds blob (design 2026-12-30-blob-seeds-example) ---

_FIXED = ("pixel.threshold_fixed", {"value": 0.3, "direction": "Above"})
_HEAD = ["pixel.stain_deconvolution", "pixel.gaussian_blur"]


def _names(definition):
    return [name for name, _ in definition.pipeline.operations]


def test_seeds_defaults(parse):
    args = parse()
    assert args.seeds == "distance" and args.seed_floor is None


def test_seed_floor_needs_blob(example, blob_slide, tmp_path, capsys):
    with pytest.raises(SystemExit) as exc:
        example.main([str(blob_slide), "--workspace", str(tmp_path / "ws"), "--out", str(tmp_path / "out"),
                      "--seed-floor", "0.1"])
    assert exc.value.code == 2
    assert "--seed-floor needs --seeds blob" in capsys.readouterr().err
    assert not (tmp_path / "ws").exists()


def test_seed_floor_not_negative(parse, capsys):
    with pytest.raises(SystemExit) as exc:
        parse("--seeds", "blob", "--seed-floor", "-1")
    assert exc.value.code == 2
    assert "--seed-floor must not be negative" in capsys.readouterr().err


@pytest.mark.parametrize("value", ["nan", "inf", "x"])
def test_seed_floor_is_a_finite_number(parse, capsys, value):
    with pytest.raises(SystemExit) as exc:
        parse("--seeds", "blob", "--seed-floor", value)
    assert exc.value.code == 2
    assert "--seed-floor" in capsys.readouterr().err


def test_seed_parameters_at_quarter_micron(example, parse):
    # d = 3 um at 0.25 um: r = 6 level pixels. The largest nucleus size plays no part.
    args = parse("--seeds", "blob", "--seed-floor", "0.2")
    s = example.seed_parameters(0.25, args, "brightfield")
    assert s["sigma_min"] == pytest.approx(2.52) and s["sigma_max"] == pytest.approx(4.2)
    assert s["scales"] == 3 and s["minimum_distance"] == 3 and s["minimum_value"] == 0.2
    assert s["halo"] == 3 + 13 + 3
    wide = parse("--seeds", "blob", "--seed-floor", "0.2", "--max-nucleus-size-um", "35")
    assert example.seed_parameters(0.25, wide, "brightfield") == s
    assert example.seed_parameters(0.25, parse("--seeds", "blob"), "brightfield")["minimum_value"] == 0.0


def test_seed_parameters_at_the_smallest_sizes(example, parse):
    # r is at least 2, so the sigmas never come closer than 0.84 and 1.4.
    args = parse("--seeds", "blob", "--nucleus-diameter-um", "1", "--max-nucleus-size-um", "1")
    s = example.seed_parameters(1.0, args, "brightfield")
    assert s["sigma_min"] == pytest.approx(0.84) and s["sigma_max"] == pytest.approx(1.4)
    assert s["scales"] == 3 and s["minimum_distance"] == 1


def test_blob_definitions_brightfield(example, parse):
    args = parse("--seeds", "blob")
    mask = example.mask_stage(None, 0.25, args, "brightfield", None, _FIXED)
    seeds = example.seeds_stage(None, 0.25, args, "brightfield", None)
    nuclei = example.nuclei_stage(None, 0.25, args, "brightfield", None, _FIXED, seeds="blob")
    assert _names(mask) == _HEAD + ["pixel.threshold_fixed", "pixel.fill_holes", "pixel.morph_open",
                                    "pixel.remove_large_objects", "segment.connected_components"]
    assert _names(seeds) == _HEAD + ["pixel.blob_response", "segment.local_maxima"]
    ops = dict(seeds.pipeline.operations)
    assert ops["pixel.blob_response"] == {"sigmaMinPx": pytest.approx(2.52), "sigmaMaxPx": pytest.approx(4.2),
                                          "scales": 3, "polarity": "Bright"}
    assert ops["segment.local_maxima"] == {"minimumDistancePx": 3, "minimumValue": 0.0}
    assert _names(nuclei) == _HEAD + ["pixel.math", "segment.watershed"]
    ops = dict(nuclei.pipeline.operations)
    assert ops["pixel.math"] == {"operation": "Multiply", "operand": "Auxiliary",
                                 "auxiliaryName": "mask", "outputType": "Float32"}
    assert ops["segment.watershed"] == {
        "markers": "AuxiliaryRaster", "auxiliaryName": "seeds", "unreachedForeground": "Drop",
        "minimumMarkerDistancePx": 3, "maximumMarkerSpacingPx": 60, "minimumAreaPx": 80,
        "measurements": "Area,Perimeter"}
    content = example.LayerRasterContent
    assert nuclei.reads_layers_as_raster == {"mask": (example.MASK, content.MEMBERSHIP),
                                             "seeds": (example.SEEDS, content.OBJECT_ANCHOR)}
    assert mask.writes_layers == (example.MASK,) and seeds.writes_layers == (example.SEEDS,)
    assert mask.restrict_to_layer == seeds.restrict_to_layer == nuclei.restrict_to_layer == example.TISSUE


def test_blob_definitions_fluorescence(example, parse):
    args = parse("--mode", "fluorescence", "--seeds", "blob")
    threshold = example.resolve_threshold(args, "fluorescence", "uint16", 0.5)
    mask = example.mask_stage(None, 0.5, args, "fluorescence", 2, threshold)
    seeds = example.seeds_stage(None, 0.5, args, "fluorescence", 2)
    nuclei = example.nuclei_stage(None, 0.5, args, "fluorescence", 2, threshold, seeds="blob")
    assert _names(mask) == ["pixel.gaussian_blur", "pixel.threshold_adaptive", "pixel.fill_holes",
                            "pixel.morph_open", "pixel.remove_large_objects", "segment.connected_components"]
    assert _names(seeds) == ["pixel.gaussian_blur", "pixel.blob_response", "segment.local_maxima"]
    assert dict(seeds.pipeline.operations)["pixel.blob_response"]["polarity"] == "Bright"
    assert _names(nuclei) == ["pixel.gaussian_blur", "pixel.math", "segment.watershed"]
    for definition in (mask, seeds, nuclei):
        assert json.loads(definition.pipeline.to_json())["channels"] == [2]


@pytest.mark.parametrize("mode, channel, head, spacing", [
    ("brightfield", None, [("pixel.stain_deconvolution", {})], 60),
    ("fluorescence", 2, [], 180)])
def test_distance_mode_definitions_unchanged(example, parse, mode, channel, head, spacing):
    nuclei = example.nuclei_stage(None, 0.25, parse(), mode, channel, _FIXED)
    assert nuclei.pipeline.operations == head + [
        ("pixel.gaussian_blur", {"sigma": 1.0}),
        _FIXED,
        ("pixel.fill_holes", {"maximumHoleSizePx": 12}),
        ("pixel.morph_open", {"shape": "Ellipse", "elementWidth": 9, "elementHeight": 9, "iterations": 1}),
        ("pixel.remove_large_objects", {"maximumObjectSizePx": spacing}),
        ("pixel.distance_transform", {"maximumDistancePx": 31}),
        ("segment.watershed", {"minimumMarkerDistancePx": 3, "maximumMarkerSpacingPx": spacing,
                               "minimumMarkerValue": pytest.approx(1.8), "minimumAreaPx": 80,
                               "measurements": "Area,Perimeter"})]
    assert not nuclei.reads_layers_as_raster
    assert nuclei.writes_layers == (example.NUCLEI,) and nuclei.restrict_to_layer == example.TISSUE


def test_stage_halos_by_mode(example, parse):
    args = parse("--seeds", "blob")
    halos = example.stage_halos(0.25, args, "brightfield", _FIXED)
    # nuclei: blur 3, watershed 4 x 60 + 1 (with unreachedForeground Drop).
    assert halos == {example.MASK: 83, example.SEEDS: 19, example.NUCLEI: 244}
    distance = parse()
    assert example.stage_halos(0.25, distance, "brightfield", _FIXED) == {
        example.NUCLEI: example.chain_halo_px(0.25, distance, "brightfield", _FIXED)}
    refined = example.stage_halos(0.25, parse("--seeds", "blob", "--refine"), "brightfield", _FIXED)
    assert list(refined) == [example.MASK, example.SEEDS, example.RAW]


# --- the declumping controls (design 2026-12-30-declumping-controls) ---

def test_declumping_defaults(parse):
    args = parse()
    assert args.blur_sigma_px == 1.0 and args.marker_distance_um is None


@pytest.mark.parametrize("option, value, message", [
    ("--blur-sigma-px", "0", "--blur-sigma-px must be greater than 0"),
    ("--blur-sigma-px", "-1", "--blur-sigma-px must be greater than 0"),
    ("--blur-sigma-px", "nan", "must be a finite number"),
    ("--marker-distance-um", "0", "--marker-distance-um must be greater than 0"),
    ("--marker-distance-um", "inf", "must be a finite number"),
    ("--marker-distance-um", "x", "not a number")])
def test_declumping_option_ranges(parse, capsys, option, value, message):
    with pytest.raises(SystemExit) as exc:
        parse(option, value)
    assert exc.value.code == 2
    assert message in capsys.readouterr().err


def test_marker_distance_option_sets_the_pixel_distance(example, parse):
    # 0.25 um/px, diameter 3 um: r = 6, default int(0.6 * 6) = 3.
    assert example.nuclei_parameters(0.25, parse(), "brightfield")["marker_distance"] == 3
    p = example.nuclei_parameters(0.25, parse("--marker-distance-um", "1.5"), "brightfield")
    assert p["marker_distance"] == 6 and p["opening_radius"] == 7
    # Below one pixel it is one pixel.
    p = example.nuclei_parameters(0.25, parse("--marker-distance-um", "0.1"), "brightfield")
    assert p["marker_distance"] == 1


@pytest.mark.parametrize("mode, channel", [("brightfield", None), ("fluorescence", 2)])
def test_blur_sigma_option_reaches_every_blur(example, parse, mode, channel):
    args = parse("--blur-sigma-px", "2.5")
    stages = [example.nuclei_stage(None, 0.25, args, mode, channel, _FIXED),
              example.nuclei_stage(None, 0.25, args, mode, channel, _FIXED, seeds="blob"),
              example.mask_stage(None, 0.25, args, mode, channel, _FIXED),
              example.seeds_stage(None, 0.25, args, mode, channel)]
    for stage in stages:
        blurs = [p for n, p in stage.pipeline.operations if n == "pixel.gaussian_blur"]
        assert blurs == [{"sigma": 2.5}]


def test_blur_sigma_option_leaves_the_refinement_stage(example, parse):
    args = parse("--blur-sigma-px", "2.5", "--refine")
    refine = example.refine_stage(None, 0.25, args, 100.0)
    assert dict(refine.pipeline.operations)["pixel.gaussian_blur"] == {"sigma": 1.0}


def test_blur_sigma_option_reaches_every_halo(example, parse):
    # The blur's halo is ceil(3 sigma): 8 px at 2.5, 3 px at the default 1.
    wide = ("--blur-sigma-px", "2.5")
    assert (example.chain_halo_px(0.25, parse(*wide), "brightfield", _FIXED)
            == example.chain_halo_px(0.25, parse(), "brightfield", _FIXED) + (8 - 3))
    assert (example.seed_parameters(0.25, parse(*wide), "brightfield")["halo"]
            == 8 + math.ceil(3 * 0.7 * 6) + 3)
    assert example.stage_halos(0.25, parse("--seeds", "blob", *wide), "brightfield", _FIXED) == {
        example.MASK: 83 + 5, example.SEEDS: 19 + 5, example.NUCLEI: 244 + 5}


@pytest.mark.parametrize("mode, channel", [("brightfield", None), ("fluorescence", 2)])
def test_marker_distance_option_reaches_both_seed_modes(example, parse, mode, channel):
    args = parse("--marker-distance-um", "1.5", "--seeds", "blob")
    for seeds in ("distance", "blob"):
        nuclei = example.nuclei_stage(None, 0.25, args, mode, channel, _FIXED, seeds=seeds)
        assert dict(nuclei.pipeline.operations)["segment.watershed"]["minimumMarkerDistancePx"] == 6
    mask = dict(example.mask_stage(None, 0.25, args, mode, channel, _FIXED).pipeline.operations)
    assert mask["pixel.morph_open"]["elementWidth"] == mask["pixel.morph_open"]["elementHeight"] == 15
    seeds = dict(example.seeds_stage(None, 0.25, args, mode, channel).pipeline.operations)
    assert seeds["segment.local_maxima"]["minimumDistancePx"] == 6
    q = example.seed_parameters(0.25, args, mode)
    assert q["minimum_distance"] == 6 and q["halo"] == 3 + 13 + 6
    # The refinement stage keeps its own distance.
    assert (example.refine_parameters(0.25, args, 100.0)["marker_distance"]
            == example.refine_parameters(0.25, parse(), 100.0)["marker_distance"])


def test_tile_follows_the_widest_halo(example, large_stained_slide, tmp_path, capsys):
    """With a 35 um largest nucleus only the nuclei stage's halo asks for a tile below the
    1024 px maximum: 2048 - 2 x 564."""
    example.main([str(large_stained_slide), "--workspace", str(tmp_path / "ws"), "--out", str(tmp_path / "out"),
                  "--pixel-size-um", "0.25", "--max-nucleus-size-um", "35", "--seeds", "blob",
                  "--hematoxylin-threshold", "0.3"])
    assert ("tile: 920 px (halos: nuclei_mask 163, nuclei_seeds 19, nuclei 564 px)"
            in capsys.readouterr().out.splitlines())
    assert example.tile_size_px(163) == example.tile_size_px(19) == 1024


def test_blob_halos_match_the_library(example, large_stained_slide, tmp_path, capsys):
    """After a blob run, each stage is run again under a memory ceiling no tile fits, and the
    library's refusal names the side of a tile grown by the stage's halo. The diameter is the
    discs' own, 8 um: at the default 3 um the blob scales are too small for them, and each disc
    is cut into 3 nuclei (measured)."""
    from slideio_processor import Configuration, Workspace
    from slideio_processor.errors import StageError

    argv = [str(large_stained_slide), "--workspace", str(tmp_path / "ws"), "--out", str(tmp_path / "out"),
            "--pixel-size-um", "0.25", "--seeds", "blob", "--hematoxylin-threshold", "0.3",
            "--nucleus-diameter-um", "8"]
    example.main(argv)
    assert "tile: 1024 px (halos: nuclei_mask 115, nuclei_seeds 46, nuclei 244 px)" in capsys.readouterr().out
    assert len(_features(tmp_path / "out" / "nuclei.geojson")) == 16

    halos = example.stage_halos(0.25, example.build_parser().parse_args(argv), "brightfield", _FIXED)
    configuration = Configuration(tile_size=(256, 256), tile_size_from_slide=False,
                                  memory_ceiling_bytes=1 << 20)
    with Workspace.open(tmp_path / "ws", configuration=configuration) as ws:
        for name in (example.NUCLEI, example.SEEDS, example.MASK):   # a refused stage blocks those after it
            side = 256 + 2 * halos[name]
            with pytest.raises(StageError, match=rf"\({side} x {side} with the chain's halo\)"):
                ws.run_stage(name)


@pytest.fixture
def touching_slide(tmp_path):
    """A 1200x1200 RGB PNG at 72 dpi (so the script assumes 0.25 um per pixel): a pink tissue
    square, eight separate nuclei (y 200) and four pairs of touching ones (y 600). A nucleus is
    a dark Gaussian dome, 4 px wide (sigma), on a paler plateau: a control is one dome at the
    centre of a disc of radius 12 px, a pair is one disc of radius 16 px with domes at x -7 and
    +7 px. The pair's outline has no neck, so only the intensity tells its two nuclei apart.
    Hematoxylin optical density after deconvolution and the 1 px blur, measured: tissue 0.056,
    plateau 0.36, dome peak 0.83, the valley between a pair's domes 0.48; at a threshold of 0.3
    a pair is one object."""
    import numpy as np
    from PIL import Image

    size = 1200
    image = np.full((size, size, 3), 255.0)
    image[50:1150, 50:1150] = (240, 190, 215)
    yy, xx = np.mgrid[0:size, 0:size]
    weight = np.zeros((size, size))      # of the dome colour; the darker dome where two overlap
    nuclei = [(150 + 120 * i, 200, 12, (0,)) for i in range(8)]
    nuclei += [(200 + 250 * i, 600, 16, (-7, 7)) for i in range(4)]
    for cx, cy, radius, domes in nuclei:
        inside = np.hypot(xx - cx, yy - cy) <= radius
        image[inside] = (150, 110, 180)
        for dx in domes:
            dome = np.exp(-((xx - cx - dx) ** 2 + (yy - cy) ** 2) / (2 * 4 ** 2))
            weight = np.maximum(weight, np.where(inside, dome, 0))
    weight = weight[..., None]
    image = image * (1 - weight) + np.array((70, 40, 120)) * weight
    path = tmp_path / "touching.png"
    Image.fromarray(np.rint(image).astype(np.uint8)).save(path, dpi=(72, 72))
    return path


def _distance_argv(slide, tmp_path, *extra):
    # 5 um is 20 px at the assumed 0.25 um: r = 10, and the largest blob scale is 7 px.
    return [str(slide), "--workspace", str(tmp_path / "ws"), "--out", str(tmp_path / "out"),
            "--nucleus-diameter-um", "5", "--hematoxylin-threshold", "0.3", *extra]


def _seeds_argv(slide, tmp_path, *extra):
    return _distance_argv(slide, tmp_path, "--seeds", "blob", *extra)


def _pair_areas(features):
    """The areas of the nuclei in the row of pairs, by pair, each from left to right."""
    pairs = [[] for _ in range(4)]
    for feature in features:
        assert feature["geometry"]["type"] == "Polygon"
        ring = feature["geometry"]["coordinates"][0]
        xs, ys = [x for x, _ in ring], [y for _, y in ring]
        x, y = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
        if abs(y - 600) < 20:
            pairs[round((x - 200) / 250)].append((x, feature["properties"]["measurements"]["area"]))
    return [[area for _, area in sorted(pair)] for pair in pairs]


def _pipeline_stages(tmp_path):
    with open(tmp_path / "out" / "nuclei_pipeline.json", encoding="utf-8") as f:
        return [s["stage"] for s in json.load(f)["stages"]]


def test_distance_seeding_merges_the_pairs(example, touching_slide, tmp_path):
    example.main(_distance_argv(touching_slide, tmp_path))
    features = _features(tmp_path / "out" / "nuclei.geojson")
    assert len(features) == 12                                # the 8 controls and one per pair
    assert _pair_areas(features) == [[719]] * 4               # measured


def test_blob_seeding_splits_the_pairs(example, touching_slide, tmp_path, capsys):
    example.main(_seeds_argv(touching_slide, tmp_path))
    printed = capsys.readouterr().out
    # Measured: one seed per nucleus (16) and 4 in the tissue outside the mask, which make no
    # nucleus.
    assert "stage nuclei_mask: 12 objects written" in printed
    assert "stage nuclei_seeds: 20 objects written" in printed
    assert "16 nuclei" in printed.splitlines()
    assert "dropped" not in printed
    features = _features(tmp_path / "out" / "nuclei.geojson")
    assert len(features) == 16
    # Measured: 374 and 345 px in every pair, which add up to the 719 px object distance
    # seeding gives. The cut is at the valley, so neither half is a sliver.
    for halves in _pair_areas(features):
        assert len(halves) == 2 and sum(halves) == 719
        assert min(halves) > 0.8 * max(halves)
    assert _pipeline_stages(tmp_path) == ["tissue", "nuclei_mask", "nuclei_seeds", "nuclei"]


def test_seed_floor_suppresses_all_seeds(example, touching_slide, tmp_path, capsys):
    from slideio_processor import Workspace

    example.main(_seeds_argv(touching_slide, tmp_path, "--seed-floor", "1000"))
    printed = capsys.readouterr().out
    assert "stage nuclei_seeds: 0 objects written" in printed
    dropped = re.search(r"^stage nuclei: 0 objects written, (\d+) pixels dropped$", printed, re.MULTILINE)
    assert dropped
    with Workspace.open_read_only(tmp_path / "ws") as ws:
        mask_area = sum(o.measurements["area"] for o in ws.objects(layer="nuclei_mask"))
    assert int(dropped.group(1)) == mask_area > 0             # the whole mask, 5876 px measured
    assert "0 nuclei" in printed.splitlines()
    assert _features(tmp_path / "out" / "nuclei.geojson") == []


def test_seeds_mode_switch_in_one_workspace(example, touching_slide, tmp_path):
    """The stages' order in the file is checked on fresh workspaces only: in a reused one the
    nuclei stage may be listed before the mask and seeds declared after it."""
    out = tmp_path / "out" / "nuclei.geojson"
    blob = {"tissue", "nuclei_mask", "nuclei_seeds", "nuclei"}
    for argv, count, stages in ((_seeds_argv, 16, blob), (_distance_argv, 12, {"tissue", "nuclei"}),
                                (_seeds_argv, 16, blob)):
        example.main(argv(touching_slide, tmp_path))
        assert len(_features(out)) == count
        listed = _pipeline_stages(tmp_path)
        assert set(listed) == stages and len(listed) == len(stages)


def test_seeds_mode_switch_from_distance(example, touching_slide, tmp_path):
    # The nuclei stage exists before the layers it reads in blob mode do.
    example.main(_distance_argv(touching_slide, tmp_path))
    example.main(_seeds_argv(touching_slide, tmp_path))
    assert len(_features(tmp_path / "out" / "nuclei.geojson")) == 16
    assert set(_pipeline_stages(tmp_path)) == {"tissue", "nuclei_mask", "nuclei_seeds", "nuclei"}


def test_blob_rerun_is_up_to_date(example, touching_slide, tmp_path, capsys):
    example.main(_seeds_argv(touching_slide, tmp_path))
    capsys.readouterr()
    example.main(_seeds_argv(touching_slide, tmp_path))
    printed = capsys.readouterr().out.splitlines()
    for name in ("tissue", "nuclei_mask", "nuclei_seeds", "nuclei"):
        assert f"stage {name}: up to date" in printed
    assert "16 nuclei" in printed


def test_blob_with_refine_runs(example, touching_slide, tmp_path, capsys):
    example.main(_seeds_argv(touching_slide, tmp_path, "--refine", "--neck-ratio", "1"))
    # Measured. The nuclei are of similar size, so none is a clump for refinement to split.
    assert ("refinement: 16 raw -> 16 nuclei: 0 removed, 0 added by splits, 0 kept whole, 0 oversize"
            in capsys.readouterr().out.splitlines())
    assert len(_features(tmp_path / "out" / "nuclei.geojson")) == 16
    assert len(_features(tmp_path / "out" / "nuclei_raw.geojson")) == 16
    assert _pipeline_stages(tmp_path) == ["tissue", "nuclei_mask", "nuclei_seeds", "nuclei_raw", "nuclei"]


def _stage_operations(tmp_path, stage):
    """The parameters of the stage's operations, by name, from the pipeline file."""
    with open(tmp_path / "out" / "nuclei_pipeline.json", encoding="utf-8") as f:
        stages = {s["stage"]: s for s in json.load(f)["stages"]}
    return {op["name"]: op["parameters"] for op in stages[stage]["pipeline"]["operations"]}


@pytest.mark.parametrize("sigma, count", [("1", 20), ("2", 12)])
def test_blur_sigma_changes_the_split(example, clumped_slide, tmp_path, sigma, count):
    """On clumped_slide: no blur from 0.5 to 3 px changes touching_slide's count in distance
    mode. At the default marker distance none changes this slide's either, so the distance is
    1.8 um (7 px), where the default blur finds the three discs of each line (8 + 4 x 3) and
    2 px leaves each line whole (8 + 4). Measured."""
    example.main(_refine_argv(clumped_slide, tmp_path, "--marker-distance-um", "1.8", "--blur-sigma-px", sigma))
    assert len(_features(tmp_path / "out" / "nuclei.geojson")) == count
    assert _stage_operations(tmp_path, "nuclei")["pixel.gaussian_blur"] == {"sigma": float(sigma)}


@pytest.mark.parametrize("option, count, distance", [
    ((), 12, 10), (("--marker-distance-um", "1.8"), 20, 7)])
def test_marker_distance_changes_the_split(example, clumped_slide, tmp_path, option, count, distance):
    """On clumped_slide: the one distance that changes touching_slide's count does it through
    the opening (the next test). The default here is int(0.6 x 18) = 10 px. Measured."""
    example.main(_refine_argv(clumped_slide, tmp_path, *option))
    assert len(_features(tmp_path / "out" / "nuclei.geojson")) == count
    assert _stage_operations(tmp_path, "nuclei")["segment.watershed"]["minimumMarkerDistancePx"] == distance


def test_marker_distance_widens_the_opening(example, touching_slide, tmp_path):
    # 2.5 um is 10 px, so the opening is 2 (10 + 1) + 1 = 23 px wide: it removes the 8 controls,
    # 21 px wide in the default run, and keeps the 4 pairs, each still one object. Measured.
    example.main(_distance_argv(touching_slide, tmp_path, "--marker-distance-um", "2.5"))
    features = _features(tmp_path / "out" / "nuclei.geojson")
    assert len(features) == 4
    assert _pair_areas(features) == [[699]] * 4
    assert _stage_operations(tmp_path, "nuclei")["pixel.morph_open"]["elementWidth"] == 23


@pytest.mark.parametrize("option, count", [
    ((), 48), (("--blur-sigma-px", "2"), 16), (("--marker-distance-um", "1.5"), 16)])
def test_declumping_options_join_a_cut_nucleus(example, large_stained_slide, tmp_path, option, count):
    """At the default diameter, 3 um, blob seeding cuts each of the 16 discs, 8 um wide, into
    3 objects; either option alone gives one object per disc. Measured."""
    example.main([str(large_stained_slide), "--workspace", str(tmp_path / "ws"), "--out", str(tmp_path / "out"),
                  "--pixel-size-um", "0.25", "--seeds", "blob", "--hematoxylin-threshold", "0.3", *option])
    assert len(_features(tmp_path / "out" / "nuclei.geojson")) == count
