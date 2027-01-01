"""SlideRun: runs a pipeline file against one slide scene and writes its exports."""
import dataclasses
import importlib
import math
import numbers
import threading
from typing import Callable, Optional, Tuple

from ._loader import load_native
from ._runner import operation_causes, run_interruptibly
from .configuration import Configuration
from .errors import InvalidArgumentError
from .pipeline_file import _path_string, _text

_INT32_MIN = -(2**31)
_INT32_MAX = 2**31 - 1
_RUN_IN_PROGRESS = "SlideRun: a run of this object is in progress"

_native = load_native()


def _pixel_size(value, who):
    """The level-0 pixel size in micrometres as a float, or None for None. A bool, a
    non-number, or a value that is not finite and above 0 raises InvalidArgumentError naming
    repr(value)."""
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, numbers.Real):
        raise InvalidArgumentError(f"{who}: pixel_size_um must be a number of micrometres above 0, got {value!r}")
    try:
        number = float(value)
    except OverflowError:
        number = math.inf
    if not math.isfinite(number) or number <= 0:
        raise InvalidArgumentError(f"{who}: pixel_size_um must be finite and above 0, got {value!r}")
    return number


class Cancellation:
    """A cancellation flag for a run. cancel() may be called from any thread; it is
    permanent and idempotent."""

    __slots__ = ("_source",)

    def __init__(self):
        self._source = _native._CancellationSource()

    def cancel(self):
        """Requests cancellation of every run given this object."""
        self._source.cancel()

    @property
    def cancelled(self):
        return self._source.is_cancelled()

    def __repr__(self):
        return f"Cancellation(cancelled={self.cancelled})"


@dataclasses.dataclass(frozen=True)
class StageResult:
    """One stage of a run: whether it ran (False when it was complete and current) and
    what it wrote. truncated_objects counts dropped tile views, not distinct objects.
    dropped_pixels counts the foreground pixels a segment.watershed with
    unreachedForeground "Drop" left out (analysis-level pixels). The other three come from
    segment.refine_objects: removed_objects the selected objects an action removed,
    kept_whole_objects those left whole (their pieces absorbed into one, or the neck test
    refusing the split), oversize_objects the objects larger than maximumObjectSizePx, kept
    or left out as oversizeObjects says. Each is 0 for a stage without such an operation.
    merged_objects counts the objects merging took away, the sum over merged groups of the
    members less one; 0 for a stage without a merging action.
    objects_imported counts the objects an import stage's file gave; labels_registered the
    labels a PERMISSIVE import added to the vocabulary (0 under STRICT); features_skipped the
    GeoJSON features without a supported geometry or, for a label mask, the truncated objects.
    All three are 0 for a stage with a pipeline and when ran is False. A file changed under the
    same path does not make an import stage stale: to re-import it, call
    Workspace.run_stage() again, or Workspace.mark_stale() before the run.
    objects_annotated counts the objects an object stage's rule annotated and objects_skipped
    those it left alone; both are 0 for a stage with a pipeline or an import and when ran is
    False."""

    name: str
    ran: bool
    objects_written: int
    truncated_objects: int
    dropped_pixels: int
    removed_objects: int
    kept_whole_objects: int
    oversize_objects: int
    merged_objects: int
    objects_imported: int
    labels_registered: int
    features_skipped: int
    objects_annotated: int
    objects_skipped: int


@dataclasses.dataclass(frozen=True)
class ExportResult:
    """One export of a run: its plain file name and the bytes written."""

    file: str
    bytes: int


@dataclasses.dataclass(frozen=True)
class SlideRunResult:
    """What a run did, per stage and per export, in pipeline-file order."""

    stages: Tuple[StageResult, ...]
    exports: Tuple[ExportResult, ...]


