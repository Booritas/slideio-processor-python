"""Python bindings for slideio-processor."""
from . import _build_info
from ._loader import load_native

_native = load_native()

from .configuration import Configuration, LogLevel, configure_logging  # noqa: E402
from .errors import (  # noqa: E402  (after the native module is loaded)
    CancelledError,
    ChannelArityError,
    ErrorCode,
    InternalError,
    InvalidArgumentError,
    IoError,
    ProcessorError,
    StageError,
    StoreFormatError,
    TileError,
    UnsupportedDataTypeError,
)
from .objects import (  # noqa: E402
    AttachmentFilter,
    MeasurementSummary,
    ObjectBatch,
    ObjectQuery,
    ObjectRecord,
    ResultSummary,
    SpatialPredicate,
)
from .operation import (  # noqa: E402
    Operation,
    Output,
    Parameter,
    TileContext,
    catalog,
    describe,
    registered_operations,
    registered_rules,
)
from .pipeline_file import ExportKind, ExportSpec, PipelineFile  # noqa: E402
from .run import Cancellation, ExportResult, SlideRun, SlideRunResult, StageResult  # noqa: E402
from .stages import (  # noqa: E402
    ImportKind,
    ImportPolicy,
    LayerRasterContent,
    ObjectRule,
    PipelineSpec,
    RefineAction,
    RunBlocker,
    StageDefinition,
    StageInfo,
    StageStatus,
)
from .workspace import Layer, LayerKind, Raster, RasterBlock, StageRunResult, Workspace  # noqa: E402

__version__ = _build_info.VERSION
SLIDEIO_VERSION = _build_info.SLIDEIO_VERSION


def library_version():
    """Returns the version of the slideio-processor C++ library, as "major.minor.patch"."""
    return _native.library_version()


__all__ = [
    "__version__", "SLIDEIO_VERSION", "library_version",
    "ErrorCode", "ProcessorError", "InvalidArgumentError", "UnsupportedDataTypeError",
    "ChannelArityError", "StoreFormatError", "StageError", "TileError", "CancelledError",
    "IoError", "InternalError",
    "ExportKind", "ExportSpec", "PipelineFile",
    "Cancellation", "ExportResult", "SlideRun", "SlideRunResult", "StageResult",
    "Operation", "Output", "Parameter", "TileContext", "registered_operations",
    "registered_rules", "catalog", "describe",
    "Configuration", "LogLevel", "configure_logging",
    "Workspace", "Layer", "LayerKind", "Raster", "RasterBlock", "StageRunResult",
    "PipelineSpec", "RefineAction", "StageDefinition", "StageInfo", "StageStatus", "RunBlocker", "LayerRasterContent",
    "ImportKind", "ImportPolicy", "ObjectRule",
    "ObjectQuery", "SpatialPredicate", "AttachmentFilter", "ObjectRecord", "ObjectBatch", "MeasurementSummary",
    "ResultSummary",
]
