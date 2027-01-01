"""examples/ihc_scoring.py on a synthetic H-DAB picture."""
import csv
import importlib.util
import json
import os
import re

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


def _expand_cells(example, args, pixel_um=1.0, membrane_width_px=None, membrane_threshold=None):
    stage = example.cells_stage(None, pixel_um, args.cell_radius_um, 15.0,
                                args.cell_growth, args.cell_intensity_weight,
                                args.cell_intensity_ceiling, membrane_width_px=membrane_width_px,
                                membrane_threshold=membrane_threshold)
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


def test_propagation_carries_the_ceiling(example, parse):
    p = _expand_cells(example, parse(*_propagation(117, 0.051)))
    assert p["growth"] == "Propagation" and p["intensityWeight"] == 117.0
    assert p["intensityCeiling"] == 0.051
    for ceiling in (0.0, -0.05):  # any finite number is a ceiling, 0 included
        p = _expand_cells(example, parse(*_propagation(117, ceiling)))
        assert p["intensityCeiling"] == ceiling


def test_propagation_without_ceiling_omits_the_key(example, parse):
    assert "intensityCeiling" not in _expand_cells(example, parse(*_propagation(117)))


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
    (["--cell-growth", "distance", "--cell-intensity-ceiling", "0.05"],
     "--cell-intensity-ceiling applies only with --cell-growth propagation "
     "(hematoxylin optical density)"),
    (["--cell-growth", "propagation", "--cell-intensity-weight", "117",
      "--cell-intensity-ceiling", "nan"], "must be finite, in hematoxylin optical density"),
    (["--cell-growth", "propagation", "--cell-intensity-weight", "117",
      "--cell-intensity-ceiling", "inf"], "must be finite, in hematoxylin optical density"),
    # with "=", since argparse takes a separate -inf for an option
    (["--cell-growth", "propagation", "--cell-intensity-weight", "117",
      "--cell-intensity-ceiling=-inf"], "must be finite, in hematoxylin optical density"),
])
def test_growth_options_refused(example, capsys, argv, message):
    with pytest.raises(SystemExit) as e:
        example.main(["slide.svs", "--workspace", "ws", "--out", "out", *argv])
    assert e.value.code == 2 and message in capsys.readouterr().err


def test_membrane_width_carries_the_three_keys(example, parse):
    args = parse("--membrane-width-um", "1", "--cutoffs", "0.2,0.4,0.7")
    p = _expand_cells(example, args, membrane_width_px=4, membrane_threshold=args.membrane_threshold)
    assert p["membraneWidthPx"] == 4 and p["membranePlane"] == 1
    assert p["membraneThreshold"] == 0.15  # the default, not --cutoffs[0]
    args = parse("--membrane-width-um", "1", "--membrane-threshold", "0.3", "--cutoffs", "0.2,0.4,0.7")
    p = _expand_cells(example, args, membrane_width_px=4, membrane_threshold=args.membrane_threshold)
    assert p["membraneThreshold"] == 0.3
    args = parse("--membrane-width-um", "1", "--membrane-threshold", "0")
    p = _expand_cells(example, args, membrane_width_px=4, membrane_threshold=args.membrane_threshold)
    assert p["membraneThreshold"] == 0.0  # 0 is a threshold, not a missing one


def test_no_width_sends_no_membrane_key(example, parse):
    p = _expand_cells(example, parse())
    assert not {"membraneWidthPx", "membranePlane", "membraneThreshold"} & p.keys()


def test_membrane_width_px(example):
    assert example.membrane_width_px(1.0, 0.25) == 4
    assert example.membrane_width_px(0.1, 1.0) == 1     # never below 1
    assert example.membrane_width_px(8.0, 0.25) == 32   # the limit itself passes
    with pytest.raises(ValueError, match=r"--membrane-width-um 10 is 40 px at 0\.25 um per pixel; the limit is 32 px"):
        example.membrane_width_px(10.0, 0.25)


def test_membrane_compartment_grades_the_band(example):
    stage = example.classify_stage("membrane", [0.15, 0.4, 0.7])
    assert stage.object_rule.parameters["measurement"] == "membrane.plane.1.mean"


@pytest.mark.parametrize("argv, message", [
    (["--compartment", "membrane"],
     "--membrane-width-um is required with --compartment membrane (micrometres)"),
    # the default's own value, given explicitly
    (["--membrane-threshold", "0.15"],
     "--membrane-threshold applies only with --membrane-width-um (DAB optical density)"),
    (["--membrane-threshold", "0"],
     "--membrane-threshold applies only with --membrane-width-um (DAB optical density)"),
    (["--membrane-width-um", "0"], "must be positive and finite"),
    (["--membrane-width-um", "nan"], "must be positive and finite"),
    (["--membrane-width-um", "1", "--membrane-threshold", "nan"],
     "must be finite, in DAB optical density, got nan"),
])
def test_membrane_options_refused(example, capsys, argv, message):
    with pytest.raises(SystemExit) as e:
        example.main(["slide.svs", "--workspace", "ws", "--out", "out", *argv])
    assert e.value.code == 2 and message in capsys.readouterr().err


def test_refuses_a_membrane_over_the_limit(example, gap_slide, tmp_path, capsys):
    with pytest.raises(SystemExit) as e:
        example.main(_argv(gap_slide, tmp_path, "--membrane-width-um", "40"))
    assert e.value.code == 2
    assert ("--membrane-width-um 40 is 40 px at 1 um per pixel; the limit is 32 px"
            in capsys.readouterr().err)
    assert not (tmp_path / "ws").exists()


