"""examples/ihc_scoring.py on a synthetic H-DAB picture."""
import csv
import importlib.util
import os

import pytest
import slideio

from slideio_processor import Workspace

_EXAMPLE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "examples", "ihc_scoring.py")


@pytest.fixture(scope="module")
def example():
    spec = importlib.util.spec_from_file_location("ihc_scoring_example", _EXAMPLE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def parse(example):
    parser = example.build_parser()

    def _parse(*argv):
        return parser.parse_args(["slide.svs", "--workspace", "ws", "--out", "out", *argv])
    return _parse


@pytest.fixture
def ihc_slide(tmp_path):
    """A 600x600 RGB PNG: white, a pale 500x500 tissue square and 25 nuclei of radius 6 px
    on a 5x5 grid: the 13 with i + j even blue (hematoxylin), the 12 others brown (DAB)."""
    from PIL import Image, ImageDraw

    image = Image.new("RGB", (600, 600), (255, 255, 255))
    draw = ImageDraw.Draw(image)
    draw.rectangle((50, 50, 549, 549), fill=(240, 190, 215))
    for i in range(5):
        for j in range(5):
            cx, cy = 100 + 100 * i, 100 + 100 * j
            fill = (70, 40, 120) if (i + j) % 2 == 0 else (110, 60, 20)
            draw.ellipse((cx - 6, cy - 6, cx + 6, cy + 6), fill=fill)
    path = tmp_path / "ihc.png"
    image.save(path)
    return path


def _argv(slide, tmp_path, *more):
    return [str(slide), "--workspace", str(tmp_path / "ws"), "--out", str(tmp_path / "out"),
            "--pixel-size-um", "1.0", *more]


def test_runs_end_to_end_and_scores(example, ihc_slide, tmp_path, capsys):
    summary = example.main(_argv(ihc_slide, tmp_path))
    assert summary["cells"] == 25 and summary["unclassified"] == 0 and summary["positive"] == 12
    assert summary["positivity"] == pytest.approx(12 / 25) and summary["counts"] == [13, 0, 0, 12]
    assert summary["hScore"] == pytest.approx(144.0) and summary["allred"] == 7  # H = 100 * (12 * 3) / 25 = 144; Allred = proportion 4 (48 %) + intensity 3 = 7
    lines = capsys.readouterr().out.splitlines()
    for line in ("negative: 13 cells", "weak: 0 cells", "moderate: 0 cells", "strong: 12 cells", "cells: 25",
                 "positive: 12", "positivity: 48.0%", "h_score: 144.0", "allred: 7"):
        assert line in lines
    for name in ("cells.geojson", "cells.csv", "tissue.csv", "ihc_pipeline.json"):
        assert (tmp_path / "out" / name).exists()


def test_tissue_csv_carries_the_scores(example, ihc_slide, tmp_path):
    example.main(_argv(ihc_slide, tmp_path))
    with open(tmp_path / "out" / "tissue.csv", encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(line for line in f if not line.startswith("#")))
    assert len(rows) == 1
    assert float(rows[0]["score/ki67.cells"]) == 25 and float(rows[0]["score/ki67.positive"]) == 12


def test_rerun_with_new_cutoffs_rescores_only(example, ihc_slide, tmp_path, capsys):
    example.main(_argv(ihc_slide, tmp_path))
    capsys.readouterr()
    summary = example.main(_argv(ihc_slide, tmp_path, "--cutoffs", "5,6,7"))
    out = capsys.readouterr().out
    for stage in ("tissue", "nuclei", "cells"):
        assert f"stage {stage}: up to date" in out
    # the object stages write no objects; what they annotated: the 25 cells, the one region
    assert "stage classify: 0 objects written, 25 objects annotated" in out.splitlines()
    assert "stage score: 0 objects written, 1 objects annotated" in out.splitlines()
    with Workspace.open(tmp_path / "ws") as ws:
        assert ws.stage("classify").counters["objectsAnnotated"] == 25
        assert ws.stage("score").counters["objectsAnnotated"] == 1  # the one tissue region
    assert summary["positive"] == 0 and summary["counts"] == [25, 0, 0, 0]


def test_counts_follow_the_stage(example, ihc_slide, tmp_path):
    example.main(_argv(ihc_slide, tmp_path))
    with Workspace.open(tmp_path / "ws") as ws:
        groups = ws.summarise(layer="cells", group_by=("labels_of", "classify"))["groups"]
    counts = {group["key"]["label"]: group["count"] for group in groups}
    assert sum(counts.values()) == 25 and counts["negative"] == 13


def test_pixel_size_warning_matches(example, tmp_path, capsys):
    """For a slide without a usable pixel size the script prints nucleus_segmentation.py's warning, from the
    helper the two examples share."""
    from PIL import Image

    nucleus = example.nucleus
    assert example.resolve_pixel_size is nucleus.resolve_pixel_size
    assert example.open_or_create_workspace is nucleus.open_or_create_workspace

    path = tmp_path / "plain.png"
    Image.new("RGB", (600, 600), (255, 255, 255)).save(path)
    example.main([str(path), "--workspace", str(tmp_path / "ws"), "--out", str(tmp_path / "out")])
    reported = slideio.open_slide(str(path), "GDAL").get_scene(0).resolution[0] * 1e6
    what = f"an implausible pixel size ({reported:g} um)" if reported > 0 else "no pixel size"
    assert (f"the slide reports {what}: assuming {nucleus.ASSUMED_PIXEL_UM} um; "
            "pass --pixel-size-um to set it") in capsys.readouterr().err.splitlines()


def test_refuses_a_non_rgb_scene(example, tmp_path):
    from PIL import Image

    path = tmp_path / "grey.png"
    Image.new("L", (64, 64), 128).save(path)
    with pytest.raises(SystemExit, match="RGB"):
        example.main(_argv(path, tmp_path))
    assert not (tmp_path / "ws").exists()


def _expand_cells(example, args, pixel_um=1.0):
    stage = example.cells_stage(None, pixel_um, args.cell_radius_um, 15.0,
                                args.cell_growth, args.cell_intensity_weight)
    return dict(stage.pipeline.operations)["segment.expand_cells"]


def test_distance_growth_definitions_unchanged(example, parse):
    # The whole dict: any other key or value would make the cells of an existing workspace stale.
    assert _expand_cells(example, parse()) == {
        "nuclei": "nuclei", "radiusPx": 3, "maximumNucleusSizePx": 15, "targetLayer": "cells",
        "measurements": "Area,Perimeter,Centroid,BoundingBox,IntensityMean,IntensityStdDev,"
                        "IntensityMin,IntensityMax,Shape,PlaneMean"}


def test_propagation_carries_the_weight(example, parse):
    p = _expand_cells(example, parse("--cell-growth", "propagation", "--cell-intensity-weight", "40"))
    assert p["growth"] == "Propagation" and p["intensityWeight"] == 40.0
    p = _expand_cells(example, parse("--cell-growth", "propagation", "--cell-intensity-weight", "0"))
    assert p["intensityWeight"] == 0.0


_UNIT = "(pixels per unit of hematoxylin optical density)"


@pytest.mark.parametrize("argv, message", [
    (["--cell-growth", "propagation"],
     f"--cell-intensity-weight is required with --cell-growth propagation {_UNIT}"),
    (["--cell-intensity-weight", "40"],
     f"--cell-intensity-weight applies only with --cell-growth propagation {_UNIT}"),
    (["--cell-growth", "propagation", "--cell-intensity-weight", "-1"], "not negative"),
    (["--cell-growth", "propagation", "--cell-intensity-weight", "nan"], "finite"),
    (["--cell-growth", "propagation", "--cell-intensity-weight", "inf"], "finite"),
    (["--cell-growth", "sideways"], "invalid choice"),
])
def test_growth_options_refused(example, capsys, argv, message):
    with pytest.raises(SystemExit) as e:
        example.main(["slide.svs", "--workspace", "ws", "--out", "out", *argv])
    assert e.value.code == 2 and message in capsys.readouterr().err
