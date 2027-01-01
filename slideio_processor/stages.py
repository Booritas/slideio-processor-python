"""Pipeline specs, stage definitions and what the stage registry reports about a stage."""
import copy
import dataclasses
import datetime
import enum
import json
import math
import numbers
import os
import types
from typing import Any, List, Mapping, Optional, Tuple, Union

from . import _geometry
from ._loader import load_native
from .errors import InvalidArgumentError
from .objects import ObjectQuery
from .operation import Operation, _python_operation_names
from .pipeline_file import _path_string, _text

_native = load_native()

_INT32_MAX = 2**31 - 1
_INT64_MIN = -2**63
_INT64_MAX = 2**63 - 1


def _spec_error(error):
    return type(error)(f"PipelineSpec: {error}")


def _spec_text(value, what):
    try:
        return _text(value, what)
    except (TypeError, InvalidArgumentError) as error:
        raise _spec_error(error) from None


def _channels(channels):
    if isinstance(channels, str):
        if channels != "all":
            raise TypeError(f"PipelineSpec: channels must be \"all\" or a sequence of ints, got {channels!r}")
        return "all"
    try:
        items = list(channels)
    except TypeError:
        raise TypeError(f"PipelineSpec: channels must be \"all\" or a sequence of ints, got {channels!r}") from None
    result = []
    for item in items:
        if isinstance(item, bool) or not isinstance(item, numbers.Integral):
            raise TypeError(f"PipelineSpec: a channel must be an int, got {item!r}")
        if not 0 <= int(item) <= _INT32_MAX:
            raise InvalidArgumentError(f"PipelineSpec: channel {int(item)} is out of range")
        result.append(int(item))
    return result


def _level(level):
    if isinstance(level, bool) or not isinstance(level, numbers.Integral):
        raise TypeError(f"PipelineSpec: analysis_level must be an int, got {level!r}")
    if not -1 <= int(level) <= _INT32_MAX:
        raise InvalidArgumentError(f"PipelineSpec: analysis_level must be -1 or a level index, got {int(level)}")
    return int(level)


def _describe(value):
    """repr(value) for a refusal, or its type when repr itself raises (an int of thousands
    of digits)."""
    try:
        return repr(value)
    except ValueError:
        return f"a value of type {type(value).__name__} too long to show"


def _parameter(key, value):
    """value as a JSON value PipelineSpec::fromJson accepts as a parameter."""
    if isinstance(value, (bool, str)):
        if isinstance(value, str):
            _spec_text(value, f"parameter {key!r}")
        return value
    if isinstance(value, numbers.Integral):
        if not _INT64_MIN <= int(value) <= _INT64_MAX:
            raise InvalidArgumentError(f"PipelineSpec: parameter {key!r} holds an int out of the 64-bit range, "
                                       f"got {_describe(value)}")
        return int(value)
    if isinstance(value, numbers.Real):
        try:
            number = float(value)
        except OverflowError:
            raise InvalidArgumentError(f"PipelineSpec: parameter {key!r} holds a number out of the float range, "
                                       f"got {_describe(value)}") from None
        if not math.isfinite(number):
            raise InvalidArgumentError(f"PipelineSpec: parameter {key!r} holds a non-finite number, "
                                       f"got {_describe(value)}")
        return number
    if isinstance(value, (list, tuple)):
        result = []
        for item in value:
            if isinstance(item, bool) or not isinstance(item, numbers.Real):
                raise TypeError(f"PipelineSpec: parameter {key!r} holds a list with a non-number "
                                f"{_describe(item)}")
            try:
                number = float(item)
            except OverflowError:
                raise InvalidArgumentError(f"PipelineSpec: parameter {key!r} holds a number out of the float range, "
                                           f"got {_describe(item)}") from None
            if not math.isfinite(number):
                raise InvalidArgumentError(f"PipelineSpec: parameter {key!r} holds a non-finite number, "
                                           f"got {_describe(item)}")
            result.append(number)
        return result
    raise TypeError(f"PipelineSpec: parameter {key!r} must be a bool, int, float, str or a list of numbers, "
                    f"got {_describe(value)}")


def _action_text(value, what):
    try:
        return _text(value, what)
    except (TypeError, InvalidArgumentError) as error:
        raise type(error)(f"RefineAction: {error}") from None


def _is_action_list(value):
    return isinstance(value, (list, tuple)) and any(isinstance(item, RefineAction) for item in value)


def _actions_text(key, value):
    for index, item in enumerate(value):
        if not isinstance(item, RefineAction):
            raise TypeError(f"PipelineSpec: parameter {key!r} mixes RefineAction with {item!r} at index {index}")
    return json.dumps([item.to_dict() for item in value])