_GAP_NUCLEI = {"A": (60, 150), "B": (300, 400), "C": (326, 400)}
_TISSUE_H = 0.05115  # hematoxylin optical density of the tissue colour (240, 190, 215); white is 0
_GAP_RADIUS = 12
_RULE_WEIGHT = round(_GAP_RADIUS / (2 * _TISSUE_H))  # 117, the manual's rule with contrast h
_STOP_WEIGHT = round(2 * _GAP_RADIUS / _TISSUE_H)    # 469: one step into the white costs 24
_CEILING = 0.051                                     # the tissue's, as a user would write it


def _gap_picture(path, nucleus, blur=0):
    from PIL import Image, ImageDraw, ImageFilter

    image = Image.new("RGB", (600, 600), (255, 255, 255))
    draw = ImageDraw.Draw(image)
    draw.rectangle((50, 50, 549, 549), fill=(240, 190, 215))
    draw.rectangle((312, 380, 313, 420), fill=(255, 255, 255))
    for cx, cy in _GAP_NUCLEI.values():
        draw.ellipse((cx - 6, cy - 6, cx + 6, cy + 6), fill=nucleus)
    if blur:
        image = image.filter(ImageFilter.GaussianBlur(blur))
    image.save(path)
    return path


@pytest.fixture
def gap_slide(tmp_path):
    """A 600x600 RGB PNG: white, a tissue square from 50 to 549, a white line two pixels wide
    (x 312..313, y 380..420) and three nuclei of radius 6 px: A 4 px inside the left tissue
    edge, B and C either side of the line.

    The tissue's hematoxylin optical density h is 0.05115 (cytoplasm.plane.0.mean of a cell
    that holds no white pixel). The nuclei are a DAB brown (0.78 on plane 1) whose hematoxylin
    is the tissue's to 3e-6, so that only the white costs a path more than its length. The 3e-6
    still counts at the radius itself: a path of exactly 12 px across the rim is over the cap
    at these weights, and the pinned areas leave such pixels out.

    The nuclei stage finds each disc one pixel smaller at its four extremes: A is x 55..65,
    B 295..305, C 321..331, 93 pixels each."""
    return _gap_picture(tmp_path / "gap.png", (144, 86, 61))


def _gap_cells(example, slide, tmp_path, *more):
    """The cells of A, B and C by name: the rows of cells.csv, the measurements as numbers."""
    example.main(_argv(slide, tmp_path, "--cell-radius-um", str(_GAP_RADIUS), *more))
    with open(tmp_path / "out" / "cells.csv", encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(line for line in f if not line.startswith("#")))
    assert len(rows) == 3
    cells = {}
    for name, (cx, cy) in _GAP_NUCLEI.items():
        # the pixel size is 1 um, so centroid.x.um is in pixels
        row = min(rows, key=lambda r: (float(r["centroid.x.um"]) - cx) ** 2
                  + (float(r["centroid.y.um"]) - cy) ** 2)
        left = float(row["bbox_x"])
        cells[name] = {"left": left, "right": left + float(row["bbox_width"]),  # right: exclusive
                       "nucleus": float(row["nucleus.area"]),
                       "cytoplasm": float(row["cytoplasm.area"]),
                       "hematoxylin": float(row["cytoplasm.plane.0.mean"])}
    assert len({cell["left"] for cell in cells.values()}) == 3
    return cells


def _propagation(weight, ceiling=None):
    options = "--cell-growth", "propagation", "--cell-intensity-weight", str(weight)
    return options if ceiling is None else (*options, "--cell-intensity-ceiling", str(ceiling))


def test_distance_growth_reaches_into_the_white(example, gap_slide, tmp_path):
    cells = _gap_cells(example, gap_slide, tmp_path)
    assert [cell["nucleus"] for cell in cells.values()] == [93, 93, 93]
    assert cells["A"]["left"] == 43  # 55 - 12: 7 px into the white
    # x 313 is 8 px from both nuclei and goes to B, the smaller anchor: B holds the whole line
    assert cells["B"]["right"] == 314 and cells["C"]["left"] == 314
    assert [cell["cytoplasm"] for cell in cells.values()] == [816, 762, 741]  # cells.csv
    assert cells["C"]["hematoxylin"] == pytest.approx(_TISSUE_H, abs=1e-5)  # h: C holds no white
    assert cells["A"]["hematoxylin"] < 0.045  # 0.0434: 123 of the 816 pixels are white


@pytest.mark.parametrize("weight", [_STOP_WEIGHT, 1000])
def test_propagation_stops_at_the_edge_and_the_line(example, gap_slide, tmp_path, weight):
    cells = _gap_cells(example, gap_slide, tmp_path, *_propagation(weight))
    assert cells["A"]["left"] == 50  # the first tissue pixel
    assert cells["B"]["right"] == 312 and cells["C"]["left"] == 314  # nobody has the line
    # cells.csv, the same at both weights; A had 816 with distance growth, 162 more
    assert [cell["cytoplasm"] for cell in cells.values()] == [654, 679, 702]
    for cell in cells.values():  # not one white pixel in any cytoplasm
        assert cell["hematoxylin"] == pytest.approx(_TISSUE_H, abs=1e-5)


def test_propagation_rule_weight(example, gap_slide, tmp_path):
    assert _RULE_WEIGHT == 117 and _STOP_WEIGHT == 469
    cells = _gap_cells(example, gap_slide, tmp_path, *_propagation(_RULE_WEIGHT))
    # The step into the white costs sqrt(1 + (117 h)^2) = 6.07. A is at x 50 after 5 px, at 49
    # for 11.07, and 48 would cost 12.07: one pixel of white, where distance growth takes seven.
    assert cells["A"]["left"] == 49 and cells["A"]["right"] == 77
    assert cells["A"]["cytoplasm"] == 665  # cells.csv: 11 white pixels more than at 469
    # B reaches x 311 after 6 px, so the line would cost it 12.07 too; C is 7 px from x 314
    assert cells["B"]["left"] == 284 and cells["B"]["right"] == 312
    assert cells["C"]["left"] == 314 and cells["C"]["right"] == 343
    assert cells["B"]["cytoplasm"] == 679 and cells["C"]["cytoplasm"] == 702  # as at 469


