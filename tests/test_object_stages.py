"""Object stages: a StageDefinition that selects objects and runs an ObjectRule over them.

nuclei_workspace holds nine discs of radius 40 centred on (100 + 200i, 100 + 200j)."""
from fractions import Fraction

import numpy
import pytest
from PIL import Image

from slideio_processor import (
    AttachmentFilter,
    ImportKind,
    InvalidArgumentError,
    ObjectQuery,
    ObjectRule,
    PipelineFile,
    SlideRun,
    StageDefinition,
    StageError,
    Workspace,
)
from support.imports import square, write_geojson
from support.tiled_tiff import write_tiled_rgb
from support.workspaces import nuclei_definition, nuclei_spec


def _classify(cutoffs=(200, 400), classes=("left", "middle", "right")):
    rule = ObjectRule.threshold_classes("centroid.x", list(cutoffs), list(classes))
    return StageDefinition("classify", selects_objects=ObjectQuery(layer="nuclei"), object_rule=rule)


_SELECTION = ObjectQuery(layer="regions")
_RULE = ObjectRule.score("nuclei", "classify", 4, "k")


@pytest.mark.parametrize("fields, named", [
    (dict(object_rule=_RULE), "selects_objects"),
    (dict(selects_objects=_SELECTION), "object_rule"),
    (dict(pipeline=nuclei_spec(), selects_objects=_SELECTION, object_rule=_RULE), "pipeline"),
    (dict(imports_file=(ImportKind.GEOJSON, "a.geojson"), selects_objects=_SELECTION, object_rule=_RULE),
     "imports_file"),
    (dict(selects_objects=ObjectQuery(), object_rule=_RULE), "layer"),
    (dict(selects_objects=ObjectQuery(layer="regions", limit=1), object_rule=_RULE), "limit"),
    (dict(selects_objects=ObjectQuery(layer="regions", include_in_flight=True), object_rule=_RULE),
     "include_in_flight"),
    (dict(selects_objects=ObjectQuery(layer="regions", at_least={"area": float("inf")}), object_rule=_RULE),
     "at_least"),
    (dict(), "object_rule"),
])
def test_object_stage_definition_rules(fields, named):
    with pytest.raises(InvalidArgumentError, match="^StageDefinition: .*'score'") as info:
        StageDefinition("score", **fields)
    assert named in str(info.value)


def test_object_stage_definition_types():
    with pytest.raises(TypeError, match="^StageDefinition: .*selects_objects.*'regions'"):
        StageDefinition("score", selects_objects="regions", object_rule=_RULE)
    with pytest.raises(TypeError, match="^StageDefinition: .*object_rule.*'object.score'"):
        StageDefinition("score", selects_objects=_SELECTION, object_rule="object.score")


@pytest.mark.parametrize("value, error", [
    ({"b": 1}, TypeError),
    ([1, "x"], TypeError),
    (["x", 1], TypeError),
    (None, TypeError),
    (float("nan"), InvalidArgumentError),
    ([float("inf")], InvalidArgumentError),
    (2**63, InvalidArgumentError),
    ("x\0", InvalidArgumentError),
    (["x\0"], InvalidArgumentError),
])
def test_rule_parameters_are_checked(value, error):
    with pytest.raises(error, match="^ObjectRule: .*'a'"):
        ObjectRule("object.x", {"a": value})


@pytest.mark.parametrize("build, error, named", [
    (lambda: ObjectRule(3), TypeError, "3"),
    (lambda: ObjectRule(""), InvalidArgumentError, "name"),
    (lambda: ObjectRule("object.x", ["a"]), TypeError, "['a']"),
    (lambda: ObjectRule.threshold_classes("m", "12", ["a"]), TypeError, "'12'"),
    (lambda: ObjectRule.threshold_classes("m", ["1"], ["a", "b"]), TypeError, "'1'"),
    (lambda: ObjectRule.threshold_classes("m", [1], "ab"), TypeError, "'ab'"),
    (lambda: ObjectRule.threshold_classes("m", [1], ["a", 2]), TypeError, "2"),
    (lambda: ObjectRule.threshold_classes(5, [1], ["a", "b"]), TypeError, "5"),
    (lambda: ObjectRule.score("cells", "classify", 4.0, "k"), TypeError, "4.0"),
    (lambda: ObjectRule.score("cells", "classify", 4, "k", positive_from=True), TypeError, "True"),
    (lambda: ObjectRule.score("cells", None, 4, "k"), TypeError, "None"),
])
def test_rule_arguments_are_checked(build, error, named):
    with pytest.raises(error, match="^ObjectRule: ") as info:
        build()
    assert named in str(info.value)


