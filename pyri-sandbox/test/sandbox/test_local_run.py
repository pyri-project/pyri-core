"""pyri-run (pyri.sandbox.local_run): procedures and user modules from folders, without devices"""

import json
import os
import subprocess
import sys
import textwrap

import pytest

from pyri.sandbox.local_run import (
    EXIT_ERROR,
    EXIT_INTERRUPTED,
    EXIT_RESULT,
    EXIT_UNREACHABLE,
    EXIT_USAGE,
    PyriLocalRun,
    PyriRunError,
    _target,
)
from pyri.sandbox.procedure_namespace import SandboxRestrictionError

CELL = """
from pyri.user_module import procedure, sandbox_function
from pyri.sandbox_functions.sandbox_functions import proc_result_set


@sandbox_function
def cell_double(x):
    return x * 2


def helper():
    return "not a procedure"


@procedure
def go_home(speed: float = 50):
    print(f"home at {speed}")
    proc_result_set("HOME")


@procedure
def interrupted():
    raise KeyboardInterrupt()


if __name__ == "__main__":
    from pyri.sandbox.local_run import run_main

    run_main(go_home)
"""

PICK = """
def pick(slot):
    print("pick " + slot)
    cell.go_home(10)
    print(proc_last_result_get())
    place()
    print(cell_double(2))
    proc_result_set("PICKED")
"""

PLACE = """
def place():
    print("place")
"""

# Not allowed in the sandbox: names starting with _
SNEAKY = """
def sneaky():
    _hidden = 1
    print(_hidden)
"""

HELPER = """
def calls_helper():
    cell.helper()
"""


