"""Workspace: the directory that binds one slide scene to a store, with its layers and rasters."""
import contextlib
import dataclasses
import enum
import json
import os
import threading
from collections import abc
from typing import Callable, Iterator, Optional, Sequence, Tuple

import numpy

from . import _aggregates, _geometry
from . import objects as _objects
from ._loader import load_native
from ._runner import operation_causes, run_interruptibly
from .configuration import Configuration
from .errors import CancelledError, InvalidArgumentError, IoError
from .objects import ObjectBatch, ObjectQuery, ObjectRecord, ResultSummary
from .pipeline_file import ExportSpec, _path_string, _text
from .run import Cancellation, ExportResult, _pixel_size
from .stages import StageDefinition, StageInfo, _declare, _info

_native = load_native()

_INT32_MAX = 2**31 - 1
_MAX_PLANES = 65535

# The NumPy dtypes a raster may have, as the library's DataType values.
_RASTER_DTYPES = tuple(numpy.dtype(name) for name in (
    "uint8", "int8", "uint16", "int16", "uint32", "int32",
    "uint64", "int64", "float16", "float32", "float64"))


class LayerKind(enum.IntEnum):
    """Where a layer sits: in the semantic hierarchy, or outside it (primitive)."""

    SEMANTIC = 0
    PRIMITIVE = 1


@dataclasses.dataclass(frozen=True)
class Layer:
    """A declared layer. parent is None for a primitive layer and for a semantic layer
    directly above the pixel layer. object_count counts the objects stored in the layer,
    whatever their stage's status; dropped tells whether the (primitive) layer was dropped."""

    name: str
    kind: LayerKind
    parent: Optional[str]
    dropped: bool
    object_count: int


@dataclasses.dataclass(frozen=True)
class Raster:
    """A declared raster: its sample type, its plane count, and whether a stage has written it."""

    name: str
    dtype: numpy.dtype
    planes: int
    populated: bool


@dataclasses.dataclass(frozen=True, eq=False)
class RasterBlock:
    """A raster read on its own sample grid: samples is (rows, cols) for one plane, else
    (planes, rows, cols), dtype the raster's; rect is (x, y, width, height) in level-0 pixels,
    the area the samples cover; scale is the pixels per sample along x and y. Two blocks
    compare by identity: compare their samples with numpy.array_equal."""

    samples: numpy.ndarray
    rect: Tuple[int, int, int, int]
    scale: float


@dataclasses.dataclass(frozen=True)
class StageRunResult:
    """What one run_stage() did. rerun tells whether it replaced an earlier run (the stage
    was not Pending). truncated_objects counts dropped tile views, not distinct objects.
    dropped_pixels counts the foreground pixels a segment.watershed with
    unreachedForeground "Drop" left out (analysis-level pixels). The next three come from
    segment.refine_objects: removed_objects the selected objects an action removed,
    kept_whole_objects those left whole (their pieces absorbed into one, or the neck test
    refusing the split), oversize_objects the objects larger than maximumObjectSizePx, kept
    or left out as oversizeObjects says. Each is 0 for a stage without such an operation.
    merged_objects counts the objects merging took away, the sum over merged groups of the
    members less one; 0 for a stage without a merging action.
    The last three come from an import stage: objects_imported the objects the file gave,
    labels_registered the labels a Permissive import added to the vocabulary,
    features_skipped the GeoJSON features without a supported geometry or, for a label mask,
    the truncated objects; 0 for a stage with a pipeline. The last two come from an object
    stage (an object rule): objects_annotated the objects the rule annotated,
    objects_skipped those it left alone; together they are the objects the selection
    matched; 0 for a stage with a pipeline or an import."""

    name: str
    rerun: bool
    objects_written: int
    edges_asserted: int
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


def _name(value, what="the name"):
    try:
        return _text(value, what)
    except (TypeError, InvalidArgumentError) as error:
        raise type(error)(f"Workspace: {error}") from None


