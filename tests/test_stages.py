"""PipelineSpec, StageDefinition and the workspace's stage registry."""
import json
import types

import numpy
import pytest
from slideio_processor import (
    ImportKind,
    ImportPolicy,
    InvalidArgumentError,
    IoError,
    LayerRasterContent,
    Operation,
    Output,
    PipelineSpec,
    RunBlocker,
    StageDefinition,
    StageInfo,
    StageStatus,
    Workspace,
)
from support.workspaces import nuclei_definition, nuclei_spec


def test_spec_json_round_trip():
    s = nuclei_spec()
    assert PipelineSpec.from_json(s.to_json()) == s
    parsed = json.loads(s.to_json())
    assert len(parsed["operations"]) == 3
    assert s.operations[1] == ("pixel.threshold_fixed", {"value": 128.0, "direction": "Below"})
    assert s != PipelineSpec()


def test_spec_options():
    s = PipelineSpec(channels=[0], analysis_level=0, roi=(0, 0, 300, 300),
                     polygon=[([(0, 0), (300, 0), (300, 300)], False)])
    parsed = json.loads(s.to_json())
    assert parsed["channels"] == [0]
    assert parsed["analysisLevel"] == 0
    assert parsed["roi"] == [0, 0, 300, 300]
    assert parsed["polygon"] == [{"hole": False, "points": [[0, 0], [300, 0], [300, 300]]}]
    assert PipelineSpec.from_json(s.to_json()) == s


def test_spec_polygon_numpy_points():
    points = numpy.array([[0, 0], [10, 0], [10, 10]], dtype=numpy.int32)
    s = PipelineSpec(polygon=[(points, False)])
    assert json.loads(s.to_json())["polygon"][0]["points"] == [[0, 0], [10, 0], [10, 10]]


def test_spec_bad_parameter_type():
    with pytest.raises(TypeError, match="value"):
        PipelineSpec().add("pixel.threshold_fixed", value=object())


def test_spec_add_takes_a_parameter_named_operation():
    spec = PipelineSpec().add("pixel.math", operation="Add", operand="Plane", plane=1)
    assert spec.operations == [("pixel.math", {"operation": "Add", "operand": "Plane", "plane": 1})]


def test_spec_bad_roi():
    with pytest.raises(InvalidArgumentError):
        PipelineSpec(roi=(0, 0, -1, 5))


def test_spec_bad_polygon():
    with pytest.raises(InvalidArgumentError):
        PipelineSpec(polygon=[([(0, 0), (1, 1)], False)])
    with pytest.raises(InvalidArgumentError):
        PipelineSpec(polygon=[([(0, 0), (1, 1), (2, 0)], "no")])


def test_spec_bad_options():
    with pytest.raises(InvalidArgumentError):
        PipelineSpec(analysis_level=-2)
    with pytest.raises(InvalidArgumentError):
        PipelineSpec(channels=[-1])
    with pytest.raises(TypeError):
        PipelineSpec(channels="some")


def test_spec_bad_json():
    with pytest.raises(InvalidArgumentError):
        PipelineSpec.from_json("{")


def test_spec_python_operation():
    class Grey(Operation):
        name = "test.grey"
        version = "1"
        output = Output.RASTER

        def apply(self, tile, context):
            return tile.mean(axis=2, dtype=numpy.float32)

    s = PipelineSpec().add(Grey)
    name, parameters = s.operations[0]
    assert name == "test.grey"
    assert parameters["version"] == "1"


def test_definition_is_frozen():
    definition = StageDefinition("s", nuclei_spec(), writes_layers=["nuclei"], reads_rasters={"p": "prob"})
    assert definition.writes_layers == ("nuclei",)
    assert isinstance(definition.reads_rasters, types.MappingProxyType)
    with pytest.raises(TypeError):
        definition.reads_rasters["q"] = "x"


