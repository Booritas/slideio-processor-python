"""Workspace.read_raster: a raster on its own sample grid, with its rectangle and scale."""
import numpy
import pytest
import slideio
from PIL import Image

from slideio_processor import (
    Configuration,
    InvalidArgumentError,
    IoError,
    ObjectQuery,
    ObjectRule,
    Operation,
    Output,
    PipelineSpec,
    RasterBlock,
    StageDefinition,
    Workspace,
)
from slideio_processor.workspace import _native
from support.tiled_tiff import write_tiled_scn
from support.workspaces import nuclei_definition


def _write_density(ws, cell):
    """Writes raster "density": the count of the nuclei per cell x cell level-0 pixels."""
    ws.declare_raster("density", "float64")
    ws.declare_stage(StageDefinition("density", selects_objects=ObjectQuery(layer="nuclei"),
                                     object_rule=ObjectRule.density(cell_size_px=cell), writes_raster="density"))
    ws.run_stage("density")


def test_read_raster_returns_the_density_grid(nuclei_workspace):
    _write_density(nuclei_workspace, 200)
    block = nuclei_workspace.read_raster("density")
    assert isinstance(block, RasterBlock)
    assert block.samples.dtype == numpy.float64
    assert numpy.array_equal(block.samples, numpy.ones((3, 3)))
    assert block.rect == (0, 0, 600, 600)
    assert block.scale == 200.0


def test_read_raster_of_partial_cells(nuclei_workspace):
    _write_density(nuclei_workspace, 400)
    block = nuclei_workspace.read_raster("density")
    assert block.samples.tolist() == [[4, 2], [2, 1]]
    assert block.rect == (0, 0, 800, 800)
    assert block.scale == 400.0


def test_read_raster_rect_rounds_outward(nuclei_workspace):
    _write_density(nuclei_workspace, 200)
    block = nuclei_workspace.read_raster("density", rect=(150, 150, 100, 100))
    assert block.rect == (0, 0, 400, 400)
    assert numpy.array_equal(block.samples, numpy.ones((2, 2)))


def test_read_raster_rows_are_y(nuclei_workspace):
    _write_density(nuclei_workspace, 200)
    block = nuclei_workspace.read_raster("density", rect=(400, 0, 400, 600))
    assert block.rect == (400, 0, 400, 600)
    assert block.samples.tolist() == [[1, 0], [1, 0], [1, 0]]


def test_read_raster_outside_the_scene_reads_zero(nuclei_workspace):
    _write_density(nuclei_workspace, 200)
    block = nuclei_workspace.read_raster("density", rect=(400, 400, 600, 600))
    assert block.rect == (400, 400, 600, 600)
    assert block.samples.tolist() == [[1, 0, 0], [0, 0, 0], [0, 0, 0]]
    before = nuclei_workspace.read_raster("density", rect=(-1, -1, 2, 2))
    assert before.rect == (-200, -200, 400, 400)
    assert before.samples.tolist() == [[0, 0], [0, 1]]


def test_grid_span_at_fractional_scales():
    # The samples are the grid's cells, not ceil(601 / 2.3) = 262.
    assert _native._grid_span(0, 600, 2.3) == (0, 601, 261)
    # 349 / (349 / 174) is just above 174, and 11 * (50 / 11) just above 50: neither adds a cell or a pixel.
    assert _native._grid_span(0, 349, 349 / 174) == (0, 349, 174)
    assert _native._grid_span(0, 50, 50 / 11) == (0, 50, 11)
    assert _native._grid_span(0, 600, 200.0) == (0, 600, 3)
    assert _native._grid_span(150, 250, 200.0) == (0, 400, 2)


def test_read_raster_is_relative_to_the_scene(blob_slide, tmp_path):
    # The scene lies at (1000, 2000) in its slide; objects, rasters and rect do not count that.
    with Image.open(blob_slide) as image:
        write_tiled_scn(tmp_path / "placed.scn", numpy.asarray(image), origin=(1000, 2000))
    with Workspace.create(tmp_path / "placed_ws", tmp_path / "placed.scn") as ws:
        assert slideio.open_slide(ws.slide_path, "SCN").get_scene(0).rect == (1000, 2000, 600, 600)
        ws.declare_layer("nuclei")
        ws.declare_stage(nuclei_definition())
        ws.run_stage("nuclei")
        _write_density(ws, 200)
        block = ws.read_raster("density")
        assert block.rect == (0, 0, 600, 600)
        assert numpy.array_equal(block.samples, numpy.ones((3, 3)))


