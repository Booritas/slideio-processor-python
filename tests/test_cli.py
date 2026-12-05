import re
import subprocess
import sys

import pytest

from slideio_processor.cli import main


def _args(tmp_path, pipeline, slide, ws="ws", out="out", *extra):
    return ["run", "--pipeline", str(pipeline), "--slide", str(slide),
            "--workspace", str(tmp_path / ws), "--out", str(tmp_path / out), *extra]


@pytest.fixture
def pipeline_path(tmp_path, three_stage_json):
    p = tmp_path / "three_stage.json"
    p.write_text(three_stage_json, encoding="utf-8")
    return p


def test_run_prints_summary_and_exits_0(tmp_path, pipeline_path, blob_slide, capsys):
    assert main(_args(tmp_path, pipeline_path, blob_slide, "ws", "out", "--quiet")) == 0
    captured = capsys.readouterr()
    lines = captured.out.splitlines()
    assert lines[:3] == ["stage tissue: ran, 9 objects", "stage nuclei: ran, 9 objects",
                         "stage prob: ran, 0 objects"]
    assert len(lines) == 7
    assert all(re.fullmatch(r"export \S+: \d+ bytes", line) for line in lines[3:])
    assert captured.err == ""


def test_second_run_reports_current(tmp_path, pipeline_path, blob_slide, capsys):
    args = _args(tmp_path, pipeline_path, blob_slide, "ws", "out", "--quiet")
    assert main(args) == 0
    capsys.readouterr()
    assert main(args) == 0
    assert "stage tissue: current, not run" in capsys.readouterr().out.splitlines()


def test_progress_on_stderr(tmp_path, pipeline_path, blob_slide, capsys):
    assert main(_args(tmp_path, pipeline_path, blob_slide)) == 0
    err = capsys.readouterr().err.splitlines()
    assert any(re.fullmatch(r"(tissue|nuclei|prob): \d+%", line) for line in err)
    assert all(re.fullmatch(r".+: \d+%", line) for line in err)


def test_cli_errors_exit_1(tmp_path, pipeline_path, blob_slide, capsys):
    other = tmp_path / "other_secret.png"
    other.write_bytes(blob_slide.read_bytes())
    assert main(_args(tmp_path, pipeline_path, blob_slide, "bound", "o1", "--quiet")) == 0
    capsys.readouterr()
    cases = [
        _args(tmp_path, tmp_path / "missing_pipeline.json", blob_slide, "w1", "o2", "--quiet"),
        _args(tmp_path, pipeline_path, tmp_path / "missing_slide.png", "w2", "o3", "--quiet"),
        _args(tmp_path, pipeline_path, other, "bound", "o4", "--quiet"),
    ]
    for argv in cases:
        assert main(argv) == 1
        captured = capsys.readouterr()
        assert captured.err.startswith("error: ")
        assert re.match(r"error: \w+Error: ", captured.err)


def test_usage_error_exits_2(capsys):
    with pytest.raises(SystemExit) as info:
        main(["run"])
    assert info.value.code == 2
    assert "required" in capsys.readouterr().err


def test_usage_error_prints_argparse_message(tmp_path, pipeline_path, blob_slide, capsys):
    stray = tmp_path / "stray_secret_dir" / "patient_slide.svs"
    with pytest.raises(SystemExit) as info:
        main(_args(tmp_path, pipeline_path, blob_slide, "ws", "out", "--quiet", str(stray)))
    assert info.value.code == 2
    assert "unrecognized arguments" in capsys.readouterr().err


def test_scene_out_of_int32_exits_1(tmp_path, pipeline_path, blob_slide, capsys):
    argv = _args(tmp_path, pipeline_path, blob_slide, "ws", "out", "--scene", "99999999999", "--quiet")
    assert main(argv) == 1
    captured = capsys.readouterr()
    assert captured.err.startswith("error: ")
    assert "the scene 99999999999 is out of range" in captured.err


def test_unexpected_error_prints_class_and_message(tmp_path, pipeline_path, blob_slide, capsys, monkeypatch):
    from slideio_processor import cli

    def boom(args):
        raise RuntimeError(f"failed on {args.slide}")

    monkeypatch.setattr(cli, "_run", boom)
    assert main(_args(tmp_path, pipeline_path, blob_slide, "ws", "out", "--quiet")) == 1
    captured = capsys.readouterr()
    assert captured.err == f"error: RuntimeError: failed on {blob_slide}\n"
    assert captured.out == ""


def test_module_entry_point():
    done = subprocess.run([sys.executable, "-m", "slideio_processor", "--help"],
                          capture_output=True, text=True)
    assert done.returncode == 0
    assert "run" in done.stdout


def _pixel_sizes(out):
    lines = [x for x in (out / "nuclei.csv").read_text(encoding="utf-8").splitlines() if not x.startswith("#")]
    header = lines[0].split(",")
    rows = [x.split(",") for x in lines[1:]]
    return [float(r[header.index("boundingBox.width.um")]) / float(r[header.index("bbox_width")]) for r in rows]


def test_run_pixel_size_flags(tmp_path, pipeline_path, dpi_slide, capsys):
    args = _args(tmp_path, pipeline_path, dpi_slide, "ws", "out", "--quiet", "--pixel-size-um", "0.25")
    assert main(args) == 0
    assert _pixel_sizes(tmp_path / "out") == pytest.approx([0.25] * 9)
    args = _args(tmp_path, pipeline_path, dpi_slide, "ws", "out2", "--quiet", "--slide-pixel-size")
    assert main(args) == 0
    assert _pixel_sizes(tmp_path / "out2") == pytest.approx([352.78] * 9, rel=1e-3)
    capsys.readouterr()
    both = _args(tmp_path, pipeline_path, dpi_slide, "ws", "out3", "--pixel-size-um", "0.25", "--slide-pixel-size")
    with pytest.raises(SystemExit) as exit_info:
        main(both)
    assert exit_info.value.code == 2
    assert "not allowed with" in capsys.readouterr().err


@pytest.mark.parametrize("value", ["-2", "0", "nan", "inf", "-inf", "abc"])
def test_run_pixel_size_invalid_exits_2(tmp_path, pipeline_path, blob_slide, capsys, value):
    args = _args(tmp_path, pipeline_path, blob_slide, "ws", "out", "--quiet", f"--pixel-size-um={value}")
    with pytest.raises(SystemExit) as exit_info:
        main(args)
    assert exit_info.value.code == 2
    assert "--pixel-size-um" in capsys.readouterr().err