def test_rule_to_dict():
    assert ObjectRule.threshold_classes("m", [1, 2], ["a", "b", "c"]).to_dict() == {
        "name": "object.threshold_classes",
        "parameters": {"measurement": "m", "cutoffs": [1.0, 2.0], "classes": ["a", "b", "c"], "missing": "skip"}}
    assert ObjectRule.threshold_classes("m", [1], ["a", "b"], source="s").to_dict()["parameters"]["source"] == "s"
    assert ObjectRule.score("cells", "classify", 4, "ki67").to_dict()["parameters"] == {
        "cells": "cells", "classes": "classify", "bins": 4, "prefix": "ki67", "positiveFrom": 1,
        "classMeasurement": "class", "minimumCells": 1}


def test_neighbours_rule_to_dict():
    assert ObjectRule.neighbours(10).to_dict() == {
        "name": "object.neighbours",
        "parameters": {"radiusPx": 10.0, "classMeasurement": "class", "prefix": "neighbours"}}
    assert ObjectRule.neighbours(10) == ObjectRule.neighbours(10.0)
    assert type(ObjectRule.neighbours(10).parameters["radiusPx"]) is float
    assert ObjectRule.neighbours(0.5).to_dict()["parameters"]["radiusPx"] == 0.5
    full = ObjectRule.neighbours(12.5, layer="lymphocytes", label="positive", labelled_by="classify",
                                 class_measurement="class", prefix="til")
    assert full.to_dict()["parameters"] == {
        "radiusPx": 12.5, "layer": "lymphocytes", "label": "positive", "labelledBy": "classify",
        "classMeasurement": "class", "prefix": "til"}


@pytest.mark.parametrize("build, error, named", [
    (lambda: ObjectRule.neighbours(True), TypeError, "True"),
    (lambda: ObjectRule.neighbours("10"), TypeError, "'10'"),
    (lambda: ObjectRule.neighbours(float("nan")), InvalidArgumentError, "non-finite"),
    (lambda: ObjectRule.neighbours(float("inf")), InvalidArgumentError, "non-finite"),
    (lambda: ObjectRule.neighbours(0), InvalidArgumentError, "must be positive, got 0"),
    (lambda: ObjectRule.neighbours(-1.5), InvalidArgumentError, "must be positive, got -1.5"),
    (lambda: ObjectRule.neighbours(10, label=5), TypeError, "5"),
    (lambda: ObjectRule.neighbours(10, layer=None), TypeError, "None"),
    (lambda: ObjectRule.neighbours(10, prefix=None), TypeError, "None"),
])
def test_neighbours_rule_arguments_are_checked(build, error, named):
    with pytest.raises(error, match="^ObjectRule: ") as info:
        build()
    assert named in str(info.value)


def test_rule_parameters_are_copied():
    classes = ["a", "b"]
    parameters = {"classes": classes}
    rule = ObjectRule("object.x", parameters)
    classes.append("c")
    parameters["more"] = 1
    assert rule.to_dict()["parameters"] == {"classes": ["a", "b"]}
    with pytest.raises(TypeError):
        rule.parameters["more"] = 1


