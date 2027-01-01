"""segment.refine_objects from Python: query-selected objects, RefineAction, the counts and the
pipeline-file round trip (design docs/superpowers/specs/2026-12-11-refine-objects-bindings-design.md)."""
import pytest
from slideio_processor import (
    InvalidArgumentError,
    LayerRasterContent,
    ObjectQuery,
    PipelineFile,
    PipelineSpec,
    RefineAction,
    SlideRun,
    StageDefinition,
    StageError,
    Workspace,
)

_RADIUS = 12
_SINGLES = 8
_PAIRS = 4
_ANCHOR = LayerRasterContent.OBJECT_ANCHOR
# One disc is about 490 px, a touching pair about 930, the large disc about 11500.
_CLUMPS = ObjectQuery(layer="raw", at_least={"area": 650.0}, at_most={"area": 5000.0})
_SPLIT = RefineAction("clumps", operations=[
    ("pixel.distance_weight", {"maximumDistancePx": 20}),
    ("segment.watershed", {"minimumMarkerDistancePx": 6, "maximumMarkerSpacingPx": 40})],
    maximum_neck_ratio=0.85)
# A single disc of the gapped slide: the fragments a merging action owns.
_FRAGMENTS = ObjectQuery(layer="raw", at_most={"area": 600.0})
_GAPPED_PAIRS = 4
_GAPPED_SINGLES = 2


@pytest.fixture
def pairs_slide(tmp_path):
    """A 512x512 RGB PNG: eight separate dark discs of radius 12, four pairs of such discs
    with centres 20 px apart (each pair one connected object with a neck), and one disc of
    radius 60, larger than the declared maximum object size."""
    from PIL import Image, ImageDraw

    image = Image.new("RGB", (512, 512), (240, 240, 240))
    draw = ImageDraw.Draw(image)

    def disc(cx, cy, r=_RADIUS):
        draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(40, 40, 40))

    for i in range(_SINGLES):
        disc(40 + 60 * i, 40)
    for i in range(_PAIRS):
        disc(40 + 120 * i, 150)
        disc(60 + 120 * i, 150)
    disc(300, 360, 60)
    path = tmp_path / "pairs.png"
    image.save(path)
    return path


@pytest.fixture
def gapped_slide(tmp_path):
    """A 512x512 RGB PNG: two single dark discs of radius 12 and four pairs of such discs with
    centres 32 px apart, so each pair is two objects across an 8 px gap (Manhattan gap 7)."""
    from PIL import Image, ImageDraw

    image = Image.new("RGB", (512, 512), (240, 240, 240))
    draw = ImageDraw.Draw(image)

    def disc(cx, cy):
        draw.ellipse((cx - _RADIUS, cy - _RADIUS, cx + _RADIUS, cy + _RADIUS), fill=(40, 40, 40))

    disc(60, 60)
    disc(120, 60)
    for i in range(_GAPPED_PAIRS):
        disc(60 + 110 * i, 200)
        disc(92 + 110 * i, 200)
    path = tmp_path / "gapped.png"
    image.save(path)
    return path


def _mask():
    return (PipelineSpec()
            .add("pixel.colour_convert", **{"from": "Rgb", "to": "Grey"})
            .add("pixel.threshold_fixed", value=128.0, direction="Below"))


def _refine(actions, *, oversize="Keep", clumps=_CLUMPS):
    spec = _mask().add("segment.refine_objects", auxiliaryName="all", maximumObjectSizePx=64,
                       oversizeObjects=oversize, actions=actions)
    return StageDefinition("refined", spec, writes_layers=("refined",), restrict_to_layer="raw",
                           reads_layers_as_raster={"all": ("raw", _ANCHOR), "clumps": (clumps, _ANCHOR)})


def _merge(fraction, distance=8):
    action = RefineAction("fragments", merge_distance_px=distance, minimum_bridge_intensity_fraction=fraction)
    spec = _mask().add("segment.refine_objects", auxiliaryName="all", maximumObjectSizePx=64,
                       oversizeObjects="Keep", actions=[action])
    return StageDefinition("refined", spec, writes_layers=("refined",), restrict_to_layer="raw",
                           reads_layers_as_raster={"all": ("raw", _ANCHOR), "fragments": (_FRAGMENTS, _ANCHOR)})


