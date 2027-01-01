"""Python operations: a subclass of Operation that sets `name` registers in the library's
operation catalog, and a pipeline file that names it runs it tile by tile."""
import dataclasses
import enum
import json
import math
import sys
import threading
from typing import Optional, Tuple

import numpy

from ._loader import load_native
from .errors import InvalidArgumentError
from .pipeline_file import _text

_native = load_native()

_INT32_MAX = 2**31 - 1
_INT64_MIN = -(2**63)
_INT64_MAX = 2**63 - 1

# Keys a stage's parameters give meaning to; a class may not declare them.
_RESERVED = ("version", "targetLayer")

# NumPy dtype -> library DataType name.
_DATA_TYPES = {
    numpy.dtype(numpy.uint8): "Byte",
    numpy.dtype(numpy.int8): "Int8",
    numpy.dtype(numpy.uint16): "UInt16",
    numpy.dtype(numpy.int16): "Int16",
    numpy.dtype(numpy.uint32): "UInt32",
    numpy.dtype(numpy.int32): "Int32",
    numpy.dtype(numpy.uint64): "UInt64",
    numpy.dtype(numpy.int64): "Int64",
    numpy.dtype(numpy.float16): "Float16",
    numpy.dtype(numpy.float32): "Float32",
    numpy.dtype(numpy.float64): "Float64",
}


TileContext = _native.TileContext
TileContext.__module__ = __name__


class Output(enum.Enum):
    """What an operation's apply returns: a label image the library turns into objects,
    or a raster."""

    LABELS = "labels"
    RASTER = "raster"


@dataclasses.dataclass(frozen=True)
class Parameter:
    """A declared parameter with its default and what describe() says about it: a one-sentence
    description, a unit ("px", "um"), a minimum and maximum (int or float defaults only,
    inclusive) and choices (str defaults only: the accepted spellings, the default among them).
    A bare default in `parameters` is the same as Parameter(default)."""

    default: object
    description: str = ""
    unit: str = ""
    minimum: Optional[float] = None
    maximum: Optional[float] = None
    choices: Optional[Tuple[str, ...]] = None

    def __post_init__(self):
        if isinstance(self.choices, list):
            object.__setattr__(self, "choices", tuple(self.choices))


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _is_finite(number):
    """False too for an int no double holds."""
    try:
        return math.isfinite(number)
    except OverflowError:
        return False


def _is_text(value):
    """True for a str the library can hold: valid Unicode without NUL."""
    if not isinstance(value, str) or "\0" in value:
        return False
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def _parameter_kind(value):
    """The library kind of a default value, or None when it has none. bool before int."""
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, int):
        return "int" if _INT64_MIN <= value <= _INT64_MAX else None
    if isinstance(value, float):
        return "double"
    if isinstance(value, str):
        return "string" if _is_text(value) else None
    if isinstance(value, (list, tuple)) and all(_is_number(v) for v in value):
        return "doubleArray"
    return None


def _parameter_snapshot(key, value, refuse):
    """Validates one entry of a class's `parameters`, a Parameter or a bare default, and
    returns what the native factory keeps of it. `refuse(text)` raises."""
    parameter = value if isinstance(value, Parameter) else Parameter(value)
    default = parameter.default
    kind = _parameter_kind(default)
    if kind is None:
        refuse(f"parameters: the default of {key!r} must be a bool, int, float, str or a list of numbers, "
               f"got {type(default).__name__}")
    if kind == "double" and not _is_finite(default):
        refuse(f"parameters: the default of {key!r} must be finite, got {default!r}")
    if kind == "doubleArray" and not all(_is_finite(v) for v in default):
        refuse(f"parameters: the default of {key!r} must hold finite numbers only, got {default!r}")

    for attribute in ("description", "unit"):
        text = getattr(parameter, attribute)
        if not _is_text(text):
            refuse(f"parameters: the {attribute} of {key!r} must be a str without NUL, got {text!r}")

    choices = parameter.choices
    if choices is not None:
        if kind != "string":
            refuse(f"parameters: {key!r} takes no choices: its default is not a str")
        if not isinstance(choices, tuple) or not choices or not all(_is_text(c) for c in choices):
            refuse(f"parameters: the choices of {key!r} must be a non-empty tuple or list of str without NUL, "
                   f"got {choices!r}")
        if len(set(choices)) != len(choices):
            refuse(f"parameters: the choices of {key!r} repeat a value")
        if default not in choices:
            refuse(f"parameters: the default of {key!r} must be one of its choices {choices!r}, got {default!r}")

    minimum, maximum = parameter.minimum, parameter.maximum
    for attribute, bound in (("minimum", minimum), ("maximum", maximum)):
        if bound is None:
            continue
        if kind not in ("int", "double"):
            refuse(f"parameters: {key!r} takes no {attribute}: its default is not an int or float")
        if not _is_number(bound) or not _is_finite(bound):
            refuse(f"parameters: the {attribute} of {key!r} must be a finite int or float, got {bound!r}")
    if minimum is not None and maximum is not None and minimum > maximum:
        refuse(f"parameters: the minimum of {key!r} is above its maximum: {minimum!r} > {maximum!r}")
    if minimum is not None and default < minimum:
        refuse(f"parameters: the default of {key!r} is below its minimum: {default!r} < {minimum!r}")
    if maximum is not None and default > maximum:
        refuse(f"parameters: the default of {key!r} is above its maximum: {default!r} > {maximum!r}")

    return {
        "kind": kind,
        "default": [float(v) for v in default] if kind == "doubleArray" else default,
        "description": parameter.description,
        "unit": parameter.unit,
        "minimum": minimum,
        "maximum": maximum,
        "choices": None if choices is None else list(choices),
    }