def test_declare_and_run_a_threshold_classes_stage(nuclei_workspace):
    ws = nuclei_workspace
    info = ws.declare_stage(_classify())
    assert '"objectRule"' in info.record and '"selectsObjects"' in info.record
    assert info.dependencies == ("nuclei",)
    result = ws.run_stage("classify")
    assert (result.objects_written, result.objects_annotated, result.objects_skipped) == (0, 9, 0)
    assert ws.count(layer="nuclei", label="left") == 3
    assert ws.count(layer="nuclei", label="right") == 3


def test_redeclared_cutoffs_make_the_stage_stale(nuclei_workspace):
    ws = nuclei_workspace
    ws.declare_stage(_classify())
    ws.run_stage("classify")
    # The centroids are pixel centres (100.5, 300.5, 500.5), so the second cutoff is 600.
    ws.declare_stage(_classify(cutoffs=(400, 600)))
    assert ws.stage("classify").stale is True
    ws.run_stage("classify")
    assert ws.count(layer="nuclei", label="left") == 6
    assert ws.count(layer="nuclei", label="right") == 0


def test_score_stage_over_imported_regions(nuclei_workspace, tmp_path):
    ws = nuclei_workspace
    path = write_geojson(tmp_path / "regions.geojson",
                         [square(0, 0, 200), square(200, 0, 200), square(0, 200, 400)])
    ws.declare_layer("regions")
    ws.declare_stage(StageDefinition("regions", None, writes_layers=("regions",),
                                     imports_file=(ImportKind.GEOJSON, path)))
    ws.declare_stage(_classify(cutoffs=(200, 300, 400), classes=("n", "w", "m", "s")))
    # object.score refuses to run unless the stage declares that it reads the cells layer.
    ws.declare_stage(StageDefinition("score", selects_objects=_SELECTION, reads_layers=("nuclei",),
                                     depends_on=("classify",), object_rule=_RULE))
    ws.run_stage("regions")
    ws.run_stage("classify")
    result = ws.run_stage("score")
    assert (result.objects_written, result.objects_annotated, result.objects_skipped) == (0, 3, 0)
    # The per-region figures are read through summarise: asserted measurements are not on ObjectRecord.
    assert ws.stage("score").dependencies == ("nuclei", "regions", "classify")
    assert ws.stage("score").stale is False
    ws.run_stage("classify")
    assert ws.stage("score").stale is True


def test_unknown_rule_name_is_refused_at_the_run(nuclei_workspace):
    ws = nuclei_workspace
    ws.declare_stage(StageDefinition("classify", selects_objects=ObjectQuery(layer="nuclei"),
                                     object_rule=ObjectRule("pixel.gaussian_blur", {"sigma": 1.0})))
    with pytest.raises((StageError, InvalidArgumentError), match="pixel.gaussian_blur"):
        ws.run_stage("classify")


def test_pipeline_file_round_trips_an_object_stage(nuclei_workspace, tmp_path, blob_slide):
    nuclei_workspace.declare_stage(_classify())
    text = PipelineFile.from_workspace(nuclei_workspace).to_json()
    assert '"objectRule"' in text
    run = SlideRun(PipelineFile.from_json(text), blob_slide, tmp_path / "fresh_ws", tmp_path / "fresh_out").run()
    stage = next(s for s in run.stages if s.name == "classify")
    assert stage.objects_annotated == 9


@pytest.mark.parametrize("build, key, bad", [
    (lambda: ObjectRule("o", {"a": float("nan")}), "a", float("nan")),
    (lambda: ObjectRule("o", {"a": [1, float("inf")]}), "a", float("inf")),
    (lambda: ObjectRule("o", {"a": 2**63}), "a", 2**63),
    (lambda: ObjectRule("o", {"a": [10**400]}), "a", 10**400),
    (lambda: ObjectRule.threshold_classes("m", [10**400], ["a", "b"]), "cutoffs", 10**400),
    (lambda: ObjectRule.threshold_classes("m", [float("nan")], ["a", "b"]), "cutoffs", float("nan")),
])
def test_rule_number_refusals_name_the_value(build, key, bad):
    with pytest.raises(InvalidArgumentError, match=f"^ObjectRule: parameter '{key}' ") as info:
        build()
    assert repr(bad) in str(info.value)


