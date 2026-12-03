"""The threshold choice of examples/nucleus_segmentation.py."""
import importlib.util
import json
import os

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