def test_definition_copies_its_spec():
    spec = nuclei_spec()
    definition = StageDefinition("s", spec)
    assert definition.pipeline is not spec
    assert definition.pipeline == spec
    spec.add("segment.connected_components")
    assert len(definition.pipeline.operations) == 3


def _declare_nuclei(ws):
    ws.declare_layer("nuclei")
    return ws.declare_stage(StageDefinition("nuclei", nuclei_spec(), writes_layers=("nuclei",)))


def test_declare_stage(blob_slide, tmp_path):
    with Workspace.create(tmp_path / "ws", blob_slide) as ws:
        info = _declare_nuclei(ws)
        assert isinstance(info, StageInfo)
        assert info.name == "nuclei"
        assert info.status is StageStatus.PENDING
        assert info.stale is False
        assert info.runnable is True
        assert info.blocker is RunBlocker.NONE
        assert info.blocker_name is None
        assert info.completed_at is None
        assert info.dependencies == ()
        assert info.unresolved_dependencies == ()
        assert json.loads(info.record)["stage"] == "nuclei"
        assert tuple(s.name for s in ws.stages) == ("nuclei",)
        assert ws.stage("nuclei") == info


def test_redeclare_identical_is_accepted(blob_slide, tmp_path):
    with Workspace.create(tmp_path / "ws", blob_slide) as ws:
        first = _declare_nuclei(ws)
        second = ws.declare_stage(StageDefinition("nuclei", nuclei_spec(), writes_layers=("nuclei",)))
        assert first == second


def test_unknown_layer_refused(blob_slide, tmp_path):
    with Workspace.create(tmp_path / "ws", blob_slide) as ws:
        with pytest.raises(InvalidArgumentError, match="missing"):
            ws.declare_stage(StageDefinition("s", nuclei_spec(), writes_layers=("missing",)))
        assert ws.stages == ()


def test_unknown_raster_refused(blob_slide, tmp_path):
    with Workspace.create(tmp_path / "ws", blob_slide) as ws:
        with pytest.raises(InvalidArgumentError, match="nothere"):
            ws.declare_stage(StageDefinition("s", nuclei_spec(), writes_raster="nothere"))


def test_unresolved_dependency_blocks(blob_slide, tmp_path):
    with Workspace.create(tmp_path / "ws", blob_slide) as ws:
        ws.declare_layer("nuclei")
        info = ws.declare_stage(StageDefinition("nuclei", nuclei_spec(), writes_layers=("nuclei",),
                                                depends_on=("later",)))
        assert info.unresolved_dependencies == ("later",)
        assert info.runnable is False
        assert info.blocker is RunBlocker.UNRESOLVED_DEPENDENCY
        assert info.blocker_name == "later"


def test_dependency_and_mark_stale(blob_slide, tmp_path):
    with Workspace.create(tmp_path / "ws", blob_slide) as ws:
        _declare_nuclei(ws)
        ws.declare_layer("cells")
        reader = ws.declare_stage(StageDefinition("cells", nuclei_spec(), reads_layers=("nuclei",),
                                                  writes_layers=("cells",)))
        assert reader.dependencies == ("nuclei",)
        assert reader.runnable is False
        assert reader.blocker is RunBlocker.DEPENDENCY_INCOMPLETE
        assert reader.blocker_name == "nuclei"
        ws.mark_stale("nuclei", downstream=True)
        assert ws.stage("nuclei").stale is False
        assert ws.stage("cells").stale is True
        ws.mark_stale("nuclei")
        assert ws.stage("nuclei").stale is True


def test_layer_as_raster_and_restriction(blob_slide, tmp_path):
    with Workspace.create(tmp_path / "ws", blob_slide) as ws:
        _declare_nuclei(ws)
        ws.declare_raster("prob", "float32")
        info = ws.declare_stage(StageDefinition(
            "prob", PipelineSpec().add("pixel.colour_convert", **{"from": "Rgb", "to": "Grey"}),
            writes_raster="prob", restrict_to_layer="nuclei",
            reads_layers_as_raster={"mask": ("nuclei", LayerRasterContent.MEMBERSHIP)}))
        assert info.dependencies == ("nuclei",)
        assert json.loads(info.record)["writesRaster"] == "prob"


