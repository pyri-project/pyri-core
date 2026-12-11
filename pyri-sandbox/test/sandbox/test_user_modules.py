import sys

import pytest
from RestrictedPython import compile_restricted

from pyri.sandbox import guards
from pyri.sandbox.restricting_transformer import PyriRestrictingNodeTransformer
from pyri.sandbox.user_modules import UserModuleRegistry, StoredProcedureProxy
from pyri.sandbox_context import PyriSandboxContext, PyriSandboxContextScope, call_procedure, MAX_PROCEDURE_CALL_DEPTH
from pyri.sandbox_functions.sandbox_functions import proc_result_set, proc_result_get, proc_last_result_get
from pyri import user_module as um


BASE = """
X = 41
"""

CELL_UTILS = """
from pyri.user_module import sandbox_function, procedure, blockly_category
from pyri.sandbox_context import PyriSandboxContext
from pyri.sandbox_functions.sandbox_functions import proc_result_set
from pyri_user_modules import base

blockly_category("Cell", 120)

@sandbox_function(
    category="Cell",
    fields=("SLOT",),
    blockly={"type": "cell_slot", "message0": "slot %1",
             "args0": [{"type": "field_number", "name": "SLOT", "value": 0}], "output": None, "colour": 120},
)
def cell_slot(slot: int):
    return base.X + slot

@procedure
def pick(slot: int, fast: bool):
    PyriSandboxContext.context_vars["active_robot"] = "robot" + str(slot)
    PyriSandboxContext.print_func(f"pick {slot} {fast} {PyriSandboxContext.call_stack}")
    if slot < 0:
        proc_result_set("NO_PART")

@procedure
def fails():
    raise ValueError("boom")
"""


def _scope(printed, name="main"):
    return PyriSandboxContextScope(None, None, printed.append, None, procedure_name=name)


def test_finder_loads_fresh_and_cleans_up():
    with UserModuleRegistry({"base": BASE, "cell_utils": CELL_UTILS}) as reg:
        reg.load_all()
        assert reg.diagnostics == []
        assert reg.sandbox_functions["cell_slot"](1) == 42
        assert set(reg.procedures["cell_utils"]) == {"pick", "fails"}
        assert reg.procedures["base"] == {}
        assert "cell_slot" in reg.blockly_blocks()
        assert "Cell" in reg.blockly_category_objects()
        assert "pyri_user_modules.base" in sys.modules
    assert not any(k.startswith("pyri_user_modules") for k in sys.modules)

    # Edits apply on the next run: nothing is cached
    with UserModuleRegistry({"base": "X = 1\n", "cell_utils": CELL_UTILS}) as reg:
        reg.load_all()
        assert reg.sandbox_functions["cell_slot"](1) == 2


def test_load_errors_are_diagnostics():
    with UserModuleRegistry({"bad": "def f(:\n", "good": BASE, "Bad_Name": BASE}) as reg:
        reg.load_all(reserved_names=["good"])
        text = "\n".join(str(d) for d in reg.diagnostics)
        assert 'User module "bad" failed to load' in text
        assert 'User module "good": the name is already used' in text
        assert 'User module "Bad_Name": invalid name' in text
        assert "good" not in reg.procedures


def test_sandbox_function_conflict():
    m = "from pyri.user_module import sandbox_function\n@sandbox_function\ndef time_wait(s):\n    pass\n"
    with UserModuleRegistry({"m": m}) as reg:
        reg.load_all(reserved_names=["time_wait"])
        assert "time_wait" not in reg.sandbox_functions
        d = reg.diagnostics[0]
        assert "conflicts" in d.message
        # On the conflicting function's def (line 2 is its decorator)
        assert (d.source_type, d.source_name, d.line) == ("user_module", "m", 2)


