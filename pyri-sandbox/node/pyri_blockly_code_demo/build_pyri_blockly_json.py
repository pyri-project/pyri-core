"""Write blockly_blocks.js and blockly_toolbox.js for the demo: the blocks and toolbox of the installed PyRI plugins,
built the same way the WebUI builds them.

    python build_pyri_blockly_json.py
"""

import json

from pyri.plugins.blockly import (
    blockly_block_to_json,
    build_blockly_toolbox,
    get_all_blockly_blocks,
    get_all_blockly_categories,
)


def main():
    blocks = get_all_blockly_blocks()
    blocks_json = [blockly_block_to_json(b) for b in blocks.values()]
    toolbox_json = build_blockly_toolbox(blocks, get_all_blockly_categories())

    with open("blockly_blocks.js", "w") as f:
        f.write("PYRI_BLOCKLY_BLOCKS=" + json.dumps(blocks_json, indent=4) + ";\n")

    with open("blockly_toolbox.js", "w") as f:
        f.write("BLOCKLY_TOOLBOX=" + json.dumps(toolbox_json, indent=4) + ";\n")


if __name__ == "__main__":
    main()
