import dataclasses
import subprocess
import sys

import numpy
import pytest
from slideio_processor import (
    InvalidArgumentError,
    Operation,
    Output,
    Parameter,
    PipelineFile,
    SlideRun,
    registered_operations,
)
from support.pipelines import one_stage_pipeline


def _mean(tile):
    return tile.mean(axis=2, dtype=numpy.float32)


def _run(blob_slide, tmp_path, name, parameters, sub="run"):
    text = one_stage_pipeline(name, parameters, writes_raster="r")
    (tmp_path / sub).mkdir(exist_ok=True)
    return SlideRun(PipelineFile.from_json(text), blob_slide, tmp_path / sub / "ws", tmp_path / sub / "out")


def test_subclass_registers():
    class Grey(Operation):
        name = "test.subclass_registers"
        version = "1"
        output = Output.RASTER

        def apply(self, tile, context):
            return _mean(tile)

    assert "test.subclass_registers" in registered_operations()


def test_abstract_intermediate_not_registered():
    before = registered_operations()

    class Base(Operation):
        version = "1"
        output = Output.RASTER

    assert registered_operations() == before

    class Concrete(Base):
        name = "test.abstract_intermediate_not_registered"

        def apply(self, tile, context):
            return _mean(tile)

    assert set(registered_operations()) - set(before) == {"test.abstract_intermediate_not_registered"}


def _apply(self, tile, context):
    return _mean(tile)


_DECLARATION_CASES = {
    "missing_version": ({"version": None}, "version"),
    "empty_name": ({"name": ""}, "name"),
    "output_str": ({"output": "labels"}, "output"),
    "negative_halo": ({"halo": -1}, "halo"),
    "zero_concurrency": ({"max_concurrency": 0}, "max_concurrency"),
    "reserved_parameter": ({"parameters": {"version": 1}}, "parameters"),
    "object_parameter": ({"parameters": {"x": object()}}, "parameters"),
    "complex_dtype": ({"output_dtype": "complex64"}, "output_dtype"),
    "zero_planes": ({"output_planes": 0}, "output_planes"),
    "no_apply": ({"apply": None}, "apply"),
    "choice_default_not_a_choice": ({"parameters": {"m": Parameter("x", choices=("a", "b"))}}, "parameters"),
    "choices_on_int": ({"parameters": {"m": Parameter(1, choices=("a",))}}, "parameters"),
    "empty_choices": ({"parameters": {"m": Parameter("a", choices=())}}, "parameters"),
    "range_on_str": ({"parameters": {"m": Parameter("a", minimum=0)}}, "parameters"),
    "range_on_bool": ({"parameters": {"m": Parameter(True, maximum=1)}}, "parameters"),
    "default_below_minimum": ({"parameters": {"m": Parameter(1, minimum=2)}}, "parameters"),
    "minimum_above_maximum": ({"parameters": {"m": Parameter(5, minimum=6, maximum=4)}}, "parameters"),
    "non_finite_bound": ({"parameters": {"m": Parameter(1.0, maximum=float("inf"))}}, "parameters"),
    "nul_in_description": ({"parameters": {"m": Parameter(1, description="a\0b")}}, "parameters"),
    "description_not_str": ({"description": 3}, "description"),
    "choices_on_list": ({"parameters": {"m": Parameter([1.0], choices=("a",))}}, "'m'"),
    "choices_as_str": ({"parameters": {"m": Parameter("a", choices="ab")}}, "'m'"),
    "choice_not_str": ({"parameters": {"m": Parameter("a", choices=("a", 1))}}, "'m'"),
    "range_on_list": ({"parameters": {"m": Parameter([1.0], minimum=0)}}, "'m'"),
    "default_above_maximum": ({"parameters": {"m": Parameter(3.0, maximum=2)}}, "'m'"),
    "bool_bound": ({"parameters": {"m": Parameter(1, minimum=False)}}, "'m'"),
    "huge_bound": ({"parameters": {"m": Parameter(1, maximum=10**400)}}, "'m'"),
    "non_finite_default": ({"parameters": {"m": float("inf")}}, "'m'"),
    "unit_not_str": ({"parameters": {"m": Parameter(1, unit=2)}}, "'m'"),
    "nul_in_class_description": ({"description": "a\0b"}, "description"),
    "surrogate_key": ({"parameters": {"m\ud800": 1}}, "'m\\ud800'"),  # a key is valid text
    "duplicate_choices": ({"parameters": {"m": Parameter(1, choices=[1, 1])}}, "'m'"),
    "repeated_choice": ({"parameters": {"m": Parameter("a", choices=["a", "a"])}}, "the choices of 'm' repeat a value"),
}


