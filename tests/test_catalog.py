import json
import math
import threading

import numpy
import pytest
from slideio_processor import (
    InvalidArgumentError,
    ObjectRule,
    Operation,
    Output,
    Parameter,
    PipelineFile,
    SlideRun,
    catalog,
    describe,
    registered_operations,
    registered_rules,
)
from support.pipelines import one_stage_pipeline

_KEYS = ["name", "kind", "description", "arity", "supportedTypes", "requiresUniformTypes", "halo", "producesObjects",
         "isDeterministic", "origin", "correctnessReference", "complexityNote", "outputPlaneCount", "figuresFor",
         "parameters"]
_RULE_KEYS = ["name", "kind", "description", "correctnessReference", "writesRaster", "figuresFor", "parameters"]


def test_catalog_lists_every_registered_operation_in_order():
    entries = catalog()
    assert [e["name"] for e in entries] == registered_operations() + registered_rules()
    for entry in entries:
        assert list(entry) == (_RULE_KEYS if entry.get("kind") == "objectRule" else _KEYS)
        assert entry["kind"] == ("objectRule" if entry["name"] in registered_rules() else "operation")
        schema = entry["parameters"]
        assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
        assert schema["type"] == "object"
        assert schema["additionalProperties"] is False
        assert isinstance(schema["properties"], dict)


def test_registered_rules_names_the_six_rules():
    # The catalog keeps rules in a map: name order.
    assert registered_rules() == ["object.density", "object.neighbours", "object.overlap", "object.relate",
                                  "object.score", "object.threshold_classes"]


def test_describe_a_rule():
    entry = describe("object.score")
    assert entry["kind"] == "objectRule"
    assert set(entry["parameters"]["properties"]) == {"cells", "classes", "classMeasurement", "bins",
                                                      "positiveFrom", "prefix", "minimumCells"}


def test_describe_says_which_raster_a_rule_writes():
    assert describe("object.threshold_classes")["writesRaster"] is None
    assert describe("object.density")["writesRaster"] == {"type": "Float64", "planes": 1}


def test_describe_the_neighbours_rule():
    entry = describe("object.neighbours")
    assert entry["kind"] == "objectRule"
    assert set(entry["parameters"]["properties"]) == {"radiusPx", "layer", "label", "labelledBy",
                                                      "classMeasurement", "prefix"}


def test_describe_the_relate_rule():
    entry = describe("object.relate")
    assert entry["kind"] == "objectRule"
    assert set(entry["parameters"]["properties"]) == {"regions", "label", "labelledBy", "classMeasurement",
                                                      "prefix", "assignParent", "maximumDistancePx"}


def test_relate_rule_to_dict():
    assert ObjectRule.relate("tissue").to_dict() == {
        "name": "object.relate",
        "parameters": {"regions": "tissue", "classMeasurement": "class", "prefix": "region", "assignParent": True}}
    full = ObjectRule.relate("tissue", label="Tumour", labelled_by="classify", prefix="t", assign_parent=False,
                             maximum_distance_px=50)
    assert full.to_dict()["parameters"] == {
        "regions": "tissue", "classMeasurement": "class", "prefix": "t", "assignParent": False,
        "label": "Tumour", "labelledBy": "classify", "maximumDistancePx": 50.0}
    assert type(full.parameters["maximumDistancePx"]) is float


@pytest.mark.parametrize("build, error, named", [
    (lambda: ObjectRule.relate(""), InvalidArgumentError, "regions"),
    (lambda: ObjectRule.relate(5), TypeError, "5"),
    (lambda: ObjectRule.relate("t", assign_parent=1), TypeError, "1"),
    (lambda: ObjectRule.relate("t", maximum_distance_px=True), TypeError, "True"),
    (lambda: ObjectRule.relate("t", maximum_distance_px=0), InvalidArgumentError, "must be positive, got 0"),
    (lambda: ObjectRule.relate("t", maximum_distance_px=float("nan")), InvalidArgumentError, "non-finite"),
    (lambda: ObjectRule.relate("t", prefix=None), TypeError, "None"),
])
def test_relate_rule_arguments_are_checked(build, error, named):
    with pytest.raises(error, match="^ObjectRule: ") as info:
        build()
    assert named in str(info.value)


def test_describe_the_overlap_rule():
    entry = describe("object.overlap")
    assert entry["kind"] == "objectRule"
    assert set(entry["parameters"]["properties"]) == {"layer", "label", "labelledBy", "classMeasurement",
                                                      "prefix", "minimumIoU", "assignParent"}