def _workspace(slide, path):
    """A workspace with the raw stage run: connected components into primitive layer raw."""
    ws = Workspace.create(path, slide)
    ws.declare_primitive_layer("raw")
    ws.declare_layer("refined")
    raw = _mask().add("segment.connected_components", measurements="Area,Perimeter,Shape,PlaneMean")
    ws.declare_stage(StageDefinition("raw", raw, writes_layers=("raw",)))
    ws.run_stage("raw")
    return ws


def _run(slide, tmp_path, definition, raw_count=_SINGLES + _PAIRS + 1):
    with _workspace(slide, tmp_path / "ws") as ws:
        assert ws.count(layer="raw") == raw_count
        ws.declare_stage(definition)
        result = ws.run_stage("refined")
        return result, ws.count(layer="refined")


def test_pairs_are_split(pairs_slide, tmp_path):
    result, count = _run(pairs_slide, tmp_path, _refine([_SPLIT]))
    assert count == _SINGLES + 2 * _PAIRS + 1
    assert result.objects_written == count
    assert result.edges_asserted == count
    assert result.oversize_objects == 1
    assert result.removed_objects == 0
    assert result.kept_whole_objects == 0


def test_removal_action(pairs_slide, tmp_path):
    result, count = _run(pairs_slide, tmp_path, _refine([RefineAction("clumps")]))
    assert count == _SINGLES + 1
    assert result.removed_objects == _PAIRS


def test_neck_test_keeps_pairs_whole(pairs_slide, tmp_path):
    strict = RefineAction("clumps", operations=_SPLIT.operations, maximum_neck_ratio=0.0)
    result, count = _run(pairs_slide, tmp_path, _refine([strict]))
    assert count == _SINGLES + _PAIRS + 1
    assert result.kept_whole_objects == _PAIRS


def test_oversize_drop(pairs_slide, tmp_path):
    result, count = _run(pairs_slide, tmp_path, _refine([_SPLIT], oversize="Drop"))
    assert count == _SINGLES + 2 * _PAIRS
    assert result.oversize_objects == 1


def test_unfiltered_selection_selects_everything(pairs_slide, tmp_path):
    """The same removal through the plain layer name removes every object that is not
    oversize: the query is what limits test_removal_action to the pairs."""
    result, count = _run(pairs_slide, tmp_path, _refine([RefineAction("clumps")], clumps="raw"))
    assert count == 1
    assert result.removed_objects == _SINGLES + _PAIRS


def test_pipeline_file_round_trip(pairs_slide, tmp_path):
    """A pipeline file taken from the workspace keeps the query: a SlideRun into a fresh
    workspace removes the same four pairs, not every object."""
    with _workspace(pairs_slide, tmp_path / "ws") as ws:
        ws.declare_stage(_refine([RefineAction("clumps")]))
        expected = ws.run_stage("refined")
        text = PipelineFile.from_workspace(ws).to_json()
    run = SlideRun(PipelineFile.from_json(text), pairs_slide, tmp_path / "ws2", tmp_path / "out")
    stages = {stage.name: stage for stage in run.run().stages}
    assert stages["refined"].objects_written == expected.objects_written == _SINGLES + 1
    assert stages["refined"].removed_objects == expected.removed_objects == _PAIRS


def test_merge_keys_to_dict():
    plain = RefineAction("f").to_dict()
    assert "mergeDistancePx" not in plain
    assert "minimumBridgeIntensityFraction" not in plain
    touching = RefineAction("f", merge_distance_px=0).to_dict()
    assert touching["mergeDistancePx"] == 0
    assert "minimumBridgeIntensityFraction" not in touching
    bridged = RefineAction("f", merge_distance_px=3, minimum_bridge_intensity_fraction=0.25).to_dict()
    assert list(bridged.items())[-2:] == [("mergeDistancePx", 3), ("minimumBridgeIntensityFraction", 0.25)]
    assert RefineAction("f") != RefineAction("f", merge_distance_px=0)
    assert hash(RefineAction("f")) != hash(RefineAction("f", merge_distance_px=0))
    gap = RefineAction("f", merge_distance_px=3)
    assert gap != RefineAction("f", merge_distance_px=3, minimum_bridge_intensity_fraction=0.25)