@dataclasses.dataclass(frozen=True, eq=False)
class RefineAction:
    """One action of segment.refine_objects: what is done to an object the selection binding
    `select` (a reads_layers_as_raster entry of the stage) names. operations is a chain of
    catalog operations, as (name, parameters) pairs, run on the object's own pixels and
    ending in a segmenter; what it segments replaces the object. No operations removes the
    object. Pieces smaller than minimum_piece_area_px (analysis-level pixels) are absorbed
    into a neighbour; with two or more pieces the object is kept whole unless it is at most
    maximum_neck_ratio as wide at the cut as its narrowest piece (1 accepts every split).

    With merge_distance_px set (analysis-level pixels, Manhattan gap), objects the action owns
    within that distance, with the first plane along the straight path between them at least
    minimum_bridge_intensity_fraction of the neighbouring object pixels, become one object
    before the chain runs, and an action with a distance and no operations keeps the merged
    group whole instead of removing it. Touching objects have no path between them, so they
    merge at every fraction. See the library's docs/algorithms/object-merging.md.

    Python operations cannot be part of a chain: the library runs it inside its own block
    evaluation, on worker threads. Pass a list of actions to PipelineSpec.add as actions=.
    Two actions are equal when they spell the same JSON: an int, a float and a bool
    parameter are read differently by the library, so {"k": 1} and {"k": 1.0} differ.
    """

    select: str
    operations: Tuple[Tuple[str, Mapping], ...] = ()
    minimum_piece_area_px: int = 0
    maximum_neck_ratio: float = 1.0
    merge_distance_px: Optional[int] = None
    minimum_bridge_intensity_fraction: float = 0.0

    def __post_init__(self):
        put = object.__setattr__
        if not isinstance(self.select, str):
            raise TypeError(f"RefineAction: select must be a str, got {self.select!r}")
        if not self.select:
            raise InvalidArgumentError("RefineAction: select is empty")
        _action_text(self.select, "select")
        if not isinstance(self.operations, (list, tuple)):
            raise TypeError(f"RefineAction: operations must be a list of (name, parameters), got {self.operations!r}")
        put(self, "operations", tuple(_action_operation(index, entry) for index, entry in enumerate(self.operations)))
        area = self.minimum_piece_area_px
        if isinstance(area, bool) or not isinstance(area, numbers.Integral):
            raise TypeError(f"RefineAction: minimum_piece_area_px must be an int, got {area!r}")
        if not 0 <= int(area) <= _INT64_MAX:
            raise InvalidArgumentError(
                f"RefineAction: minimum_piece_area_px must be from 0 to {_INT64_MAX}, got {area!r}")
        put(self, "minimum_piece_area_px", int(area))
        ratio = self.maximum_neck_ratio
        if isinstance(ratio, bool) or not isinstance(ratio, numbers.Real):
            raise TypeError(f"RefineAction: maximum_neck_ratio must be a number, got {ratio!r}")
        if not (math.isfinite(ratio) and 0.0 <= float(ratio) <= 1.0):
            raise InvalidArgumentError(f"RefineAction: maximum_neck_ratio must be from 0 to 1, got {ratio!r}")
        put(self, "maximum_neck_ratio", float(ratio))
        distance = self.merge_distance_px
        if distance is not None:
            if isinstance(distance, bool) or not isinstance(distance, numbers.Integral):
                raise TypeError(f"RefineAction: merge_distance_px must be an int or None, got {distance!r}")
            if not 0 <= int(distance) <= 4096:
                raise InvalidArgumentError(f"RefineAction: merge_distance_px must be from 0 to 4096, got {distance!r}")
            put(self, "merge_distance_px", int(distance))
        fraction = self.minimum_bridge_intensity_fraction
        if isinstance(fraction, bool) or not isinstance(fraction, numbers.Real):
            raise TypeError(f"RefineAction: minimum_bridge_intensity_fraction must be a number, got {fraction!r}")
        if not (math.isfinite(fraction) and 0.0 <= float(fraction) <= 1.0):
            raise InvalidArgumentError(
                f"RefineAction: minimum_bridge_intensity_fraction must be from 0 to 1, got {fraction!r}")
        put(self, "minimum_bridge_intensity_fraction", float(fraction))
        if self.minimum_bridge_intensity_fraction > 0.0 and not self.merge_distance_px:
            raise InvalidArgumentError(
                "RefineAction: minimum_bridge_intensity_fraction needs merge_distance_px of at least 1")

    def _key(self):
        operations = json.dumps([[name, dict(parameters)] for name, parameters in self.operations], sort_keys=True)
        return (self.select, operations, self.minimum_piece_area_px, self.maximum_neck_ratio,
                self.merge_distance_px, self.minimum_bridge_intensity_fraction)

    def __eq__(self, other):
        if not isinstance(other, RefineAction):
            return NotImplemented
        return self._key() == other._key()

    def __hash__(self):
        return hash(self._key())

    def to_dict(self) -> dict:
        """The action in segment.refine_objects' JSON spelling."""
        action = {"select": self.select,
                  "operations": [{"name": name, "parameters": dict(parameters)} for name, parameters in self.operations],
                  "minimumPieceAreaPx": self.minimum_piece_area_px,
                  "maximumNeckRatio": self.maximum_neck_ratio}
        if self.merge_distance_px is not None:
            action["mergeDistancePx"] = self.merge_distance_px
        if self.minimum_bridge_intensity_fraction > 0.0:
            action["minimumBridgeIntensityFraction"] = self.minimum_bridge_intensity_fraction
        return action


def _refuse_python_operations_in(text):
    """Refuses a Python operation named in segment.refine_objects' actions as JSON text: a
    string given as such, or a list of RefineAction spelled out (an action built before its
    Operation subclass was defined carries the name unchecked). Text that is not the expected
    JSON is left to the library."""
    try:
        actions = json.loads(text)
    except ValueError:
        return
    if not isinstance(actions, list):
        return
    for index, action in enumerate(actions):
        operations = action.get("operations") if isinstance(action, dict) else None
        if not isinstance(operations, list):
            continue
        for position, operation in enumerate(operations):
            name = operation.get("name") if isinstance(operation, dict) else None
            if isinstance(name, str) and name in _python_operation_names:
                raise InvalidArgumentError(
                    f"PipelineSpec: actions[{index}].operations[{position}]: {name!r} is a Python operation; "
                    f"a chain takes catalog operations only")