def test_describe_the_texture_operation():
    entry = describe("measure.texture")
    assert entry["kind"] == describe("measure.intensity")["kind"]
    properties = entry["parameters"]["properties"]
    assert list(properties) == ["objects", "features", "levels", "rangeMin", "rangeMax", "distancesPx",
                                "windowPx", "maximumObjectSizePx", "prefix"]
    assert properties["features"]["default"] == "Haralick,LocalBinaryPatterns,Entropy,LocalStdDev"
    assert properties["levels"]["default"] == 8
    assert properties["distancesPx"]["default"] == "1"
    assert properties["windowPx"]["default"] == 5
    assert properties["maximumObjectSizePx"]["default"] == 256
    assert properties["prefix"]["default"] == ""
    assert "default" not in properties["rangeMin"] and "default" not in properties["rangeMax"]
    assert "measure.texture" in registered_operations()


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


def test_overlap_rule_to_dict():
    assert ObjectRule.overlap("annotations").to_dict() == {
        "name": "object.overlap",
        "parameters": {"layer": "annotations", "classMeasurement": "class", "prefix": "overlap",
                       "minimumIoU": 0.0, "assignParent": False}}
    full = ObjectRule.overlap("annotations", label="Tumour", labelled_by="classify", prefix="ov",
                              minimum_iou=0.5, assign_parent=True)
    assert full.to_dict()["parameters"] == {
        "layer": "annotations", "classMeasurement": "class", "prefix": "ov", "minimumIoU": 0.5,
        "assignParent": True, "label": "Tumour", "labelledBy": "classify"}
    assert type(ObjectRule.overlap("annotations", minimum_iou=1).parameters["minimumIoU"]) is float
    graded = ObjectRule.overlap("annotations", class_measurement="grade")
    assert graded.parameters["classMeasurement"] == "grade"
    zero = ObjectRule.overlap("a", minimum_iou=-0.0).parameters["minimumIoU"]
    assert zero == 0.0 and math.copysign(1, zero) == 1


@pytest.mark.parametrize("build, error, named", [
    (lambda: ObjectRule.overlap(""), InvalidArgumentError, "parameter 'layer'"),
    (lambda: ObjectRule.overlap(5), TypeError, "parameter 'layer' must be a str, got 5"),
    (lambda: ObjectRule.overlap("a", assign_parent=1), TypeError, "parameter 'assignParent' must be a bool, got 1"),
    (lambda: ObjectRule.overlap("a", minimum_iou=True), TypeError, "parameter 'minimumIoU' must be a number, got True"),
    (lambda: ObjectRule.overlap("a", minimum_iou=1.5), InvalidArgumentError,
     "parameter 'minimumIoU' must be between 0 and 1, got 1.5"),
    (lambda: ObjectRule.overlap("a", minimum_iou=-0.1), InvalidArgumentError,
     "parameter 'minimumIoU' must be between 0 and 1, got -0.1"),
    (lambda: ObjectRule.overlap("a", minimum_iou=float("nan")), InvalidArgumentError, "parameter 'minimumIoU'"),
])
def test_overlap_rule_arguments_are_checked(build, error, named):
    with pytest.raises(error, match="^ObjectRule: ") as info:
        build()
    assert named in str(info.value)


def test_describe_one_builtin():
    entry = describe("segment.contours")
    assert entry == next(e for e in catalog() if e["name"] == "segment.contours")
    assert entry["producesObjects"] is True
    value_mode = entry["parameters"]["properties"]["valueMode"]
    assert value_mode["enum"] == ["Distinct", "Foreground"]
    assert value_mode["default"] == "Distinct"


def test_describe_unknown_name_refused():
    with pytest.raises(InvalidArgumentError, match="'no.such'"):
        describe("no.such")
    with pytest.raises(TypeError):
        describe(3)
    with pytest.raises(InvalidArgumentError):
        describe("")
    with pytest.raises(InvalidArgumentError, match=r"NUL character: 'segment\.contours\\x00'"):
        describe("segment.contours\0")


def test_describe_is_plain_json():
    text = json.dumps(describe("pixel.threshold_fixed"))
    assert json.loads(text) == describe("pixel.threshold_fixed")


