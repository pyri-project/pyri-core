"""Compile Blockly procedures to Python.

Blockly is a JavaScript library, so the compiler runs Blockly and its Python generator in QuickJS, an embedded
JavaScript engine (the quickjs-ng package), in this process. The JavaScript is in the blockly_js directory:
Blockly and @xmldom/xmldom (vendored by tools/update_blockly_js.py), pyri_env.js (the browser or Node.js parts that
Blockly needs), and pyri_blockly_compile.js (the PyRI blocks and the compile function).

Command line: python -m pyri.sandbox.blockly_compiler my_procedure.json
"""

import argparse
import importlib.resources
import json
import os
import threading
from pathlib import Path

import quickjs

from pyri.plugins.blockly import blockly_block_to_json

# The JavaScript files, in load order. The xmldom modules are loaded after pyri_env.js.
_ENV_JS = "pyri_env.js"
_XMLDOM_MODULES = ["conventions", "errors", "grammar", "entities", "sax", "dom", "dom-parser", "index"]
_BLOCKLY_JS = ["blockly_compressed.js", "blocks_compressed.js", "python_compressed.js", "msg_en.js"]
_COMPILE_JS = "pyri_blockly_compile.js"

# Limits for one compile, so a bad block definition cannot hang or exhaust the sandbox service
_TIME_LIMIT_SECONDS = 60
_MEMORY_LIMIT_BYTES = 512 * 1024 * 1024


def _read_js(compiler_dir, name):
    if compiler_dir is not None:
        return Path(compiler_dir).joinpath(name).read_text(encoding="utf-8")
    return importlib.resources.files(__package__).joinpath("blockly_js", name).read_text(encoding="utf-8")


class BlocklyCompiler:
    """Compiles Blockly procedures to Python. Thread safe.

    compiler_dir: a directory with the JavaScript files to use instead of the package's blockly_js directory
    (for development). Defaults to the PYRI_SANDBOX_BLOCKLY_COMPILER_DIR environment variable, if set."""

    def __init__(self, compiler_dir=None):
        if compiler_dir is None:
            compiler_dir = os.environ.get("PYRI_SANDBOX_BLOCKLY_COMPILER_DIR", None)
        self._compiler_dir = compiler_dir
        self._lock = threading.Lock()
        self._context = None
        self._context_blocks_json = None

    def _new_context(self, blocks_json):
        ctx = quickjs.Context()
        ctx.set_memory_limit(_MEMORY_LIMIT_BYTES)
        ctx.eval(_read_js(self._compiler_dir, _ENV_JS))
        for m in _XMLDOM_MODULES:
            src = _read_js(self._compiler_dir, f"xmldom/{m}.js")
            ctx.eval(f"__pyri_define_module({json.dumps(m)}, function (module, exports, require) {{\n{src}\n}});")
        for f in _BLOCKLY_JS:
            ctx.eval(_read_js(self._compiler_dir, f))
        ctx.eval(_read_js(self._compiler_dir, _COMPILE_JS))
        ctx.get("pyri_load_blocks")(blocks_json)
        return ctx

    def compile(
        self, procedure_name, procedure_src, blockly_blocks=None, statement_markers=False, variable_names=False
    ):
        """Compile a procedure (Blockly JSON serialization, as a str or dict) and return the Python source.

        blockly_blocks: the PyRI blocks (name -> PyriBlocklyBlock), by default all blocks from the installed
        plugins. statement_markers: wrap each statement block in _begin_blockly_statement_('<block id>') and
        _end_blockly_statement_('<block id>') calls, which the sandbox uses to know the running block.
        variable_names: return (source, {python_name: blockly_name}) instead, the Python name of each workspace
        variable (the generator renames names that are not Python identifiers, reserved words and collisions)."""
        if blockly_blocks is None:
            from pyri.plugins.blockly import get_all_blockly_blocks

            blockly_blocks = get_all_blockly_blocks()

        arg = get_compile_request_args(procedure_name, procedure_src, blockly_blocks)
        blocks_json = json.dumps(arg["blockly_blocks"])
        src_json = json.dumps(arg["blockly_json_src"])
        with self._lock:
            # Blocks cannot be removed from Blockly, so use a new context when the blocks change
            if self._context is None or self._context_blocks_json != blocks_json:
                self._context = None
                self._context = self._new_context(blocks_json)
                self._context_blocks_json = blocks_json
            self._context.set_time_limit(_TIME_LIMIT_SECONDS)
            try:
                ret = self._context.get("pyri_compile")(src_json, bool(statement_markers), bool(variable_names))
                if variable_names:
                    ret = json.loads(ret)
                    return ret["code"], dict(ret["variables"])
                return ret
            except quickjs.JSException as e:
                raise Exception(f"Blockly compilation failed for procedure {procedure_name}: {e}") from e
            finally:
                self._context.set_time_limit(-1)

    def _context_for(self, blockly_blocks):
        """The context with these blocks loaded. Call with the lock held"""
        blocks_json = json.dumps([blockly_block_to_json(b) for b in blockly_blocks.values()])
        if self._context is None or self._context_blocks_json != blocks_json:
            self._context = None
            self._context = self._new_context(blocks_json)
            self._context_blocks_json = blocks_json
        return self._context

    def check_compile(self, procedure_src, blockly_blocks=None):
        """Load and compile a procedure, and say what is wrong with it: {"code" (the Python source, or None if it
        can't be loaded), "problems" (unknown block types, fields, inputs and dropdown values, blocks in the wrong
        kind of input), "warnings" (empty value inputs)}. Block ids name the blocks in the messages."""
        if blockly_blocks is None:
            from pyri.plugins.blockly import get_all_blockly_blocks

            blockly_blocks = get_all_blockly_blocks()
        if not isinstance(procedure_src, str):
            procedure_src = json.dumps(procedure_src)
        with self._lock:
            ctx = self._context_for(blockly_blocks)
            ctx.set_time_limit(_TIME_LIMIT_SECONDS)
            try:
                return json.loads(ctx.get("pyri_check_compile")(procedure_src))
            except quickjs.JSException as e:
                return {"code": None, "problems": [str(e)], "warnings": []}
            finally:
                ctx.set_time_limit(-1)

    def block_catalog(self, block_types, blockly_blocks=None):
        """The fields and inputs of block types, from Blockly: [{type, output, statement, text, tooltip, fields:
        [{name, kind, options, default}], inputs: [{name, kind (value or statement), check}]}]. Unknown types are
        left out."""
        if blockly_blocks is None:
            from pyri.plugins.blockly import get_all_blockly_blocks

            blockly_blocks = get_all_blockly_blocks()
        with self._lock:
            ctx = self._context_for(blockly_blocks)
            ctx.set_time_limit(_TIME_LIMIT_SECONDS)
            try:
                return json.loads(ctx.get("pyri_block_catalog")(json.dumps(list(block_types))))
            finally:
                ctx.set_time_limit(-1)

    def close(self):
        with self._lock:
            self._context = None


