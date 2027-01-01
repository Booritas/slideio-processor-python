"""Workspace.run_stage: results, progress, cancellation, Ctrl-C, causes and the long-call lock."""
import _thread
import gc
import threading
import time

import numpy
import pytest
from slideio_processor import (
    Cancellation,
    CancelledError,
    ExportSpec,
    InvalidArgumentError,
    IoError,
    LogLevel,
    Operation,
    Output,
    PipelineSpec,
    StageDefinition,
    StageError,
    StageRunResult,
    StageStatus,
    Workspace,
    configure_logging,
)
from support.workspaces import nuclei_definition


def _nuclei(path, slide):
    ws = Workspace.create(path, slide)
    ws.declare_layer("nuclei")
    ws.declare_stage(nuclei_definition())
    return ws


def _raster_stage(ws, operation, name="python"):
    """Declares a raster "grey" and a stage `name` running `operation` (an Operation subclass)."""
    ws.declare_raster("grey", "float32")
    ws.declare_stage(StageDefinition(name, PipelineSpec().add(operation), writes_raster="grey"))


def _mean(tile):
    return tile.mean(axis=2, dtype=numpy.float32)


def test_run_stage_writes_objects(blob_slide, tmp_path):
    with _nuclei(tmp_path / "ws", blob_slide) as ws:
        r = ws.run_stage("nuclei")
        assert isinstance(r, StageRunResult)
        assert r.name == "nuclei"
        assert r.objects_written == 9
        assert r.rerun is False
        assert r.truncated_objects == 0      # the PNG is one tile
        assert r.edges_asserted == 0
        info = ws.stage("nuclei")
        assert info.status is StageStatus.COMPLETE
        assert info.completed_at is not None
        with pytest.raises(AttributeError):
            r.rerun = True


def test_rerun_reports_rerun(nuclei_workspace):
    r = nuclei_workspace.run_stage("nuclei")
    assert r.rerun is True
    assert r.objects_written == 9


def test_unknown_stage_named(blob_slide, tmp_path):
    with _nuclei(tmp_path / "ws", blob_slide) as ws:
        with pytest.raises(InvalidArgumentError, match="'nope'"):
            ws.run_stage("nope")
        with pytest.raises(TypeError, match="^Workspace: "):
            ws.run_stage(3)


def test_run_stage_progress(blob_slide, tmp_path):
    calls = []
    with _nuclei(tmp_path / "ws", blob_slide) as ws:
        ws.run_stage("nuclei", progress=lambda *a: calls.append(a))
    assert "nuclei" in {name for name, *_ in calls}
    nuclei = [c for c in calls if c[0] == "nuclei"]
    assert nuclei[-1][1] == 1.0
    for _name, fraction, completed, total in calls:
        assert 0.0 <= fraction <= 1.0
        assert 0 <= completed <= total


def test_run_stage_progress_raises(blob_slide, tmp_path):
    def progress(*args):
        1 / 0

    with _nuclei(tmp_path / "ws", blob_slide) as ws:
        with pytest.raises(ZeroDivisionError) as info:
            ws.run_stage("nuclei", progress=progress)
        assert isinstance(info.value.__context__, CancelledError)
        assert ws.stage("nuclei").status is StageStatus.CANCELLED


def test_run_stage_cancelled_before_the_run_changes_nothing(blob_slide, tmp_path):
    c = Cancellation()
    c.cancel()
    with _nuclei(tmp_path / "ws", blob_slide) as ws:
        with pytest.raises(CancelledError):
            ws.run_stage("nuclei", cancellation=c)
        info = ws.stage("nuclei")
        assert info.status is StageStatus.PENDING
        assert info.outcome == ""
        assert info.counters is None
        assert ws.count(layer="nuclei") == 0


def test_bad_cancellation_refused(blob_slide, tmp_path):
    with _nuclei(tmp_path / "ws", blob_slide) as ws:
        with pytest.raises(TypeError, match="^Workspace: "):
            ws.run_stage("nuclei", cancellation=object())


