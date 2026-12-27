"""Workspace: create and open over a path or a slideio.Scene, layers and rasters."""
import gc
import os
import re
import threading

import numpy
import pytest
import slideio

from slideio_processor import (
    InvalidArgumentError,
    IoError,
    Layer,
    LayerKind,
    Operation,
    Output,
    PipelineSpec,
    Raster,
    StageDefinition,
    Workspace,
)
from support.imports import point_feature, write_geojson


def slide_scene(path):
    """Opens a test slide and returns (slide, its scene 0). The slide is returned too, so
    the caller keeps it open while it uses the scene."""
    driver = "SVS" if str(path).endswith(".svs") else "GDAL"
    slide = slideio.open_slide(str(path), driver)
    return slide, slide.get_scene(0)


def test_create_from_path(blob_slide, tmp_path):
    path = str(tmp_path / "ws")
    with Workspace.create(path, blob_slide) as ws:
        assert ws.path == path
        assert os.path.normcase(ws.slide_path) == os.path.normcase(os.path.abspath(blob_slide))
        assert ws.scene_index == 0
        assert ws.read_only is False
        assert ws.closed is False
        assert ws.layers == ()
        assert ws.rasters == ()


def test_create_from_scene(blob_slide, tmp_path):
    slide, scene = slide_scene(blob_slide)
    with Workspace.create(tmp_path / "ws", scene, scene=0) as ws:
        assert os.path.normcase(ws.slide_path) == os.path.normcase(os.path.abspath(blob_slide))
        assert ws.scene_index == 0
        ws.declare_layer("tissue")
        assert [layer.name for layer in ws.layers] == ["tissue"]


def test_create_from_scene_requires_scene_index(blob_slide, tmp_path):
    slide, scene = slide_scene(blob_slide)
    with pytest.raises(InvalidArgumentError, match="give scene="):
        Workspace.create(tmp_path / "ws", scene)
    assert not (tmp_path / "ws").exists()


def test_open_with_scene_requires_scene_index(blob_slide, tmp_path):
    Workspace.create(tmp_path / "ws", blob_slide).close()
    slide, scene = slide_scene(blob_slide)
    with pytest.raises(InvalidArgumentError, match="give scene="):
        Workspace.open(tmp_path / "ws", slide=scene)


def test_open_reopens_recorded_slide(blob_slide, tmp_path):
    with Workspace.create(tmp_path / "ws", blob_slide) as ws:
        ws.declare_layer("tissue")
    with Workspace.open(tmp_path / "ws") as ws:
        assert ws.read_only is False
        assert [layer.name for layer in ws.layers] == ["tissue"]
    slide, scene = slide_scene(blob_slide)
    with Workspace.open(tmp_path / "ws", slide=scene, scene=0) as ws:
        assert [layer.name for layer in ws.layers] == ["tissue"]


def test_open_with_path_slide_refused(blob_slide, tmp_path):
    Workspace.create(tmp_path / "ws", blob_slide).close()
    with pytest.raises(InvalidArgumentError, match="Workspace: "):
        Workspace.open(tmp_path / "ws", slide=str(blob_slide))


def test_create_from_scene_of_other_file_refused(blob_slide, seam_slide, tmp_path):
    Workspace.create(tmp_path / "ws", seam_slide).close()
    slide, scene = slide_scene(blob_slide)
    with pytest.raises(InvalidArgumentError):
        Workspace.open(tmp_path / "ws", slide=scene, scene=0)
    # The refusal changed nothing: the workspace still opens over its own slide.
    with Workspace.open(tmp_path / "ws") as ws:
        assert ws.scene_index == 0


def test_open_with_scene_index_mismatch_refused(blob_slide, tmp_path):
    Workspace.create(tmp_path / "ws", blob_slide).close()
    slide, scene = slide_scene(blob_slide)
    with pytest.raises(InvalidArgumentError):
        Workspace.open(tmp_path / "ws", slide=scene, scene=1)


