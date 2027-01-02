"""Texture stages through the catalog: measure.texture over an existing layer, and pixel.texture
planes stored in a raster.

nuclei_workspace holds nine uniform dark discs of radius 40 in layer "nuclei"."""
import numpy
import pytest

from slideio_processor import (LayerRasterContent, PipelineSpec, StageDefinition, StageError,
                               UnsupportedDataTypeError)


def _texture_stage():
    spec = (PipelineSpec()
            .add("pixel.colour_convert", **{"from": "Rgb", "to": "Grey"})
            .add("measure.texture", objects="objects", maximumObjectSizePx=100, prefix="tex"))
    return StageDefinition("texture", spec, annotates_layers=("nuclei",),
                           reads_layers_as_raster={"objects": ("nuclei", LayerRasterContent.OBJECT_ANCHOR)})


def _figure(ws, name):
    return ws.summarise(layer="nuclei", measurement=f"tex.texture.0.{name}", statistics=("mean",),
                        asserted_by="texture")["groups"][0]


def test_texture_stage_measures_uniform_discs(nuclei_workspace):
    ws = nuclei_workspace
    ws.declare_stage(_texture_stage())
    ws.run_stage("texture")
    # Nine uniform discs: entropy 0, local std 0, every LBP pixel the all-ones pattern, no contrast.
    for name, value in [("entropy", 0.0), ("localStdDev", 0.0), ("lbp.8", 1.0), ("lbp.0", 0.0),
                        ("haralick.1.contrast", 0.0), ("haralick.1.angularSecondMoment", 1.0)]:
        figure = _figure(ws, name)
        assert figure["measured"] == 9, name
        assert figure["mean"] == pytest.approx(value, abs=1e-12), name
    undefined = _figure(ws, "haralick.1.correlation")
    assert undefined["measured"] == 0 and "mean" not in undefined


def _planes_stage(with_range=True):
    texture = {"rangeMin": 0.0, "rangeMax": 255.0} if with_range else {}
    spec = (PipelineSpec()
            .add("pixel.colour_convert", **{"from": "Rgb", "to": "Grey"})
            .add("pixel.texture", **texture))
    return StageDefinition("planes", spec, writes_raster="texture")


def test_texture_planes_are_stored_and_read_back(nuclei_workspace):
    ws = nuclei_workspace
    ws.declare_raster("texture", "float32", planes=6)
    ws.declare_stage(_planes_stage())
    ws.run_stage("planes")
    block = ws.read_raster("texture")
    assert block.samples.shape == (6, 600, 600) and block.samples.dtype == numpy.float32
    # The default six planes in canonical order: angular second moment, contrast, inverse difference
    # moment, Haralick entropy, entropy, local standard deviation. (200, 200) is about 101 px from
    # the nearest disc edge, so its 15-px window is flat white.
    assert block.samples[:, 200, 200].tolist() == [1.0, 0.0, 1.0, 0.0, 0.0, 0.0]
    # (140, 100): the last dark column of the first disc's centre row; the window holds both tones.
    edge = block.samples[:, 100, 140]
    assert edge[1] > 0 and edge[5] > 0


def test_texture_planes_need_a_range_on_grey_input(nuclei_workspace):
    ws = nuclei_workspace
    ws.declare_raster("texture", "float32", planes=6)
    ws.declare_stage(_planes_stage(with_range=False))
    with pytest.raises((UnsupportedDataTypeError, StageError), match="Float32.*rangeMin.*rangeMax"):
        ws.run_stage("planes")
