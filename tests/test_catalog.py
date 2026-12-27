import json

import pytest
from slideio_processor import InvalidArgumentError, catalog, describe, registered_operations

_KEYS = ["name", "description", "arity", "supportedTypes", "requiresUniformTypes", "halo", "producesObjects",
         "isDeterministic", "origin", "correctnessReference", "complexityNote", "outputPlaneCount", "figuresFor",
         "parameters"]


def test_catalog_lists_every_registered_operation_in_order():
    entries = catalog()
    assert [e["name"] for e in entries] == registered_operations()
    for entry in entries:
        assert list(entry) == _KEYS
        schema = entry["parameters"]
        assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
        assert schema["type"] == "object"
        assert schema["additionalProperties"] is False
        assert isinstance(schema["properties"], dict)


def test_describe_one_builtin():
    entry = describe("segment.contours")
    assert entry == next(e for e in catalog() if e["name"] == "segment.contours")
    assert entry["producesObjects"] is True
    value_mode = entry["parameters"]["properties"]["valueMode"]
    assert value_mode["enum"] == ["Distinct", "Foreground"]
    assert value_mode["default"] == "Distinct"


def test_describe_unknown_name_refused():
    with pytest.raises(InvalidArgumentError, match="'no.such'"):
        describe("no.such")
    with pytest.raises(TypeError):
        describe(3)
    with pytest.raises(InvalidArgumentError):
        describe("")
    with pytest.raises(InvalidArgumentError, match=r"NUL character: 'segment\.contours\\x00'"):
        describe("segment.contours\0")


def test_describe_is_plain_json():
    text = json.dumps(describe("pixel.threshold_fixed"))
    assert json.loads(text) == describe("pixel.threshold_fixed")