def test_existing_nonempty_directory_refused(blob_slide, tmp_path):
    path = tmp_path / "ws"
    path.mkdir()
    (path / "keep.txt").write_text("x")
    with pytest.raises(IoError):
        Workspace.create(path, blob_slide)
    assert (path / "keep.txt").exists()


def test_second_writer_refused(blob_slide, tmp_path):
    with Workspace.create(tmp_path / "ws", blob_slide) as first:
        with pytest.raises(IoError):
            Workspace.open(tmp_path / "ws")
        first.declare_layer("tissue")
        assert [layer.name for layer in first.layers] == ["tissue"]


def test_read_only_alongside_writer(blob_slide, tmp_path):
    with Workspace.create(tmp_path / "ws", blob_slide) as writer:
        writer.declare_layer("tissue")
        with Workspace.open_read_only(tmp_path / "ws") as reader:
            assert reader.read_only is True
            assert [layer.name for layer in reader.layers] == ["tissue"]
            with pytest.raises(IoError):
                reader.declare_layer("nuclei")


def test_layers_round_trip(blob_slide, tmp_path):
    with Workspace.create(tmp_path / "ws", blob_slide) as ws:
        ws.declare_layer("tissue")
        ws.declare_layer("nuclei", parent="tissue")
        ws.declare_primitive_layer("fragments")
        assert ws.layers == (
            Layer("tissue", LayerKind.SEMANTIC, None, False, 0),
            Layer("nuclei", LayerKind.SEMANTIC, "tissue", False, 0),
            Layer("fragments", LayerKind.PRIMITIVE, None, False, 0),
        )
        assert isinstance(ws.layers[0].kind, LayerKind)
        # The same declaration again is accepted.
        ws.declare_layer("nuclei", parent="tissue")
        ws.declare_layer("tissue")
        ws.declare_primitive_layer("fragments")
        assert len(ws.layers) == 3
        # Another definition under an existing name is refused.
        with pytest.raises(InvalidArgumentError, match="nuclei"):
            ws.declare_layer("nuclei")
        with pytest.raises(InvalidArgumentError, match="fragments"):
            ws.declare_layer("fragments")
        ws.drop_layer("fragments")
        assert ws.layers[2] == Layer("fragments", LayerKind.PRIMITIVE, None, True, 0)
        with pytest.raises(InvalidArgumentError, match="tissue"):
            ws.drop_layer("tissue")
        with pytest.raises(InvalidArgumentError, match="no layer named 'nowhere'"):
            ws.drop_layer("nowhere")


def test_unknown_parent_refused(blob_slide, tmp_path):
    with Workspace.create(tmp_path / "ws", blob_slide) as ws:
        with pytest.raises(InvalidArgumentError, match="stroma"):
            ws.declare_layer("nuclei", parent="stroma")
        assert ws.layers == ()


def test_bad_names_refused(blob_slide, tmp_path):
    with Workspace.create(tmp_path / "ws", blob_slide) as ws:
        with pytest.raises(TypeError):
            ws.declare_layer(3)
        with pytest.raises(InvalidArgumentError):
            ws.declare_layer("a\0b")


def test_rasters_declared(blob_slide, tmp_path):
    with Workspace.create(tmp_path / "ws", blob_slide) as ws:
        ws.declare_raster("prob", "float32")
        assert ws.rasters == (Raster("prob", numpy.dtype("float32"), 1, False),)
        ws.declare_raster("rgb", numpy.uint8, planes=3)
        assert ws.rasters[1] == Raster("rgb", numpy.dtype("uint8"), 3, False)
        ws.declare_raster("prob", numpy.float32)  # the same again is accepted
        assert len(ws.rasters) == 2
        with pytest.raises(InvalidArgumentError, match="prob"):
            ws.declare_raster("prob", "float64")
        with pytest.raises(InvalidArgumentError, match="complex64"):
            ws.declare_raster("c", "complex64")
        with pytest.raises(InvalidArgumentError, match="planes"):
            ws.declare_raster("p0", "uint8", planes=0)