def test_diagnostic_positions():
    """Load errors are records with the module, line and column, and the other user modules in the traceback"""
    helper = "X = 1\n\ndef f():\n    return undefined_name\n"
    user = "from pyri_user_modules import helper\n\nY = helper.f()\n"
    stored = {"syntax": "X = 1\ndef f(:\n", "helper": helper, "user": user, "ok": "Z = 1\n"}
    with UserModuleRegistry(stored) as reg:
        reg.load_all()
        by_name = {d.source_name: d for d in reg.diagnostics}
        assert set(by_name) == {"syntax", "user"}

        d = by_name["syntax"]
        assert (d.source_type, d.line, d.column) == ("user_module", 2, 7)
        assert d.message.startswith('User module "syntax" failed to load: SyntaxError')
        assert "Traceback" in d.text and d.text.startswith('User module "syntax" failed to load:\n')

        d = by_name["user"]
        assert (d.line, d.column) == (3, 5)
        assert d.message == "User module \"user\" failed to load: NameError: name 'undefined_name' is not defined"
        assert d.related == [{"source_type": "user_module", "source_name": "helper", "line": 4}]
        assert d.to_json()["related"] == d.related and str(d) == d.text


def test_procedure_frames_and_context():
    printed = []
    with UserModuleRegistry({"base": BASE, "cell_utils": CELL_UTILS}) as reg:
        reg.load_all()
        pick = reg.procedures["cell_utils"]["pick"].func
        with _scope(printed):
            proc_result_set("CALLER")
            assert proc_last_result_get() is None
            pick(-1, True)
            # The called procedure's result is readable, the caller's result is unchanged
            assert proc_last_result_get() == "NO_PART"
            assert proc_result_get() == "CALLER"
            # context_vars is shared
            assert PyriSandboxContext.context_vars["active_robot"] == "robot-1"
            pick(2, False)
            assert proc_last_result_get() == "SUCCESS"
            assert PyriSandboxContext.call_stack == ["main"]
    assert printed == ["pick -1 True ['main', 'cell_utils.pick']", "pick 2 False ['main', 'cell_utils.pick']"]


def test_procedure_error_path():
    with UserModuleRegistry({"base": BASE, "cell_utils": CELL_UTILS}) as reg:
        reg.load_all()
        fails = reg.procedures["cell_utils"]["fails"].func
        with _scope([]):
            with pytest.raises(ValueError):
                fails()
            assert PyriSandboxContext.error_call_path == ["main", "cell_utils.fails"]
            assert PyriSandboxContext.call_stack == ["main"]


def test_convert_procedure_args():
    with UserModuleRegistry({"base": BASE, "cell_utils": CELL_UTILS}) as reg:
        reg.load_all()
        info = reg.get_procedure("cell_utils.pick")
        assert um.convert_procedure_args(info, ["3", "true"]) == [3, True]
        with pytest.raises(TypeError):
            um.convert_procedure_args(info, ["3"])
        with pytest.raises(KeyError, match="no procedure"):
            reg.get_procedure("cell_utils.nope")


def test_procedure_default_values():
    calls = []

    @um.procedure
    def go_home(speed: float = 50, wait: bool = True, label: str = "home"):
        calls.append((speed, wait, label))

    info = go_home.__dict__[um._PROCEDURE_ATTR]
    assert info.defaults == {"speed": 50, "wait": True, "label": "home"} and info.required_count == 0
    # Run without arguments, as from the procedure list or a program step
    assert um.convert_procedure_args(info, []) == []
    assert um.convert_procedure_args(info, ["20"]) == [20.0]
    with pytest.raises(TypeError, match="takes 0 to 3 arguments, got 4"):
        um.convert_procedure_args(info, ["1", "true", "x", "y"])

    from pyri.sandbox.user_modules import module_procedure_info, procedures_toolbox_category, procedure_call_block

    pinfo = module_procedure_info("cell", info)
    assert pinfo["parameters"][0] == {"name": "speed", "type": "float", "default": 50}
    b = procedure_call_block(pinfo)
    cat = procedures_toolbox_category({b.name: b}, [pinfo])
    entry = cat["contents"][0]["contents"][0]
    assert entry["inputs"] == {
        "SPEED": {"shadow": {"type": "math_number", "fields": {"NUM": 50}}},
        "WAIT": {"shadow": {"type": "logic_boolean", "fields": {"BOOL": "TRUE"}}},
        "LABEL": {"shadow": {"type": "text", "fields": {"TEXT": "home"}}},
    }

    with pytest.raises(TypeError, match="default of parameter x must be of type int"):

        @um.procedure
        def bad(x: int = 1.5):
            pass


def test_procedure_annotations_required():
    with pytest.raises(TypeError, match="annotated"):

        @um.procedure
        def p(x):
            pass