def test_python_operation_describes_its_declarations(blob_slide, tmp_path):
    class Described(Operation):
        name = "test.catalog_described"
        version = "2"
        output = Output.RASTER
        description = "Scales a plane."
        parameters = {
            "scale": Parameter(1.5, description="Multiplier.", unit="", minimum=0.0, maximum=10.0),
            "offset": 2,
            "mode": Parameter("Add", choices=("Add", "Multiply"), description="How scale applies."),
            "flag": True,
            "weights": Parameter([1.0, 2.0], description="Per plane."),
            "label": "x",
        }

        def apply(self, tile, context):
            return tile.mean(axis=2, dtype=numpy.float32)

    entry = describe(Described.name)
    assert entry["description"] == "Scales a plane."
    assert entry["origin"].startswith(__name__ + ":")
    assert entry["producesObjects"] is False
    properties = entry["parameters"]["properties"]
    assert list(properties) == ["scale", "offset", "mode", "flag", "weights", "label", "version"]
    assert properties["scale"] == {"type": "number", "default": 1.5, "minimum": 0, "maximum": 10,
                                   "description": "Multiplier."}
    assert properties["offset"] == {"type": "integer", "default": 2}
    assert properties["mode"] == {"type": "string", "enum": ["Add", "Multiply"], "default": "Add",
                                  "description": "How scale applies."}
    assert properties["flag"] == {"type": "boolean", "default": True}
    assert properties["weights"] == {"type": "array", "items": {"type": "number"}, "default": [1.0, 2.0],
                                     "description": "Per plane."}
    assert properties["label"] == {"type": "string", "default": "x"}
    assert properties["version"] == {"type": "string", "enum": ["2"],
                                     "description": "The class's version; a stage must carry it."}
    assert entry["parameters"]["required"] == ["version"]

    # A stage built from the schema alone is one the operation accepts.
    stage = {key: schema["default"] for key, schema in properties.items() if "default" in schema}
    stage["version"] = "2"
    assert stage == Described.stage_parameters()
    text = one_stage_pipeline(Described.name, stage, writes_raster="r")
    result = SlideRun(PipelineFile.from_json(text), blob_slide, tmp_path / "ws", tmp_path / "out").run()
    assert result.stages[0].ran


def test_labels_operation_describes_target_layer():
    class Labels(Operation):
        name = "test.catalog_labels"
        version = "1"
        output = Output.LABELS

        def apply(self, tile, context):
            return numpy.zeros(tile.shape[:2], numpy.int32)

    schema = describe(Labels.name)["parameters"]
    properties = schema["properties"]
    assert list(properties) == ["version", "targetLayer"]
    assert schema["required"] == ["version"]
    assert properties["targetLayer"] == {"type": "string", "x-kind": "layerBinding", "default": ""}


def test_parameter_unit_is_described_as_x_unit():
    class Measured(Operation):
        name = "test.catalog_unit"
        version = "1"
        output = Output.RASTER
        parameters = {"m": Parameter(2.5, unit="um")}

        def apply(self, tile, context):
            return tile.mean(axis=2, dtype=numpy.float32)

    assert describe(Measured.name)["parameters"]["properties"]["m"]["x-unit"] == "um"


def test_labels_operation_lists_target_layer_after_its_parameters():
    class Labels(Operation):
        name = "test.catalog_labels_with_parameter"
        version = "1"
        output = Output.LABELS
        parameters = {"m": 1}

        def apply(self, tile, context):
            return numpy.zeros(tile.shape[:2], numpy.int32)

    properties = describe(Labels.name)["parameters"]["properties"]
    assert list(properties) == ["m", "version", "targetLayer"]


def test_redefinition_changes_the_description():
    body = {"name": "test.catalog_redefined", "version": "1", "output": Output.RASTER,
            "apply": lambda self, tile, context: tile.mean(axis=2, dtype=numpy.float32)}
    type("First", (Operation,), dict(body, description="first"))
    assert describe("test.catalog_redefined")["description"] == "first"
    type("Second", (Operation,), dict(body, description="second", parameters={"k": 1}))
    entry = describe("test.catalog_redefined")
    assert entry["description"] == "second"
    assert list(entry["parameters"]["properties"]) == ["k", "version"]


def test_describe_is_consistent_while_the_class_is_redefined():
    name = "test.catalog_concurrent"
    body = {"name": name, "version": "1", "output": Output.RASTER,
            "apply": lambda self, tile, context: tile.mean(axis=2, dtype=numpy.float32)}

    def redefine(parameters):
        type("Concurrent", (Operation,), dict(body, parameters=parameters))

    redefine({"k": 1})
    errors = []

    def redefine_repeatedly():
        try:
            for i in range(300):
                redefine({"k": 1, "m": 2.5} if i % 2 == 0 else {"k": 1})
        except BaseException as error:
            errors.append(error)

    thread = threading.Thread(target=redefine_repeatedly)
    thread.start()
    try:
        seen = [list(describe(name)["parameters"]["properties"]) for _ in range(300)]
    finally:
        thread.join()
    assert not errors
    assert [keys for keys in seen if keys not in (["k", "version"], ["k", "m", "version"])] == []
