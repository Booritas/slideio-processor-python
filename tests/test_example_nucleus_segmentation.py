"""The threshold choice of examples/nucleus_segmentation.py."""
import importlib.util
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
    with pytest.raises(SystemExit):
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
    with pytest.raises(SystemExit):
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


@pytest.mark.parametrize("method", ["fixed", "otsu", "multi-otsu", "percentile", "adaptive"])
def test_runs_end_to_end_on_blob_slide(example, blob_slide, tmp_path, method):
    argv = [str(blob_slide), "--workspace", str(tmp_path / "ws"), "--out", str(tmp_path / "out"),
            "--pixel-size-um", "1.0", "--threshold-method", method]
    if method == "fixed":
        argv += ["--hematoxylin-threshold", "0.3"]
    example.main(argv)
    assert (tmp_path / "out" / "nuclei.geojson").is_file()