def test_recursion_limit():
    def rec():
        call_procedure("rec", rec)

    with _scope([]):
        with pytest.raises(RecursionError, match="nested more than"):
            call_procedure("rec", rec)
        assert len(PyriSandboxContext.error_call_path) == MAX_PROCEDURE_CALL_DEPTH


def _restricted(src, extra_globals):
    code = compile_restricted(src, "<procedure main>", "exec", policy=PyriRestrictingNodeTransformer)
    g = {"__builtins__": guards.get_pyri_builtins_with_name_guard(list(extra_globals))}
    g.update(extra_globals)
    exec(code, g)
    return g


def test_restricted_code_calls_modules_and_procedures():
    printed = []
    with UserModuleRegistry({"base": BASE, "cell_utils": CELL_UTILS}) as reg:
        reg.load_all()
        sources = {
            "helper": "def helper(n):\n    proc_result_set('HELPER_' + str(n))\n",
        }
        extra = {"proc_result_set": proc_result_set, "proc_last_result_get": proc_last_result_get}
        extra.update(reg.sandbox_functions)
        extra.update(reg.module_proxies())

        def load(name):
            return _restricted(sources[name], extra)[name]

        extra["helper"] = StoredProcedureProxy(load, "helper")
        main_src = "\n".join(
            [
                "def inner():",
                "    return cell_slot(1)",
                "def main():",
                "    cell_utils.pick(-1, True)",
                "    a = proc_last_result_get()",
                "    helper(inner())",
                "    return a + ',' + proc_last_result_get()",
            ]
        )
        main = _restricted(main_src, extra)["main"]
        with _scope(printed):
            assert main() == "NO_PART,HELPER_42"

        # Only procedures are reachable through a module proxy
        bad = _restricted("def bad():\n    return cell_utils.base\n", extra)["bad"]
        with _scope([]):
            with pytest.raises(AttributeError, match='no procedure "base"'):
                bad()


def test_stored_procedure_info():
    from pyri.sandbox.user_modules import stored_procedure_info

    info = stored_procedure_info("p", "pyri", 'def h():\n    pass\ndef p(a, b):\n    """Doc line"""\n    pass\n')
    assert info["parameters"] == [{"name": "a", "type": "any"}, {"name": "b", "type": "any"}]
    assert info["doc"] == "Doc line"
    blockly = {
        "blocks": {
            "blocks": [
                {"type": "procedures_defnoreturn", "fields": {"NAME": "q"}, "extraState": {"params": [{"name": "x"}]}}
            ]
        }
    }
    import json

    assert stored_procedure_info("q", "blockly", json.dumps(blockly))["parameters"] == [{"name": "x", "type": "any"}]
    assert "error" in stored_procedure_info("p", "pyri", "def p(:\n")


def test_procedure_call_blocks_compile():
    """A Blockly procedure calls a stored procedure and a module procedure through the generated call blocks"""
    import json
    from pyri.plugins.blockly import get_all_blockly_blocks, get_all_blockly_categories, build_blockly_toolbox
    from pyri.sandbox.blockly_compiler import BlocklyCompiler
    from pyri.sandbox.user_modules import (
        stored_procedure_info,
        module_procedure_info,
        procedure_call_block,
        procedures_toolbox_category,
    )

    with UserModuleRegistry({"base": BASE, "cell_utils": CELL_UTILS}) as reg:
        reg.load_all()
        infos = [
            stored_procedure_info("other", "pyri", "def other(a, b):\n    pass\n"),
            module_procedure_info("cell_utils", reg.procedures["cell_utils"]["pick"]),
        ]
    call_blocks = {}
    for i in infos:
        b = procedure_call_block(i)
        call_blocks[b.name] = b
    assert set(call_blocks) == {"procedure_call_other", "procedure_call_cell_utils__pick"}

    toolbox = build_blockly_toolbox(
        get_all_blockly_blocks(), get_all_blockly_categories(), [procedures_toolbox_category(call_blocks)]
    )
    proc_cat = toolbox["contents"][-1]
    assert proc_cat["name"] == "Procedures"
    assert proc_cat["contents"][0] == {"kind": "block", "type": "procedure_call_other"}
    assert proc_cat["contents"][1]["name"] == "cell_utils"

    blocks = dict(get_all_blockly_blocks())
    blocks.update(call_blocks)

    def num(n, i):
        return {"block": {"type": "math_number", "id": i, "fields": {"NUM": n}}}

    src = json.dumps(
        {
            "blocks": {
                "languageVersion": 0,
                "blocks": [
                    {
                        "type": "procedures_defnoreturn",
                        "id": "proc",
                        "fields": {"NAME": "main"},
                        "inputs": {
                            "STACK": {
                                "block": {
                                    "type": "procedure_call_other",
                                    "id": "c1",
                                    "inputs": {"A": num(1, "n1"), "B": num(2, "n2")},
                                    "next": {
                                        "block": {
                                            "type": "procedure_call_cell_utils__pick",
                                            "id": "c2",
                                            "inputs": {
                                                "SLOT": num(3, "n3"),
                                                "FAST": {
                                                    "block": {
                                                        "type": "logic_boolean",
                                                        "id": "b",
                                                        "fields": {"BOOL": "TRUE"},
                                                    }
                                                },
                                            },
                                        }
                                    },
                                }
                            }
                        },
                    }
                ],
            }
        }
    )
    compiler = BlocklyCompiler()
    try:
        py = compiler.compile("main", src, blocks)
    finally:
        compiler.close()
    assert "other(1, 2)" in py
    assert "cell_utils.pick(3, True)" in py