def test_run_stage_keyboard_interrupt(blob_slide, tmp_path):
    # The library checks the token before each tile and before each operation of a tile,
    # so the first of two operations holds its tile until Ctrl-C has cancelled the run:
    # the check before the second one stops it. (A cancellation that lands in the last
    # operation of the last tile is not observed; the stage then completes.)
    started = threading.Event()

    class Slow(Operation):
        name = "test.run_stage_keyboard_interrupt"
        version = "1"
        output = Output.RASTER

        def apply(self, tile, context):
            started.set()
            deadline = time.monotonic() + 30
            while not context.cancelled and time.monotonic() < deadline:
                time.sleep(0.01)
            return _mean(tile)

    class Then(Operation):
        name = "test.run_stage_keyboard_interrupt_then"
        version = "1"
        output = Output.RASTER

        def apply(self, tile, context):
            return numpy.ascontiguousarray(tile.reshape(tile.shape[:2]), dtype=numpy.float32)

    def interrupt():
        if started.wait(30):
            _thread.interrupt_main()

    with Workspace.create(tmp_path / "ws", blob_slide) as ws:
        ws.declare_raster("grey", "float32")
        ws.declare_stage(StageDefinition("python", PipelineSpec().add(Slow).add(Then), writes_raster="grey"))
        timer = threading.Thread(target=interrupt)
        timer.start()
        start = time.monotonic()
        try:
            with pytest.raises(KeyboardInterrupt) as info:
                ws.run_stage("python")
        finally:
            timer.join()
        assert time.monotonic() - start < 20
        assert isinstance(info.value.__cause__, CancelledError)
        assert ws.stage("python").status is StageStatus.CANCELLED
        assert ws.stage("python").outcome == "cancelled"
        assert ws.stage("python").counters == {}


def test_python_operation_failure_is_the_cause(blob_slide, tmp_path):
    class Broken(Operation):
        name = "test.run_stage_failure_is_the_cause"
        version = "1"
        output = Output.RASTER

        def apply(self, tile, context):
            raise ValueError("boom")

    with Workspace.create(tmp_path / "ws", blob_slide) as ws:
        _raster_stage(ws, Broken)
        with pytest.raises(StageError) as info:
            ws.run_stage("python")
        assert info.value.operation_name == Broken.name
        assert isinstance(info.value.__cause__, ValueError)
        assert str(info.value.__cause__) == "boom"
        assert ws.stage("python").status is StageStatus.FAILED
        assert "boom" in ws.stage("python").outcome
        assert ws.stage("python").counters == {}


def test_read_only_refuses_run(nuclei_workspace):
    with Workspace.open_read_only(nuclei_workspace.path) as reader:
        with pytest.raises(InvalidArgumentError, match="^Workspace: .*read-only"):
            reader.run_stage("nuclei")


def test_closed_workspace_refuses_run(blob_slide, tmp_path):
    ws = _nuclei(tmp_path / "ws", blob_slide)
    ws.close()
    with pytest.raises(IoError, match="closed"):
        ws.run_stage("nuclei")


def test_concurrent_long_call_refused(blob_slide, tmp_path):
    started = threading.Event()
    release = threading.Event()

    class Blocking(Operation):
        name = "test.run_stage_concurrent_long_call"
        version = "1"
        output = Output.RASTER

        def apply(self, tile, context):
            started.set()
            release.wait(60)
            return _mean(tile)

    results = []
    errors = []
    ws = Workspace.create(tmp_path / "ws", blob_slide)
    try:
        _raster_stage(ws, Blocking)

        def first():
            try:
                results.append(ws.run_stage("python"))
            except BaseException as error:  # noqa: B036
                errors.append(error)

        t = threading.Thread(target=first)
        t.start()
        try:
            assert started.wait(60)
            with pytest.raises(InvalidArgumentError, match="^Workspace: .*stage run or an export.*in progress"):
                ws.run_stage("python")
            with pytest.raises(InvalidArgumentError, match="^Workspace: .*stage run or an export.*in progress"):
                ws.export(ExportSpec.csv("n.csv", "nuclei"), tmp_path / "out")
            assert not (tmp_path / "out").exists()
            with pytest.raises(InvalidArgumentError, match="^Workspace: cannot close while a stage run or an export"):
                ws.close()
            assert not ws.closed
            # Queries run alongside.
            assert ws.stage("python").status is StageStatus.RUNNING
        finally:
            release.set()
            t.join(60)
        assert not t.is_alive()
        assert not errors
        assert len(results) == 1 and results[0].name == "python"
        # Once the first run has finished, the object runs again.
        assert ws.run_stage("python").rerun is True
    finally:
        release.set()
        ws.close()
    assert ws.closed