def test_raster_stage(blob_slide, tmp_path):
    with Workspace.create(tmp_path / "ws", blob_slide) as ws:
        ws.declare_raster("prob", numpy.float32)
        spec = (PipelineSpec()
                .add("pixel.colour_convert", **{"from": "Rgb", "to": "Grey"})
                .add("pixel.gaussian_blur"))
        info = ws.declare_stage(StageDefinition("prob", spec, writes_raster="prob"))
        assert info.status is StageStatus.PENDING


def test_unknown_stage_refused(blob_slide, tmp_path):
    with Workspace.create(tmp_path / "ws", blob_slide) as ws:
        with pytest.raises(InvalidArgumentError, match="'x'"):
            ws.stage("x")
        with pytest.raises(InvalidArgumentError, match="'x'"):
            ws.mark_stale("x")


def test_stages_reopen_and_read_only(blob_slide, tmp_path):
    with Workspace.create(tmp_path / "ws", blob_slide) as ws:
        info = _declare_nuclei(ws)
    with Workspace.open_read_only(tmp_path / "ws") as reader:
        assert reader.stages == (info,)
        with pytest.raises(IoError):
            reader.declare_stage(StageDefinition("nuclei", nuclei_spec(), writes_layers=("nuclei",)))
        with pytest.raises(IoError):
            reader.mark_stale("nuclei")


def test_bad_definition_types(blob_slide, tmp_path):
    with Workspace.create(tmp_path / "ws", blob_slide) as ws:
        with pytest.raises(TypeError):
            ws.declare_stage("nuclei")
    with pytest.raises(TypeError):
        StageDefinition("s", "not a spec")


@pytest.mark.parametrize("name, parameters", [
    ("pixel.threshold_multi_otsu", {"classes": 2, "cut": 1, "direction": "Below"}),
    ("pixel.threshold_multi_otsu", {"classes": 3, "cut": 1, "direction": "Below"}),
    ("pixel.threshold_percentile", {"percentile": 10.0, "direction": "Below"}),
])
def test_histogram_threshold_operations_run(blob_slide, tmp_path, name, parameters):
    spec = (PipelineSpec()
            .add("pixel.colour_convert", **{"from": "Rgb", "to": "Grey"})
            # colour_convert yields Float32, which the histogram operations bin only over a
            # given range; the image is 8-bit, so 0..255 with the default 256 bins.
            .add(name, histogramMinimum=0.0, histogramMaximum=255.0, **parameters)
            .add("segment.connected_components"))
    assert PipelineSpec.from_json(spec.to_json()) == spec
    with Workspace.create(tmp_path / "ws", blob_slide) as ws:
        ws.declare_layer("nuclei")
        ws.declare_stage(StageDefinition("nuclei", spec, writes_layers=("nuclei",)))
        ws.run_stage("nuclei")
        assert ws.count(layer="nuclei") == 9


# --- reads_layers_as_raster through an ObjectQuery (design 2026-12-11 §4.1) ---

from slideio_processor import ObjectQuery  # noqa: E402

_ANCHOR = LayerRasterContent.OBJECT_ANCHOR


def test_query_entry_is_kept():
    q = ObjectQuery(layer="raw", at_least={"area": 50.0})
    d = StageDefinition("s", nuclei_spec(), writes_layers=("out",),
                        reads_layers_as_raster={"sel": (q, _ANCHOR)})
    assert d.reads_layers_as_raster["sel"] == (q, _ANCHOR)


