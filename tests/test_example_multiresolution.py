"""examples/multiresolution_segmentation.py: a scale sweep of segment.multiresolution."""
import importlib.util
import json
import os

import pytest

_EXAMPLE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "examples", "multiresolution_segmentation.py")


@pytest.fixture(scope="module")
def example():
    spec = importlib.util.spec_from_file_location("multiresolution_example", _EXAMPLE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _blocks_image():
    """A 512x512 RGB image: a 4x4 grid of flat blocks whose colours step by 6 grey levels,
    plus noise. Neighbours differ a little, so small scales keep the blocks and large ones
    merge them."""
    import numpy as np

    rng = np.random.default_rng(0)
    image = np.zeros((512, 512, 3), dtype=np.float64)
    for row in range(4):
        for col in range(4):
            step = (row * 4 + col) * 6
            colour = [120 + step, 80 + step, 160 - step]
            image[row * 128:(row + 1) * 128, col * 128:(col + 1) * 128] = colour
    image += rng.normal(0.0, 8.0, image.shape)
    return np.clip(image, 0, 255).astype(np.uint8)


@pytest.fixture
def blocks(tmp_path):
    from PIL import Image

    path = tmp_path / "blocks.png"
    Image.fromarray(_blocks_image()).save(path)
    return path


def _argv(path, tmp_path, *extra):
    return [str(path), "--out", str(tmp_path / "out"), *extra]


def _feature_count(path):
    with open(path, encoding="utf-8") as f:
        return len(json.load(f)["features"])


def test_sweep_writes_every_scale(example, blocks, tmp_path, capsys):
    example.main(_argv(blocks, tmp_path, "--scale", "10,50,200"))
    out = tmp_path / "out"
    for tag in ("10", "50", "200"):
        assert (out / f"regions_{tag}.geojson").is_file()
        assert (out / f"regions_{tag}.csv").is_file()
    assert (out / "pipeline.json").is_file()
    assert (out / "workspace").is_dir()


def test_larger_scale_gives_fewer_regions(example, blocks, tmp_path, capsys):
    example.main(_argv(blocks, tmp_path, "--scale", "10,50,200"))
    counts = [_feature_count(tmp_path / "out" / f"regions_{t}.geojson") for t in ("10", "50", "200")]
    assert counts[0] >= counts[1] >= counts[2]
    assert counts[2] < counts[0]
    printed = capsys.readouterr().out
    assert f"scale 10: {counts[0]} regions" in printed


@pytest.mark.parametrize("value", ["", "abc", "0", "-5", "nan", "inf", "20,,50", "20,20",
                                   "20,20.0", "1e7"])
def test_bad_scale_exits_2(example, blocks, tmp_path, capsys, value):
    with pytest.raises(SystemExit) as exc:
        example.main(_argv(blocks, tmp_path, f"--scale={value}"))
    assert exc.value.code == 2
    assert "--scale" in capsys.readouterr().err


def test_bad_roi_exits_2(example, blocks, tmp_path, capsys):
    with pytest.raises(SystemExit) as exc:
        example.main(_argv(blocks, tmp_path, "--roi", "10,20,30"))
    assert exc.value.code == 2
    assert "--roi" in capsys.readouterr().err


def test_library_refusal_names_the_scale(example, blocks, tmp_path, capsys):
    with pytest.raises(SystemExit) as exc:
        example.main(_argv(blocks, tmp_path, "--scale", "50", "--level", "5"))
    assert str(exc.value.code).startswith("scale 50: ")


def test_rerun_with_other_scales(example, blocks, tmp_path, capsys):
    """A re-run writes the scales given now; an earlier run's files stay (the manual says so)."""
    example.main(_argv(blocks, tmp_path, "--scale", "10,50"))
    before = (tmp_path / "out" / "regions_10.geojson").stat().st_mtime_ns
    example.main(_argv(blocks, tmp_path, "--scale", "200"))
    names = sorted(f.name for f in (tmp_path / "out").glob("regions_*"))
    assert names == ["regions_10.csv", "regions_10.geojson", "regions_200.csv",
                     "regions_200.geojson", "regions_50.csv", "regions_50.geojson"]
    assert (tmp_path / "out" / "regions_10.geojson").stat().st_mtime_ns == before


def test_roi_beyond_the_scene_is_clipped(example, blocks, tmp_path, capsys):
    from PIL import Image

    example.main(_argv(blocks, tmp_path, "--scale", "50", "--roi", "256,0,5000,5000"))
    captured = capsys.readouterr()
    assert "--roi clipped to the scene: 256,0,256,512" in captured.err
    assert Image.open(tmp_path / "out" / "scales.png").size == (256, 512 + 24)


def test_roi_outside_the_scene_exits_2(example, blocks, tmp_path, capsys):
    with pytest.raises(SystemExit) as exc:
        example.main(_argv(blocks, tmp_path, "--roi", "600,600,10,10"))
    assert exc.value.code == 2
    assert "--roi" in capsys.readouterr().err


def test_scale_tag(example):
    assert example.scale_tag(20.0) == "20"
    assert example.scale_tag(12.5) == "12_5"


def test_overlay_has_one_panel_per_scale(example, blocks, tmp_path, capsys):
    from PIL import Image

    example.main(_argv(blocks, tmp_path, "--scale", "10,50,200"))
    image = Image.open(tmp_path / "out" / "scales.png")
    assert image.size == (3 * 512, 512 + 24)


def test_overlay_follows_the_roi(example, blocks, tmp_path, capsys):
    from PIL import Image

    example.main(_argv(blocks, tmp_path, "--scale", "50", "--roi", "0,0,256,128"))
    assert Image.open(tmp_path / "out" / "scales.png").size == (256, 128 + 24)


def test_greyscale_image_runs(example, tmp_path, capsys):
    from PIL import Image

    grey_path = tmp_path / "grey.png"
    Image.fromarray(_blocks_image()).convert("L").save(grey_path)
    example.main(_argv(grey_path, tmp_path, "--scale", "50"))
    assert (tmp_path / "out" / "scales.png").is_file()
    assert "scale 50: " in capsys.readouterr().out


@pytest.fixture
def half_glass(tmp_path):
    """The blocks image with its left half blank glass: tissue_detection.py finds the right
    half only."""
    from PIL import Image

    image = _blocks_image()
    image[:, :256] = 245
    path = tmp_path / "half.png"
    Image.fromarray(image).save(path)
    return path


def _detect_tissue(tmp_path, slide):
    """Runs tissue_detection.py into the workspace the sweep will use, <out>/workspace."""
    spec = importlib.util.spec_from_file_location(
        "tissue_detection_for_mrs", os.path.join(os.path.dirname(_EXAMPLE), "tissue_detection.py"))
    tissue = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tissue)
    (tmp_path / "out").mkdir(exist_ok=True)
    tissue.main([str(slide), "--workspace", str(tmp_path / "out" / "workspace"),
                 "--out", str(tmp_path / "tissue_out")])