def get_compile_request_args(procedure_name, procedure_src, blockly_blocks):

    blockly_blocks_list = [blockly_block_to_json(b) for b in blockly_blocks.values()]

    if isinstance(procedure_src, str):
        procedure_src = json.loads(procedure_src)

    return {"name": procedure_name, "blockly_json_src": procedure_src, "blockly_blocks": blockly_blocks_list}


def compile_blockly_file(file, output=None, arg_file=None):
    json_src = file.read()
    json_dict = json.loads(json_src)
    blocks1 = json_dict["blocks"]["blocks"]
    assert len(blocks1) == 1, "Expect one procedures_defnoreturn top level block for procedure"
    block2 = blocks1[0]
    assert block2["type"] == "procedures_defnoreturn", "Expect one procedures_defnoreturn top level block for procedure"
    procedure_name = block2["fields"]["NAME"]

    from pyri.plugins.blockly import get_all_blockly_blocks

    blockly_blocks = get_all_blockly_blocks()

    if arg_file is not None:
        args_json = get_compile_request_args(procedure_name, json_src, blockly_blocks)
        json.dump(args_json, arg_file)
        return
    compiler = BlocklyCompiler()
    try:
        py_src = compiler.compile(procedure_name, json_src, blockly_blocks)
    finally:
        compiler.close()

    if output is not None:
        output.write(py_src)
    else:
        print(py_src)


def main():

    parser = argparse.ArgumentParser(description="Compile a Blockly JSON file to Python")
    parser.add_argument(
        "--arg-file", type=argparse.FileType("w"), default=None, help="Output compiler argument to file"
    )
    parser.add_argument("--output", type=argparse.FileType("w"), default=None, help="Output filename")
    parser.add_argument("file", type=argparse.FileType("r"), help="Blockly JSON file to compile")

    args = parser.parse_args()

    compile_blockly_file(args.file, args.output, args.arg_file)


if __name__ == "__main__":
    main()