def test_huge_int_refusal_names_the_key():
    big = 10**5000  # repr() of it raises ValueError
    for bad in (big, [big]):
        with pytest.raises(InvalidArgumentError, match="^ObjectRule: parameter 'a' ") as info:
            ObjectRule("o", {"a": bad})
        assert "too long to show" in str(info.value)
    with pytest.raises(InvalidArgumentError, match="^ObjectRule: parameter 'a' "):
        ObjectRule("o", {"a": Fraction(10**400)})
    for build, named in (
            (lambda: ObjectRule.threshold_classes("m", big, ["a", "b"]), "parameter 'cutoffs'"),
            (lambda: ObjectRule.threshold_classes("m", [1], [big]), "parameter 'classes'"),
            (lambda: ObjectRule.score("cells", "classify", [big], "k"), "parameter 'bins'"),
            (lambda: ObjectRule(big, {}), "the rule name"),
            (lambda: ObjectRule("o", big), "parameters")):
        with pytest.raises(TypeError, match=f"^ObjectRule: .*{named}") as info:
            build()
        assert "too long to show" in str(info.value)


def test_object_rule_is_hashable():
    a = ObjectRule.score("cells", "classify", 4, "k")
    b = ObjectRule.score("cells", "classify", 4, "k")
    assert a == b and hash(a) == hash(b) and len({a, b}) == 1
    assert hash(a) != hash(ObjectRule.score("cells", "classify", 2, "k"))


def _regions_above_nuclei(blob_slide, tmp_path):
    """A workspace whose layer regions, three imported squares, is the parent of nuclei; both
    are produced. The nine discs of radius 40 sit at (100 + 200i, 100 + 200j). Six lie in the
    squares (two in the small ones, four in the large one) and the three at x = 500 in none.
    Every disc's outline is 60 px from the nearest square edge and its centroid 100 px from
    it: a disc inside is centred 100 px from its square's edges, and a disc at x = 500 is
    centred 100 px right of the edge x = 400."""
    path = write_geojson(tmp_path / "regions.geojson",
                         [square(0, 0, 200), square(200, 0, 200), square(0, 200, 400)])
    ws = Workspace.create(tmp_path / "relate_ws", blob_slide, pixel_size_um=1.0)
    try:
        ws.declare_layer("regions")
        ws.declare_layer("nuclei", parent="regions")
        ws.declare_stage(StageDefinition("regions", None, writes_layers=("regions",),
                                         imports_file=(ImportKind.GEOJSON, path)))
        ws.declare_stage(nuclei_definition())
        ws.run_stage("regions")
        ws.run_stage("nuclei")
    except BaseException:
        ws.close()
        raise
    return ws


def _relate(**more):
    return StageDefinition("relate", selects_objects=ObjectQuery(layer="nuclei"), reads_layers=("regions",),
                           object_rule=ObjectRule.relate("regions", **more))


def _by_parent(ws):
    """The nuclei's counts per parent region, sorted, and the count without a parent."""
    groups = ws.summarise(layer="nuclei", group_by="parent")["groups"]
    attached = [g for g in groups if g["key"] is not None]
    assert all(g["key"]["object"]["layer"] == "regions" for g in attached)
    return sorted(g["count"] for g in attached), [g["count"] for g in groups if g["key"] is None]


def _figure(ws, measurement, *statistics, asserted_by="relate"):
    return ws.summarise(layer="nuclei", measurement=measurement, statistics=statistics,
                        asserted_by=asserted_by)["groups"][0]


