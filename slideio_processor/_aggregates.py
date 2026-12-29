"""What Workspace.summarise and Workspace.score_summary do: the arguments are checked here,
before the native call, and the ids in the library's JSON are turned back into names."""
import json
import math
import numbers

from ._loader import load_native
from .errors import InvalidArgumentError
from .objects import ObjectQuery
from .pipeline_file import _text

_native = load_native()

_INT32_MIN, _INT32_MAX = -2**31, 2**31 - 1

# The statistics a caller names, as the library's Statistic values. Percentile (6) and
# Histogram (7) are asked for with percentiles and bins.
_STATISTICS = {"count": 0, "sum": 1, "mean": 2, "std_dev": 3, "min": 4, "max": 5, "density": 8, "area_fraction": 9}

# The library's GroupBy values.
_NO_GROUPING, _PRODUCER_LABEL, _LABELS_OF_STAGE, _PARENT, _REGIONS_OF = range(5)


def _name(value, what):
    """value, a non-empty str the library can take."""
    try:
        _text(value, what)
    except TypeError:
        raise TypeError(f"Workspace: {what} must be a str, got {value!r}") from None
    except InvalidArgumentError as error:
        raise InvalidArgumentError(f"Workspace: {error}") from None
    if not value:
        raise InvalidArgumentError(f"Workspace: {what} must not be empty, got {value!r}")
    return value


def _sequence(value, what, of):
    if not isinstance(value, (str, bytes)):
        try:
            return list(value)
        except TypeError:
            pass
    raise TypeError(f"Workspace: {what} must be a sequence of {of}, got {value!r}")


def _numbers(value, what):
    result = []
    for item in _sequence(value, what, "numbers"):
        if isinstance(item, bool) or not isinstance(item, numbers.Real):
            raise TypeError(f"Workspace: {what} must hold numbers, got {item!r}")
        try:
            number = float(item)
        except OverflowError:
            number = math.inf
        if not math.isfinite(number):
            raise InvalidArgumentError(f"Workspace: {what} must hold finite numbers, got {item!r}")
        result.append(number)
    return result


def _int32(value, what):
    if isinstance(value, bool) or not isinstance(value, numbers.Integral):
        raise TypeError(f"Workspace: {what} must be an int, got {value!r}")
    if not _INT32_MIN <= value <= _INT32_MAX:
        raise InvalidArgumentError(f"Workspace: {what} is out of the 32-bit range: {value!r}")
    return int(value)


def _statistics(value):
    result = []
    for name in _sequence(value, "statistics", "statistic names"):
        if not isinstance(name, str):
            raise TypeError(f"Workspace: statistics must hold str names, got {name!r}")
        if name not in _STATISTICS:
            raise InvalidArgumentError(
                f"Workspace: unknown statistic {name!r}; the statistics are {', '.join(map(repr, _STATISTICS))}")
        result.append(_STATISTICS[name])
    return result


def _edges(bins):
    if bins is None:
        return []
    edges = _numbers(bins, "bins")
    if len(edges) < 2 or any(high <= low for low, high in zip(edges, edges[1:])):
        raise InvalidArgumentError(f"Workspace: bins must be at least two edges in ascending order, got {bins!r}")
    return edges


def _grouping(group_by):
    """(GroupBy value, stage name or None, layer name or None) of group_by."""
    refusal = ("Workspace: group_by must be None, 'label', ('labels_of', stage), 'parent' or "
               f"('regions_of', layer), got {group_by!r}")
    if group_by is None:
        return _NO_GROUPING, None, None
    if isinstance(group_by, str):
        if group_by == "label":
            return _PRODUCER_LABEL, None, None
        if group_by == "parent":
            return _PARENT, None, None
        raise InvalidArgumentError(refusal)
    if not isinstance(group_by, (tuple, list)):
        raise TypeError(refusal)
    if len(group_by) == 2:
        kind, name = group_by
        if kind == "labels_of":
            return _LABELS_OF_STAGE, _name(name, "the stage of group_by"), None
        if kind == "regions_of":
            return _REGIONS_OF, None, _name(name, "the layer of group_by")
    raise InvalidArgumentError(refusal)


def summarise(handle, query, measurement, statistics, percentiles, bins, group_by, regions, include_ungrouped,
              asserted_by):
    if measurement is not None:
        measurement = _name(measurement, "measurement")
    statistics = _statistics(statistics)
    percentiles = _numbers(percentiles, "percentiles")
    edges = _edges(bins)
    kind, stage, layer = _grouping(group_by)
    if regions is not None:
        if not isinstance(regions, ObjectQuery):
            raise TypeError(f"Workspace: regions must be an ObjectQuery or None, got {regions!r}")
        if kind != _REGIONS_OF:
            raise InvalidArgumentError(
                f"Workspace: regions is given only with group_by=('regions_of', layer), got group_by={group_by!r}")
        if regions.include_in_flight:
            raise InvalidArgumentError(
                "Workspace: regions cannot set include_in_flight: the selection's visibility applies to the "
                "regions too")
        regions = regions._native()
    if not isinstance(include_ungrouped, bool):
        raise TypeError(f"Workspace: include_ungrouped must be a bool, got {include_ungrouped!r}")
    if asserted_by is not None:
        asserted_by = _name(asserted_by, "asserted_by")
    result = json.loads(_native._summarise(
        handle, query._native(), measurement, statistics, percentiles, edges, kind, stage, layer, regions,
        include_ungrouped, asserted_by))
    if asserted_by is not None:
        result["assertedBy"] = asserted_by
    objects = [group["key"]["object"] for group in result["groups"] if group["key"] and "object" in group["key"]]
    ids = sorted({item["layer"] for item in objects})
    names = dict(zip(ids, _native._layer_names(handle, ids)))
    for item in objects:
        item["layer"] = names[item["layer"]]
    return result


def score_summary(handle, query, classes, bins, positive_from, class_measurement):
    return json.loads(_native._score_summary(
        handle, query._native(), _name(classes, "classes"), _int32(bins, "bins"),
        _int32(positive_from, "positive_from"), _name(class_measurement, "class_measurement")))