@pytest.mark.parametrize("case", sorted(_DECLARATION_CASES))
def test_declaration_errors(case):
    changes, attribute = _DECLARATION_CASES[case]
    body = {"name": f"test.declaration_errors.{case}", "version": "1", "output": Output.RASTER, "apply": _apply}
    body.update(changes)
    body = {k: v for k, v in body.items() if v is not None}
    with pytest.raises(InvalidArgumentError) as info:
        type("BadDeclaration", (Operation,), body)
    assert "BadDeclaration" in str(info.value)
    assert attribute in str(info.value)
    assert f"test.declaration_errors.{case}" not in registered_operations()


def test_builtin_name_refused():
    with pytest.raises(InvalidArgumentError, match="segment.contours"):
        class Contours(Operation):
            name = "segment.contours"
            version = "1"
            output = Output.LABELS

            def apply(self, tile, context):
                return tile


def test_redefinition_replaces_class(blob_slide, tmp_path):
    calls = []

    class A(Operation):
        name = "test.redefinition_replaces_class"
        version = "1"
        output = Output.RASTER

        def apply(self, tile, context):
            calls.append("A")
            return _mean(tile)

    class B(Operation):
        name = "test.redefinition_replaces_class"
        version = "2"
        output = Output.RASTER

        def apply(self, tile, context):
            calls.append("B")
            return _mean(tile)

    assert registered_operations().count("test.redefinition_replaces_class") == 1
    _run(blob_slide, tmp_path, "test.redefinition_replaces_class", {"version": "2"}, "two").run()
    assert calls and set(calls) == {"B"}
    with pytest.raises(InvalidArgumentError):
        _run(blob_slide, tmp_path, "test.redefinition_replaces_class", {"version": "1"}, "one").run()


def test_redefinition_cannot_change_output():
    class A(Operation):
        name = "test.redefinition_cannot_change_output"
        version = "1"
        output = Output.RASTER

        def apply(self, tile, context):
            return _mean(tile)

    with pytest.raises(InvalidArgumentError, match="output"):
        class B(Operation):
            name = "test.redefinition_cannot_change_output"
            version = "1"
            output = Output.LABELS

            def apply(self, tile, context):
                return tile


def test_stage_parameters():
    class K(Operation):
        name = "test.stage_parameters"
        version = "1"
        output = Output.RASTER
        parameters = {"k": 0.5}

        def apply(self, tile, context):
            return _mean(tile)

    assert K.stage_parameters(k=2.0) == {"k": 2.0, "version": "1"}
    assert K.stage_parameters() == {"k": 0.5, "version": "1"}
    with pytest.raises(InvalidArgumentError, match="nope"):
        K.stage_parameters(nope=1)
    with pytest.raises(InvalidArgumentError, match="targetLayer"):
        K.stage_parameters(targetLayer="x")

    class L(Operation):
        name = "test.stage_parameters.labels"
        version = "3"
        output = Output.LABELS

        def apply(self, tile, context):
            return tile

    assert L.stage_parameters(targetLayer="dark") == {"targetLayer": "dark", "version": "3"}


def test_unknown_parameter_refused_before_run(blob_slide, tmp_path):
    class K(Operation):
        name = "test.unknown_parameter_refused_before_run"
        version = "1"
        output = Output.RASTER
        parameters = {"k": 0.5}

        def apply(self, tile, context):
            return _mean(tile)

    with pytest.raises(InvalidArgumentError, match="extra_key"):
        _run(blob_slide, tmp_path, K.name, {"version": "1", "k": 0.5, "extra_key": 1}).run()
    assert not (tmp_path / "run" / "ws").exists()


def test_target_layer_of_a_raster_class_refused_before_run(blob_slide, tmp_path):
    # The one reserved key the factory does not handle for a RASTER class.
    class K(Operation):
        name = "test.target_layer_of_a_raster_class_refused_before_run"
        version = "1"
        output = Output.RASTER

        def apply(self, tile, context):
            return _mean(tile)

    with pytest.raises(InvalidArgumentError, match="unknown stage parameter 'targetLayer'"):
        _run(blob_slide, tmp_path, K.name, {"version": "1", "targetLayer": "dark"}).run()
    assert not (tmp_path / "run" / "ws").exists()