def _action_operation(index, entry):
    """One (name, parameters) entry of a RefineAction's chain, checked and converted."""
    where = f"RefineAction: operations[{index}]"
    if not isinstance(entry, (list, tuple)) or len(entry) != 2:
        raise TypeError(f"{where} must be a (name, parameters) pair, got {entry!r}")
    name, parameters = entry
    if isinstance(name, type) and issubclass(name, Operation):
        raise TypeError(f"{where}: {name.__name__} is a Python operation; a chain takes catalog operations only")
    if not isinstance(name, str):
        raise TypeError(f"{where}: the name must be a str, got {name!r}")
    if not name:
        raise InvalidArgumentError(f"{where}: the name is empty")
    _action_text(name, f"operations[{index}]: the name")
    if name in _python_operation_names:
        raise InvalidArgumentError(f"{where}: {name!r} is a Python operation; a chain takes catalog operations only")
    if not isinstance(parameters, Mapping):
        raise TypeError(f"{where}: the parameters must be a mapping, got {parameters!r}")
    converted = {}
    for key, value in parameters.items():
        try:
            _spec_text(key, "a parameter name")
            converted[key] = _parameter(key, value)
        except (TypeError, InvalidArgumentError) as error:
            text = str(error).removeprefix("PipelineSpec: ")
            raise type(error)(f"{where}: {text}") from None
    return name, types.MappingProxyType(converted)


class PipelineSpec:
    """What a stage computes: the channels, the analysis level, an optional rectangle or
    polygon (level-0 pixels) and an ordered list of operations with their parameters.

    channels is "all" or a sequence of channel indices; analysis_level -1 lets the library
    choose. roi is (x, y, width, height); polygon is a sequence of (points, hole) rings,
    the first the outer one. add() appends an operation by catalog name or as an Operation
    subclass and returns the spec, so calls chain. Two specs are equal when the library's
    PipelineSpec::equals says so (key order and float formatting do not matter).
    """

    __slots__ = ("_data",)
    __hash__ = None

    def __init__(self, *, channels="all", analysis_level=-1, roi=None, polygon=None):
        data = {"specVersion": 1, "channels": _channels(channels), "analysisLevel": _level(analysis_level)}
        if roi is not None:
            try:
                data["roi"] = list(_geometry.rect(roi))
            except InvalidArgumentError as error:
                raise _spec_error(error) from None
        if polygon is not None:
            try:
                data["polygon"] = [{"hole": hole, "points": points.tolist()}
                                   for points, hole in _geometry.rings(polygon)]
            except InvalidArgumentError as error:
                raise _spec_error(error) from None
        data["operations"] = []
        self._data = data

    def add(self, operation, /, **parameters) -> "PipelineSpec":
        """Appends an operation: a catalog name with its parameters, or an Operation
        subclass, whose stage_parameters(**parameters) (its defaults, the values given and
        "version") become the parameters. Parameter values are bool, int, float, str or a
        list or tuple of numbers; a list of RefineAction is stored as its JSON text, and so
        is an empty list given as segment.refine_objects' actions. Nothing is resolved here;
        an unknown name fails when the stage runs."""
        if isinstance(operation, type) and issubclass(operation, Operation):
            name = _spec_text(getattr(operation, "name", None), "the operation's name")
            parameters = operation.stage_parameters(**parameters)
        elif isinstance(operation, str):
            name = _spec_text(operation, "the operation name")
            if not name:
                raise InvalidArgumentError("PipelineSpec: the operation name is empty")
        else:
            raise TypeError(f"PipelineSpec: the operation must be a name or an Operation subclass, got {operation!r}")
        converted = {}
        for key, value in parameters.items():
            _spec_text(key, "a parameter name")
            refine_actions = name == "segment.refine_objects" and key == "actions"
            if refine_actions and isinstance(value, (list, tuple)) and not value:
                converted[key] = "[]"
            elif _is_action_list(value):
                converted[key] = _actions_text(key, value)
            else:
                converted[key] = _parameter(key, value)
            if refine_actions and isinstance(converted[key], str):
                _refuse_python_operations_in(converted[key])
        self._data["operations"].append({"name": name, "parameters": converted})
        return self

    @property
    def operations(self) -> List[Tuple[str, dict]]:
        """The operations in order, as (name, parameters); copies."""
        return [(op["name"], copy.deepcopy(op["parameters"])) for op in self._data["operations"]]

    def _native(self):
        return _native._PipelineSpec.from_json(json.dumps(self._data))

    def to_json(self) -> str:
        """The library's canonical JSON for this spec (specVersion 1)."""
        return self._native().to_json()

    @classmethod
    def from_json(cls, text) -> "PipelineSpec":
        """Reads a spec from its JSON form, as to_json() writes it or a stage record holds
        it; InvalidArgumentError names what is wrong."""
        text = _spec_text(text, "the JSON text")
        spec = cls.__new__(cls)
        spec._data = json.loads(_native._PipelineSpec.from_json(text).to_json())
        spec._data.setdefault("operations", [])
        return spec

    def __eq__(self, other):
        if not isinstance(other, PipelineSpec):
            return NotImplemented
        return self._native().equals(other._native())

    def __repr__(self):
        return f"PipelineSpec.from_json({json.dumps(self._data)!r})"