def test_a_nucleus_touching_the_glass_grows_into_it_at_any_weight(example, tmp_path, monkeypatch):
    """A centred at x 55, detected at x 50..60: bare glass touches the outline above and below the
    drawn disc's rim at x 49. The step out of the nucleus is free of the extra cost and the glass
    is even, so the weight never counts: the cell holds 227 glass pixels, against 265 by
    distance."""
    def glass(cell):  # the glass is 0 on plane 0, the rest of the ring is at _TISSUE_H
        return cell["cytoplasm"] * (1 - cell["hematoxylin"] / _TISSUE_H)

    monkeypatch.setitem(_GAP_NUCLEI, "A", (55, 150))
    slide = _gap_picture(tmp_path / "touching.png", (144, 86, 61))
    a = _gap_cells(example, slide, tmp_path)["A"]
    assert a["left"] == 38 and a["cytoplasm"] == 816
    assert glass(a) == pytest.approx(265, abs=0.5)
    for weight in (_RULE_WEIGHT, _STOP_WEIGHT, 1000):
        a = _gap_cells(example, slide, tmp_path, *_propagation(weight))["A"]
        # Not 38: straight out lies the rim, and the step from it into the glass is charged. The
        # free step past it is a diagonal one, so x 39 costs 11.41 and x 38 would cost 12.41.
        assert a["nucleus"] == 93 and a["left"] == 39 and a["cytoplasm"] == 745
        assert glass(a) == pytest.approx(227, abs=0.5)

    # One pixel further right the step into the glass is charged, and the cell stops at it.
    monkeypatch.setitem(_GAP_NUCLEI, "A", (56, 150))
    beside = tmp_path / "beside"  # another slide needs another workspace
    beside.mkdir()
    slide = _gap_picture(beside / "beside.png", (144, 86, 61))
    a = _gap_cells(example, slide, beside, *_propagation(_STOP_WEIGHT))["A"]
    assert a["left"] == 50 and a["cytoplasm"] == 542


def test_a_soft_edge_at_the_glass_is_still_charged(example, tmp_path, monkeypatch):
    """The touching nucleus, blue and blurred by 1 px, with the ceiling: the stain fades into the
    glass over a few pixels, so there the weight does count."""
    monkeypatch.setitem(_GAP_NUCLEI, "A", (55, 150))
    slide = _gap_picture(tmp_path / "soft_touching.png", (70, 40, 120), blur=1)
    for weight, left, area in ((_RULE_WEIGHT, 43, 655), (_STOP_WEIGHT, 48, 534)):
        a = _gap_cells(example, slide, tmp_path, *_propagation(weight, _CEILING))["A"]
        assert a["left"] == left and a["cytoplasm"] == area


@pytest.mark.parametrize("weight, left, areas", [
    (_RULE_WEIGHT, 49, [631, 646, 669]), (_STOP_WEIGHT, 50, [621, 646, 669])])
def test_blue_nuclei_grow_like_brown_ones(example, tmp_path, weight, left, areas):
    """A blue nucleus is 0.92 in hematoxylin, 0.87 above the tissue, but the step out of it costs
    only its length: the boxes are those of the brown nuclei at the same weight.

    The areas (cells.csv) are 33 or 34 px smaller. The nuclei stage leaves out a one-pixel rim
    of each disc, still blue, and a step from the rim to the tissue is charged (102 at 117), so
    the paths go out only where the detected nucleus touches the tissue at a corner."""
    cells = _gap_cells(example, _gap_picture(tmp_path / "blue.png", (70, 40, 120)), tmp_path,
                       *_propagation(weight))
    assert [cell["nucleus"] for cell in cells.values()] == [93, 93, 93]
    assert cells["A"]["left"] == left and cells["A"]["right"] == 77
    assert cells["B"]["left"] == 284 and cells["B"]["right"] == 312
    assert cells["C"]["left"] == 314 and cells["C"]["right"] == 343
    assert [cell["cytoplasm"] for cell in cells.values()] == areas


def test_ceiling_leaves_the_gap_charged(example, gap_slide, tmp_path):
    """The white is paler than the ceiling and costs what it did: the cells stop where they do in
    test_propagation_rule_weight."""
    without = _gap_cells(example, gap_slide, tmp_path, *_propagation(_RULE_WEIGHT))
    # just above the tissue: no sample is over the ceiling, and nothing changes
    assert _gap_cells(example, gap_slide, tmp_path, *_propagation(_RULE_WEIGHT, 0.052)) == without

    cells = _gap_cells(example, gap_slide, tmp_path, *_propagation(_RULE_WEIGHT, _CEILING))
    assert cells["A"]["left"] == 49  # one pixel of white, as without the ceiling
    assert cells["B"]["right"] == 312 and cells["C"]["left"] == 314
    # 0.051 is just below the tissue's 0.05115, so the 3e-6 between nucleus and tissue is gone
    # too, and with it the reason the paths of exactly 12 px were over the cap: 11 px more each
    assert [cell["cytoplasm"] for cell in without.values()] == [665, 679, 702]
    assert [cell["cytoplasm"] for cell in cells.values()] == [676, 690, 713]