def test_drop_unclosed_workspaces_while_stage_runs(blob_slide, seam_slide, tmp_path):
    """Unclosed workspaces are dropped and collected again and again on the main thread
    while a three-tile stage runs on worker threads, with the library logging to Python at
    TRACE. Each drop closes a store from the native deleter, which releases the GIL; the
    run and the drops must all finish.

    Limitation (see the task 5 fix report): this is a liveness check, not a proof. With the
    deleter's GIL release reverted, the test still passes: closing one workspace's store
    waits on no lock that another workspace's run holds while it waits for the GIL, and
    the library logs nothing from the tile workers during such a run. A deadlock needs a
    thread that holds a lock the closing store waits on and wants the GIL, which this
    library build does not offer to a test."""
    tiles = []

    class Steady(Operation):
        name = "test.drop_unclosed_workspaces_while_stage_runs"
        version = "1"
        output = Output.RASTER
        max_concurrency = 1

        def apply(self, tile, context):
            tiles.append(True)
            time.sleep(0.2)
            return _mean(tile)

    configure_logging(LogLevel.TRACE, python=True)
    try:
        with Workspace.create(tmp_path / "ws", seam_slide) as ws:
            _raster_stage(ws, Steady)
            errors = []

            def run():
                try:
                    ws.run_stage("python")
                except BaseException as error:  # noqa: B036
                    errors.append(error)

            t = threading.Thread(target=run)
            t.start()
            drops = 0
            try:
                deadline = time.monotonic() + 60
                while (t.is_alive() or drops < 3) and time.monotonic() < deadline:
                    other = Workspace.create(tmp_path / f"other{drops}", blob_slide)
                    other.declare_layer("tissue")
                    del other
                    gc.collect()
                    drops += 1
            finally:
                t.join(60)
            assert not t.is_alive()
            assert not errors
            assert len(tiles) == 3
            assert drops >= 3
        # Every dropped workspace's lock is free again.
        for i in range(drops):
            Workspace.open(tmp_path / f"other{i}").close()
    finally:
        configure_logging(LogLevel.WARNING)


def test_close_between_checks_refuses_run(blob_slide, tmp_path):
    """A close() that lands after run_stage's first closed check, while the arguments are
    validated, still gives IoError: the check is repeated atomically with close()."""
    ws = _nuclei(tmp_path / "ws", blob_slide)

    class ClosingName(str):
        def encode(self, *args, **kwargs):
            ws.close()  # runs inside run_stage's argument validation
            return str.encode(self, *args, **kwargs)

    try:
        with pytest.raises(IoError, match="^Workspace: the workspace is closed$"):
            ws.run_stage(ClosingName("nuclei"))
        assert ws.closed
    finally:
        ws.close()


def test_concurrent_second_close_is_a_no_op(blob_slide, tmp_path):
    """While one close() is inside the native close, a second close() returns at once and
    run_stage gives IoError, not 'in progress'."""
    ws = _nuclei(tmp_path / "ws", blob_slide)
    native = ws._native
    entered = threading.Event()
    release = threading.Event()

    class SlowClose:
        def close(self):
            entered.set()
            release.wait(30)
            native.close()

    ws._native = SlowClose()
    errors = []

    def first():
        try:
            ws.close()
        except BaseException as error:  # noqa: B036
            errors.append(error)

    t = threading.Thread(target=first)
    t.start()
    try:
        assert entered.wait(30)
        assert ws.close() is None
        with pytest.raises(IoError, match="closed"):
            ws.run_stage("nuclei")
    finally:
        release.set()
        t.join(30)
    assert not t.is_alive()
    assert not errors
    assert ws.closed
    # The native close ran once: the lock is free again.
    Workspace.open(tmp_path / "ws").close()