class LayerRasterContent(enum.IntEnum):
    """What a layer read as a raster holds per pixel: the covering object's label, 1 inside
    any object, or the covering object's packed anchor (-1 where none)."""

    LABEL = 0
    MEMBERSHIP = 1
    OBJECT_ANCHOR = 2


class ImportKind(enum.IntEnum):
    """What the file of an import stage holds. GEOJSON: a GeoJSON feature collection,
    QuPath-shaped; LABEL_MASK: an image whose size matches a pyramid level exactly, in which 0
    is background and each connected region of one other value becomes an object."""

    GEOJSON = 0
    LABEL_MASK = 1


class ImportPolicy(enum.IntEnum):
    """How an import treats a label the vocabulary lacks. STRICT: an unknown label refuses the
    run, leaving the stage's status and objects as they were; PERMISSIVE: registers it."""

    STRICT = 0
    PERMISSIVE = 1


class StageStatus(enum.IntEnum):
    """A stage's status. CANCELLED: stopped by a cancellation; blocks dependents and re-runs
    like FAILED."""

    PENDING = 0
    RUNNING = 1
    COMPLETE = 2
    FAILED = 3
    CANCELLED = 4


class RunBlocker(enum.IntEnum):
    """The first reason a stage cannot run, in the order a stage run refuses them."""

    NONE = 0
    UNREADABLE = 1
    UNRESOLVED_DEPENDENCY = 2
    DEPENDENCY_INCOMPLETE = 3
    DEPENDENCY_STALE = 4


def _definition_name(value, what):
    try:
        return _text(value, what)
    except (TypeError, InvalidArgumentError) as error:
        raise type(error)(f"StageDefinition: {error}") from None


def _names(value, what):
    if isinstance(value, str):
        raise TypeError(f"StageDefinition: {what} must be a sequence of names, not a str ({value!r})")
    try:
        items = tuple(value)
    except TypeError:
        raise TypeError(f"StageDefinition: {what} must be a sequence of names, got {value!r}") from None
    return tuple(_definition_name(item, f"a name in {what}") for item in items)


def _mapping(value, what):
    if not isinstance(value, Mapping):
        raise TypeError(f"StageDefinition: {what} must be a mapping, got {value!r}")
    return dict(value)


def _import_file(value):
    """imports_file as (ImportKind, str), checked; the file itself is not looked at."""
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise TypeError(f"StageDefinition: imports_file must be (ImportKind, path), got {value!r}")
    kind, path = value
    if not isinstance(kind, ImportKind):
        raise TypeError(f"StageDefinition: the kind in imports_file must be an ImportKind, got {kind!r}")
    if not isinstance(path, (str, os.PathLike)):
        raise TypeError(f"StageDefinition: the path in imports_file must be a str or os.PathLike, got {path!r}")
    try:
        text = _path_string(path)
    except (TypeError, InvalidArgumentError) as error:
        raise type(error)(f"StageDefinition: imports_file: {error}") from None
    if not text:
        raise InvalidArgumentError(f"StageDefinition: the path in imports_file is empty, got {path!r}")
    return kind, text


def _label_values(value):
    """label_values as a read-only int -> str mapping, ascending by pixel value."""
    labels = {}
    for pixel, label in _mapping(value, "label_values").items():
        if isinstance(pixel, bool) or not isinstance(pixel, numbers.Integral):
            raise TypeError(f"StageDefinition: a pixel value in label_values must be an int, got {pixel!r}")
        if not _INT64_MIN <= int(pixel) <= _INT64_MAX:
            raise InvalidArgumentError(
                f"StageDefinition: a pixel value in label_values is out of the 64-bit range, got {pixel!r}")
        if not isinstance(label, str):
            raise TypeError(f"StageDefinition: label_values[{pixel!r}] must be a str, got {label!r}")
        if not label:
            raise InvalidArgumentError(f"StageDefinition: label_values[{pixel!r}] is empty, got {label!r}")
        labels[int(pixel)] = _definition_name(label, f"label_values[{pixel!r}]")
    return types.MappingProxyType(dict(sorted(labels.items())))


def _stage_query(query, where):
    """query, checked as a query a stage records (a reads_layers_as_raster entry or an object
    stage's selection): it must name its layer, may neither limit nor include in-flight
    stages, and every measurement bound must be finite (the library refuses all of these;
    this names the value)."""
    if query.layer is None:
        raise InvalidArgumentError(f"{where}: the query must set layer")
    if query.limit is not None:
        raise InvalidArgumentError(f"{where}: the query must not set limit, got {query.limit!r}")
    if query.include_in_flight:
        raise InvalidArgumentError(f"{where}: the query must not set include_in_flight")
    for what, bounds in (("at_least", query.at_least), ("at_most", query.at_most)):
        for name, bound in bounds.items():
            if not math.isfinite(bound):
                raise InvalidArgumentError(f"{where}: {what}[{name!r}] is not finite, got {bound!r}")
    return query


def _rule_text(value, what):
    if not isinstance(value, str):
        raise TypeError(f"ObjectRule: {what} must be a str, got {_describe(value)}")
    try:
        return _text(value, what)
    except (TypeError, InvalidArgumentError) as error:
        raise type(error)(f"ObjectRule: {error}") from None


def _rule_int(key, value):
    if isinstance(value, bool) or not isinstance(value, numbers.Integral):
        raise TypeError(f"ObjectRule: parameter {key!r} must be an int, got {_describe(value)}")
    return value


