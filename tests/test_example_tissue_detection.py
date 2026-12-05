"""The pixel size handling of examples/tissue_detection.py."""
import importlib.util
import os

import pytest

_EXAMPLE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "examples", "tissue_detection.py")


@pytest.fixture(scope="module")
def example():
    spec = importlib.util.spec_from_file_location("tissue_detection_example", _EXAMPLE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def slide(tmp_path):
    """A 1200x1200 PNG with a large pink tissue square; GDAL reports 72 dpi (353 um)."""
    from PIL import Image, ImageDraw

    image = Image.new("RGB", (1200, 1200), (255, 255, 255))
    ImageDraw.Draw(image).rectangle((50, 50, 1149, 1149), fill=(240, 190, 215))
    path = tmp_path / "tissue.png"
    image.save(path)
    return path


@pytest.fixture
def calibrated_slide(slide, tmp_path):
    """The same slide as a TIFF at 25400 dpi: 1 um per pixel."""
    from PIL import Image

    path = tmp_path / "tissue.tif"
    Image.open(slide).save(path, dpi=(25400, 25400))
    return path


def _argv(slide, tmp_path, *extra):
    return [str(slide), "--workspace", str(tmp_path / "ws"), "--out", str(tmp_path / "out"), *extra]


def test_pixel_size_option_overrides_the_slide(example, slide, tmp_path, capsys):
    from slideio_processor import Workspace

    example.main(_argv(slide, tmp_path, "--pixel-size-um", "0.5"))
    assert "pixel size: 0.5 um (override)" in capsys.readouterr().out
    with Workspace.open_read_only(tmp_path / "ws") as ws:
        assert ws.pixel_size_overridden
        assert ws.pixel_size_um == pytest.approx(0.5)


@pytest.mark.parametrize("value", ["nan", "inf", "0", "-1"])
def test_pixel_size_option_rejects_unusable_values(example, slide, tmp_path, value):
    with pytest.raises(SystemExit, match="--pixel-size-um must be positive and finite"):
        example.main(_argv(slide, tmp_path, f"--pixel-size-um={value}"))


def test_reused_workspace_drops_old_override(example, calibrated_slide, tmp_path, capsys):
    from slideio_processor import Workspace

    example.main(_argv(calibrated_slide, tmp_path, "--pixel-size-um", "0.5"))
    with Workspace.open_read_only(tmp_path / "ws") as ws:
        assert ws.pixel_size_overridden
    capsys.readouterr()
    example.main(_argv(calibrated_slide, tmp_path))
    assert "pixel size: 1 um (from the slide)" in capsys.readouterr().out
    with Workspace.open_read_only(tmp_path / "ws") as ws:
        assert not ws.pixel_size_overridden
        assert ws.pixel_size_um == pytest.approx(1.0)


def test_implausible_size_warns_about_the_exports(example, slide, tmp_path, capsys):
    example.main(_argv(slide, tmp_path))
    captured = capsys.readouterr()
    assert "pixel size: 352.734 um (from the slide, implausible; not used for the size filters)" \
        in captured.out
    assert "--min-area-mm2 is ignored" in captured.err
    assert "micrometre columns of the CSV and GeoJSON follow the slide's reported value" in captured.err
    assert "--pixel-size-um fixes both" in captured.err


def test_anisotropic_implausible_slide_has_no_pixel_size(example, slide, tmp_path, capsys):
    from PIL import Image

    path = tmp_path / "aniso.tif"
    Image.open(slide).save(path, dpi=(72, 96))
    example.main(_argv(path, tmp_path))
    captured = capsys.readouterr()
    assert "pixel size: none (the slide has no usable pixel size)" in captured.out
    assert "the slide reports no usable pixel size: --min-area-mm2 is ignored" in captured.err
    assert "implausible" not in captured.err
    assert "follow the slide's reported value" not in captured.err
    assert "no micrometre columns" in captured.err


def test_slide_without_tissue_reports_zero_regions(example, tmp_path, capsys):
    """An all-white slide finds no tissue: the run reports 0 regions and still writes the
    exports, instead of failing on the empty layer's summary."""
    from PIL import Image

    path = tmp_path / "blank.tif"
    Image.new("RGB", (1200, 1200), (255, 255, 255)).save(path, dpi=(25400, 25400))
    example.main(_argv(path, tmp_path))
    out = capsys.readouterr().out
    assert "0 tissue regions" in out
    assert "total tissue area" not in out
    for name in ("tissue.geojson", "tissue.csv", "tissue_pipeline.json"):
        assert (tmp_path / "out" / name).is_file()


def test_slide_own_pixel_um_helper(example):
    class Scene:
        def __init__(self, resolution):
            self.resolution = resolution

    assert example.slide_own_pixel_um(Scene((0.25e-6, 0.25e-6))) == pytest.approx(0.25)
    assert example.slide_own_pixel_um(Scene((0.25e-6, 0.5e-6))) == 0.0
    assert example.slide_own_pixel_um(Scene((0.0, 0.0))) == 0.0