@pytest.mark.parametrize("query", [ObjectQuery(at_least={"area": 1.0}),
                                   ObjectQuery(layer="raw", limit=5),
                                   ObjectQuery(layer="raw", include_in_flight=True),
                                   ObjectQuery(layer="raw", at_least={"area": float("inf")}),
                                   ObjectQuery(layer="raw", at_most={"area": float("-inf")})])
def test_query_entry_refused(query):
    with pytest.raises(InvalidArgumentError, match="'sel'"):
        StageDefinition("s", nuclei_spec(), reads_layers_as_raster={"sel": (query, _ANCHOR)})


def test_query_entry_with_a_non_finite_bound_names_it():
    q = ObjectQuery(layer="raw", at_least={"area": float("inf")})
    with pytest.raises(InvalidArgumentError, match=r"'sel'.*at_least\['area'\].*inf"):
        StageDefinition("s", nuclei_spec(), reads_layers_as_raster={"sel": (q, _ANCHOR)})


def test_query_entry_of_wrong_type_refused():
    with pytest.raises(TypeError, match="'sel'"):
        StageDefinition("s", nuclei_spec(), reads_layers_as_raster={"sel": (3.5, _ANCHOR)})


def _query_workspace(ws):
    _declare_nuclei(ws)
    ws.run_stage("nuclei")
    ws.declare_layer("out")


def _selecting(query, name="sel"):
    return StageDefinition(name, nuclei_spec(), writes_layers=("out",), restrict_to_layer="nuclei",
                           reads_layers_as_raster={"sel": (query, _ANCHOR)})


def test_declared_query_is_in_the_record(blob_slide, tmp_path):
    with Workspace.create(tmp_path / "ws", blob_slide) as ws:
        _query_workspace(ws)
        info = ws.declare_stage(_selecting(ObjectQuery(layer="nuclei", at_least={"area": 10.0})))
        entry = json.loads(info.record)["readsLayersAsRaster"][0]
        assert entry["query"]["atLeast"] == [{"name": "area", "value": 10.0}]
        plain = ws.declare_stage(StageDefinition(
            "plain", nuclei_spec(), writes_layers=("out",),
            reads_layers_as_raster={"sel": ("nuclei", _ANCHOR)}))
        assert "query" not in json.loads(plain.record)["readsLayersAsRaster"][0]


def test_query_with_unknown_stage_refused(blob_slide, tmp_path):
    with Workspace.create(tmp_path / "ws", blob_slide) as ws:
        _query_workspace(ws)
        with pytest.raises(InvalidArgumentError, match="'later'"):
            ws.declare_stage(_selecting(ObjectQuery(layer="nuclei", stage="later")))


def test_query_with_unrecorded_measurement_is_accepted(blob_slide, tmp_path):
    with Workspace.create(tmp_path / "ws", blob_slide) as ws:
        _query_workspace(ws)
        ws.declare_stage(_selecting(ObjectQuery(layer="nuclei", at_least={"nothing.yet": 1.0})))
        ws.run_stage("sel")


def test_same_query_redeclared_is_same_declaration(blob_slide, tmp_path):
    with Workspace.create(tmp_path / "ws", blob_slide) as ws:
        _query_workspace(ws)
        ws.declare_stage(_selecting(ObjectQuery(layer="nuclei", at_least={"area": 10.0})))
        ws.run_stage("sel")
        # The same query is the same declaration: the completed stage stays current.
        again = ws.declare_stage(_selecting(ObjectQuery(layer="nuclei", at_least={"area": 10.0})))
        assert again.status is StageStatus.COMPLETE and again.stale is False
        # A changed bound is a changed declaration: the library replaces it and marks it stale.
        changed = ws.declare_stage(_selecting(ObjectQuery(layer="nuclei", at_least={"area": 11.0})))
        assert changed.stale is True
        assert json.loads(changed.record)["readsLayersAsRaster"][0]["query"]["atLeast"] == [
            {"name": "area", "value": 11.0}]


# --- RefineAction (design 2026-12-11 §4.3) ---

