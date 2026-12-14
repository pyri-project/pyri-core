"""Tests of the QuickJS Blockly compiler that the expected-output tests in test_blockly_compiler.py do not cover"""

import json
import threading

import pytest

from pyri.plugins.blockly import add_blockly_block, get_all_blockly_blocks
from pyri.sandbox.blockly_compiler import BlocklyCompiler


def _procedure(statement_block):
    return json.dumps(
        {
            "blocks": {
                "languageVersion": 0,
                "blocks": [
                    {
                        "type": "procedures_defnoreturn",
                        "id": "proc",
                        "fields": {"NAME": "my_procedure"},
                        "inputs": {"STACK": {"block": statement_block}},
                    }
                ],
            }
        }
    )


def _print_procedure(text):
    return _procedure(
        {
            "type": "text_print",
            "id": "print",
            "inputs": {"TEXT": {"shadow": {"type": "text", "id": "text", "fields": {"TEXT": text}}}},
        }
    )


def test_python_generator_blockly8_style():
    """A block whose generator is JavaScript written for Blockly 8 (Blockly.Python[...], ORDER_* constants)"""
    blocks = dict(get_all_blockly_blocks())
    add_blockly_block(
        blocks,
        category="Test",
        blockly_json={
            "type": "test_legacy_beep",
            "message0": "beep %1",
            "args0": [{"type": "input_value", "name": "TIMES"}],
            "previousStatement": None,
            "nextStatement": None,
        },
        python_generator="""(function(block) {
        var times = Blockly.Python.valueToCode(block, 'TIMES', Blockly.Python.ORDER_ATOMIC) || '1';
        return 'beep(' + times + ')\\n';
    })""",
    )

    src = _procedure(
        {
            "type": "test_legacy_beep",
            "id": "beep",
            "inputs": {"TIMES": {"block": {"type": "math_number", "id": "n", "fields": {"NUM": 3}}}},
        }
    )
    compiler = BlocklyCompiler()
    try:
        assert compiler.compile("my_procedure", src, blocks) == "def my_procedure():\n  beep(3)\n"
    finally:
        compiler.close()


def test_compile_error_names_procedure():
    compiler = BlocklyCompiler()
    try:
        with pytest.raises(Exception, match="my_procedure"):
            compiler.compile("my_procedure", _procedure({"type": "no_such_block", "id": "x"}))
    finally:
        compiler.close()