@pytest.mark.parametrize("kwargs, error, text", [
    ({"merge_distance_px": True}, TypeError, "int or None"),
    ({"merge_distance_px": 2.5}, TypeError, "int or None"),
    ({"merge_distance_px": -1}, InvalidArgumentError, "from 0 to 4096"),
    ({"merge_distance_px": 4097}, InvalidArgumentError, "from 0 to 4096"),
    ({"minimum_bridge_intensity_fraction": "0.5"}, TypeError, "must be a number"),
    ({"merge_distance_px": 1, "minimum_bridge_intensity_fraction": 1.5}, InvalidArgumentError, "from 0 to 1"),
    ({"merge_distance_px": 1, "minimum_bridge_intensity_fraction": float("nan")},
     InvalidArgumentError, "from 0 to 1"),
    ({"minimum_bridge_intensity_fraction": 0.5}, InvalidArgumentError, "needs merge_distance_px of at least 1"),
    ({"merge_distance_px": 0, "minimum_bridge_intensity_fraction": 0.5},
     InvalidArgumentError, "needs merge_distance_px of at least 1"),
])
def test_merge_key_refusals(kwargs, error, text):
    with pytest.raises(error, match=text):
        RefineAction("f", **kwargs)


def _run_merge(gapped_slide, tmp_path, definition):
    return _run(gapped_slide, tmp_path, definition, raw_count=_GAPPED_SINGLES + 2 * _GAPPED_PAIRS)


def test_merging_joins_gapped_pairs(gapped_slide, tmp_path):
    result, count = _run_merge(gapped_slide, tmp_path, _merge(0.0))
    assert count == _GAPPED_SINGLES + _GAPPED_PAIRS
    assert result.merged_objects == _GAPPED_PAIRS
    assert result.objects_written == count
    assert result.removed_objects == 0
    assert result.kept_whole_objects == 0
    assert result.oversize_objects == 0


def test_merging_keeps_groups_whole(gapped_slide, tmp_path):
    """A merging action with no operations keeps each group, the groups of one included."""
    with _workspace(gapped_slide, tmp_path / "ws") as ws:
        ws.declare_stage(_merge(0.0))
        ws.run_stage("refined")
        assert ws.count(layer="refined", at_most={"area": 600.0}) == _GAPPED_SINGLES
        assert ws.count(layer="refined", at_least={"area": 800.0}) == _GAPPED_PAIRS


def test_bridge_fraction_refuses_an_empty_gap(gapped_slide, tmp_path):
    """The first plane is the threshold mask, 0 in the gap."""
    result, count = _run_merge(gapped_slide, tmp_path, _merge(0.5))
    assert count == _GAPPED_SINGLES + 2 * _GAPPED_PAIRS
    assert result.merged_objects == 0


def test_merge_distance_above_the_object_size_is_refused(gapped_slide, tmp_path):
    """The Python check stops at 4096; the stage's maximumObjectSizePx is the library's bound."""
    with _workspace(gapped_slide, tmp_path / "ws") as ws:
        # declare_stage accepts the stage; the library refuses when run_stage prepares the pipeline.
        ws.declare_stage(_merge(0.0, distance=100))
        with pytest.raises(StageError, match=r"mergeDistancePx' must be from -1 to maximumObjectSizePx \(64\)"):
            ws.run_stage("refined")


def test_merged_count_in_a_slide_run(gapped_slide, tmp_path):
    with _workspace(gapped_slide, tmp_path / "ws") as ws:
        ws.declare_stage(_merge(0.0))
        expected = ws.run_stage("refined")
        text = PipelineFile.from_workspace(ws).to_json()
    run = SlideRun(PipelineFile.from_json(text), gapped_slide, tmp_path / "ws2", tmp_path / "out")
    stages = {stage.name: stage for stage in run.run().stages}
    assert stages["refined"].merged_objects == expected.merged_objects == _GAPPED_PAIRS