from slideio_processor import RefineAction  # noqa: E402


def test_refine_action_spelling():
    a = RefineAction("clumps", operations=[("pixel.distance_weight", {"maximumDistancePx": 40}),
                                           ("segment.watershed", {"minimumMarkerDistancePx": 4})],
                     minimum_piece_area_px=30, maximum_neck_ratio=0.85)
    assert a.to_dict() == {"select": "clumps",
                           "operations": [{"name": "pixel.distance_weight", "parameters": {"maximumDistancePx": 40}},
                                          {"name": "segment.watershed", "parameters": {"minimumMarkerDistancePx": 4}}],
                           "minimumPieceAreaPx": 30, "maximumNeckRatio": 0.85}


def test_removal_action_has_no_operations():
    assert RefineAction("junk").to_dict() == {"select": "junk", "operations": [],
                                              "minimumPieceAreaPx": 0, "maximumNeckRatio": 1.0}


def test_refine_action_is_frozen_and_hashable():
    a = RefineAction("a", operations=[("pixel.distance_weight", {"maximumDistancePx": 4})])
    b = RefineAction("a", operations=(("pixel.distance_weight", {"maximumDistancePx": 4}),))
    assert a == b and hash(a) == hash(b)
    assert a != "a"
    with pytest.raises(Exception):
        a.select = "b"


def test_refine_action_equality_follows_the_spelling():
    """The library reads an int, a float and a bool parameter differently, so actions that
    spell them differently are different, and equal actions hash equally."""
    one = RefineAction("a", operations=[("x", {"k": 1})])
    one_point_zero = RefineAction("a", operations=[("x", {"k": 1.0})])
    true = RefineAction("a", operations=[("x", {"k": True})])
    assert one != one_point_zero and one != true and one_point_zero != true
    assert len({one, one_point_zero, true}) == 3
    assert one == RefineAction("a", operations=[("x", {"k": 1})])


def test_add_spells_actions():
    spec = PipelineSpec().add("segment.refine_objects", auxiliaryName="all",
                              actions=[RefineAction("junk"), RefineAction("clumps")])
    params = spec.operations[0][1]
    assert json.loads(params["actions"]) == [RefineAction("junk").to_dict(), RefineAction("clumps").to_dict()]
    assert PipelineSpec.from_json(spec.to_json()) == spec


def test_add_refuses_a_mixed_action_list():
    with pytest.raises(TypeError, match=r"'actions'.*1"):
        PipelineSpec().add("segment.refine_objects", actions=[RefineAction("a"), 3])


def test_add_keeps_an_empty_list():
    assert PipelineSpec().add("x", actions=[]).operations[0][1]["actions"] == []


def test_add_spells_an_empty_action_list_as_text():
    """segment.refine_objects takes actions as JSON text; [] would fail when the stage runs."""
    for empty in ([], ()):
        spec = PipelineSpec().add("segment.refine_objects", actions=empty)
        assert spec.operations[0][1]["actions"] == "[]"
        assert PipelineSpec.from_json(spec.to_json()) == spec


def test_add_keeps_an_action_string():
    text = '[{"select": "a"}]'
    assert PipelineSpec().add("x", actions=text).operations[0][1]["actions"] == text


@pytest.mark.parametrize("kwargs, error", [
    (dict(select=""), InvalidArgumentError),
    (dict(select=3), TypeError),
    (dict(select="a\0b"), InvalidArgumentError),
    (dict(select="\ud800"), InvalidArgumentError),
    (dict(select="a", operations=[("x\0", {})]), InvalidArgumentError),
    (dict(select="a", operations=[("\udc00", {})]), InvalidArgumentError),
    (dict(select="a", operations=[("", {})]), InvalidArgumentError),
    (dict(select="a", operations=["pixel.threshold_fixed"]), TypeError),
    (dict(select="a", operations=[("x", {"k": object()})]), TypeError),
    (dict(select="a", minimum_piece_area_px=-1), InvalidArgumentError),
    (dict(select="a", minimum_piece_area_px=True), TypeError),
    (dict(select="a", minimum_piece_area_px=2.5), TypeError),
    (dict(select="a", maximum_neck_ratio=1.5), InvalidArgumentError),
    (dict(select="a", maximum_neck_ratio=-0.1), InvalidArgumentError),
    (dict(select="a", maximum_neck_ratio=float("nan")), InvalidArgumentError),
    (dict(select="a", maximum_neck_ratio=False), TypeError)])