def _rule_real(key, value):
    """value, a finite number above 0, as a float."""
    if isinstance(value, bool) or not isinstance(value, numbers.Real):
        raise TypeError(f"ObjectRule: parameter {key!r} must be a number, got {_describe(value)}")
    number = float(_rule_parameter(key, value))
    if number <= 0:
        raise InvalidArgumentError(f"ObjectRule: parameter {key!r} must be positive, got {value!r}")
    return number


def _rule_list(key, value, kind, what):
    """value, an iterable whose items are all of kind, as a list."""
    if not isinstance(value, (str, bytes)):
        try:
            items = list(value)
        except TypeError:
            pass
        else:
            for item in items:
                if isinstance(item, bool) or not isinstance(item, kind):
                    raise TypeError(f"ObjectRule: parameter {key!r} holds a list with a non-{what} {_describe(item)}")
            return items
    raise TypeError(f"ObjectRule: parameter {key!r} must be a list of {what}s, got {_describe(value)}")


def _rule_parameter(key, value):
    """value as a parameter of an object rule: a bool, int, float or str, or a tuple of
    numbers or of strings."""
    if isinstance(value, (list, tuple)) and value and all(isinstance(item, str) for item in value):
        return tuple(_rule_text(item, f"parameter {key!r}") for item in value)
    if not isinstance(value, (str, numbers.Real, list, tuple)):
        raise TypeError(f"ObjectRule: parameter {key!r} must be a bool, int, float, str, a list of numbers "
                        f"or a list of strings, got {_describe(value)}")
    try:
        converted = _parameter(key, value)
    except (TypeError, InvalidArgumentError) as error:
        raise type(error)(f"ObjectRule: {str(error).removeprefix('PipelineSpec: ')}") from None
    return tuple(converted) if isinstance(converted, list) else converted