def test_wheel_user_modules(tmp_path, monkeypatch):
    """A package's user module (entry point group pyri.user_modules) loads like a stored one, under its entry point's
    name, is importable as pyri_user_modules.<name>, and wins over a stored module with the same name"""
    pkg = tmp_path / "um_test_pkg"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("")
    (pkg / "cell.py").write_text(
        "from pyri.user_module import procedure, sandbox_function\n"
        "from pyri.sandbox_context import PyriSandboxContext\n"
        "@sandbox_function\ndef wheel_fn():\n    return 'wheel'\n"
        "@procedure\ndef proc():\n    PyriSandboxContext.print_func(str(PyriSandboxContext.call_stack))\n"
    )
    monkeypatch.syspath_prepend(str(tmp_path))
    stored = {
        "wheel_cell": "X = 1\n",
        "user": "from pyri_user_modules import wheel_cell\n"
        "from pyri.user_module import procedure\n"
        "@procedure\ndef go():\n    wheel_cell.proc()\n",
    }
    printed = []
    with UserModuleRegistry(stored, wheel_modules={"wheel_cell": "um_test_pkg.cell"}) as reg:
        reg.load_all()
        assert any("an installed package has a user module" in d.message for d in reg.diagnostics)
        assert reg.sandbox_functions["wheel_fn"]() == "wheel"
        assert reg.get_procedure("wheel_cell.proc").name == "proc"
        with _scope(printed):
            reg.procedures["user"]["go"].func()
    assert printed == ["['main', 'user.go', 'wheel_cell.proc']"]
    assert "pyri_user_modules.wheel_cell" not in sys.modules
    assert "um_test_pkg.cell" in sys.modules


def test_print_multiple_values():
    """print() in procedures and in user modules takes several values, sep and end, like Python's print"""
    from pyri.sandbox.pyri_sandbox import PrintCollector

    collector = PrintCollector()
    src = "\n".join(
        [
            "def main():",
            "    print('a', 1, 2.5)",
            "    print('a', 'b', sep='-')",
            "    print('x', end='')",
            "    print()",
            "    print([1, 2], None, True)",
        ]
    )
    code = compile_restricted(src, "<procedure main>", "exec", policy=PyriRestrictingNodeTransformer)
    g = {"__builtins__": guards.get_pyri_builtins_with_name_guard(), "_print_": collector}
    exec(code, g)
    g["main"]()
    assert collector.printed == ["a 1 2.5", "a-b", "x", "", "[1, 2] None True"]

    bad = compile_restricted(
        "def bad():\n    print('a', file=5)\n", "<p>", "exec", policy=PyriRestrictingNodeTransformer
    )
    g = {"__builtins__": guards.get_pyri_builtins_with_name_guard(), "_print_": PrintCollector()}
    exec(bad, g)
    with pytest.raises(TypeError, match="file"):
        g["bad"]()

    printed = []
    module = "def show():\n    print('m', 1, sep=':')\n"
    with UserModuleRegistry({"m": module}, wheel_modules={}) as reg:
        reg.load_all()
        with _scope(printed):
            reg.modules["m"].show()
    assert printed == ["m:1"]