def test_ceiling_rescues_the_soft_edged_blue_nucleus(example, tmp_path):
    """The blue slide blurred by 1 px: the stain fades out over the pixels around the detected
    nucleus, no corner of it touches plain tissue, and that fall is charged. At the rule's weight
    the cell keeps 60 px of cytoplasm of the 816 distance growth gives it. A ceiling at the
    tissue's hematoxylin takes the charge away.

    The ceiling is the tissue's 0.051, not a reading from the distance run: on this slide
    cytoplasm.plane.0.mean is 0.071 to 0.081, raised by the soft edge inside the ring. The
    median reading, 0.078, is the last case."""
    slide = _gap_picture(tmp_path / "soft.png", (70, 40, 120), blur=1)
    distance = _gap_cells(example, slide, tmp_path)
    assert distance["A"]["cytoplasm"] == 816
    reading = sorted(cell["hematoxylin"] for cell in distance.values())[1]
    assert reading == pytest.approx(0.078, abs=5e-4)

    cells = _gap_cells(example, slide, tmp_path, *_propagation(_RULE_WEIGHT))
    assert cells["A"]["left"] == 53 and cells["A"]["right"] == 68  # the drawn disc is x 54..66
    for cell in cells.values():
        assert cell["nucleus"] == 93 and cell["cytoplasm"] == 60
        assert cell["hematoxylin"] > 0.3  # 0.365: mostly the nucleus's own fading stain

    # 706 against the sharp brown nucleus's 676 at this ceiling: the blur softens the tissue edge
    # too, and A goes to x 47 instead of 49. It also fills the white line to about 0.018, so that
    # its contrast is 0.033, not 0.051: this weight is below the rule's there, and B has
    # the line, as with distance growth.
    cells = _gap_cells(example, slide, tmp_path, *_propagation(_RULE_WEIGHT, _CEILING))
    assert [cell["cytoplasm"] for cell in cells.values()] == [706, 724, 713]
    assert cells["A"]["left"] == 47
    assert cells["B"]["right"] == 314 and cells["C"]["left"] == 314

    # At twice the weight nobody has the line, and the cells keep their size.
    cells = _gap_cells(example, slide, tmp_path, *_propagation(2 * _RULE_WEIGHT, _CEILING))
    assert [cell["cytoplasm"] for cell in cells.values()] == [661, 684, 709]
    assert cells["A"]["left"] == 50
    assert cells["B"]["right"] == 312 and cells["C"]["left"] == 314

    # The reading is too high here, and what lies between it and the tissue is still charged:
    # most of the cell is back, not all of it.
    cells = _gap_cells(example, slide, tmp_path, *_propagation(_RULE_WEIGHT, 0.078))
    assert cells["A"]["cytoplasm"] == 578


def test_mode_change_reruns_the_cells_stage(example, gap_slide, tmp_path, capsys):
    def run(*more):
        capsys.readouterr()
        cells = _gap_cells(example, gap_slide, tmp_path, *more)
        lines = capsys.readouterr().out.splitlines()
        with open(tmp_path / "out" / "ihc_pipeline.json", encoding="utf-8") as f:
            stages = {stage["stage"]: stage for stage in json.load(f)["stages"]}
        operations = {operation["name"]: operation["parameters"]
                      for operation in stages["cells"]["pipeline"]["operations"]}
        return cells, lines, operations["segment.expand_cells"]

    def assert_only_the_cells_reran(lines):
        assert "stage tissue: up to date" in lines and "stage nuclei: up to date" in lines
        assert "stage cells: 3 objects written" in lines
        assert "stage classify: 0 objects written, 3 objects annotated" in lines
        assert "stage score: 0 objects written, 1 objects annotated" in lines

    first, _, parameters = run()
    assert "growth" not in parameters and "intensityWeight" not in parameters

    cells, lines, parameters = run(*_propagation(_STOP_WEIGHT))
    assert_only_the_cells_reran(lines)
    assert parameters["growth"] == "Propagation" and parameters["intensityWeight"] == _STOP_WEIGHT
    assert "intensityCeiling" not in parameters
    assert cells["A"]["left"] == 50

    cells, lines, parameters = run(*_propagation(_STOP_WEIGHT, _CEILING))
    assert_only_the_cells_reran(lines)
    assert parameters["intensityWeight"] == _STOP_WEIGHT
    assert parameters["intensityCeiling"] == _CEILING
    assert cells["A"]["cytoplasm"] == 665  # 654 without the ceiling

    cells, lines, parameters = run()
    assert_only_the_cells_reran(lines)
    assert "growth" not in parameters and "intensityWeight" not in parameters
    assert cells == first


_RING_NUCLEI = {"A": (150, 300), "B": (300, 300), "C": (450, 300)}
_RING_RADIUS = 12


@pytest.fixture
def ring_slide(tmp_path):
    """A 600x600 RGB PNG: white, the gap slide's tissue square and three nuclei of radius 6 px in its
    DAB brown, 150 px apart, so that no cell touches another. Around A a full ring of the same brown,
    the pixels 14 to 16 px from the centre; around B its upper half (y above the centre's row);
    nothing around C.

    The cell radius counts from the nucleus's edge: at 12 px each cell is 35 px wide, 17 px either
    side of the centre's column, and a band of 3 px along its edge holds most of the ring. Tissue
    separates the ring from the nucleus. The nuclei stage finds each disc as in the gap slide, 93
    pixels."""
    from PIL import Image, ImageDraw

    brown = (144, 86, 61)
    image = Image.new("RGB", (600, 600), (255, 255, 255))
    draw = ImageDraw.Draw(image)
    draw.rectangle((50, 50, 549, 549), fill=(240, 190, 215))
    for cx, cy in _RING_NUCLEI.values():
        draw.ellipse((cx - 6, cy - 6, cx + 6, cy + 6), fill=brown)
    ring = [(dx, dy) for dx in range(-16, 17) for dy in range(-16, 17)
            if 14 ** 2 <= dx ** 2 + dy ** 2 <= 16 ** 2]
    for name, pixels in (("A", ring), ("B", [(dx, dy) for dx, dy in ring if dy < 0])):
        cx, cy = _RING_NUCLEI[name]
        for dx, dy in pixels:
            image.putpixel((cx + dx, cy + dy), brown)
    path = tmp_path / "ring.png"
    image.save(path)
    return path