def test_refine_action_refusals(kwargs, error):
    with pytest.raises(error, match="^RefineAction: "):
        RefineAction(**kwargs)


def test_refine_action_refusal_names_the_value():
    with pytest.raises(InvalidArgumentError, match=r"^RefineAction: select.*'a\\x00b'"):
        RefineAction("a\0b")
    with pytest.raises(InvalidArgumentError, match=r"^RefineAction: operations\[0\].*'x\\x00'"):
        RefineAction("a", operations=[("x\0", {})])


def test_refine_action_refuses_python_operations():
    class Halve(Operation):
        name = "test.refine_action_python_op"
        version = "1"
        output = Output.RASTER

        def apply(self, tile, context):
            return tile / 2

    with pytest.raises(TypeError, match="^RefineAction: "):
        RefineAction("a", operations=[(Halve, {})])
    with pytest.raises(InvalidArgumentError, match="test.refine_action_python_op.*catalog operations"):
        RefineAction("a", operations=[("test.refine_action_python_op", {})])


def test_add_refuses_python_operations_in_an_action_built_earlier():
    """An action built before the Operation subclass exists carries the name; add() is the
    latest point and checks it, as it does for a string."""
    early = RefineAction("a", operations=[("test.refine_action_late_python_op", {})])

    class Late(Operation):
        name = "test.refine_action_late_python_op"
        version = "1"
        output = Output.RASTER

        def apply(self, tile, context):
            return tile

    with pytest.raises(InvalidArgumentError, match="test.refine_action_late_python_op.*catalog operations"):
        PipelineSpec().add("segment.refine_objects", actions=[early])


def test_add_refuses_python_operations_in_an_action_string():
    class Third(Operation):
        name = "test.refine_action_string_python_op"
        version = "1"
        output = Output.RASTER

        def apply(self, tile, context):
            return tile / 3

    text = json.dumps([{"select": "a", "operations": [{"name": "test.refine_action_string_python_op",
                                                       "parameters": {}}]}])
    with pytest.raises(InvalidArgumentError, match="test.refine_action_string_python_op.*catalog operations"):
        PipelineSpec().add("segment.refine_objects", actions=text)
    # Catalog operations in a string, and malformed text (the library's to judge), pass.
    ok = json.dumps([{"select": "a", "operations": [{"name": "pixel.distance_weight", "parameters": {}}]}])
    assert PipelineSpec().add("segment.refine_objects", actions=ok).operations[0][1]["actions"] == ok
    assert PipelineSpec().add("segment.refine_objects", actions="not json").operations[0][1]["actions"] == "not json"


def test_stage_info_outcome_and_counters(nuclei_workspace):
    info = nuclei_workspace.stage("nuclei")
    assert info.status is StageStatus.COMPLETE
    assert info.outcome == ""
    assert isinstance(info.counters, dict)
    assert info.counters["objectsWritten"] == 9
    assert list(info.counters) == ["objectsWritten", "edgesAsserted", "derivedEdges", "truncatedObjects",
                                   "droppedPixels", "removedObjects", "keptWholeObjects", "oversizeObjects",
                                   "mergedObjects", "objectsImported", "labelsRegistered", "featuresSkipped",
                                   "objectsAnnotated", "objectsSkipped"]