def test_closed_workspace_refuses(blob_slide, tmp_path):
    path = str(tmp_path / "ws")
    ws = Workspace.create(path, blob_slide)
    ws.close()
    assert ws.closed is True
    assert ws.path == path
    assert ws.scene_index == 0
    assert ws.read_only is False
    assert ws.slide_path
    with pytest.raises(IoError, match="closed"):
        ws.layers
    with pytest.raises(IoError, match="closed"):
        ws.declare_raster("prob", "float32")
    ws.close()  # a second close does nothing
    with Workspace.create(tmp_path / "ws2", blob_slide) as other:
        pass
    assert other.closed is True
    # The writer lock was released: the workspace opens again.
    Workspace.open(tmp_path / "ws2").close()


def test_not_a_scene_refused(tmp_path):
    with pytest.raises((TypeError, InvalidArgumentError), match="path or a slideio.Scene"):
        Workspace.create(tmp_path / "ws", object(), scene=0)


def test_invalid_capsule_refused(blob_slide, tmp_path):
    class Fake:
        file_path = str(blob_slide)

        def _native_handle(self):
            return object()

    with pytest.raises(InvalidArgumentError, match="path or a slideio.Scene"):
        Workspace.create(tmp_path / "ws", Fake(), scene=0)


def test_unclosed_workspace_dropped_releases_lock(blob_slide, tmp_path):
    ws = Workspace.create(tmp_path / "ws", blob_slide)
    ws.declare_layer("tissue")
    del ws
    gc.collect()
    # The destructor closed the store (with the GIL released): the lock is free again.
    with Workspace.open(tmp_path / "ws") as again:
        assert [layer.name for layer in again.layers] == ["tissue"]


def test_read_only_refuses_every_declare(blob_slide, tmp_path):
    with Workspace.create(tmp_path / "ws", blob_slide) as ws:
        ws.declare_layer("tissue")
        ws.declare_primitive_layer("fragments")
        ws.declare_raster("prob", "float32")
    with Workspace.open_read_only(tmp_path / "ws") as reader:
        # Identical to what exists, yet refused: a read-only workspace declares nothing.
        with pytest.raises(IoError, match="read-only"):
            reader.declare_layer("tissue")
        with pytest.raises(IoError, match="read-only"):
            reader.declare_primitive_layer("fragments")
        with pytest.raises(IoError, match="read-only"):
            reader.declare_raster("prob", "float32")
        with pytest.raises(IoError, match="read-only"):
            reader.drop_layer("fragments")
        with pytest.raises(IoError, match="read-only"):
            reader.drop_layer("nowhere")


def test_raster_dtype_messages(blob_slide, tmp_path):
    with Workspace.create(tmp_path / "ws", blob_slide) as ws:
        with pytest.raises(InvalidArgumentError, match=">f4"):
            ws.declare_raster("big", ">f4")
        with pytest.raises(InvalidArgumentError, match="not a NumPy dtype"):
            ws.declare_raster("bad", "not-a-dtype")
        with pytest.raises(InvalidArgumentError, match="not a NumPy dtype"):
            ws.declare_raster("bad", (numpy.float32, -1))
        assert ws.rasters == ()


def test_pixel_size_override_round_trip(dpi_slide, tmp_path):
    path = tmp_path / "ws"
    with Workspace.create(path, dpi_slide, pixel_size_um=0.25) as ws:
        assert ws.pixel_size_um == 0.25
        assert ws.pixel_size_overridden is True
    with Workspace.open(path) as ws:
        assert ws.pixel_size_um == 0.25
        assert ws.pixel_size_overridden is True
        ws.clear_pixel_size()
        assert ws.pixel_size_overridden is False
        assert ws.pixel_size_um == pytest.approx(352.78, rel=1e-3)
    with Workspace.open_read_only(path) as ws:
        assert ws.pixel_size_overridden is False
        assert ws.pixel_size_um == pytest.approx(352.78, rel=1e-3)
        with pytest.raises(IoError):
            ws.clear_pixel_size()


