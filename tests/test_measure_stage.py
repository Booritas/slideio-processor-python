"""A measuring stage over an existing layer: measure.texture through the catalog.

nuclei_workspace holds nine uniform dark discs of radius 40 in layer "nuclei"."""
import pytest

from slideio_processor import LayerRasterContent, PipelineSpec, StageDefinition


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