def test_pending_stage_has_no_outcome_or_counters(blob_slide, tmp_path):
    with Workspace.create(tmp_path / "ws", blob_slide) as ws:
        ws.declare_layer("nuclei")
        info = ws.declare_stage(nuclei_definition())
        assert info.status is StageStatus.PENDING
        assert info.outcome == ""
        assert info.counters is None


def test_stage_status_has_cancelled():
    assert StageStatus.CANCELLED == 4
    assert [s.name for s in StageStatus] == ["PENDING", "RUNNING", "COMPLETE", "FAILED", "CANCELLED"]


_IMPORT_CASES = {
    "pipeline_and_import": (dict(pipeline=nuclei_spec(), imports_file=(ImportKind.GEOJSON, "a.geojson")), "imports_file"),
    "neither": (dict(pipeline=None), "pipeline"),
    "kind_not_enum": (dict(pipeline=None, imports_file=("GeoJson", "a.geojson")), "ImportKind"),
    "path_not_str": (dict(pipeline=None, imports_file=(ImportKind.GEOJSON, 3)), "path"),
    "empty_path": (dict(pipeline=None, imports_file=(ImportKind.GEOJSON, "")), "path"),
    "policy_not_enum": (dict(pipeline=None, imports_file=(ImportKind.GEOJSON, "a"), import_policy="Strict"), "import_policy"),
    "label_key_bool": (dict(pipeline=None, imports_file=(ImportKind.LABEL_MASK, "a"), label_values={True: "x"}), "label_values"),
    "label_key_float": (dict(pipeline=None, imports_file=(ImportKind.LABEL_MASK, "a"), label_values={1.5: "x"}), "label_values"),
    "label_key_huge": (dict(pipeline=None, imports_file=(ImportKind.LABEL_MASK, "a"), label_values={2**63: "x"}), "label_values"),
    "label_empty": (dict(pipeline=None, imports_file=(ImportKind.LABEL_MASK, "a"), label_values={1: ""}), "label_values"),
    "label_not_str": (dict(pipeline=None, imports_file=(ImportKind.LABEL_MASK, "a"), label_values={1: 2}), "label_values"),
    "label_nul": (dict(pipeline=None, imports_file=(ImportKind.LABEL_MASK, "a"), label_values={1: "a\0b"}), "label_values"),
}


@pytest.mark.parametrize("case", sorted(_IMPORT_CASES))
def test_import_definition_refused(case):
    changes, named = _IMPORT_CASES[case]
    with pytest.raises((TypeError, InvalidArgumentError), match="^StageDefinition: ") as info:
        StageDefinition("import", writes_layers=("cells",), **changes)
    assert named in str(info.value)


def test_label_values_with_a_pipeline_is_refused():
    with pytest.raises(InvalidArgumentError, match="^StageDefinition: label_values is accepted only with imports_file$"):
        StageDefinition("s", nuclei_spec(), writes_layers=("nuclei",), label_values={7: "x"})
    assert StageDefinition("s", nuclei_spec(), label_values={}).label_values == {}


def test_import_definition_normalises(tmp_path):
    d = StageDefinition("import", None, writes_layers=("cells",),
                        imports_file=(ImportKind.LABEL_MASK, tmp_path / "m.tif"), label_values={2: "b", 1: "a"})
    assert d.pipeline is None
    assert d.imports_file == (ImportKind.LABEL_MASK, str(tmp_path / "m.tif"))
    assert d.import_policy is ImportPolicy.STRICT
    assert list(d.label_values.items()) == [(1, "a"), (2, "b")]


def test_geojson_import_with_label_values_refused_by_the_library(blob_slide, tmp_path):
    with Workspace.create(tmp_path / "ws", blob_slide) as ws:
        ws.declare_layer("cells")
        with pytest.raises(InvalidArgumentError):
            ws.declare_stage(StageDefinition("import", None, writes_layers=("cells",),
                                             imports_file=(ImportKind.GEOJSON, "a.geojson"), label_values={1: "a"}))