class SlideRun:
    """Runs a pipeline file against one slide scene.

    The workspace directory is created on the first run and reused by later ones, which
    run only the stages that are not current. The exports go to the out directory. The
    paths are str or os.PathLike. slide_id is the identifier the CSV and GeoJSON exports
    carry; the default "" means they carry none. configuration is a Configuration; None
    means the library defaults.

    pixel_size_um (a float above 0, micrometres) overrides the slide's level-0 pixel size and
    is stored in the workspace, where later runs keep using it; slide_pixel_size=True clears a
    stored override instead, so the slide's own value applies again (which makes every stage
    stale when an override was stored). With neither, the workspace keeps what it has. Giving
    both raises InvalidArgumentError.
    """

    __slots__ = ("_run", "_lock", "_requires")

    def __init__(self, pipeline, slide, workspace, out, *, scene=0, slide_id="", configuration=None,
                 pixel_size_um=None, slide_pixel_size=False):
        # Outside int32, pybind11's conversion would fail with a TypeError that
        # repeats every argument; refuse here with a clean message.
        # Negative scenes inside int32 are refused by the library, with its own message.
        if isinstance(scene, bool) or not isinstance(scene, int):
            raise InvalidArgumentError(f"SlideRun: the scene must be an int, got {scene!r}")
        if not _INT32_MIN <= scene <= _INT32_MAX:
            raise InvalidArgumentError(f"SlideRun: the scene {scene} is out of range")
        if configuration is None:
            configuration = Configuration()
        elif not isinstance(configuration, Configuration):
            raise TypeError(f"SlideRun: the configuration must be a Configuration, got {configuration!r}")
        pixel_size = _pixel_size(pixel_size_um, "SlideRun")
        if not isinstance(slide_pixel_size, bool):
            raise InvalidArgumentError(f"SlideRun: slide_pixel_size must be a bool, got {slide_pixel_size!r}")
        if pixel_size is not None and slide_pixel_size:
            raise InvalidArgumentError(
                f"SlideRun: pixel_size_um ({pixel_size_um!r}) and slide_pixel_size=True exclude each other")
        self._run = _native._SlideRun(pipeline._file, _path_string(slide), scene, _path_string(workspace),
                                      _path_string(out), _text(slide_id, "the slide id"), configuration._native(),
                                      pixel_size, slide_pixel_size)
        self._lock = threading.Lock()
        self._requires = tuple(pipeline.requires)

    def import_path(self, stage, path) -> "SlideRun":
        """Names the file an import stage reads, in place of the path the pipeline file
        carries. stage is a stage name, path a str or os.PathLike.

        The override stays in force for every later run of this SlideRun object and cannot
        be removed; another call for the same stage replaces the path. A path that differs
        from the workspace's record makes the stage and its dependents stale.

        The stage name is checked by run(), not here: a stage the file lacks or that
        imports no file makes every later run() of this object raise StageError naming it,
        before anything is created. Refused while a run of this object is in progress.
        Returns self."""
        if not _text(stage, "SlideRun: the stage name"):
            raise InvalidArgumentError(f"SlideRun: the stage name must not be empty, got {stage!r}")
        text = _path_string(path)
        if not text:
            raise InvalidArgumentError(f"SlideRun: the import path must not be empty, got {path!r}")
        if not self._lock.acquire(blocking=False):
            raise InvalidArgumentError(_RUN_IN_PROGRESS)
        try:
            self._run.import_path(stage, text)
        finally:
            self._lock.release()
        return self

    def run(self, *, progress: Optional[Callable[[str, float, int, int], None]] = None,
            cancellation: Optional[Cancellation] = None) -> SlideRunResult:
        """Runs the file: validates, opens or creates the workspace, runs what is not
        current and writes the exports.

        progress(name, fraction, completed, total) is called from worker threads. name is
        a stage name or the name of a library step: "export", "raster export" or
        "seam merge". When progress raises, the run is cancelled and its exception is
        raised, with the CancelledError as its __context__. Ctrl-C cancels the run and
        raises KeyboardInterrupt once the run has stopped. A cancelled run raises
        CancelledError and leaves no partial file. A cancellation seen before a stage
        starts leaves that stage as it was; the workspace may already have been created.

        When a Python operation's __init__ or apply raises, the run raises a StageError
        naming the operation, with that exception as its __cause__.

        The pipeline file's `requires` modules are imported first, on the calling thread. A
        module whose import raises (ImportError or anything else) gives an
        InvalidArgumentError naming it, with the original exception as its __cause__,
        before the workspace is touched.

        One object runs once at a time: run() while another run() of the same object is
        in progress raises InvalidArgumentError.
        """
        if not self._lock.acquire(blocking=False):
            raise InvalidArgumentError(_RUN_IN_PROGRESS)
        try:
            for module in self._requires:
                try:
                    importlib.import_module(module)
                except Exception as error:
                    raise InvalidArgumentError(
                        f"SlideRun: the required module {module!r} cannot be imported: "
                        f"{type(error).__name__}: {error}") from error
            if cancellation is None:
                cancellation = Cancellation()
            native = self._run
            with operation_causes():
                stages, exports = run_interruptibly(lambda: native.run(progress, cancellation._source), cancellation)
            return SlideRunResult(tuple(StageResult(*s) for s in stages), tuple(ExportResult(*e) for e in exports))
        finally:
            self._lock.release()
