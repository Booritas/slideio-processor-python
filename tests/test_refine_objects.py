"""segment.refine_objects from Python: query-selected objects, RefineAction, the counts and the
pipeline-file round trip (design docs/superpowers/specs/2026-12-11-refine-objects-bindings-design.md)."""
import pytest
from slideio_processor import (
    LayerRasterContent,
    ObjectQuery,
    PipelineFile,
    PipelineSpec,
    RefineAction,
    SlideRun,
    StageDefinition,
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


def _mask():
    return (PipelineSpec()
            .add("pixel.colour_convert", **{"from": "Rgb", "to": "Grey"})
            .add("pixel.threshold_fixed", value=128.0, direction="Below"))


def _refine(actions, *, oversize="Keep", clumps=_CLUMPS):
    spec = _mask().add("segment.refine_objects", auxiliaryName="all", maximumObjectSizePx=64,
                       oversizeObjects=oversize, actions=actions)
    return StageDefinition("refined", spec, writes_layers=("refined",), restrict_to_layer="raw",
                           reads_layers_as_raster={"all": ("raw", _ANCHOR), "clumps": (clumps, _ANCHOR)})


def _workspace(slide, path):
    """A workspace with the raw stage run: connected components into primitive layer raw."""
    ws = Workspace.create(path, slide)
    ws.declare_primitive_layer("raw")
    ws.declare_layer("refined")
    raw = _mask().add("segment.connected_components", measurements="Area,Perimeter,Shape,PlaneMean")
    ws.declare_stage(StageDefinition("raw", raw, writes_layers=("raw",)))
    ws.run_stage("raw")
    return ws


def _run(slide, tmp_path, definition):
    with _workspace(slide, tmp_path / "ws") as ws:
        assert ws.count(layer="raw") == _SINGLES + _PAIRS + 1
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
