import sanic.response as res
from sanic.exceptions import NotFound
import re
from pyri.plugins.blockly import (
    get_all_blockly_blocks,
    get_all_blockly_categories,
    blockly_block_to_json,
    build_blockly_toolbox,
)
import json


class PryiWebUIBlocklyBlocksRouteHandler:
    def __init__(self, sandbox_lists=None):
        # SandboxListsClient: the lists from the sandbox, with user modules and procedure call blocks
        self._sandbox_lists = sandbox_lists

    def get_block_names(self):
        return list(get_all_blockly_blocks().keys())

    def get_toolbox_json(self):
        """The plugin blocks only (used when the sandbox can't be reached)"""
        return json.dumps(build_blockly_toolbox(get_all_blockly_blocks(), get_all_blockly_categories()))

    def get_blocks_json(self):
        """The plugin blocks only (used when the sandbox can't be reached)"""
        all_blocks = get_all_blockly_blocks()
        all_blocks_json = []
        for b in all_blocks.values():
            all_blocks_json.append(blockly_block_to_json(b))
        return json.dumps(all_blocks_json)

    async def _from_sandbox(self, function_name):
        if self._sandbox_lists is None:
            return None
        return await self._sandbox_lists.async_call(function_name)

    async def handler(self, request, path=None):
        if path is None:
            raise NotFound(path)

        if "/" in path or "\\" in path:
            raise NotFound(path)

        if path == "toolbox.json":
            text = await self._from_sandbox("getf_blockly_toolbox") or self.get_toolbox_json()
            return res.raw(text, content_type="application/json")

        if path == "pyri_blocks.json":
            text = await self._from_sandbox("getf_blockly_blocks") or self.get_blocks_json()
            return res.raw(text, content_type="application/json")

        # blockdef_match = re.match("^blockdef_([0-9a-zA-Z_]+)\\.json$",path)
        # if blockdef_match is not None:
        #     block_name = blockdef_match.group(1)
        #     block = self._blocks.get(block_name, None)
        #     if block is None:
        #         abort(404)
        #     return res.raw(json.dumps(block.blockly_json), content_type = "application/json")

        # blockpygen_match = re.match("^blockpygen_([0-9a-zA-Z_]+)\\.js$",path)
        # if blockpygen_match is not None:
        #     block_name = blockpygen_match.group(1)
        #     block = self._blocks.get(block_name, None)
        #     if block is None:
        #         abort(404)
        #     return res.raw(block.python_generator,content_type="text/javascript")

        raise NotFound()