def test_relate_attaches_and_measures(blob_slide, tmp_path):
    with _regions_above_nuclei(blob_slide, tmp_path) as ws:
        ws.declare_stage(_relate())
        result = ws.run_stage("relate")
        assert (result.objects_written, result.objects_annotated, result.objects_skipped) == (0, 9, 0)
        # (0,0)-(200,200) holds 1 disc; (200,0)-(400,200) 1; (0,200)-(400,600) 4; x = 500 none.
        assert _by_parent(ws) == ([1, 1, 4], [3])
        assert ws.count(layer="nuclei", attachment=AttachmentFilter.ATTACHED_ONLY) == 6
        assert ws.count(layer="nuclei", attachment=AttachmentFilter.UNATTACHED_ONLY) == 3
        # The three without a parent are the discs at x = 500, whose boxes start at 460.
        right = {r.id for r in ws.objects(layer="nuclei") if r.bbox[0] >= 460}
        unattached = [r.id for r in ws.objects(layer="nuclei", attachment=AttachmentFilter.UNATTACHED_ONLY)]
        assert len(unattached) == 3 and set(unattached) == right
        assert _figure(ws, "region.inside", "sum")["sum"] == 6
        # Outline to edge: 100 px to the centre less the radius 40, +60 inside and -60 outside;
        # the rasterised disc's outline is within a pixel of the drawn circle.
        outline = _figure(ws, "region.distance", "min", "max")
        assert outline["min"] == pytest.approx(-60, abs=1.5)
        assert outline["max"] == pytest.approx(60, abs=1.5)
        # Centroid to edge: +100 inside and -100 outside (the pixel disc's centroid is at x.5).
        centroid = _figure(ws, "region.centroidDistance", "min", "max")
        assert centroid["min"] == pytest.approx(-100, abs=1.5)
        assert centroid["max"] == pytest.approx(100, abs=1.5)
        # 1 um/px: the .um twin equals the pixel figure.
        um = _figure(ws, "region.distance.um", "min", "max")
        assert (um["min"], um["max"]) == (outline["min"], outline["max"])


def test_relate_without_parents(blob_slide, tmp_path):
    with _regions_above_nuclei(blob_slide, tmp_path) as ws:
        ws.declare_stage(_relate(assign_parent=False))
        ws.run_stage("relate")
        assert _by_parent(ws) == ([], [9])
        assert _figure(ws, "region.inside", "sum")["sum"] == 6


def test_relate_refuses_the_selections_own_layer(blob_slide, tmp_path):
    with _regions_above_nuclei(blob_slide, tmp_path) as ws:
        ws.declare_stage(StageDefinition("relate", selects_objects=ObjectQuery(layer="nuclei"),
                                         reads_layers=("nuclei",), object_rule=ObjectRule.relate("nuclei")))
        # StageError: stage "relate" cannot run: object.relate: parameter 'regions' names layer
        # "nuclei", which is the layer the stage selects; stage: relate
        with pytest.raises((StageError, InvalidArgumentError), match="is the layer the stage selects"):
            ws.run_stage("relate")


def test_relate_is_stale_with_the_regions(blob_slide, tmp_path):
    with _regions_above_nuclei(blob_slide, tmp_path) as ws:
        ws.declare_stage(_relate())
        ws.run_stage("relate")
        assert ws.stage("relate").stale is False
        ws.run_stage("regions")
        assert ws.stage("relate").stale is True
        # The child layer's writer goes stale with its parent layer's producer.
        assert ws.stage("nuclei").stale is True
        ws.run_stage("nuclei")
        ws.run_stage("relate")
        assert _by_parent(ws) == ([1, 1, 4], [3])


def _overlap(layer="regions", **more):
    return StageDefinition("overlap", selects_objects=ObjectQuery(layer="nuclei"), reads_layers=(layer,),
                           object_rule=ObjectRule.overlap(layer, **more))


def _overlap_figure(ws, name, *statistics):
    figure = _figure(ws, f"overlap.{name}", *statistics, asserted_by="overlap")
    assert figure["measured"] == 9  # every selected object gets every figure
    return figure


def _disc_area(ws):
    """The pixels of one disc of radius 40: the nine rasterise alike, and at 1 um/px the
    recorded area is their count."""
    area = ws.summarise(layer="nuclei", measurement="area", statistics=("min", "max"))["groups"][0]
    assert area["min"] == area["max"] == pytest.approx(numpy.pi * 40 ** 2, rel=0.03)
    return area["max"]