def test_compiler_reused_and_thread_safe():
    """One compiler, many compiles from several threads: each result must match its own procedure"""
    compiler = BlocklyCompiler()
    errors = []

    def work(i):
        try:
            for j in range(5):
                text = f"thread {i} compile {j}"
                assert (
                    compiler.compile("my_procedure", _print_procedure(text))
                    == f"def my_procedure():\n  print('{text}')\n"
                )
        except Exception as e:
            errors.append(e)

    try:
        threads = [threading.Thread(target=work, args=(i,)) for i in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
    finally:
        compiler.close()
    assert not errors, errors


def test_angle_conversion_blocks():
    """The degrees to radians and radians to degrees blocks call their sandbox functions (joint positions are in
    radians, so procedures convert from and to degrees with these)"""
    src = _procedure(
        {
            "type": "text_print",
            "id": "print",
            "inputs": {
                "TEXT": {
                    "block": {
                        "type": "geometry_radians_to_degrees",
                        "id": "r2d",
                        "inputs": {
                            "VALUE": {
                                "block": {
                                    "type": "geometry_degrees_to_radians",
                                    "id": "d2r",
                                    "inputs": {
                                        "VALUE": {"block": {"type": "math_number", "id": "n", "fields": {"NUM": 90}}}
                                    },
                                }
                            }
                        },
                    }
                }
            },
        }
    )
    pysrc = BlocklyCompiler().compile("my_procedure", src)
    # Blockly wraps the inner call in parentheses
    assert "print(geometry_radians_to_degrees((geometry_degrees_to_radians(90))))" in pysrc, pysrc


def test_name_picker_field_compiles_as_text():
    """Fields made with pick_field (field_pyri_name, the WebUI's name picker) compile to quoted names"""
    from pyri.plugins.blockly import pick_field

    field = pick_field("NAME", "global_name", "global", tags=["kind:joint_pose"])
    assert field["type"] == "field_pyri_name"
    assert field["alt"] == {"type": "field_input", "name": "NAME", "text": "global_name"}

    blocks = get_all_blockly_blocks()
    assert blocks["global_variable_get"].blockly_json["args0"][0]["type"] == "field_pyri_name"
    assert blocks["global_variable_set"].sandbox_function_arguments[0].arg_interpretation == "quote"

    src = _procedure(
        {
            "type": "global_variable_set",
            "id": "set",
            "fields": {"NAME": "pose2"},
            "inputs": {"VALUE": {"block": {"type": "global_variable_get", "id": "get", "fields": {"NAME": "pose1"}}}},
        }
    )
    compiler = BlocklyCompiler()
    try:
        out = compiler.compile("my_procedure", src)
        assert out == 'def my_procedure():\n  global_variable_set("pose2", (global_variable_get("pose1")))\n'
    finally:
        compiler.close()


def _print_value_procedure(value_block):
    return _procedure({"type": "text_print", "id": "print", "inputs": {"TEXT": {"block": value_block}}})


def _number(block_id, value):
    return {"block": {"type": "math_number", "id": block_id, "fields": {"NUM": value}}}


def test_pose_new_with_units_block():
    """The pose block with units passes the translation and rotation units dropdowns to the sandbox function"""
    src = _print_value_procedure(
        {
            "type": "geometry_pose_new_with_units",
            "id": "pose",
            "fields": {"TRANSLATION_UNITS": "millimeters", "ROTATION_UNITS": "degrees"},
            "inputs": {
                "X": _number("x", 100),
                "Y": _number("y", 200),
                "Z": _number("z", 300),
                "R_R": _number("r", 90),
                "R_P": _number("p", 0),
                "R_Y": _number("w", 45),
            },
        }
    )
    pysrc = BlocklyCompiler().compile("my_procedure", src)
    assert 'print(geometry_pose_new_with_units(100, 200, 300, 90, 0, 45, "millimeters", "degrees"))' in pysrc, pysrc


def test_joint_pose_new_block():
    """The joint pose block passes the angles text and the units dropdown to the sandbox function"""
    src = _print_value_procedure(
        {
            "type": "geometry_joint_pose_new",
            "id": "joints",
            "fields": {"JOINT_POSITION": "0, 90, -45, 0, 30, 0", "UNITS": "degrees"},
        }
    )
    pysrc = BlocklyCompiler().compile("my_procedure", src)
    assert 'print(geometry_joint_pose_new("0, 90, -45, 0, 30, 0", "degrees"))' in pysrc, pysrc


def test_joint_pose_get_block():
    """The joint pose angles block passes the joint position and the units dropdown to the sandbox function"""
    src = _print_value_procedure(
        {
            "type": "geometry_joint_pose_get",
            "id": "angles",
            "fields": {"UNITS": "degrees"},
            "inputs": {
                "JOINT_POSITION": {
                    "block": {
                        "type": "geometry_joint_pose_new",
                        "id": "joints",
                        "fields": {"JOINT_POSITION": "0, 90", "UNITS": "degrees"},
                    }
                }
            },
        }
    )
    pysrc = BlocklyCompiler().compile("my_procedure", src)
    assert 'print(geometry_joint_pose_get((geometry_joint_pose_new("0, 90", "degrees")), "degrees"))' in pysrc, pysrc


def test_pose_component_get_with_units_block():
    """The pose component block with units passes the component and both units dropdowns to the sandbox function"""
    src = _print_value_procedure(
        {
            "type": "geometry_pose_component_get_with_units",
            "id": "get",
            "fields": {"COMPONENT": "R_P", "TRANSLATION_UNITS": "millimeters", "ROTATION_UNITS": "degrees"},
            "inputs": {"POSE": {"block": {"type": "variables_get", "id": "v", "fields": {"VAR": {"id": "pose_var"}}}}},
        }
    )
    src = json.loads(src)
    src["variables"] = [{"name": "pose", "id": "pose_var"}]
    pysrc = BlocklyCompiler().compile("my_procedure", json.dumps(src))
    assert 'print(geometry_pose_component_get_with_units(pose, "R_P", "millimeters", "degrees"))' in pysrc, pysrc