def _blockly_main():
    return {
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
                                "type": "procedure_call_place",
                                "id": "c1",
                                "next": {
                                    "block": {
                                        "type": "procedure_call_cell__go_home",
                                        "id": "c2",
                                        "inputs": {
                                            "SPEED": {"block": {"type": "math_number", "id": "n", "fields": {"NUM": 7}}}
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


def _write(root, files):
    for name, text in files.items():
        p = root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(textwrap.dedent(text) if isinstance(text, str) else json.dumps(text), encoding="utf-8")


@pytest.fixture
def cell_root(tmp_path):
    root = tmp_path / "cell"
    _write(
        root,
        {
            "user_modules/cell.py": CELL,
            "procedures/pick.py": PICK,
            "procedures/place.py": PLACE,
            "procedures/sneaky.py": SNEAKY,
            "procedures/calls_helper.py": HELPER,
            "procedures/main.blockly.json": _blockly_main(),
        },
    )
    return root


def _session(root, printed, warnings, **kwargs):
    return PyriLocalRun([root], no_devices=True, print_func=printed.append, warning_func=warnings.append, **kwargs)


@pytest.mark.parametrize("restricted", [False, True])
def test_procedure_calls_modules_and_procedures(cell_root, restricted):
    printed, warnings = [], []
    with _session(cell_root, printed, warnings, restricted=restricted) as r:
        assert r.call("pick", "3") == "PICKED"
        assert r.last_result == "PICKED"
        assert r.call("cell.go_home", "12.5") == "HOME"
        assert r.call("place") == "SUCCESS"
    assert printed == ["pick 3", "home at 10", "HOME", "place", "4", "home at 12.5", "place"]
    assert not any("pick" in w for w in warnings)


def test_real_filenames(cell_root):
    printed, warnings = [], []
    with _session(cell_root, printed, warnings) as r:
        fn = r.namespace.load_stored("pick")
        assert fn.__code__.co_filename == str(cell_root.resolve() / "procedures" / "pick.py")
        module = r.registry.modules["cell"]
        assert module.__file__ == str(cell_root.resolve() / "user_modules" / "cell.py")
        assert module.go_home.__wrapped__.__code__.co_filename == module.__file__


def test_blockly_procedure_writes_python(cell_root):
    printed, warnings = [], []
    with _session(cell_root, printed, warnings) as r:
        assert r.call("main") == "SUCCESS"
        fn = r.namespace.load_stored("main")
    generated = cell_root.resolve() / ".pyri_cache" / "main.py"
    assert fn.__code__.co_filename == str(generated)
    assert "place()" in generated.read_text()
    assert (cell_root / ".pyri_cache" / ".gitignore").read_text().strip().endswith("*")
    assert printed == ["place", "home at 7"]
    # The function's first line is the def in the generated file
    lines = generated.read_text().splitlines()
    assert lines[fn.__code__.co_firstlineno - 1].startswith("def main")


def test_sandbox_restrictions(cell_root):
    printed, warnings = [], []
    with _session(cell_root, printed, warnings) as r:
        r.call("sneaky")
    assert printed == ["1"]
    assert any('Procedure "sneaky" will not run in the sandbox' in w for w in warnings)

    with _session(cell_root, [], [], strict=True) as r:
        with pytest.raises(SandboxRestrictionError):
            r.call("sneaky")

    with _session(cell_root, [], [], restricted=True) as r:
        with pytest.raises(SyntaxError):
            r.call("sneaky")


@pytest.mark.parametrize("restricted", [False, True])
def test_module_proxy_only_shows_procedures(cell_root, restricted):
    with _session(cell_root, [], [], restricted=restricted) as r:
        with pytest.raises(AttributeError, match='has no procedure "helper"'):
            r.call("calls_helper")


def test_context_vars_shared(cell_root):
    with _session(cell_root, [], []) as r:
        r.context_vars["x"] = 1
        r.call("place")
        assert r.context_vars == {"x": 1}


def test_shadowed_names(tmp_path, cell_root):
    other = tmp_path / "other"
    _write(other, {"procedures/place.py": 'def place():\n    print("other place")\n', "user_modules/cell.py": ""})
    printed, warnings = [], []
    with PyriLocalRun(
        [other, cell_root], no_devices=True, print_func=printed.append, warning_func=warnings.append
    ) as r:
        r.call("place")
        assert "cell.go_home" not in r.procedure_names()
    assert printed == ["other place"]
    assert any('Procedure "place"' in w and "hidden" in w for w in warnings)
    assert any('User module "cell"' in w and "hidden" in w for w in warnings)


def test_unknown_procedure(cell_root):
    with _session(cell_root, [], []) as r:
        with pytest.raises(PyriRunError, match="nope"):
            r.call("nope")
        with pytest.raises(PyriRunError, match="cell"):
            r.call("cell.nope")
        assert set(r.procedure_names()) >= {"pick", "place", "main", "cell.go_home"}


def test_target(cell_root):
    assert _target("pick") == ("pick", None)
    assert _target("cell.go_home") == ("cell.go_home", None)
    root = cell_root.resolve()
    assert _target(str(cell_root / "procedures" / "pick.py")) == ("pick", root)
    assert _target(str(cell_root / "procedures" / "main.blockly.json")) == ("main", root)
    assert _target(str(cell_root / "user_modules" / "cell.py") + ":go_home") == ("cell.go_home", root)
    with pytest.raises(PyriRunError, match="name the procedure"):
        _target(str(cell_root / "user_modules" / "cell.py"))
    with pytest.raises(PyriRunError, match="no such file"):
        _target(str(cell_root / "procedures" / "missing.py"))


def _cli(*args, cwd=None, devices=False, env=None):
    return subprocess.run(
        [sys.executable, "-m", "pyri.sandbox.local_run", *([] if devices else ["--no-devices"]), *args],
        capture_output=True,
        text=True,
        cwd=cwd,
        timeout=120,
        env=env,
    )


def test_cli(cell_root):
    res = _cli("-p", str(cell_root), "pick", "5")
    assert res.returncode == 0, res.stderr
    assert res.stdout.splitlines() == ["pick 5", "home at 10", "HOME", "place", "4"]
    assert 'Procedure "pick" complete: PICKED' in res.stderr

    res = _cli("--fail-on-result", str(cell_root / "procedures" / "pick.py"), "5")
    assert res.returncode == EXIT_RESULT, res.stderr

    res = _cli(str(cell_root / "user_modules" / "cell.py") + ":go_home", "3")
    assert res.returncode == 0, res.stderr
    assert res.stdout.strip() == "home at 3.0"

    res = _cli("cell.interrupted", cwd=cell_root)
    assert res.returncode == EXIT_INTERRUPTED, res.stderr

    res = _cli("calls_helper", cwd=cell_root)
    assert res.returncode == EXIT_ERROR
    assert 'Procedure "calls_helper" failed' in res.stderr
    assert "procedures/calls_helper.py" in res.stderr.replace("\\", "/")

    res = _cli("--list", cwd=cell_root)
    assert res.returncode == 0, res.stderr
    assert "cell.go_home" in res.stdout.split()


def test_cli_devices(cell_root):
    # With devices, a run needs --allow-motion; --list doesn't
    res = _cli("pick", "5", cwd=cell_root, devices=True)
    assert res.returncode == EXIT_USAGE
    assert "--allow-motion" in res.stderr

    # Nothing listens there: exit 3. The URL comes from the environment variable.
    url = "rr+tcp://localhost:1?service=device_manager"
    env = {**os.environ, "PYRI_DEVICE_MANAGER_URL": url}
    res = _cli("--allow-motion", "--connect-timeout", "1", "pick", "5", cwd=cell_root, devices=True, env=env)
    assert res.returncode == EXIT_UNREACHABLE, res.stderr
    assert url in res.stderr
    res = _cli("--list", "--connect-timeout", "1", cwd=cell_root, devices=True, env=env)
    assert res.returncode == EXIT_UNREACHABLE, res.stderr


def test_run_main(cell_root):
    res = subprocess.run(
        [sys.executable, str(cell_root / "user_modules" / "cell.py"), "--no-devices", "4"],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert res.returncode == 0, res.stderr
    assert res.stdout.strip() == "home at 4.0"
    assert 'Procedure "cell.go_home" complete: HOME' in res.stderr