def test_overlap_measures_the_discs(blob_slide, tmp_path):
    with _regions_above_nuclei(blob_slide, tmp_path) as ws:
        ws.declare_stage(_overlap())
        result = ws.run_stage("overlap")
        assert (result.objects_written, result.objects_annotated, result.objects_skipped) == (0, 9, 0)
        # Six discs lie wholly inside one square each; the three at x = 500 touch none.
        for name in ("count", "fraction", "covered"):
            figure = _overlap_figure(ws, name, "sum", "min", "max")
            assert (figure["sum"], figure["min"], figure["max"]) == (6, 0, 1)
        # A disc inside a square shares all its pixels with it, and the union is the square: two
        # discs lie in the squares of 200 x 200 pixels and four in the one of 400 x 400.
        disc = _disc_area(ws)
        iou = _overlap_figure(ws, "iou", "sum", "min", "max")
        assert iou["max"] == pytest.approx(disc / 200 ** 2)
        assert iou["min"] == 0
        assert iou["sum"] == pytest.approx(2 * disc / 200 ** 2 + 4 * disc / 400 ** 2)
        assert _by_parent(ws) == ([], [9])


def test_overlap_assigns_the_best_match_as_parent(blob_slide, tmp_path):
    with _regions_above_nuclei(blob_slide, tmp_path) as ws:
        ws.declare_stage(_overlap(assign_parent=True))
        ws.run_stage("overlap")
        assert _by_parent(ws) == ([1, 1, 4], [3])


def test_overlap_minimum_iou_gates_the_best_figures(blob_slide, tmp_path):
    with _regions_above_nuclei(blob_slide, tmp_path) as ws:
        # Every disc's intersection over union with its square is below 0.5.
        ws.declare_stage(_overlap(minimum_iou=0.5, assign_parent=True))
        ws.run_stage("overlap")
        assert _overlap_figure(ws, "count", "sum")["sum"] == 6
        assert _overlap_figure(ws, "iou", "sum")["sum"] == 0
        assert _overlap_figure(ws, "fraction", "sum")["sum"] == 0
        assert _overlap_figure(ws, "covered", "sum")["sum"] == 6
        assert _by_parent(ws) == ([], [9])


def test_overlap_refuses_the_selections_own_layer(blob_slide, tmp_path):
    with _regions_above_nuclei(blob_slide, tmp_path) as ws:
        ws.declare_stage(_overlap("nuclei"))
        with pytest.raises((StageError, InvalidArgumentError), match="is the selection's own layer"):
            ws.run_stage("overlap")


def test_overlap_refuses_a_sibling_parent(blob_slide, tmp_path):
    with _regions_above_nuclei(blob_slide, tmp_path) as ws:
        # "other" holds the same squares as "regions" and has no child layer.
        ws.declare_layer("other")
        ws.declare_stage(StageDefinition("other", None, writes_layers=("other",),
                                         imports_file=(ImportKind.GEOJSON, tmp_path / "regions.geojson")))
        ws.run_stage("other")
        ws.declare_stage(_overlap("other", assign_parent=True))
        with pytest.raises((StageError, InvalidArgumentError),
                           match="is no ancestor of the layer the stage selects"):
            ws.run_stage("overlap")


def test_overlap_is_stale_with_the_other_layer(blob_slide, tmp_path):
    with _regions_above_nuclei(blob_slide, tmp_path) as ws:
        ws.declare_stage(_overlap(assign_parent=True))
        ws.run_stage("overlap")
        assert ws.stage("overlap").stale is False
        ws.run_stage("regions")
        assert ws.stage("overlap").stale is True
        ws.run_stage("nuclei")
        ws.run_stage("overlap")
        assert ws.stage("overlap").stale is False
        assert _by_parent(ws) == ([1, 1, 4], [3])