def _ring_cells(example, slide, tmp_path, *more):
    """The cells of A, B and C by name: the rows of cells.csv, the measurements as numbers. The
    membrane's and the neighbours' are None where cells.csv has no such column or an empty field."""
    example.main(_argv(slide, tmp_path, "--cell-radius-um", str(_RING_RADIUS), *more))
    with open(tmp_path / "out" / "cells.csv", encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(line for line in f if not line.startswith("#")))
    assert len(rows) == 3

    def membrane(row, name):
        text = row.get(f"membrane.{name}", "")
        return float(text) if text else None

    def neighbours(row, name):
        # stage/measurement: the column without the stage is empty for what a rule asserts
        text = row.get(f"neighbours/neighbours.{name}", "")
        return float(text) if text else None

    cells = {}
    for name, (cx, cy) in _RING_NUCLEI.items():
        # the pixel size is 1 um, so centroid.x.um is in pixels
        row = min(rows, key=lambda r: (float(r["centroid.x.um"]) - cx) ** 2
                  + (float(r["centroid.y.um"]) - cy) ** 2)
        cells[name] = {"left": float(row["bbox_x"]),
                       "nucleus": float(row["nucleus.area"]),
                       "cytoplasm": float(row["cytoplasm.area"]),
                       "cytoplasm_dab": float(row["cytoplasm.plane.1.mean"]),
                       "membrane": membrane(row, "area"),
                       "membrane_dab": membrane(row, "plane.1.mean"),
                       "completeness": membrane(row, "completeness"),
                       "count": neighbours(row, "count"),
                       "touching": neighbours(row, "touching"),
                       "distance": neighbours(row, "distance.um"),
                       "centroid_distance": neighbours(row, "centroidDistance.um"),
                       "class": row["labels"]}
    assert len({cell["left"] for cell in cells.values()}) == 3
    return cells


def test_full_half_and_no_ring_completeness(example, ring_slide, tmp_path):
    plain = _ring_cells(example, ring_slide, tmp_path)
    assert [cell["cytoplasm"] for cell in plain.values()] == [816, 816, 816]
    assert "membrane." not in (tmp_path / "out" / "cells.csv").read_text(encoding="utf-8")

    cells = _ring_cells(example, ring_slide, tmp_path, "--membrane-width-um", "3")
    # 36 sectors of 10 degrees: A's ring stains them all, B's the 18 above the centre. C's band has
    # pixels in every sector and DAB in none: 0, not empty.
    assert [cell["completeness"] for cell in cells.values()] == [1.0, 0.5, 0.0]
    # The three cells have one shape, so the rings change no area.
    # A cell is a disc of radius ~17 px, 909 px: 93 nucleus, 816 cytoplasm, the outer 3 px (300) band.
    for name, cell in cells.items():
        assert [cell["nucleus"], cell["cytoplasm"], cell["membrane"]] == [93, 516, 300]
        # the band is taken out of the cytoplasm; the cell is as before
        assert (cell["nucleus"] + cell["cytoplasm"] + cell["membrane"]
                == plain[name]["nucleus"] + plain[name]["cytoplasm"])
    # DAB is 0.77727 in the brown and 0.09666 in the tissue. Brown pixels in the band of 300:
    # 180 of the full ring's 188, 88 of the half ring's 91, none of C.
    assert [cell["membrane_dab"] for cell in cells.values()] == pytest.approx(
        [0.50503, 0.29631, 0.09666], abs=1e-5)
    # The other 8 and 3 are in the cytoplasm of 516, with the 36 px of the drawn disc (129 px)
    # that the nuclei stage leaves out (it finds 93): 44, 39 and 36 brown pixels.
    assert [cell["cytoplasm_dab"] for cell in cells.values()] == pytest.approx(
        [0.15470, 0.14810, 0.14415], abs=1e-5)


def test_membrane_compartment_grades_by_the_band(example, ring_slide, tmp_path):
    width = "--membrane-width-um", "3"
    # the default compartment is the nucleus, and the three nuclei are the same brown, 0.777
    cells = _ring_cells(example, ring_slide, tmp_path, *width)
    assert [cell["class"] for cell in cells.values()] == ["strong", "strong", "strong"]
    # The band's means are 0.505, 0.296 and 0.097 against the default cut-offs 0.15, 0.4 and 0.7. A's
    # ring is as brown as a nucleus, but 120 of the band's 300 pixels are tissue: not strong.
    cells = _ring_cells(example, ring_slide, tmp_path, *width, "--compartment", "membrane")
    assert [cell["class"] for cell in cells.values()] == ["moderate", "weak", "negative"]