def _path(value, what):
    if not isinstance(value, (str, os.PathLike)):
        raise TypeError(f"Workspace: {what} must be a str or os.PathLike, got {value!r}")
    try:
        return _path_string(value)
    except (TypeError, InvalidArgumentError) as error:
        raise type(error)(f"Workspace: {what}: {error}") from None


def _configuration(configuration):
    if configuration is None:
        configuration = Configuration()
    if not isinstance(configuration, Configuration):
        raise TypeError(f"Workspace: configuration must be a Configuration or None, got {configuration!r}")
    return configuration._native()


def _is_scene(slide):
    # Decision 4: a slideio.Scene is recognised by duck typing.
    return hasattr(slide, "_native_handle") and hasattr(slide, "file_path")


def _scene_index(scene):
    if not isinstance(scene, int) or isinstance(scene, bool):
        raise TypeError(f"Workspace: scene must be an int, got {scene!r}")
    if not -_INT32_MAX - 1 <= scene <= _INT32_MAX:
        raise InvalidArgumentError(f"Workspace: scene {scene} is out of range")
    return int(scene)


def _require_scene_index(scene):
    if scene is None:
        raise InvalidArgumentError("Workspace: give scene=, the index of this scene in its slide")
    return _scene_index(scene)


class Workspace:
    """A directory holding one slide scene's analysis: its store, the binding to the slide
    and scene, and a scratch area.

    create() and open() give a writable workspace, which holds the store's writer lock
    until close(): a second writer, in this process or another, raises IoError.
    open_read_only() takes no lock and runs alongside a writer. Use it as a context
    manager, or call close().

    Over a slideio.Scene, the workspace shares the scene and keeps it, and with it its
    slide, open; scene= must then say which scene of its slide it is, since a Scene cannot
    tell. Reopening the workspace without a scene reopens the slide by its recorded path.

    Layers and rasters are named by str. Declaring one that exists with the same definition
    does nothing; with another definition it raises InvalidArgumentError. In a read-only
    workspace every declare, drop and mark_stale raises IoError, whatever it names. A closed
    workspace still answers path, slide_path, scene_index, read_only and closed; every other
    member raises IoError.

    One long call (run_stage or export) of an object runs at a time: a second one, close(),
    describe(), or any declare, drop or mark_stale of the object while it is in progress
    raises InvalidArgumentError. Queries may run alongside it from other threads.
    """

    __slots__ = ("_native", "_closed", "_path", "_slide_path", "_scene_index", "_read_only", "_state", "_running")

    def __init__(self, native):
        """Not for direct use: call create(), open() or open_read_only()."""
        self._native = native
        self._closed = False
        self._path = native.path()
        self._slide_path = native.slide_path()
        self._scene_index = native.scene_index()
        self._read_only = native.is_read_only()
        # _state guards _closed and _running, so that close() and the start of a long call
        # decide atomically: neither starts once the other has.
        self._state = threading.Lock()
        self._running = False

    @classmethod
    def create(cls, path, slide, *, scene=None, configuration=None, pixel_size_um=None) -> "Workspace":
        """Creates a workspace at path, which must not exist or be an empty directory, over
        slide: a slide path (str or os.PathLike; scene defaults to 0) or a slideio.Scene
        (scene= required). pixel_size_um, a float above 0 in micrometres, overrides the slide's
        level-0 pixel size and is stored in the workspace."""
        path = _path(path, "the workspace path")
        pixel_size = _pixel_size(pixel_size_um, "Workspace")
        if _is_scene(slide):
            index = _require_scene_index(scene)
            slide_path = _path(slide.file_path, "the scene's file path")
            native_configuration = _configuration(configuration)
            return cls(_native._Workspace.create_from_scene(
                path, slide._native_handle(), slide_path, index, native_configuration, pixel_size))
        if isinstance(slide, (str, os.PathLike)):
            slide_path = _path(slide, "the slide path")
            index = 0 if scene is None else _scene_index(scene)
            return cls(_native._Workspace.create_from_path(
                path, slide_path, index, _configuration(configuration), pixel_size))
        raise TypeError(f"Workspace: the slide must be a path or a slideio.Scene, got {slide!r}")

    @staticmethod
    def roi_from_geojson(path) -> list:
        """The first polygon of a GeoJSON file (its first feature with a Polygon or MultiPolygon
        geometry; earlier features without one are skipped), as the rings PipelineSpec(polygon=...)
        takes: a list of (int64 array of shape (n, 2), hole) in level-0 pixels. InvalidArgumentError
        when the file holds no polygon or is not GeoJSON; IoError when it cannot be read. Later
        polygon features are ignored."""
        return _native._roi_from_geojson(_path(path, "the GeoJSON path"))

    @classmethod
    def open(cls, path, *, slide=None, scene=None, configuration=None, pixel_size_um=None) -> "Workspace":
        """Opens an existing workspace for writing. Without slide, the slide is reopened from
        the path the workspace recorded; with a slideio.Scene of that slide, the scene is
        bound instead, and scene= must equal the recorded index. pixel_size_um, a float above
        0 in micrometres, replaces the stored override (marking every stage stale when the
        value changes); None keeps what the workspace has."""
        path = _path(path, "the workspace path")
        pixel_size = _pixel_size(pixel_size_um, "Workspace")
        if slide is None:
            if scene is not None:
                raise InvalidArgumentError("Workspace: scene= is given only with a slideio.Scene")
            return cls(_native._Workspace.open(path, _configuration(configuration), pixel_size))
        if _is_scene(slide):
            index = _require_scene_index(scene)
            native_configuration = _configuration(configuration)
            return cls(_native._Workspace.open_with_scene(
                path, slide._native_handle(), index, native_configuration, pixel_size))
        if isinstance(slide, (str, os.PathLike)):
            raise InvalidArgumentError(
                f"Workspace: open takes no slide path ({slide!r}): the workspace records its slide; "
                "give a slideio.Scene or None")
        raise TypeError(f"Workspace: the slide must be a slideio.Scene or None, got {slide!r}")

    @classmethod
    def open_read_only(cls, path, *, configuration=None) -> "Workspace":
        """Opens an existing workspace without the writer lock: everything is readable,
        nothing may be declared, run or written."""
        path = _path(path, "the workspace path")
        return cls(_native._Workspace.open_read_only(path, _configuration(configuration)))

    @property
    def path(self) -> str:
        return self._path

    @property
    def slide_path(self) -> str:
        """The slide's path, absolute and normalised, as the workspace recorded it."""
        return self._slide_path

    @property
    def scene_index(self) -> int:
        return self._scene_index

    @property
    def read_only(self) -> bool:
        return self._read_only

    @property
    def closed(self) -> bool:
        return self._closed

    @property
    def pixel_size_um(self) -> Optional[float]:
        """The level-0 pixel size in micrometres in effect: the stored override, else the
        slide's own value; None when there is neither (an uncalibrated or anisotropic slide).
        As of the create or open, or of this object's own last clear_pixel_size(); a change
        made by another process is not seen until the workspace is reopened."""
        value = self._handle().pixel_size_um()
        return value if value > 0 else None

    @property
    def pixel_size_overridden(self) -> bool:
        """Whether pixel_size_um comes from a stored override rather than from the slide; as
        of the same moment as pixel_size_um."""
        return self._handle().pixel_size_overridden()

    def clear_pixel_size(self) -> None:
        """Removes the stored override, so the slide's own pixel size applies again; every
        stage becomes stale when one was stored. A read-only workspace raises IoError; a stage
        run or export of this object in progress raises InvalidArgumentError."""
        self._require_writable()
        with self._exclusive("clear the pixel size") as handle:
            handle.clear_pixel_size()

    def describe(self) -> dict:
        """What the workspace holds and the state of its stages, as the library's one JSON object
        parsed into a dict: summaryVersion, workspacePath, isReadOnly, slide, pixelSize,
        provenance, layers, rasters, stages (each with status, isStale, outcome, counters and
        record), vocabulary and measurementNames. Works on a read-only workspace and alongside a
        stage another process or object runs; a stage run or export of this object in progress
        raises InvalidArgumentError (the summary and a CSV export share a store snapshot)."""
        with self._exclusive("describe the workspace") as handle:
            text = handle.describe()
        return json.loads(text)

    def close(self) -> None:
        """Closes the store, releasing the writer lock, and releases the slide. A second
        call does nothing. When closing the store fails, IoError is raised and the
        workspace is closed even so. While a stage run or an export of this object is in
        progress, InvalidArgumentError is raised and nothing is closed."""
        with self._state:
            if self._closed:
                return  # closed, or being closed by another thread
            if self._running:
                raise InvalidArgumentError(
                    "Workspace: cannot close while a stage run or an export of this object is in progress")
            self._closed = True
        self._native.close()

    def __enter__(self) -> "Workspace":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def __repr__(self):
        state = "closed" if self._closed else ("read-only" if self._read_only else "writable")
        return f"Workspace({self._path!r}, slide={self._slide_path!r}, scene={self._scene_index}, {state})"

    def _begin_long_call(self):
        """Starts this object's one long call (decision 8): IoError once the workspace is
        closed (or being closed), InvalidArgumentError while another long call runs."""
        with self._state:
            if self._closed:
                raise IoError("Workspace: the workspace is closed")
            if self._running:
                raise InvalidArgumentError("Workspace: a stage run or an export of this object is already in progress")
            self._running = True

    def _end_long_call(self):
        with self._state:
            self._running = False

    @contextlib.contextmanager
    def _exclusive(self, what):
        """Holds _state around one declare, drop, mark_stale, clear_pixel_size or describe of
        the native workspace, so that neither close() nor a long call starts meanwhile, and
        refuses it while a long call of this object is in progress (decision 8: only queries
        run alongside one). It guards describe() too, which writes nothing: the summary and a
        CSV export share a store snapshot. Validate the arguments before entering: _state is
        not reentrant."""
        with self._state:
            if self._closed:
                raise IoError("Workspace: the workspace is closed")
            if self._running:
                raise InvalidArgumentError(
                    f"Workspace: cannot {what} while a stage run or an export of this object is in progress")
            yield self._native

    def _handle(self):
        """The native workspace; raises IoError once the workspace is closed."""
        if self._closed:
            raise IoError("Workspace: the workspace is closed")
        return self._native

    def _require_writable(self):
        """Raises IoError once the workspace is closed or when it is read-only, before the
        arguments are validated; _exclusive() checks closed again under _state."""
        self._handle()
        if self._read_only:
            raise IoError("Workspace: the workspace is read-only")

    @property
    def layers(self) -> Tuple[Layer, ...]:
        """The declared layers in declaration order, the pixel layer excluded."""
        rows = self._handle().layers()
        return tuple(Layer(name, LayerKind(kind), parent, dropped, count)
                     for name, kind, parent, dropped, count in rows)

    def declare_layer(self, name, *, parent=None) -> None:
        """Declares a semantic layer directly above parent, a semantic layer's name; None
        puts it directly above the pixel layer."""
        self._require_writable()
        name = _name(name, "the layer name")
        if parent is not None:
            parent = _name(parent, "the parent name")
        with self._exclusive("declare a layer") as handle:
            handle.declare_layer(name, parent)

    def declare_primitive_layer(self, name) -> None:
        """Declares a primitive layer, outside the semantic hierarchy."""
        self._require_writable()
        name = _name(name, "the layer name")
        with self._exclusive("declare a layer") as handle:
            handle.declare_primitive_layer(name)

    def drop_layer(self, name) -> None:
        """Discards every object of a primitive layer, keeping the layer. Objects derived
        from it stay; no stage becomes stale. Dropping a dropped layer does nothing."""
        self._require_writable()
        name = _name(name, "the layer name")
        with self._exclusive("drop a layer") as handle:
            handle.drop_layer(name)

    @property
    def rasters(self) -> Tuple[Raster, ...]:
        """The declared rasters in declaration order."""
        return tuple(Raster(name, numpy.dtype(dtype), planes, populated)
                     for name, dtype, planes, populated in self._handle().rasters())

    def declare_raster(self, name, dtype, *, planes=1) -> None:
        """Declares a raster of planes planes of dtype (anything numpy.dtype() accepts that
        is an 8- to 64-bit integer or a 16-, 32- or 64-bit float)."""
        self._require_writable()
        name = _name(name, "the raster name")
        try:
            resolved = numpy.dtype(dtype)
        except (TypeError, ValueError):
            raise InvalidArgumentError(f"Workspace: {dtype!r} is not a NumPy dtype") from None
        if resolved not in _RASTER_DTYPES:
            # repr shows a non-native byte order (dtype('>f4')), where .name would say float32.
            raise InvalidArgumentError(
                f"Workspace: {resolved!r} is not a raster dtype; use one of "
                f"{[d.name for d in _RASTER_DTYPES]}, in native byte order")
        if not isinstance(planes, int) or isinstance(planes, bool):
            raise TypeError(f"Workspace: planes must be an int, got {planes!r}")
        if not 1 <= planes <= _MAX_PLANES:
            raise InvalidArgumentError(f"Workspace: planes must be from 1 to {_MAX_PLANES}, got {planes}")
        with self._exclusive("declare a raster") as handle:
            handle.declare_raster(name, resolved.name, int(planes))

    def read_raster(self, name, *, rect=None) -> RasterBlock:
        """Reads a raster a stage has written, on its own sample grid, into a NumPy array.

        rect is (x, y, width, height) in level-0 pixels relative to the scene, as objects are,
        wherever the scene lies in its slide; None reads the whole scene. It is rounded outward
        to whole samples, and the returned block's rect is the area read. Samples outside the
        raster are 0.

        The samples are the nearest ones at the block's scale, in level-0 pixels per sample. For
        a raster written at level 0, a density grid included, they are exactly the stored ones.
        A raster a stage wrote at a coarser level may have a fractional scale, or one that differs
        along y; its samples are then a nearest resampling, within a pixel of the stored ones.
        A whole-scene read of such a raster often ends in a row or column of zeros, because the
        area is rounded outward to whole samples; the TIFF export counts samples the same way.

        The raster is read as it is when the call starts. A drop or a re-run of its stage that
        races the call can give zeros or the earlier grid: do not read a raster while its stage
        runs.

        InvalidArgumentError is raised for an unknown raster, one no stage has written, a bad
        rect, and a read that needs more bytes than the configuration's memory_ceiling_bytes."""
        handle = self._handle()
        name = _name(name, "the raster name")
        if rect is None:
            # Under _state: close() releases the slide, and the scene must not be used after it.
            with self._state:
                x, y, (width, height) = 0, 0, self._handle().scene_size()
        else:
            try:
                x, y, width, height = _geometry.rect(rect)
            except InvalidArgumentError as error:
                raise InvalidArgumentError(f"Workspace: {error}") from None
        samples, x, y, width, height, scale = handle.read_raster(name, x, y, width, height)
        return RasterBlock(samples[0] if samples.shape[0] == 1 else samples, (x, y, width, height), scale)

    @property
    def stages(self) -> Tuple[StageInfo, ...]:
        """The declared stages in the registry's order (ascending id)."""
        handle = self._handle()
        return tuple(_info(_native._stage_info(handle, name)) for name in _native._stage_names(handle))

    def stage(self, name) -> StageInfo:
        """The stage named name; InvalidArgumentError when there is none."""
        handle = self._handle()
        return _info(_native._stage_info(handle, _name(name, "the stage name")))

    def declare_stage(self, definition: StageDefinition) -> StageInfo:
        """Declares a stage, resolving its layer and raster names, and returns its state.
        Declaring the same definition again changes nothing; a changed definition replaces
        the stored one and marks the stage and its dependents stale. An unknown layer or
        raster raises InvalidArgumentError naming it; a cycle or a stage depending on
        itself raises StageError."""
        self._require_writable()
        with self._exclusive("declare a stage") as handle:
            row = _native._stage_info(handle, _declare(handle, definition))
        return _info(row)

    def mark_stale(self, name, *, downstream=False) -> None:
        """Marks the stage and every stage its re-run would invalidate as stale; with
        downstream=True, only those other stages, not the stage itself."""
        self._require_writable()
        name = _name(name, "the stage name")
        with self._exclusive("mark a stage stale") as handle:
            _native._mark_stale(handle, name, bool(downstream))

    def run_stage(self, name, *, progress: Optional[Callable[[str, float, int, int], None]] = None,
                  cancellation: Optional[Cancellation] = None) -> StageRunResult:
        """Runs the stage named name to completion, re-running it when it ran before, and
        returns what it wrote. Its dependencies must be complete and current: the library
        refuses the run otherwise, with a StageError naming the dependency.

        An import stage reads its file instead of running a pipeline. Before anything changes, the
        file is checked: a file that is missing, cannot be opened or parsed, a label STRICT
        refuses, or a label mask of the wrong type, channels or size, raises StageError and leaves
        the stage's status and objects as they were; a cancellation at that point raises
        CancelledError with nothing changed. A failure after that (a file changed between the
        check and the import, unreadable mask pixels) leaves the stage StageStatus.FAILED with no
        objects.

        progress(name, fraction, completed, total) is called from worker threads, as for
        SlideRun.run: when it raises, the run is cancelled and its exception is raised, with the
        CancelledError as its __context__. Ctrl-C cancels the run and raises KeyboardInterrupt
        once the run has stopped; a cancelled run raises CancelledError and leaves the stage
        StageStatus.CANCELLED, with outcome "cancelled". A token already cancelled when the run
        starts raises CancelledError and leaves the stage as it was, for any stage kind. The
        library looks at the cancellation before each tile and before each operation of a tile, so
        one that arrives while the last operation of the last tiles runs is not seen, and the
        stage completes. When a Python operation's __init__ or apply raises, the StageError names
        the operation and has that exception as its __cause__.

        A read-only workspace refuses with InvalidArgumentError, as does a second
        run_stage() of this object while one is in progress.
        """
        handle = self._handle()
        if self._read_only:
            raise InvalidArgumentError("Workspace: cannot run a stage in a read-only workspace")
        name = _name(name, "the stage name")
        if progress is not None and not callable(progress):
            raise TypeError(f"Workspace: progress must be callable or None, got {progress!r}")
        if cancellation is None:
            cancellation = Cancellation()
        elif not isinstance(cancellation, Cancellation):
            raise TypeError(f"Workspace: cancellation must be a Cancellation or None, got {cancellation!r}")
        # Checks closed again, atomically with close(): the check in _handle() above only
        # orders the errors, and a close() may have run since.
        self._begin_long_call()
        try:
            # close() is refused until _end_long_call(), so handle stays open throughout.
            with operation_causes():
                row = run_interruptibly(
                    lambda: _native._run_stage(handle, name, progress, cancellation._source), cancellation)
            return StageRunResult(*row)
        finally:
            self._end_long_call()

    @property
    def measurement_names(self) -> Tuple[str, ...]:
        """Every measurement name the store holds, in ascending byte order."""
        return _objects.measurement_names_of(self._handle())

    def count(self, query: Optional[ObjectQuery] = None, **filters) -> int:
        """The number of objects a query selects: an ObjectQuery, or its fields as keyword
        filters (not both)."""
        handle = self._handle()
        return _objects.count(handle, _objects.query_of(query, filters))

    def object(self, object_id: str) -> Optional[ObjectRecord]:
        """The object with this id ("<layer>:<x>:<y>"), when it exists and its stage is
        complete; else None. A malformed id raises InvalidArgumentError."""
        return _objects.record(self._handle(), object_id)

    def objects(self, query: Optional[ObjectQuery] = None, **filters) -> Iterator[ObjectRecord]:
        """The objects a query selects, as ObjectRecord, fetched 1024 at a time from one
        snapshot of the store taken by this call. The iterator keeps the workspace alive;
        once the workspace is closed, its next item raises IoError."""
        self._handle()
        cursor = _objects._open_cursor(self, _objects.query_of(query, filters))
        return _objects.records(self, cursor)

    def batches(self, query: Optional[ObjectQuery] = None, *, batch_size: int = 10000,
                measurements: Optional[Sequence[str]] = None, geometry: bool = False,
                **filters) -> Iterator[ObjectBatch]:
        """The objects a query selects, as ObjectBatch columns of up to batch_size objects,
        from one snapshot of the store taken by this call. measurements names the
        measurement columns (None: every name in measurement_names); geometry=True adds
        each object's rings. The iterator keeps the workspace alive; once the workspace is
        closed, its next item raises IoError."""
        handle = self._handle()
        query = _objects.query_of(query, filters)
        size = _objects.batch_size_of(batch_size)
        names = _objects.requested_names(handle, measurements)
        cursor = _objects._open_cursor(self, query)
        return _objects.batches(self, cursor, size, names, bool(geometry))

    def dataframe(self, query: Optional[ObjectQuery] = None, *, measurements: Optional[Sequence[str]] = None,
                  **filters) -> "pandas.DataFrame":  # noqa: F821
        """The objects a query selects as a pandas DataFrame: columns id, layer, stage, x,
        y, width, height, label, then one per measurement (None: every name in
        measurement_names), NaN where an object lacks it. Needs pandas."""
        try:
            import pandas  # noqa: F401
        except ImportError:
            raise ImportError("Workspace.dataframe needs pandas: pip install slideio-processor[pandas]") from None
        handle = self._handle()
        query = _objects.query_of(query, filters)
        names = _objects.requested_names(handle, measurements)
        _objects.check_frame_names(names)
        cursor = _objects._open_cursor(self, query)
        return _objects.dataframe(_objects.batches(self, cursor, 10000, names, False), names)

    def summary(self, query: Optional[ObjectQuery] = None, *, measurements: Optional[Sequence[str]] = None,
                **filters) -> ResultSummary:
        """The number of objects a query selects and, per measurement (None: every name in
        measurement_names), the count, mean, population standard deviation, minimum and
        maximum of its values, streamed over batches."""
        handle = self._handle()
        query = _objects.query_of(query, filters)
        names = _objects.requested_names(handle, measurements)
        cursor = _objects._open_cursor(self, query)
        return _objects.summary(_objects.batches(self, cursor, 10000, names, False), names)

    def summarise(self, query: Optional[ObjectQuery] = None, *, measurement: Optional[str] = None,
                  statistics: Sequence[str] = ("count",), percentiles: Sequence[float] = (),
                  bins: Optional[Sequence[float]] = None, group_by=None, regions: Optional[ObjectQuery] = None,
                  include_ungrouped: bool = True, asserted_by: Optional[str] = None, **filters) -> dict:
        """Statistics of the objects a query selects, in groups, computed by the library.

        statistics: names among "count", "sum", "mean", "std_dev", "min", "max", "density" and
        "area_fraction"; the count is always computed, and all but "count", "density" and
        "area_fraction" need a measurement. percentiles: numbers from 0 to 100 (adds the
        percentile statistic). bins: the histogram's edges, a strictly ascending sequence of 2
        to 1024 numbers (adds the histogram statistic). group_by: None, "label" (the producer's
        label), ("labels_of", stage), "parent" or ("regions_of", layer); regions, an
        ObjectQuery given only with "regions_of", narrows which objects of the layer are
        regions (it may not set include_in_flight, because the selection's visibility applies
        to the regions too); an object contributes its whole area to its region, so
        "area_fraction" can exceed 1. A measurement name no object carries gives "measured" 0,
        a "sum" of 0, a histogram of zero counts when bins is given, and no other statistics of
        its values, not an error. include_ungrouped: whether objects in no group form a group, whose key is
        None. asserted_by: a stage name; the measurement as that stage asserted it.

        Returns the library's JSON parsed; "assertedBy" carries the stage name and a group
        key's object the layer name. Density and areas use the workspace's pixel size."""
        handle = self._handle()
        return _aggregates.summarise(handle, _objects.query_of(query, filters), measurement, statistics,
                                     percentiles, bins, group_by, regions, include_ungrouped, asserted_by)

    def score_summary(self, query: Optional[ObjectQuery] = None, *, classes: str, bins: int,
                      positive_from: int = 1, class_measurement: str = "class", **filters) -> dict:
        """The positivity, H-score and Allred figures over the cells the query selects,
        classified by the stage classes: its assertions of class_measurement are the bins, 0 to
        bins - 1, with bins 2 or 4 and the positive ones from positive_from up. A bins or
        class_measurement that a threshold_classes classifier does not produce is refused.
        Returns the library's JSON parsed: bins, positiveFrom, minimumCells, cells,
        unclassified, counts, positive, positivity, hScore and allred, the last three only when
        there is a classified cell (hScore and allred only with four bins), and classifier and
        classMeasurement, the stage and measurement read."""
        handle = self._handle()
        return _aggregates.score_summary(handle, _objects.query_of(query, filters), classes, bins, positive_from,
                                         class_measurement)

    def export(self, specs, out, *, slide_id="", progress: Optional[Callable[[str, float, int, int], None]] = None,
               cancellation: Optional[Cancellation] = None) -> Tuple[ExportResult, ...]:
        """Writes each export of specs (an ExportSpec or a sequence of them), in order, to
        os.path.join(out, spec.file), and returns what each wrote. out is a directory (str or
        os.PathLike), made with its parents when missing. The files are those a SlideRun
        with the same specs writes: each is written as "<file>.partial" and renamed when
        complete. slide_id is written in the CSV and GeoJSON provenance in place of the
        slide path; the default "" writes none.

        A label mask holds each object's label value, 0 for an object with no label; the
        built-in operations attach none.

        progress and Ctrl-C behave as for run_stage. A cancelled export raises
        CancelledError and leaves no file of that export; the exports before it stay. An
        unknown layer or raster, or a raster no stage has written, raises the library's
        InvalidArgumentError naming it. Allowed on a read-only workspace; one long call of
        this object runs at a time, so export() during run_stage() (or another export())
        raises InvalidArgumentError.
        """
        handle = self._handle()
        if isinstance(specs, ExportSpec):
            specs = (specs,)
        elif isinstance(specs, (str, bytes)) or not isinstance(specs, abc.Sequence):
            raise TypeError(f"Workspace: specs must be an ExportSpec or a sequence of them, got {specs!r}")
        specs = tuple(specs)
        for spec in specs:
            if not isinstance(spec, ExportSpec):
                raise TypeError(f"Workspace: specs must be an ExportSpec or a sequence of them, got {spec!r}")
        out = _path(out, "the output directory")
        slide_id = _name(slide_id, "the slide id")
        if progress is not None and not callable(progress):
            raise TypeError(f"Workspace: progress must be callable or None, got {progress!r}")
        if cancellation is None:
            cancellation = Cancellation()
        elif not isinstance(cancellation, Cancellation):
            raise TypeError(f"Workspace: cancellation must be a Cancellation or None, got {cancellation!r}")
        self._begin_long_call()
        try:
            os.makedirs(out, exist_ok=True)
            results = []
            for spec in specs:
                file = spec.file
                path = os.path.join(out, file)

                def write(spec=spec, path=path):
                    # Raised on the helper thread, so that Ctrl-C's KeyboardInterrupt chains
                    # from it, as a stage run's does.
                    written, cancelled = _native._export(
                        handle, spec._spec, path, slide_id, progress, cancellation._source)
                    if cancelled:
                        raise CancelledError(f"Workspace: the {spec.kind.value} export was cancelled")
                    return written

                results.append(ExportResult(file, run_interruptibly(write, cancellation)))
            return tuple(results)
        finally:
            self._end_long_call()