def test_read_raster_is_exact_for_an_operation_raster(seam_slide, tmp_path):
    class Grey(Operation):
        name = "test.read_raster_is_exact"
        version = "1"
        output = Output.RASTER
        halo = 16

        def apply(self, tile, context):
            return tile.mean(axis=2, dtype=numpy.float32)

    with Workspace.create(tmp_path / "grey_ws", seam_slide) as ws:
        ws.declare_raster("grey", "float32")
        ws.declare_stage(StageDefinition("grey", PipelineSpec().add(Grey), writes_raster="grey"))
        ws.run_stage("grey")
        block = ws.read_raster("grey")
        part = ws.read_raster("grey", rect=(1000, 150, 60, 100))
    with Image.open(seam_slide.with_suffix(".png")) as image:
        expected = numpy.asarray(image).mean(axis=2, dtype=numpy.float32)
    assert block.samples.dtype == numpy.float32
    assert numpy.array_equal(block.samples, expected)
    assert block.rect == (0, 0, 2200, 400)
    assert block.scale == 1.0
    assert part.rect == (1000, 150, 60, 100)
    assert numpy.array_equal(part.samples, expected[150:250, 1000:1060])


def test_read_raster_of_several_planes(seam_slide, tmp_path):
    class Planes(Operation):
        name = "test.read_raster_of_several_planes"
        version = "1"
        output = Output.RASTER
        output_dtype = "uint16"
        output_planes = 2

        def apply(self, tile, context):
            first = tile[:, :, 0].astype(numpy.uint16)
            return numpy.stack([first, first + 1000], axis=2)

    with Workspace.create(tmp_path / "planes_ws", seam_slide) as ws:
        ws.declare_raster("planes", "uint16", planes=2)
        ws.declare_stage(StageDefinition("planes", PipelineSpec().add(Planes), writes_raster="planes"))
        ws.run_stage("planes")
        block = ws.read_raster("planes")
    with Image.open(seam_slide.with_suffix(".png")) as image:
        first = numpy.asarray(image)[:, :, 0].astype(numpy.uint16)
    assert block.samples.dtype == numpy.uint16
    assert block.samples.shape == (2, 400, 2200)
    assert numpy.array_equal(block.samples[0], first)
    assert numpy.array_equal(block.samples[1], first + 1000)


def test_read_raster_refusals(nuclei_workspace):
    ws = nuclei_workspace
    with pytest.raises(InvalidArgumentError, match="the workspace has no raster 'ghost'"):
        ws.read_raster("ghost")
    ws.declare_raster("empty", "uint8")
    with pytest.raises(InvalidArgumentError, match="the raster 'empty' has not been written"):
        ws.read_raster("empty")
    _write_density(ws, 200)
    with pytest.raises(InvalidArgumentError, match="a rectangle must be \\(x, y, width, height\\)"):
        ws.read_raster("density", rect=(0, 0, 10))
    with pytest.raises(InvalidArgumentError, match="width and height must be above 0"):
        ws.read_raster("density", rect=(0, 0, 0, 10))
    # Rectangles whose sample count or corners a 64-bit integer cannot hold are refused, not wrapped.
    with pytest.raises(InvalidArgumentError, match="the memory ceiling is"):
        ws.read_raster("density", rect=(0, 0, 2**52, 2**52))
    with pytest.raises(InvalidArgumentError, match="out of range"):
        ws.read_raster("density", rect=(2**63 - 1, 0, 2**63 - 1, 10))
    with pytest.raises(InvalidArgumentError, match="out of range"):
        ws.read_raster("density", rect=(-2**63, 0, 1, 10))


def test_read_raster_above_the_memory_ceiling_is_refused(nuclei_workspace):
    _write_density(nuclei_workspace, 200)
    nuclei_workspace.close()
    with Workspace.open_read_only(nuclei_workspace.path, configuration=Configuration(memory_ceiling_bytes=16)) as ws:
        with pytest.raises(InvalidArgumentError, match="reading the raster 'density' needs 72 bytes; "
                                                       "the memory ceiling is 16 bytes"):
            ws.read_raster("density")
        # Two samples are 16 bytes: at the ceiling, not above it.
        assert ws.read_raster("density", rect=(0, 0, 400, 200)).samples.tolist() == [[1, 1]]


def test_read_raster_on_a_read_only_workspace(nuclei_workspace):
    _write_density(nuclei_workspace, 200)
    nuclei_workspace.close()
    with pytest.raises(IoError, match="closed"):
        nuclei_workspace.read_raster("density")
    with Workspace.open_read_only(nuclei_workspace.path) as ws:
        assert numpy.array_equal(ws.read_raster("density").samples, numpy.ones((3, 3)))