def test_width_change_reruns_the_cells_stage(example, ring_slide, tmp_path, capsys):
    def run(*more):
        capsys.readouterr()
        cells = _ring_cells(example, ring_slide, tmp_path, *more)
        lines = capsys.readouterr().out.splitlines()
        with open(tmp_path / "out" / "ihc_pipeline.json", encoding="utf-8") as f:
            stages = {stage["stage"]: stage for stage in json.load(f)["stages"]}
        operations = {operation["name"]: operation["parameters"]
                      for operation in stages["cells"]["pipeline"]["operations"]}
        return cells, lines, operations["segment.expand_cells"]

    def assert_reran(lines, cells_stage):
        assert "stage tissue: up to date" in lines and "stage nuclei: up to date" in lines
        assert f"stage cells: {cells_stage}" in lines
        assert "stage classify: 0 objects written, 3 objects annotated" in lines
        assert "stage score: 0 objects written, 1 objects annotated" in lines

    keys = {"membraneWidthPx", "membranePlane", "membraneThreshold"}
    width = "--membrane-width-um", "3"
    first, _, parameters = run()
    assert not keys & parameters.keys()

    with_width, lines, parameters = run(*width)
    assert_reran(lines, "3 objects written")
    assert {key: parameters[key] for key in keys} == {
        "membraneWidthPx": 3, "membranePlane": 1, "membraneThreshold": 0.15}
    assert with_width["A"]["completeness"] == 1.0

    # The threshold is a fixed default, not the first cut-off, so the cells stay as they are.
    cells, lines, parameters = run(*width, "--cutoffs", "0.2,0.4,0.7")
    assert_reran(lines, "up to date")
    assert parameters["membraneThreshold"] == 0.15
    assert cells == with_width

    # The workspace keeps the membrane columns in cells.csv, with empty fields: None, as in first.
    cells, lines, parameters = run()
    assert_reran(lines, "3 objects written")
    assert not keys & parameters.keys()
    assert cells == first
    assert all(cell["membrane"] is None and cell["completeness"] is None for cell in cells.values())


def test_neighbours_stage_definition(example):
    stage = example.neighbours_stage(120.0, None)
    assert stage.depends_on == () and stage.selects_objects.layer == "cells"
    assert stage.object_rule.to_dict()["parameters"] == {
        "radiusPx": 120.0, "classMeasurement": "class", "prefix": "neighbours"}
    stage = example.neighbours_stage(120.0, "weak")
    assert stage.depends_on == ("classify",)
    assert stage.object_rule.parameters["label"] == "weak"
    assert stage.object_rule.parameters["labelledBy"] == "classify"


def test_neighbour_class_without_radius_refused(example, capsys):
    with pytest.raises(SystemExit) as e:
        example.main(["slide.svs", "--workspace", "ws", "--out", "out", "--neighbour-class", "weak"])
    assert e.value.code == 2
    assert "--neighbour-class applies only with --neighbour-radius-um (micrometres)" in capsys.readouterr().err


def test_neighbours_within_the_radius(example, ring_slide, tmp_path, capsys):
    # Three cells about 35 px wide with centres 150 px apart: the gap between two edges is about
    # 115 px. At a radius of 120 px the outer cells have one neighbour and the middle one two.
    cells = _ring_cells(example, ring_slide, tmp_path, "--neighbour-radius-um", "120")
    assert [cell["count"] for cell in cells.values()] == [1, 2, 1]
    assert [cell["touching"] for cell in cells.values()] == [0, 0, 0]
    assert [cell["distance"] for cell in cells.values()] == pytest.approx([115, 115, 115], abs=2)
    assert [cell["centroid_distance"] for cell in cells.values()] == pytest.approx([150, 150, 150], abs=0.5)
    assert "neighbours: mean 1.33 within 120 um" in capsys.readouterr().out
    # At 100 px nobody is within reach: counts 0, no distances.
    cells = _ring_cells(example, ring_slide, tmp_path, "--neighbour-radius-um", "100")
    assert [cell["count"] for cell in cells.values()] == [0, 0, 0]
    assert [cell["distance"] for cell in cells.values()] == [None, None, None]


def test_neighbour_class_counts_only_that_class(example, ring_slide, tmp_path):
    # With the membrane compartment the classes are moderate, weak and negative (see
    # test_membrane_compartment_grades_by_the_band): only B is weak.
    membrane = "--membrane-width-um", "3", "--compartment", "membrane", "--neighbour-radius-um", "120"
    cells = _ring_cells(example, ring_slide, tmp_path, *membrane, "--neighbour-class", "weak")
    assert [cell["class"] for cell in cells.values()] == ["moderate", "weak", "negative"]
    assert [cell["count"] for cell in cells.values()] == [1, 0, 1]
    assert [cell["distance"] for cell in cells.values()] == pytest.approx([115, None, 115], abs=2)


def test_neighbour_class_nobody_has_gives_zeros(example, ring_slide, tmp_path):
    membrane = "--membrane-width-um", "3", "--compartment", "membrane", "--neighbour-radius-um", "120"
    cells = _ring_cells(example, ring_slide, tmp_path, *membrane, "--neighbour-class", "strong")
    assert [cell["count"] for cell in cells.values()] == [0, 0, 0]
    assert "neighbours.distance" not in (tmp_path / "out" / "cells.csv").read_text(encoding="utf-8")