@dataclasses.dataclass(frozen=True)
class ObjectRule:
    """A rule an object stage runs over the objects it selects, by catalog name with its
    parameters (bool, int, float, str, a list of numbers or a list of strings).

    registered_rules() lists the names. The name and the parameters are stored with the
    stage and resolved when it runs, so an unknown name fails there. The lists are kept as
    tuples; to_dict() gives them back as lists."""

    name: str
    parameters: Mapping[str, Any] = dataclasses.field(default_factory=dict)

    def __post_init__(self):
        put = object.__setattr__
        put(self, "name", _rule_text(self.name, "the rule name"))
        if not self.name:
            raise InvalidArgumentError("ObjectRule: the rule name is empty")
        if not isinstance(self.parameters, Mapping):
            raise TypeError(f"ObjectRule: parameters must be a mapping, got {_describe(self.parameters)}")
        converted = {}
        for key, value in self.parameters.items():
            key = _rule_text(key, "a parameter name")
            if not key:
                raise InvalidArgumentError("ObjectRule: a parameter name is empty")
            converted[key] = _rule_parameter(key, value)
        put(self, "parameters", types.MappingProxyType(converted))

    def __hash__(self):
        return hash((self.name, tuple(sorted(self.parameters.items()))))

    @staticmethod
    def threshold_classes(measurement, cutoffs, classes, missing="skip", source="") -> "ObjectRule":
        """object.threshold_classes: labels each object with the class its measurement falls
        in: classes[i] below cutoffs[i], else the last class. source, when not empty, names
        the stage whose value of the measurement is read."""
        parameters = {
            "measurement": _rule_text(measurement, "parameter 'measurement'"),
            "cutoffs": _rule_list("cutoffs", cutoffs, numbers.Real, "number"),
            "classes": _rule_list("classes", classes, str, "string"),
            "missing": _rule_text(missing, "parameter 'missing'")}
        if _rule_text(source, "parameter 'source'"):
            parameters["source"] = source
        return ObjectRule("object.threshold_classes", parameters)

    @staticmethod
    def score(cells, classes, bins, prefix, *, positive_from=1, class_measurement="class",
              minimum_cells=1) -> "ObjectRule":
        """object.score: counts, for each selected region, the objects of layer cells in each
        of the bins classes the stage classes asserted, and asserts <prefix>.cells,
        .unclassified, .positive, .positivity, .h_score and .allred on the region."""
        return ObjectRule("object.score", {
            "cells": _rule_text(cells, "parameter 'cells'"),
            "classes": _rule_text(classes, "parameter 'classes'"),
            "bins": _rule_int("bins", bins),
            "prefix": _rule_text(prefix, "parameter 'prefix'"),
            "positiveFrom": _rule_int("positiveFrom", positive_from),
            "classMeasurement": _rule_text(class_measurement, "parameter 'classMeasurement'"),
            "minimumCells": _rule_int("minimumCells", minimum_cells)})

    @staticmethod
    def neighbours(radius_px, *, layer="", label="", labelled_by="", class_measurement="class",
                   prefix="neighbours") -> "ObjectRule":
        """object.neighbours: records on each selected object <prefix>.count and .touching, the
        objects within radius_px level-0 pixels of its outline and those at distance 0, and,
        when the count is above 0, <prefix>.distance and .centroidDistance to the nearest, with
        .um twins when the pixel size is known. label counts only one class and needs
        labelled_by, a threshold_classes stage in the stage's depends_on, and a pool layer
        other than the selected one must be in the stage's reads_layers."""
        parameters = {
            "radiusPx": _rule_real("radiusPx", radius_px),
            "classMeasurement": _rule_text(class_measurement, "parameter 'classMeasurement'"),
            "prefix": _rule_text(prefix, "parameter 'prefix'")}
        for key, value in (("layer", layer), ("label", label), ("labelledBy", labelled_by)):
            if _rule_text(value, f"parameter {key!r}"):
                parameters[key] = value
        return ObjectRule("object.neighbours", parameters)

    @staticmethod
    def relate(regions, *, label="", labelled_by="", class_measurement="class", prefix="region",
               assign_parent=True, maximum_distance_px=None) -> "ObjectRule":
        """object.relate: relates each selected object to the objects of layer regions. It
        records <prefix>.inside, and, when a region is found, <prefix>.distance and
        .centroidDistance in level-0 pixels, to the boundary of its region or, outside every
        region, of the nearest one, positive inside and negative outside, with .um twins when
        the pixel size is known; maximum_distance_px drops the distances beyond it. A region
        holding the object becomes its parent, unless the object has one already or
        assign_parent is False. The regions layer must be in the stage's reads_layers and, with
        assign_parent, be an ancestor of the selected layer.
        label alone counts the regions whose own label it is; with labelled_by, a
        threshold_classes stage in the stage's depends_on, those that stage put in that
        class."""
        parameters = {
            "regions": _rule_text(regions, "parameter 'regions'"),
            "classMeasurement": _rule_text(class_measurement, "parameter 'classMeasurement'"),
            "prefix": _rule_text(prefix, "parameter 'prefix'")}
        if not regions:
            raise InvalidArgumentError("ObjectRule: parameter 'regions' must not be empty")
        if not isinstance(assign_parent, bool):
            raise TypeError(f"ObjectRule: parameter 'assignParent' must be a bool, got {_describe(assign_parent)}")
        parameters["assignParent"] = assign_parent
        for key, value in (("label", label), ("labelledBy", labelled_by)):
            if _rule_text(value, f"parameter {key!r}"):
                parameters[key] = value
        if maximum_distance_px is not None:
            parameters["maximumDistancePx"] = _rule_real("maximumDistancePx", maximum_distance_px)
        return ObjectRule("object.relate", parameters)

    @staticmethod
    def overlap(layer, *, label="", labelled_by="", class_measurement="class", prefix="overlap",
                minimum_iou=0.0, assign_parent=False) -> "ObjectRule":
        """object.overlap: compares each selected object with the objects of layer, by the
        level-0 pixels whose centre lies inside their outlines. It records on every selected
        object with an outline <prefix>.count, the objects that share a pixel with it, .iou,
        the intersection over union with the best match, .fraction, the share of the object
        that the best match holds, and .covered, the share that all of them hold together.
        The best match is the object of layer with the greatest intersection over union
        (ties to the smaller id); .iou, .fraction and the parent refer to it.
        Below minimum_iou the best match does not count: .iou and .fraction are 0 and it
        becomes no parent; .count and .covered do not depend on minimum_iou. With
        assign_parent, the best match becomes the parent of an object that has none. The layer
        must be in the stage's reads_layers, not be the selected one and, with assign_parent, be
        an ancestor of it.
        label alone counts the objects of layer whose own label it is; with labelled_by, which
        needs label and names a threshold_classes stage in the stage's depends_on, those that
        stage put in that class."""
        parameters = {
            "layer": _rule_text(layer, "parameter 'layer'"),
            "classMeasurement": _rule_text(class_measurement, "parameter 'classMeasurement'"),
            "prefix": _rule_text(prefix, "parameter 'prefix'")}
        if not layer:
            raise InvalidArgumentError("ObjectRule: parameter 'layer' must not be empty")
        if isinstance(minimum_iou, bool) or not isinstance(minimum_iou, numbers.Real):
            raise TypeError(f"ObjectRule: parameter 'minimumIoU' must be a number, got {_describe(minimum_iou)}")
        share = float(_rule_parameter("minimumIoU", minimum_iou)) + 0.0  # -0.0 becomes 0.0
        if not 0 <= share <= 1:
            raise InvalidArgumentError(
                f"ObjectRule: parameter 'minimumIoU' must be between 0 and 1, got {minimum_iou!r}")
        parameters["minimumIoU"] = share
        if not isinstance(assign_parent, bool):
            raise TypeError(f"ObjectRule: parameter 'assignParent' must be a bool, got {_describe(assign_parent)}")
        parameters["assignParent"] = assign_parent
        for key, value in (("label", label), ("labelledBy", labelled_by)):
            if _rule_text(value, f"parameter {key!r}"):
                parameters[key] = value
        return ObjectRule("object.overlap", parameters)

    @staticmethod
    def density(*, cell_size_um=0.0, cell_size_px=0, statistic="count", measurement="",
                asserted_by="") -> "ObjectRule":
        """object.density: bins the selected objects by anchor point into square cells of
        cell_size_um (or cell_size_px, one of the two) and writes, to the stage's writes_raster
        (Float64, 1 plane), per cell: "count" of objects, "density" per mm², or the "sum" or
        "mean" of measurement (asserted by the stage asserted_by, which depends_on must list,
        or by the objects' producer when asserted_by is ""). Empty cells hold 0 (NaN for "mean").
        The grid starts at the scene origin; the last row and column may be partial cells."""
        where = "ObjectRule.density"
        # 0 is the library's "not given", so neither _rule_real nor _rule_int checks these.
        if isinstance(cell_size_um, bool) or not isinstance(cell_size_um, numbers.Real):
            raise TypeError(f"{where}: cell_size_um must be a number, got {_describe(cell_size_um)}")
        size_um = float(_rule_parameter("cellSizeUm", cell_size_um))
        if size_um < 0:
            raise InvalidArgumentError(f"{where}: cell_size_um must be 0 or above, got {cell_size_um!r}")
        if isinstance(cell_size_px, bool) or not isinstance(cell_size_px, numbers.Integral):
            raise TypeError(f"{where}: cell_size_px must be an int, got {_describe(cell_size_px)}")
        if cell_size_px < 0:
            raise InvalidArgumentError(f"{where}: cell_size_px must be 0 or above, got {cell_size_px!r}")
        choices = ("count", "density", "sum", "mean")
        if _rule_text(statistic, "parameter 'statistic'") not in choices:
            raise InvalidArgumentError(
                f"{where}: statistic must be one of {', '.join(map(repr, choices))}, got {statistic!r}")
        return ObjectRule("object.density", {
            "cellSizeUm": size_um,
            "cellSizePx": cell_size_px,
            "statistic": statistic.capitalize(),
            "measurement": _rule_text(measurement, "parameter 'measurement'"),
            "assertedBy": _rule_text(asserted_by, "parameter 'assertedBy'")})

    def to_dict(self) -> dict:
        """{"name": ..., "parameters": ...}, the lists as new lists."""
        return {"name": self.name,
                "parameters": {key: list(value) if isinstance(value, tuple) else value
                               for key, value in self.parameters.items()}}