def test_mutations_refused_during_long_call(blob_slide, tmp_path):
    """Decision 8: only queries run alongside a long call. Every declare, drop and
    mark_stale of the same object is refused while a stage run is in progress, so a changed
    definition cannot be stored under the running stage; after the run they succeed."""
    started = threading.Event()
    release = threading.Event()

    class Blocking(Operation):
        name = "test.mutations_refused_during_long_call"
        version = "1"
        output = Output.RASTER

        def apply(self, tile, context):
            started.set()
            release.wait(60)
            return _mean(tile)

    in_progress = "^Workspace: cannot .* while a stage run or an export of this object is in progress$"
    changed = StageDefinition("python", PipelineSpec().add(Blocking), writes_raster="other")
    errors = []
    ws = Workspace.create(tmp_path / "ws", blob_slide)
    try:
        _raster_stage(ws, Blocking)
        ws.declare_raster("other", "float32")
        ws.declare_primitive_layer("cells")

        def run():
            try:
                ws.run_stage("python")
            except BaseException as error:  # noqa: B036
                errors.append(error)

        t = threading.Thread(target=run)
        t.start()
        try:
            assert started.wait(60)
            with pytest.raises(InvalidArgumentError, match=in_progress):
                ws.declare_stage(changed)
            with pytest.raises(InvalidArgumentError, match=in_progress):
                ws.declare_layer("nuclei")
            with pytest.raises(InvalidArgumentError, match=in_progress):
                ws.declare_primitive_layer("more")
            with pytest.raises(InvalidArgumentError, match=in_progress):
                ws.drop_layer("cells")
            with pytest.raises(InvalidArgumentError, match=in_progress):
                ws.declare_raster("third", "uint8")
            with pytest.raises(InvalidArgumentError, match=in_progress):
                ws.mark_stale("python")
            # Queries run alongside.
            assert ws.stage("python").status is StageStatus.RUNNING
        finally:
            release.set()
            t.join(60)
        assert not t.is_alive()
        assert not errors
        info = ws.stage("python")
        assert info.status is StageStatus.COMPLETE and not info.stale
        assert "other" not in info.record
        # Once the run has finished, every mutation succeeds.
        ws.mark_stale("python")
        assert ws.stage("python").stale
        assert ws.declare_stage(changed).stale
        ws.declare_layer("nuclei")
        ws.declare_primitive_layer("more")
        ws.drop_layer("cells")
        ws.declare_raster("third", "uint8")
    finally:
        release.set()
        ws.close()


def test_bad_progress_refused(blob_slide, tmp_path):
    with _nuclei(tmp_path / "ws", blob_slide) as ws:
        with pytest.raises(TypeError, match="^Workspace: progress must be callable or None"):
            ws.run_stage("nuclei", progress=3)
        assert ws.stage("nuclei").status is StageStatus.PENDING