def _defaults(cls):
    """The declared default of each parameter of `cls`, as a new dict."""
    return {key: value.default if isinstance(value, Parameter) else value for key, value in cls.parameters.items()}


def _origin(cls):
    """"<module>:<qualname>", plus " <version>" when the module, or failing that its
    top-level package, has a __version__."""
    origin = f"{cls.__module__}:{cls.__qualname__}"
    module = sys.modules.get(cls.__module__)
    version = getattr(module, "__version__", None)
    if version is None:
        package = sys.modules.get(cls.__module__.partition(".")[0])
        version = getattr(package, "__version__", None)
    if version is not None:
        origin += f" {version}"
    return origin


def _snapshot(cls):
    """Validates the declarations of `cls` and returns what the native factory keeps."""
    name = cls.__dict__["name"]
    label = f"operation {name!r}: class {cls.__qualname__}"

    def refuse(text):
        raise InvalidArgumentError(f"{label}: {text}")

    def text(attribute):
        value = getattr(cls, attribute, None)
        if not isinstance(value, str) or not value or "\0" in value:
            refuse(f"{attribute} must be a non-empty str without NUL, got {value!r}")
        return value

    def integer(attribute, minimum, maximum):
        value = getattr(cls, attribute)
        if not _is_int(value) or not minimum <= value <= maximum:
            refuse(f"{attribute} must be an int in [{minimum}, {maximum}], got {value!r}")
        return value

    text("name")
    version = text("version")
    output = getattr(cls, "output", None)
    if not isinstance(output, Output):
        refuse(f"output must be an Output (Output.LABELS or Output.RASTER), got {output!r}")
    if not _is_text(cls.description):
        refuse(f"description must be a str without NUL, got {cls.description!r}")
    halo = integer("halo", 0, _INT32_MAX)
    if not isinstance(cls.deterministic, bool):
        refuse(f"deterministic must be a bool, got {cls.deterministic!r}")
    max_concurrency = cls.max_concurrency
    if max_concurrency is not None:
        max_concurrency = integer("max_concurrency", 1, _INT32_MAX)
    working_set = integer("working_set_bytes_per_pixel", 0, _INT64_MAX)

    parameters = cls.parameters
    if not isinstance(parameters, dict):
        refuse(f"parameters must be a dict, got {type(parameters).__name__}")
    declared = {}
    for key, value in parameters.items():
        if not _is_text(key) or not key:
            refuse(f"parameters: the key {key!r} must be a non-empty str without NUL")
        if key in _RESERVED:
            refuse(f"parameters: the key {key!r} is reserved")
        declared[key] = _parameter_snapshot(key, value, refuse)

    output_type, output_planes = "Int32", 1
    if output is Output.RASTER:
        dtype = None
        if cls.output_dtype is not None:  # numpy.dtype(None) is float64
            try:
                dtype = numpy.dtype(cls.output_dtype)
            except (TypeError, ValueError):
                pass
        if dtype not in _DATA_TYPES:
            refuse(f"output_dtype {cls.output_dtype!r} is not one of "
                   + ", ".join(str(d) for d in _DATA_TYPES))
        output_type = _DATA_TYPES[dtype]
        output_planes = integer("output_planes", 1, _INT32_MAX)

    if not callable(getattr(cls, "apply", None)) or cls.apply is Operation.apply:
        refuse("apply is not defined")

    return {
        "name": name,
        "version": version,
        "description": cls.description,
        "output": output.value,
        "halo": halo,
        "deterministic": cls.deterministic,
        "max_concurrency": max_concurrency or 0,
        "parameters": declared,
        "output_type": output_type,
        "output_planes": output_planes,
        "working_set_bytes_per_pixel": working_set,
        "origin": _origin(cls),
    }