@dataclasses.dataclass(frozen=True)
class StageDefinition:
    """A stage by names: what it computes (pipeline) and the layers and rasters it reads
    and writes. reads_rasters maps a binding name to a raster; reads_layers_as_raster maps a
    binding name to (layer, LayerRasterContent), where layer is a layer name or an ObjectQuery
    whose layer is set: the binding then holds only the objects the query selects (limit and
    include_in_flight are refused). The workspace resolves every name when the stage is
    declared.

    An import stage takes its objects from a file instead: pipeline is None and imports_file
    is (ImportKind, path). It writes one layer and, apart from depends_on, declares nothing
    else; declare_stage() refuses the rest. The path is part of the declaration, so another
    path is a changed stage; the file is opened only when the stage runs. A file changed under
    the same path does not make the stage stale: to re-import it, call Workspace.run_stage()
    again, or Workspace.mark_stale() before a SlideRun. import_policy says what happens to a
    label the vocabulary lacks, and label_values maps pixel values of a label mask to labels
    (objects of other values stay unlabelled; an ObjectQuery's label finds the labelled ones,
    whose ObjectRecord.label stays None). Without imports_file, import_policy is ignored and a
    non-empty label_values is refused.

    An object stage runs a rule over objects the workspace holds: selects_objects, an
    ObjectQuery whose layer is set (limit and include_in_flight are refused), says which, and
    object_rule, an ObjectRule, what is done to them. It has no pipeline and no imports_file;
    it annotates the selection's layer, and for a rule that writes a raster, such as
    object.density, writes_raster names that raster. declare_stage() refuses what else it may
    not declare."""

    name: str
    pipeline: Optional[PipelineSpec] = None
    reads_layers: Tuple[str, ...] = ()
    writes_layers: Tuple[str, ...] = ()
    annotates_layers: Tuple[str, ...] = ()
    depends_on: Tuple[str, ...] = ()
    writes_raster: Optional[str] = None
    reads_rasters: Mapping[str, str] = dataclasses.field(default_factory=dict)
    reads_layers_as_raster: Mapping[str, Tuple[Union[str, ObjectQuery], LayerRasterContent]] = dataclasses.field(default_factory=dict)
    restrict_to_layer: Optional[str] = None
    imports_file: Optional[Tuple[ImportKind, str]] = None
    import_policy: ImportPolicy = ImportPolicy.STRICT
    label_values: Mapping[int, str] = dataclasses.field(default_factory=dict)
    selects_objects: Optional[ObjectQuery] = None
    object_rule: Optional[ObjectRule] = None

    def __post_init__(self):
        put = object.__setattr__
        put(self, "name", _definition_name(self.name, "the stage name"))
        if not self.name:
            raise InvalidArgumentError("StageDefinition: the stage name is empty")
        if self.selects_objects is not None or self.object_rule is not None:
            self._check_object_stage()
        elif self.imports_file is not None:
            if self.pipeline is not None:
                raise InvalidArgumentError("StageDefinition: pipeline must be None when imports_file is set, "
                                           f"got {self.pipeline!r}")
            put(self, "imports_file", _import_file(self.imports_file))
        elif self.pipeline is None:
            raise InvalidArgumentError(f"StageDefinition: stage {self.name!r} has no pipeline, imports_file "
                                       f"or object_rule")
        elif not isinstance(self.pipeline, PipelineSpec):
            raise TypeError("StageDefinition: pipeline must be a PipelineSpec, or None with imports_file or "
                            f"object_rule set, got {self.pipeline!r}")
        else:
            # A copy: a later add() to the caller's spec must not change a frozen definition.
            put(self, "pipeline", PipelineSpec.from_json(self.pipeline.to_json()))
        if not isinstance(self.import_policy, ImportPolicy):
            raise TypeError(f"StageDefinition: import_policy must be an ImportPolicy, got {self.import_policy!r}")
        put(self, "label_values", _label_values(self.label_values))
        if self.label_values and self.imports_file is None:
            raise InvalidArgumentError("StageDefinition: label_values is accepted only with imports_file")
        for field in ("reads_layers", "writes_layers", "annotates_layers", "depends_on"):
            put(self, field, _names(getattr(self, field), field))
        for field in ("writes_raster", "restrict_to_layer"):
            value = getattr(self, field)
            if value is not None:
                put(self, field, _definition_name(value, field))
        rasters = {}
        for binding, raster in _mapping(self.reads_rasters, "reads_rasters").items():
            rasters[_definition_name(binding, "a binding in reads_rasters")] = _definition_name(
                raster, "a raster in reads_rasters")
        put(self, "reads_rasters", types.MappingProxyType(rasters))
        layers = {}
        for binding, entry in _mapping(self.reads_layers_as_raster, "reads_layers_as_raster").items():
            binding = _definition_name(binding, "a binding in reads_layers_as_raster")
            try:
                layer, content = entry
            except (TypeError, ValueError):
                raise TypeError(f"StageDefinition: reads_layers_as_raster[{binding!r}] must be "
                                f"(layer, LayerRasterContent), got {entry!r}") from None
            try:
                content = LayerRasterContent(content)
            except ValueError:
                raise InvalidArgumentError(f"StageDefinition: reads_layers_as_raster[{binding!r}]: "
                                           f"{content!r} is not a LayerRasterContent") from None
            if isinstance(layer, ObjectQuery):
                where = f"StageDefinition: reads_layers_as_raster[{binding!r}]"
                layers[binding] = (_stage_query(layer, where), content)
                continue
            try:
                layer = _definition_name(layer, "a layer in reads_layers_as_raster")
            except TypeError:
                raise TypeError(f"StageDefinition: reads_layers_as_raster[{binding!r}]: the layer must be "
                                f"a str or an ObjectQuery, got {layer!r}") from None
            layers[binding] = (layer, content)
        put(self, "reads_layers_as_raster", types.MappingProxyType(layers))

    def _check_object_stage(self):
        where = f"StageDefinition: stage {self.name!r}"
        if self.selects_objects is None:
            raise InvalidArgumentError(f"{where}: object_rule needs selects_objects")
        if self.object_rule is None:
            raise InvalidArgumentError(f"{where}: selects_objects needs object_rule")
        if self.pipeline is not None:
            raise InvalidArgumentError(f"{where}: an object stage has no pipeline, got {self.pipeline!r}")
        if self.imports_file is not None:
            raise InvalidArgumentError(f"{where}: an object stage has no imports_file, got {self.imports_file!r}")
        if not isinstance(self.selects_objects, ObjectQuery):
            raise TypeError(f"{where}: selects_objects must be an ObjectQuery, got {self.selects_objects!r}")
        if not isinstance(self.object_rule, ObjectRule):
            raise TypeError(f"{where}: object_rule must be an ObjectRule, got {self.object_rule!r}")
        _stage_query(self.selects_objects, f"{where}: selects_objects")


