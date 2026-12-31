"""Object stages: a StageDefinition that selects objects and runs an ObjectRule over them.

nuclei_workspace holds nine discs of radius 40 centred on (100 + 200i, 100 + 200j)."""
from fractions import Fraction

import pytest

from slideio_processor import (
    ImportKind,
    InvalidArgumentError,
    ObjectQuery,
    ObjectRule,
    PipelineFile,
    SlideRun,
    StageDefinition,
    StageError,
)
from support.imports import square, write_geojson
from support.workspaces import nuclei_spec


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