def test_pixel_size_open_override_and_uncalibrated(blob_slide, tmp_path):
    from PIL import Image

    # A TIFF without resolution tags is uncalibrated: no value in effect until an override.
    plain = tmp_path / "plain.tif"
    Image.open(blob_slide).save(plain)
    with Workspace.create(tmp_path / "plain_ws", plain) as ws:
        assert ws.pixel_size_um is None
        assert ws.pixel_size_overridden is False
    with Workspace.open(tmp_path / "plain_ws", pixel_size_um=1.5) as ws:
        assert ws.pixel_size_um == 1.5
    path = tmp_path / "ws"
    with Workspace.create(path, blob_slide) as ws:
        assert ws.pixel_size_overridden is False
    with Workspace.open(path, pixel_size_um=2) as ws:
        assert ws.pixel_size_um == 2.0
        assert ws.pixel_size_overridden is True
    slide, scene = slide_scene(blob_slide)
    with Workspace.open(path, slide=scene, scene=0, pixel_size_um=3.5) as ws:
        assert ws.pixel_size_um == 3.5


def test_pixel_size_override_with_scene(blob_slide, tmp_path):
    slide, scene = slide_scene(blob_slide)
    with Workspace.create(tmp_path / "ws", scene, scene=0, pixel_size_um=0.5) as ws:
        assert ws.pixel_size_um == 0.5


@pytest.mark.parametrize("value", [0, -1, float("nan"), float("inf"), -float("inf"), "0.25", True, [1.0], 10**400])
def test_pixel_size_invalid_refused(blob_slide, tmp_path, value):
    path = tmp_path / "ws"
    with pytest.raises(InvalidArgumentError, match=r"^Workspace: .*" + re.escape(repr(value))):
        Workspace.create(path, blob_slide, pixel_size_um=value)
    assert not path.exists()
    Workspace.create(path, blob_slide).close()
    with pytest.raises(InvalidArgumentError, match=r"^Workspace: .*" + re.escape(repr(value))):
        Workspace.open(path, pixel_size_um=value)


def test_clear_pixel_size_refused_during_long_call(blob_slide, tmp_path):
    started = threading.Event()
    release = threading.Event()

    class Blocking(Operation):
        name = "test.clear_pixel_size_refused_during_long_call"
        version = "1"
        output = Output.RASTER

        def apply(self, tile, context):
            started.set()
            release.wait(60)
            return tile.mean(axis=2, dtype=numpy.float32)

    errors = []
    ws = Workspace.create(tmp_path / "ws", blob_slide, pixel_size_um=0.25)
    try:
        ws.declare_raster("out", "float32")
        ws.declare_stage(StageDefinition("python", PipelineSpec().add(Blocking), writes_raster="out"))

        def run():
            try:
                ws.run_stage("python")
            except BaseException as error:  # noqa: B036
                errors.append(error)

        t = threading.Thread(target=run)
        t.start()
        try:
            assert started.wait(60)
            with pytest.raises(InvalidArgumentError, match="^Workspace: cannot clear the pixel size while a stage run"):
                ws.clear_pixel_size()
            assert ws.pixel_size_overridden is True
        finally:
            release.set()
            t.join(60)
        assert not t.is_alive() and not errors
        ws.clear_pixel_size()
        assert ws.pixel_size_overridden is False
    finally:
        ws.close()


def test_pixel_size_closed_workspace_refused(blob_slide, tmp_path):
    ws = Workspace.create(tmp_path / "ws", blob_slide, pixel_size_um=0.25)
    ws.close()
    with pytest.raises(IoError):
        ws.pixel_size_um
    with pytest.raises(IoError):
        ws.pixel_size_overridden
    with pytest.raises(IoError):
        ws.clear_pixel_size()