def test_neighbour_class_change_reruns_only_the_stage(example, ring_slide, tmp_path, capsys):
    def run(*more):
        capsys.readouterr()
        _ring_cells(example, ring_slide, tmp_path, *more)
        return capsys.readouterr().out.splitlines()

    membrane = "--membrane-width-um", "3", "--compartment", "membrane", "--neighbour-radius-um", "120"
    run(*membrane)
    lines = run(*membrane, "--neighbour-class", "weak")
    assert "stage tissue: up to date" in lines and "stage nuclei: up to date" in lines
    assert "stage cells: up to date" in lines
    assert "stage score: up to date" in lines and "stage classify: up to date" in lines
    assert "stage neighbours: 0 objects written, 3 objects annotated" in lines
    # New cut-offs re-run the classifier, and the neighbours stage that depends on it.
    lines = run(*membrane, "--neighbour-class", "weak", "--cutoffs", "0.2,0.4,0.7")
    assert "stage classify: 0 objects written, 3 objects annotated" in lines
    assert "stage neighbours: 0 objects written, 3 objects annotated" in lines
    # Without a class the stage does not depend on the classifier: new cut-offs leave it alone.
    run(*membrane)
    lines = run(*membrane, "--cutoffs", "0.2,0.4,0.7")
    assert "stage classify: 0 objects written, 3 objects annotated" in lines
    assert "stage neighbours: up to date" in lines


def test_removing_the_radius_keeps_the_columns(example, ring_slide, tmp_path):
    _ring_cells(example, ring_slide, tmp_path, "--neighbour-radius-um", "120")
    cells = _ring_cells(example, ring_slide, tmp_path)
    assert [cell["count"] for cell in cells.values()] == [1, 2, 1]


_STALE_NEIGHBOURS = ("neighbours stage is stale: its figures in cells.csv are outdated or missing; "
                     "pass --neighbour-radius-um to refresh them")


def test_stale_neighbours_warn_without_the_radius(example, ring_slide, tmp_path, capsys):
    def errors(*more):
        capsys.readouterr()
        _ring_cells(example, ring_slide, tmp_path, "--membrane-width-um", "3",
                    "--compartment", "membrane", *more)
        return capsys.readouterr().err

    assert _STALE_NEIGHBOURS not in errors("--neighbour-radius-um", "120", "--neighbour-class", "weak")
    # The kept stage is up to date until new cut-offs re-run the classifier it depends on.
    assert _STALE_NEIGHBOURS not in errors()
    assert _STALE_NEIGHBOURS in errors("--cutoffs", "0.2,0.4,0.7")


def test_stale_neighbours_warn_after_the_cells_rerun(example, ring_slide, tmp_path, capsys):
    _ring_cells(example, ring_slide, tmp_path, "--neighbour-radius-um", "120")
    capsys.readouterr()
    # Another cell radius replaces the cells, and the figures recorded on them go with them.
    cells = _ring_cells(example, ring_slide, tmp_path, "--cell-radius-um", "10")
    assert _STALE_NEIGHBOURS in capsys.readouterr().err
    assert [cell["count"] for cell in cells.values()] == [None, None, None]


def test_relate_stage_definition(example):
    stage = example.relate_stage()
    assert stage.selects_objects.layer == "cells" and stage.reads_layers == ("tissue",)
    assert stage.depends_on == ()
    assert stage.object_rule.to_dict()["parameters"] == {
        "regions": "tissue", "classMeasurement": "class", "prefix": "tissue", "assignParent": True}


def _gap_tissue(example, slide, tmp_path, *more):
    """The relate figures of the cells of A, B and C by name, None where cells.csv has no such
    column or an empty field."""
    example.main(_argv(slide, tmp_path, "--cell-radius-um", str(_GAP_RADIUS), *more))
    with open(tmp_path / "out" / "cells.csv", encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(line for line in f if not line.startswith("#")))
    assert len(rows) == 3

    def tissue(row, name):
        text = row.get(f"relate/tissue.{name}", "")
        return float(text) if text else None

    cells = {}
    for name, (cx, cy) in _GAP_NUCLEI.items():
        # the pixel size is 1 um, so centroid.x.um is in pixels
        row = min(rows, key=lambda r: (float(r["centroid.x.um"]) - cx) ** 2
                  + (float(r["centroid.y.um"]) - cy) ** 2)
        cells[name] = {"inside": tissue(row, "inside"),
                       "distance": tissue(row, "distance.um"),
                       "centroid_distance": tissue(row, "centroidDistance.um")}
    return cells


def _pipeline_stages(tmp_path):
    with open(tmp_path / "out" / "ihc_pipeline.json", encoding="utf-8") as f:
        return [stage["stage"] for stage in json.load(f)["stages"]]


def _tissue_line(lines):
    """The cells, mean and nearest of the one summary line of --tissue-distance."""
    found = [match for match in (re.match(
        r"^tissue: (\d+) cells in 1 regions, distance to the edge mean (\d+\.\d) um, "
        r"nearest (\d+\.\d) um$", line) for line in lines) if match]
    assert len(found) == 1
    return int(found[0][1]), float(found[0][2]), float(found[0][3])


def test_tissue_distance_measures_the_edge(example, gap_slide, tmp_path, capsys):
    cells = _gap_tissue(example, gap_slide, tmp_path)
    assert "relate/" not in (tmp_path / "out" / "cells.csv").read_text(encoding="utf-8")
    assert "relate" not in _pipeline_stages(tmp_path)
    assert not any(line.startswith("tissue: ") for line in capsys.readouterr().out.splitlines())

    cells = _gap_tissue(example, gap_slide, tmp_path, "--tissue-distance")
    assert [cell["inside"] for cell in cells.values()] == [1, 1, 1]
    distances = [cell["distance"] for cell in cells.values()]
    assert all(distance >= 0 for distance in distances)
    # A's cell grows 12 px from x = 55 to x = 43, across the tissue edge at x = 50: distance 0.
    # B and C are nearest the bottom edge, y = 550 as a pixel boundary: their nuclei end at y = 406
    # (pixel 405), the cells 12 px further at 418, so 550 - 418 = 132.
    assert distances == pytest.approx([0, 132, 132], abs=3)
    assert distances[0] <= min(distances[1:]) - 100
    for cell in cells.values():
        assert cell["centroid_distance"] > cell["distance"]
    out = capsys.readouterr().out.splitlines()
    cells_in_line, mean, nearest = _tissue_line(out)
    assert cells_in_line == 3  # the manual's sample line: (0 + 132 + 132) / 3 and A's 0
    assert mean == pytest.approx(88.0, abs=3)
    assert nearest == pytest.approx(0.0, abs=3)
    assert "stage relate: 0 objects written, 3 objects annotated" in out
    assert _pipeline_stages(tmp_path)[-1] == "relate"

    _gap_tissue(example, gap_slide, tmp_path, "--tissue-distance", "--neighbour-radius-um", "10")
    assert _pipeline_stages(tmp_path)[-2:] == ["relate", "neighbours"]