class Operation:
    """Base class of Python operations.

    A subclass whose own body sets `name` is registered in the library's operation
    catalog when it is defined; one without is an abstract intermediate. Defining a class
    again under the same name replaces the earlier one. Class attributes:

    name, version (non-empty str), output (Output): required.
    description (str, ""): what the operation does, in one sentence; describe() returns it.
    halo (int >= 0, 0): level pixels added on each side of the tile.
    deterministic (bool, True).
    max_concurrency (None or int >= 1, None): concurrent apply calls across the process.
    parameters (dict, {}): each key's default, a bool, int, float, str or list of numbers,
        or a Parameter, which adds a description, a unit, a range or choices to the default.
        A stage value out of the range or not among the choices is refused before the run.
    output_dtype ("float32") and output_planes (1): the raster apply returns (RASTER only).
    working_set_bytes_per_pixel (int >= 0, 32): working memory per level pixel.

    A stage that uses the operation carries "version" equal to the class's version among
    its parameters; stage_parameters() builds them.
    """

    description = ""
    halo = 0
    deterministic = True
    max_concurrency = None
    parameters = {}
    output_dtype = "float32"
    output_planes = 1
    working_set_bytes_per_pixel = 32

    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)
        if "name" not in cls.__dict__:
            return
        _native._register_python_operation(cls, _snapshot(cls))
        _python_operation_names.add(cls.name)

    def __init__(self, parameters):
        """Receives the stage's parameters, with defaults for the missing keys and without
        "version". The base does nothing."""

    def apply(self, tile, context):
        """Returns the result for one tile. `tile` is a C-contiguous copy of the input,
        shaped (height, width, planes), over the halo rect; `context` is a TileContext,
        valid only during the call. A LABELS operation returns an int32 label image shaped
        (height, width) or (height, width, 1), 0 for background; the library turns it into
        objects on the stage's layer. A RASTER operation returns an array of output_dtype
        shaped (height, width, output_planes), or (height, width) for one plane. Nothing is
        cast: another dtype or shape fails the run. Subclasses must override it."""
        raise NotImplementedError

    @classmethod
    def stage_parameters(cls, **values):
        """The parameters to put in a stage record: the declared defaults updated with
        `values`, plus "version"."""
        allowed = set(cls.parameters)
        if getattr(cls, "output", None) is Output.LABELS:
            allowed.add("targetLayer")
        for key in values:
            if key not in allowed:
                raise InvalidArgumentError(f"operation {getattr(cls, 'name', None)!r}: unknown parameter {key!r}")
        version = getattr(cls, "version", None)
        if not isinstance(version, str) or not version:
            raise InvalidArgumentError(f"operation {getattr(cls, 'name', None)!r}: class {cls.__qualname__} "
                                       f"has no version")
        result = _defaults(cls)
        result.update(values)
        result["version"] = version
        return result


# The names registered by Operation subclasses in this process: a RefineAction refuses them,
# since an action's chain runs inside the library's block chain (design 2026-12-11 §6).
_python_operation_names = set()


def registered_operations():
    """The names in the library's operation catalog, built-in and Python, in its order."""
    return list(_native._catalog_names())


def registered_rules():
    """The names of the object rules in the library's operation catalog, in its order."""
    return list(_native._catalog_rule_names())


def catalog() -> list:
    """Every operation and object rule in the library's catalog, as the library describes them:
    a list of dicts, first the operations (built-in and Python) in registered_operations()
    order, then the rules in registered_rules() order. An operation has the keys name,
    kind ("operation"), description, arity, supportedTypes, requiresUniformTypes, halo,
    producesObjects, isDeterministic, origin, correctnessReference, complexityNote, outputPlaneCount,
    figuresFor and parameters (a JSON Schema of the parameter object). A rule has the keys
    name, kind ("objectRule"), description, correctnessReference, writesRaster (null, or
    {"type", "planes"} for a rule that writes a raster), figuresFor and parameters.
    Read from the library on every call."""
    return json.loads(_native._describe_all())


def describe(name) -> dict:
    """The catalog() entry of one operation or object rule; InvalidArgumentError names an
    unknown name."""
    _text(name, "an operation name")
    if not name:
        raise InvalidArgumentError(f"an operation name must not be empty: {name!r}")
    return json.loads(_native._describe(name))


# Exceptions __init__ or apply raised, as (sequence number, operation name, exception),
# for SlideRun.run to chain as the cause of the ProcessorError (a StageError) it raises
# (decision 7).
_errors_lock = threading.Lock()
_errors = []
_next_error = 0


def _record_error(name, error):
    global _next_error
    with _errors_lock:
        _errors.append((_next_error, name, error))
        _next_error += 1


def _error_mark():
    """The sequence number the next recorded error gets."""
    with _errors_lock:
        return _next_error


def _peek_errors():
    """Every recorded error, as (operation name, exception); changes nothing."""
    with _errors_lock:
        return [(n, error) for _, n, error in _errors]


def _take_errors(name, since):
    """Removes every error recorded at or after `since` and returns those of `name`."""
    with _errors_lock:
        taken = [error for number, n, error in _errors if number >= since and n == name]
        _errors[:] = [entry for entry in _errors if entry[0] < since]
        return taken


def _instantiate(cls, values):
    """Builds the instance a stand-in uses: the declared defaults updated with the
    stage's values (without "version")."""
    parameters = _defaults(cls)
    parameters.update(values)
    return cls(parameters)