def test_density_rule_to_dict():
    rule = ObjectRule.density(cell_size_um=100.0, statistic="density")
    assert rule.to_dict() == {"name": "object.density", "parameters": {
        "cellSizeUm": 100.0, "cellSizePx": 0, "statistic": "Density", "measurement": "", "assertedBy": ""}}
    rule = ObjectRule.density(cell_size_px=200, statistic="mean", measurement="area", asserted_by="measure")
    assert rule.to_dict()["parameters"] == {"cellSizeUm": 0.0, "cellSizePx": 200, "statistic": "Mean",
                                            "measurement": "area", "assertedBy": "measure"}
    assert ObjectRule.density(cell_size_px=1, statistic="count").parameters["statistic"] == "Count"
    assert ObjectRule.density(cell_size_px=1, statistic="sum").parameters["statistic"] == "Sum"


@pytest.mark.parametrize("kwargs, error, named", [
    ({"cell_size_px": -1}, InvalidArgumentError, "cell_size_px must be 0 or above, got -1"),
    ({"cell_size_um": -0.5}, InvalidArgumentError, "cell_size_um must be 0 or above, got -0.5"),
    ({"statistic": "max"}, InvalidArgumentError,
     "statistic must be one of 'count', 'density', 'sum', 'mean', got 'max'"),
    ({"statistic": "Count"}, InvalidArgumentError, "got 'Count'"),
    ({"statistic": None}, TypeError, "statistic"),
    ({"cell_size_px": 2.5}, TypeError, "cell_size_px"),
    ({"cell_size_px": True}, TypeError, "cell_size_px"),
    ({"cell_size_um": True}, TypeError, "cell_size_um"),
    ({"cell_size_um": "10"}, TypeError, "cell_size_um"),
    ({"cell_size_um": float("nan")}, InvalidArgumentError, "non-finite"),
    ({"measurement": 5}, TypeError, "measurement"),
    ({"asserted_by": None}, TypeError, "assertedBy"),
])
def test_density_rule_arguments_are_checked(kwargs, error, named):
    with pytest.raises(error, match="^ObjectRule") as info:
        ObjectRule.density(**kwargs)
    assert named in str(info.value)


def test_density_stage_writes_its_raster(nuclei_workspace):
    ws = nuclei_workspace
    ws.declare_raster("density", "float64")
    ws.declare_stage(StageDefinition("density", selects_objects=ObjectQuery(layer="nuclei"),
                                     object_rule=ObjectRule.density(cell_size_px=200), writes_raster="density"))
    result = ws.run_stage("density")
    assert result.objects_annotated == 9
    assert [r for r in ws.rasters if r.name == "density"][0].populated
    record = [s for s in ws.describe()["stages"] if s["name"] == "density"][0]["record"]
    assert record["writesRaster"] == "density"


def test_density_stage_without_writes_raster_is_refused(nuclei_workspace):
    ws = nuclei_workspace
    ws.declare_stage(StageDefinition("density", selects_objects=ObjectQuery(layer="nuclei"),
                                     object_rule=ObjectRule.density(cell_size_px=200)))
    with pytest.raises(StageError, match="object.density writes a raster, which the stage does not declare "
                                         "with writesRaster"):
        ws.run_stage("density")


def test_density_in_um_needs_a_pixel_size(blob_slide, tmp_path):
    # blob_slide reports 72 dpi, SlideIO's default for a PNG; the TIFF writer records no resolution.
    with Image.open(blob_slide) as image:
        write_tiled_rgb(tmp_path / "unscaled.svs", numpy.asarray(image))
    with Workspace.create(tmp_path / "unscaled_ws", tmp_path / "unscaled.svs") as ws:
        assert ws.describe()["pixelSize"]["um"] == 0
        ws.declare_layer("nuclei")
        ws.declare_stage(nuclei_definition())
        ws.run_stage("nuclei")
        ws.declare_raster("density", "float64")
        ws.declare_stage(StageDefinition("density", selects_objects=ObjectQuery(layer="nuclei"),
                                         object_rule=ObjectRule.density(cell_size_um=2000.0),
                                         writes_raster="density"))
        with pytest.raises(StageError, match="object.density: parameter 'cellSizeUm' needs the workspace's "
                                             "pixel size"):
            ws.run_stage("density")