def test_second_ctrl_c_waits_for_the_run(blob_slide, tmp_path):
    """A second Ctrl-C while the cancelled run is still stopping does not end run_stage
    early: it returns (with KeyboardInterrupt) only once the native call has finished, and
    close() is refused until then. Deterministic: a SIGINT handler reports each interrupt it
    raises, and the run's operation stays blocked until the waiting loop re-asserts the
    cancellation after the second interrupt."""
    import signal

    started = threading.Event()
    release = threading.Event()
    finished = threading.Event()
    handled = [threading.Event(), threading.Event()]
    waiting_again = threading.Event()
    proceed = threading.Event()
    seen = []
    close_errors = []

    def handler(signum, frame):
        handled[min(len(seen), 1)].set()
        seen.append(signum)
        raise KeyboardInterrupt

    class Recording(Cancellation):
        def cancel(self):
            super().cancel()
            if handled[1].is_set():
                waiting_again.set()
                proceed.set()

    class Blocking(Operation):
        name = "test.second_ctrl_c_waits_for_the_run"
        version = "1"
        output = Output.RASTER

        def apply(self, tile, context):
            started.set()
            release.wait(60)
            finished.set()
            return _mean(tile)

    class Then(Operation):
        name = "test.second_ctrl_c_waits_for_the_run_then"
        version = "1"
        output = Output.RASTER

        def apply(self, tile, context):
            return numpy.ascontiguousarray(tile.reshape(tile.shape[:2]), dtype=numpy.float32)

    ws = Workspace.create(tmp_path / "ws", blob_slide)

    def interrupter():
        try:
            if not started.wait(30):
                return
            _thread.interrupt_main()
            if not handled[0].wait(30):
                return
            _thread.interrupt_main()
            if not handled[1].wait(30):
                return
            # Either run_stage is back in its wait (fixed) or it has returned (broken).
            if proceed.wait(30) and waiting_again.is_set():
                try:
                    ws.close()
                except InvalidArgumentError as error:
                    close_errors.append(error)
        finally:
            release.set()

    previous = signal.signal(signal.SIGINT, handler)
    try:
        ws.declare_raster("grey", "float32")
        ws.declare_stage(StageDefinition("python", PipelineSpec().add(Blocking).add(Then), writes_raster="grey"))
        helper = threading.Thread(target=interrupter)
        helper.start()
        try:
            with pytest.raises(KeyboardInterrupt) as info:
                ws.run_stage("python", cancellation=Recording())
            finished_at_return = finished.is_set()
        finally:
            proceed.set()
            helper.join(60)
        assert len(seen) == 2
        assert finished_at_return, "run_stage returned while the native run was still going"
        assert len(close_errors) == 1
        assert "cannot close while a stage run" in str(close_errors[0])
        assert not ws.closed
        assert isinstance(info.value.__cause__, CancelledError)
        assert ws.stage("python").status is StageStatus.CANCELLED
        assert ws.stage("python").outcome == "cancelled"
        assert ws.stage("python").counters == {}
    finally:
        signal.signal(signal.SIGINT, previous)
        release.set()
        ws.close()


def test_override_reaches_csv(blob_slide, tmp_path):
    from slideio_processor import ExportSpec
    from support.workspaces import nuclei_definition

    with Workspace.create(tmp_path / "ws", blob_slide, pixel_size_um=0.25) as ws:
        ws.declare_layer("nuclei")
        ws.declare_stage(nuclei_definition())
        ws.run_stage("nuclei")
        pixel_areas = sorted(o.measurements["area"] for o in ws.objects())
        ws.export(ExportSpec.csv("n.csv", "nuclei"), tmp_path / "out")
    # The CSV carries area.um2 only; the pixel area is the stored "area" measurement.
    lines = [line for line in (tmp_path / "out" / "n.csv").read_text(encoding="utf-8").splitlines()
             if not line.startswith("#")]
    header = lines[0].split(",")
    um2 = sorted(float(line.split(",")[header.index("area.um2")]) for line in lines[1:])
    assert len(um2) == len(pixel_areas) == 9
    assert um2 == pytest.approx([area * 0.0625 for area in pixel_areas])


_COUNTS = ("dropped_pixels", "removed_objects", "kept_whole_objects", "oversize_objects",
           "merged_objects", "objects_imported", "labels_registered", "features_skipped", "objects_annotated",
           "objects_skipped")


def test_counts_are_zero_without_refinement(nuclei_workspace):
    r = nuclei_workspace.run_stage("nuclei")
    assert all(getattr(r, field) == 0 for field in _COUNTS)
    assert all(type(getattr(r, field)) is int for field in _COUNTS)


def test_watershed_reports_dropped_pixels(blob_slide, tmp_path):
    """Markers that reach only 6 pixels cannot cover discs of radius 40: with Drop, the
    unreached foreground is left out and counted."""
    from slideio_processor import PipelineSpec, StageDefinition, Workspace

    spec = (PipelineSpec()
            .add("pixel.colour_convert", **{"from": "Rgb", "to": "Grey"})
            .add("pixel.threshold_fixed", value=128.0, direction="Below")
            .add("pixel.distance_transform")
            .add("segment.watershed", minimumMarkerDistancePx=5, maximumMarkerSpacingPx=6,
                 unreachedForeground="Drop"))
    with Workspace.create(tmp_path / "ws", blob_slide) as ws:
        ws.declare_layer("cells")
        ws.declare_stage(StageDefinition("cells", spec, writes_layers=("cells",)))
        r = ws.run_stage("cells")
    assert r.dropped_pixels > 0
    assert r.removed_objects == r.kept_whole_objects == r.oversize_objects == 0