def _min_x(path):
    with open(path, encoding="utf-8") as f:
        features = json.load(f)["features"]
    return min(x for feature in features for x, _ in feature["geometry"]["coordinates"][0])


def test_tissue_layer_restricts_the_regions(example, half_glass, tmp_path, capsys):
    _detect_tissue(tmp_path, half_glass)
    capsys.readouterr()
    example.main(_argv(half_glass, tmp_path, "--scale", "50"))
    assert "restricted to layer 'tissue' (1 region)" in capsys.readouterr().out
    assert _min_x(tmp_path / "out" / "regions_50.geojson") >= 250


def test_without_tissue_layer_the_whole_image_is_segmented(example, half_glass, tmp_path, capsys):
    example.main(_argv(half_glass, tmp_path, "--scale", "50"))
    assert "no layer 'tissue'" in capsys.readouterr().out
    assert _min_x(tmp_path / "out" / "regions_50.geojson") == 0


def test_empty_tissue_layer_gives_no_regions(example, half_glass, tmp_path, capsys):
    import slideio
    from slideio_processor import Workspace

    scene = slideio.open_slide(str(half_glass), "GDAL").get_scene(0)
    (tmp_path / "out").mkdir()
    with Workspace.create(str(tmp_path / "out" / "workspace"), scene, scene=0) as ws:
        ws.declare_layer("tissue")
    example.main(_argv(half_glass, tmp_path, "--scale", "50"))
    out = capsys.readouterr().out
    assert "layer 'tissue' is empty" in out
    assert "scale 50: 0 regions" in out