def test_tissue_distance_line_leaves_out_an_outside_cell(example, tmp_path, monkeypatch, capsys):
    """A's nucleus 8 px below the top tissue edge, y = 50: its cell grows 12 px, past the edge, so
    the leftmost pixel of its top row is in the white and no region holds it."""
    monkeypatch.setitem(_GAP_NUCLEI, "A", (300, 58))
    slide = _gap_picture(tmp_path / "top.png", (144, 86, 61))
    cells = _gap_tissue(example, slide, tmp_path, "--tissue-distance")
    assert cells["A"]["inside"] == 0 and cells["A"]["distance"] == 0
    # the sign follows the anchor: the centroid itself is inside the tissue
    assert cells["A"]["centroid_distance"] == pytest.approx(-8.5, abs=3)
    attached = [cell["distance"] for cell in cells.values() if cell["inside"] == 1]
    assert len(attached) == len(cells) - 1
    cells_in_line, mean, nearest = _tissue_line(capsys.readouterr().out.splitlines())
    assert cells_in_line == len(attached)
    # over all three rows the mean would be a third lower and the nearest 0
    assert mean == pytest.approx(sum(attached) / len(attached), abs=3)
    assert nearest == pytest.approx(min(attached), abs=3)


def test_tissue_distance_with_no_tissue(example, tmp_path, capsys):
    from PIL import Image

    slide = tmp_path / "white.png"
    Image.new("RGB", (600, 600), (255, 255, 255)).save(slide)
    example.main(_argv(slide, tmp_path, "--tissue-distance"))
    captured = capsys.readouterr()
    assert "no tissue found" in captured.err
    assert "tissue: no cells" in captured.out.splitlines()


_STALE_RELATE = ("relate stage is stale: its figures in cells.csv are outdated or missing; "
                 "pass --tissue-distance to refresh them")


def test_stale_relate_warns_without_the_flag(example, gap_slide, tmp_path, capsys):
    def run(*more):
        capsys.readouterr()
        cells = _gap_tissue(example, gap_slide, tmp_path, *more)
        return cells, capsys.readouterr().err

    with_flag, err = run("--tissue-distance")
    assert _STALE_RELATE not in err
    kept, err = run()
    assert _STALE_RELATE not in err and kept == with_flag
    # Another cell radius replaces the cells, and the figures recorded on them go with them.
    cells, err = run("--cell-radius-um", "10")
    assert _STALE_RELATE in err
    assert all(value is None for cell in cells.values() for value in cell.values())


def _density_grid(tmp_path):
    scene = slideio.open_slide(str(tmp_path / "out" / "density.tif"), "OMETIFF").get_scene(0)
    assert scene.num_channels == 1
    return scene.read_block()


def test_density_writes_the_grid(example, ihc_slide, tmp_path, capsys):
    example.main(_argv(ihc_slide, tmp_path, "--density", "2000"))
    out = capsys.readouterr().out.splitlines()
    assert "stage density: 0 objects written, 25 objects annotated" in out
    assert f"wrote {tmp_path / 'out'}/cells.geojson, cells.csv, tissue.csv, ihc_pipeline.json, density.tif" in out
    # 2000 um at 1 um per pixel is one cell over the whole 600 x 600 scene
    grid = _density_grid(tmp_path)
    assert grid.shape == (1, 1) and grid.sum() == 25
    assert _pipeline_stages(tmp_path)[-1] == "density"
    with open(tmp_path / "out" / "ihc_pipeline.json", encoding="utf-8") as f:
        assert "density.tif" in [export["file"] for export in json.load(f)["exports"]]
    # new cut-offs leave the grid up to date; a new size runs only the density stage again
    example.main(_argv(ihc_slide, tmp_path, "--density", "2000", "--cutoffs", "5,6,7"))
    assert "stage density: up to date" in capsys.readouterr().out.splitlines()
    example.main(_argv(ihc_slide, tmp_path, "--density", "200", "--cutoffs", "5,6,7"))
    out = capsys.readouterr().out.splitlines()
    for stage in ("tissue", "nuclei", "cells", "classify", "score"):
        assert f"stage {stage}: up to date" in out
    grid = _density_grid(tmp_path)
    assert grid.shape == (3, 3) and grid.sum() == 25


def test_without_density_no_grid(example, ihc_slide, tmp_path, capsys):
    example.main(_argv(ihc_slide, tmp_path))
    assert (f"wrote {tmp_path / 'out'}/cells.geojson, cells.csv, tissue.csv, ihc_pipeline.json"
            in capsys.readouterr().out.splitlines())
    assert not (tmp_path / "out" / "density.tif").exists()
    assert "density" not in _pipeline_stages(tmp_path)
    with Workspace.open(tmp_path / "ws") as ws:
        assert "density" not in [info.name for info in ws.stages]
        assert "density" not in [info.name for info in ws.rasters]