@dataclasses.dataclass(frozen=True)
class StageInfo:
    """A declared stage as the registry reports it. completed_at is when it last completed
    (UTC), None if never; dependencies are the stages it depends on, unresolved_dependencies
    the depends_on names no stage carries yet; blocker is why it cannot run (blocker_name the
    stage concerned); record is its stored configuration JSON. outcome is "" for a Complete or
    never-run stage, "cancelled" for a Cancelled one and the error text for a Failed one.
    counters is the library's stored JSON object: None when none is recorded (a stage that never
    ran, or is running); {} after a failed or cancelled run. A store of format 1 or 2 opened
    read-only gives "" and None for every stage."""

    name: str
    status: StageStatus
    stale: bool
    deterministic: bool
    completed_at: Optional[datetime.datetime]
    dependencies: Tuple[str, ...]
    unresolved_dependencies: Tuple[str, ...]
    runnable: bool
    blocker: RunBlocker
    blocker_name: Optional[str]
    record: str
    outcome: str
    counters: Optional[dict]


def _info(row):
    (name, status, stale, deterministic, completed_ms, dependencies, unresolved, runnable, blocker,
     blocker_name, record, outcome, counters) = row
    completed_at = None
    if completed_ms != 0:
        completed_at = datetime.datetime.fromtimestamp(completed_ms / 1000, tz=datetime.timezone.utc)
    return StageInfo(name, StageStatus(status), stale, deterministic, completed_at, tuple(dependencies),
                     tuple(unresolved), runnable, RunBlocker(blocker), blocker_name, record, outcome,
                     json.loads(counters) if counters else None)


def _declare(handle, definition):
    """Declares definition in the native workspace handle and returns the stage's name."""
    if not isinstance(definition, StageDefinition):
        raise TypeError(f"Workspace: the stage must be a StageDefinition, got {definition!r}")
    spec = import_kind = import_path = selects_objects = object_rule = None
    label_values = []
    if definition.object_rule is not None:
        selects_objects = definition.selects_objects._native()
        object_rule = (definition.object_rule.name, list(definition.object_rule.to_dict()["parameters"].items()))
    elif definition.imports_file is None:
        spec = definition.pipeline._native()
    else:
        import_kind, import_path = int(definition.imports_file[0]), definition.imports_file[1]
        label_values = list(definition.label_values.items())
    return _native._declare_stage(
        handle, definition.name, spec,
        list(definition.reads_layers), list(definition.writes_layers), list(definition.annotates_layers),
        list(definition.depends_on), definition.writes_raster,
        list(definition.reads_rasters.items()),
        [(binding, layer.layer, int(content), layer._native()) if isinstance(layer, ObjectQuery)
         else (binding, layer, int(content), None)
         for binding, (layer, content) in definition.reads_layers_as_raster.items()],
        definition.restrict_to_layer, import_kind, import_path, int(definition.import_policy), label_values,
        selects_objects, object_rule)