def test_parameter_type_refused_before_run(blob_slide, tmp_path):
    class K(Operation):
        name = "test.parameter_type_refused_before_run"
        version = "1"
        output = Output.RASTER
        parameters = {"k": 0.5}

        def apply(self, tile, context):
            return _mean(tile)

    with pytest.raises(InvalidArgumentError, match="'k'"):
        _run(blob_slide, tmp_path, K.name, {"version": "1", "k": "text"}, "text").run()
    assert not (tmp_path / "text" / "ws").exists()
    result = _run(blob_slide, tmp_path, K.name, {"version": "1", "k": 1}, "int").run()
    assert result.stages[0].ran


def test_version_mismatch_refused_before_run(blob_slide, tmp_path):
    class K(Operation):
        name = "test.version_mismatch_refused_before_run"
        version = "1"
        output = Output.RASTER

        def apply(self, tile, context):
            return _mean(tile)

    with pytest.raises(InvalidArgumentError) as info:
        _run(blob_slide, tmp_path, K.name, {"version": "0"}, "old").run()
    message = str(info.value)
    assert K.name in message and "'0'" in message and "'1'" in message
    assert not (tmp_path / "old" / "ws").exists()

    with pytest.raises(InvalidArgumentError, match="version"):
        _run(blob_slide, tmp_path, K.name, {}, "none").run()
    assert not (tmp_path / "none" / "ws").exists()


def test_exit_after_registration_is_clean(tmp_path):
    code = (
        "import slideio_processor as sp\n"
        "class Grey(sp.Operation):\n"
        "    name = 'test.exit_after_registration_is_clean'\n"
        "    version = '1'\n"
        "    output = sp.Output.RASTER\n"
        "    def apply(self, tile, context):\n"
        "        return tile\n"
        "assert 'test.exit_after_registration_is_clean' in sp.registered_operations()\n"
    )
    done = subprocess.run([sys.executable, "-c", code], cwd=tmp_path, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    assert done.stderr == ""


def test_output_dtype_none_refused():
    with pytest.raises(InvalidArgumentError, match="output_dtype"):
        class NoDtype(Operation):
            name = "test.output_dtype_none_refused"
            version = "1"
            output = Output.RASTER
            output_dtype = None

            def apply(self, tile, context):
                return _mean(tile)

    assert "test.output_dtype_none_refused" not in registered_operations()


def test_stage_parameters_without_version_refused():
    class Base(Operation):
        output = Output.RASTER

    with pytest.raises(InvalidArgumentError, match="version"):
        Base.stage_parameters()


def test_stage_parameters_unwrap_parameter_defaults():
    class P(Operation):
        name = "test.declaration_parameter_defaults"
        version = "1"
        output = Output.RASTER
        parameters = {"a": Parameter(2, minimum=0), "b": 3.0}

        def apply(self, tile, context):
            return _mean(tile)

    assert P.stage_parameters(b=4.0) == {"a": 2, "b": 4.0, "version": "1"}


def test_out_of_range_value_refused_before_run(blob_slide, tmp_path):
    class R(Operation):
        name = "test.declaration_out_of_range"
        version = "1"
        output = Output.RASTER
        parameters = {"a": Parameter(2, minimum=0, maximum=5), "m": Parameter("x", choices=("x", "y"))}

        def apply(self, tile, context):
            return _mean(tile)

    for index, (values, key) in enumerate((({"a": 6}, "a"), ({"a": -1}, "a"), ({"m": "z"}, "m"))):
        run = _run(blob_slide, tmp_path, R.name, R.stage_parameters(**values), sub=f"case{index}")
        with pytest.raises(InvalidArgumentError, match=f"'{key}'"):
            run.run()
    _run(blob_slide, tmp_path, R.name, R.stage_parameters(a=5, m="y"), sub="ok").run()


def test_parameter_choices_list_becomes_a_tuple():
    parameter = Parameter("a", choices=["a", "b"])
    assert parameter.choices == ("a", "b")
    with pytest.raises(dataclasses.FrozenInstanceError):
        parameter.default = "b"


def test_instance_receives_unwrapped_defaults(blob_slide, tmp_path):
    seen = []

    class U(Operation):
        name = "test.declaration_instance_defaults"
        version = "1"
        output = Output.RASTER
        parameters = {"a": Parameter(2, minimum=0), "x": Parameter(1.5, minimum=1, maximum=3), "b": "t"}

        def __init__(self, parameters):
            seen.append(parameters)

        def apply(self, tile, context):
            return _mean(tile)

    _run(blob_slide, tmp_path, U.name, {"version": "1", "x": 3}).run()
    assert seen and all(p == {"a": 2, "x": 3.0, "b": "t"} for p in seen)
    with pytest.raises(InvalidArgumentError, match="'x' is out of its declared range"):
        _run(blob_slide, tmp_path, U.name, {"version": "1", "x": 4}, "int_above").run()
