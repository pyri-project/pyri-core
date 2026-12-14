"""Toolbox defaults of plugin blocks: toolbox_inputs puts shadow blocks in the block's toolbox entry"""

from pyri.blockly.blockly import get_blockly_factory
from pyri.plugins.blockly import (
    add_blockly_block,
    blockly_block_to_json,
    build_blockly_toolbox,
    number_shadow,
)


def _core_toolbox():
    f = get_blockly_factory()
    return build_blockly_toolbox(f.get_all_blocks(), f.get_categories())


def _toolbox_entry(toolbox, block_type):
    for c in toolbox["contents"]:
        for b in c.get("contents", []):
            if b.get("type") == block_type:
                return b
    raise AssertionError(f"{block_type} not in toolbox")


def test_number_shadow():
    assert number_shadow(2.5) == {"shadow": {"type": "math_number", "fields": {"NUM": 2.5}}}


def test_pose_blocks_inline_with_zero_defaults():
    toolbox = _core_toolbox()
    blocks = get_blockly_factory().get_all_blocks()
    for block_type, inputs in (
        ("geometry_pose_new", ("X", "Y", "Z", "R_X", "R_P", "R_Y")),
        ("geometry_pose_new_with_units", ("X", "Y", "Z", "R_R", "R_P", "R_Y")),
    ):
        assert blocks[block_type].blockly_json["inputsInline"] is True
        entry = _toolbox_entry(toolbox, block_type)
        assert entry["inputs"] == {n: number_shadow(0) for n in inputs}


def test_block_without_toolbox_inputs_is_plain():
    assert _toolbox_entry(_core_toolbox(), "geometry_pose_inv") == {"kind": "block", "type": "geometry_pose_inv"}


def test_toolbox_inputs_in_block_json():
    b = add_blockly_block(
        None,
        category="Test",
        blockly_json={"type": "test_block", "message0": "x %1", "args0": [{"type": "input_value", "name": "X"}]},
        python_generator="return ''",
        toolbox_inputs={"X": number_shadow(1)},
    )
    assert blockly_block_to_json(b)["toolbox_inputs"] == {"X": number_shadow(1)}