def test_describe_reports_layers_stages_and_counters(nuclei_workspace):
    ws = nuclei_workspace
    summary = ws.describe()
    assert summary["summaryVersion"] == 1
    assert summary["workspacePath"] == ws.path
    assert summary["isReadOnly"] is False
    assert summary["slide"]["path"] == ws.slide_path
    assert summary["slide"]["sceneOpen"] is True
    assert summary["slide"]["width"] == 600
    layers = {layer["name"]: layer for layer in summary["layers"]}
    assert layers["nuclei"]["objectCount"] == 9
    assert layers["nuclei"]["writerStages"] == ["nuclei"]
    assert "Area" in layers["nuclei"]["declaredMeasurementKinds"]
    stage = summary["stages"][0]
    assert stage["name"] == "nuclei"
    assert stage["status"] == "Complete"
    assert stage["outcome"] == ""
    assert stage["counters"]["objectsWritten"] == 9
    assert isinstance(stage["record"], dict)
    assert "area" in summary["measurementNames"]


def test_describe_read_only_alongside_a_running_stage(blob_slide, tmp_path):
    started, release = threading.Event(), threading.Event()

    class Blocking(Operation):
        name = "test.describe_alongside"
        version = "1"
        output = Output.RASTER

        def apply(self, tile, context):
            started.set()
            release.wait(60)
            return tile.mean(axis=2, dtype=numpy.float32)

    with Workspace.create(tmp_path / "ws", blob_slide) as ws:
        ws.declare_raster("grey", "float32")
        ws.declare_stage(StageDefinition("python", PipelineSpec().add(Blocking), writes_raster="grey"))
        worker = threading.Thread(target=ws.run_stage, args=("python",))
        worker.start()
        try:
            assert started.wait(30)
            with pytest.raises(InvalidArgumentError, match="describe"):
                ws.describe()                       # the running object refuses
            with Workspace.open_read_only(tmp_path / "ws") as reader:
                summary = reader.describe()         # another object reads alongside
            assert summary["isReadOnly"] is True
            assert summary["stages"][0]["status"] == "Running"
            assert summary["stages"][0]["counters"] is None
        finally:
            release.set()
            worker.join(60)
        assert ws.describe()["stages"][0]["status"] == "Complete"


def test_describe_closed_refused(blob_slide, tmp_path):
    ws = Workspace.create(tmp_path / "ws", blob_slide)
    ws.close()
    with pytest.raises(IoError):
        ws.describe()


def test_roi_from_geojson_reads_the_first_polygon(blob_slide, tmp_path):
    # The top third of blob_slide (its first row of three discs, centred at y = 100 with radius
    # 40), with a hole in the white between the discs: no disc is cut.
    outer = [[0, 0], [600, 0], [600, 200], [0, 200], [0, 0]]
    hole = [[160, 20], [240, 20], [240, 40], [160, 40], [160, 20]]
    feature = {"type": "Feature", "properties": {},
               "geometry": {"type": "Polygon", "coordinates": [outer, hole]}}
    path = write_geojson(tmp_path / "roi.geojson", [point_feature(), feature])
    rings = Workspace.roi_from_geojson(path)
    assert [(points.shape, points.dtype, hole) for points, hole in rings] == [((4, 2), numpy.dtype("int64"), False),
                                                                             ((4, 2), numpy.dtype("int64"), True)]
    assert rings[0][0].tolist() == outer[:4]
    assert rings[1][0].tolist() == hole[:4]
    spec = (PipelineSpec(polygon=rings)
            .add("pixel.colour_convert", **{"from": "Rgb", "to": "Grey"})
            .add("pixel.threshold_fixed", value=128.0, direction="Below")
            .add("segment.connected_components"))
    with Workspace.create(tmp_path / "ws", blob_slide) as ws:
        ws.declare_layer("nuclei")
        ws.declare_stage(StageDefinition("nuclei", spec, writes_layers=("nuclei",)))
        assert ws.run_stage("nuclei").objects_written == 3


def test_roi_from_geojson_errors(tmp_path):
    path = write_geojson(tmp_path / "none.geojson", [point_feature()])
    with pytest.raises(InvalidArgumentError, match="no polygon"):
        Workspace.roi_from_geojson(path)
    with pytest.raises(IoError):
        Workspace.roi_from_geojson(tmp_path / "missing.geojson")
    with pytest.raises(TypeError, match="^Workspace: "):
        Workspace.roi_from_geojson(3)
