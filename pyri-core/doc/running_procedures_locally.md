# Running Procedures Locally (pyri-run)

`pyri-run` runs PyRI procedures, Blockly procedures and user module procedures from a folder on your computer, as an
ordinary Python process. Use it to keep your code in git, edit it in any editor, and debug it with pdb, debugpy or VS
Code's Python debugger, without going through the WebUI or the variable storage.

The procedures see what they see in the sandbox: the sandbox functions of the installed plugins, the user modules,
the other procedures, `proc_result_set` and the other procedure functions, and device actions. Devices and global
variables come from a running PyRI, through its device manager.

`pyri-run` is installed with the `pyri-sandbox` package.

## The folder

The folder has the layout that `pyri-cli procedure export` writes (see the
[pyri-cli README](https://github.com/pyri-project/pyri-core/tree/master/pyri-cli)):

```
my_cell/
  procedures/pick.py               a PyRI (Python) procedure
  procedures/place.blockly.json    a Blockly procedure
  user_modules/cell_utils.py       a user module
```

So the usual workflow is:

```
pyri-cli procedure export my_cell        # once: get the stored procedures and modules
pyri-run -p my_cell --allow-motion pick 3   # edit, run, debug ...
pyri-cli procedure import my_cell --overwrite   # store the changes back
```

## Running

```
pyri-run [-p ROOT]... [options] TARGET [ARG...]
```

`TARGET` is one of:

* a procedure name: `pick`
* a user module procedure: `cell_utils.go_home`
* a procedure file: `my_cell/procedures/pick.py` or `my_cell/procedures/place.blockly.json`
* a user module file and procedure: `my_cell/user_modules/cell_utils.py:go_home`

The arguments after the target are passed to the procedure as strings, as the sandbox's `execute_procedure` passes
them. A user module procedure converts them to its parameter types (`str`, `int`, `float`, `bool`).

The output of `print()` goes to the terminal. When the procedure ends, `pyri-run` prints its result code
(`SUCCESS`, unless it called `proc_result_set`).

Options come before the target:

* `-p ROOT`, `--path ROOT`: a folder with `procedures/` and `user_modules/`. Repeat it for several folders: the first
  one that has a name wins, and a name that is in more than one folder is a warning.
* `--allow-motion`: needed to run a procedure with the devices of a running PyRI, since it can move hardware. Without
  it (and without `--no-devices`), `pyri-run` refuses to start and exits with code 2. `--list` doesn't need it.
* `--device-manager-url URL`: the device manager of the running PyRI. Without it, the `PYRI_DEVICE_MANAGER_URL`
  environment variable, else `rr+tcp://localhost:59902?service=device_manager`.
* `--device-manager-identifier ID`: find the device manager by discovery instead, by its identifier (such as
  `pyri_device_manager`); the `PYRI_DEVICE_MANAGER_IDENTIFIER` environment variable does the same.
* `--no-devices`: run without a PyRI. Sandbox functions that use a device or a global variable then fail; the others
  (math, geometry, procedure results) work. Good for testing logic.
* `--with-stored`: also use the procedures and user modules stored in the variable storage, for names the folders
  don't have. Use it to test one changed module against the rest of the cell.
* `--restricted`: run procedures with the sandbox's RestrictedPython rules (see below).
* `--strict`: fail, instead of warning, when a procedure would not run in the sandbox.
* `--fail-on-result`: exit with code 5 if the result code is not `SUCCESS`.
* `--connect-timeout SECONDS`: how long to wait for the device manager, by default 10.
* `--list`: list the procedures found on the path, and exit.

Without `-p`, the folders come from the `PYRI_PATH` environment variable (separated by `:` on Linux and macOS, `;` on
Windows), else the current directory is used. A file target adds its folder first.

`pyri-cli run-local ...` is the same as `pyri-run ...`, and so is `python -m pyri.sandbox.local_run ...`. It is not
`pyri-cli procedure run`, which runs a stored procedure in the running sandbox service.

Exit codes, the same as `pyri-cli`'s: 0 when the procedure completed, 1 when it failed (the traceback is printed), 2
for a usage error or a missing `--allow-motion`, 3 when the device manager (or the variable storage, for
`--with-stored`) can't be reached, 5 with `--fail-on-result` when the result isn't `SUCCESS`, 130 when interrupted.

**Ctrl+C** stops the procedure and the device actions it started (robot motions), as the Stop button does in the
WebUI. The procedure runs in the `pyri-run` process, not in the sandbox, so `pyri-cli stop` and the WebUI's Stop
button don't stop it: only its Ctrl+C does.

## Restricted or plain Python

In the sandbox, procedures are compiled with RestrictedPython, which rejects some Python (names starting with `_`,
classes, imports, code outside the procedure's function) and checks some operations as they run. A debugger can't
step through that code as you wrote it.

By default `pyri-run` runs procedures as **plain Python**, so a debugger steps through them like any script. It still
checks each procedure with the sandbox's compiler and prints a warning for code the sandbox would refuse, such as:

```
Warning: Procedure "pick" will not run in the sandbox:
Line 3: "_tmp" is an invalid variable name because it starts with "_"
Line 3: "_tmp" is an invalid variable name because it starts or ends with "_"
```

With `--strict` that warning is an error. The checks the sandbox makes while a procedure runs (for example on
writing to attributes) are not made in plain Python.

With **`--restricted`** procedures run exactly as in the sandbox. Breakpoints still work, but stepping also goes
through the sandbox's guard functions. Use it to check that a procedure will behave the same once stored.

User modules are plain Python in both modes, as they are in the sandbox.

## Debugging

`pyri-run` is an ordinary Python program, so any Python debugger works:

```
python -m pdb -m pyri.sandbox.local_run -p my_cell pick 3
python -m debugpy --listen 5678 --wait-for-client -m pyri.sandbox.local_run -p my_cell pick 3
```

Procedures and user modules are compiled with their real file paths, so breakpoints set in the editor stop there.

A Blockly procedure is compiled to Python in `.pyri_cache/<name>.py` inside its folder (with a `.gitignore`, so git
ignores it). Open that file to set breakpoints in a Blockly procedure; edit the `.blockly.json`, not the generated
file.

In VS Code (with the Python extension), add to `.vscode/launch.json`:

```json
{
  "version": "0.2.0",
  "configurations": [
    {
      "name": "pyri-run pick",
      "type": "debugpy",
      "request": "launch",
      "module": "pyri.sandbox.local_run",
      "args": ["-p", "${workspaceFolder}", "--allow-motion", "pick", "3"],
      "justMyCode": true
    }
  ]
}
```

This is separate from the debugging that the PyRI VS Code extension gives for procedures running in the sandbox (see
[procedure_debugging.md](procedure_debugging.md)).

## From Python: scripts and tests

`PyriLocalRun` is a session that runs procedures from Python, such as a test script or pytest:

```python
from pyri.sandbox.local_run import PyriLocalRun


def test_pick():
    with PyriLocalRun(["my_cell"], device_manager_url=None) as r:
        assert r.call("pick", "3") == "PICKED"
        r.call("cell_utils.go_home", 50)
        assert r.last_result == "SUCCESS"
        assert r.context_vars["parts_picked"] == 1
```

Its arguments are the options above: `path`, `device_manager_url`, `device_manager_identifier`, `no_devices`,
`with_stored`, `restricted`, `strict`, `timeout`, and `print_func` and `warning_func` to collect the output. Each `call` is a run of its
own (its device actions end with it), and returns the result code; the context variables are shared by the session's
calls. `printed` has the output of the procedures' `print()`, one entry per call of `print()`. Call it from the thread
that entered the `with` block. Only one session can be open at a time in a process.

### pytest

pyri-sandbox installs a pytest plugin with a `pyri_run` fixture: a `PyriLocalRun` session for the test, closed after
it.

```python
def test_pick(pyri_run):
    assert pyri_run.call("pick", "3") == "PICKED"
    assert pyri_run.printed == ["picked 3"]
```

Set the folders and the other options in the pytest configuration, for example in `pyproject.toml`:

```toml
[tool.pytest.ini_options]
pyri_path = ["my_cell"]          # relative to this file
pyri_no_devices = true           # or pyri_device_manager_url = "rr+tcp://..."
```

The settings are `pyri_path`, `pyri_device_manager_url`, `pyri_no_devices`, `pyri_with_stored`, `pyri_restricted`
and `pyri_strict`. The command line options `--pyri-path` (repeatable), `--pyri-device-manager-url`,
`--pyri-no-devices`, `--pyri-with-stored`, `--pyri-restricted` and `--pyri-strict` override them, so the same tests
can run without devices on a laptop and against a cell with `--pyri-device-manager-url`.

One test can change the settings with a marker, which takes the arguments of `PyriLocalRun` (`path`,
`device_manager_url`, `device_manager_identifier`, `no_devices`, `with_stored`, `restricted`, `strict`, `timeout`):

```python
import pytest


@pytest.mark.pyri_run(restricted=True)
def test_pick_restricted(pyri_run):
    assert pyri_run.call("pick", "3") == "PICKED"
```

`pyri_run_factory` opens a session with other settings, for example to run a test both ways. Opening a session
closes the one the test had open:

```python
@pytest.mark.parametrize("restricted", [False, True])
def test_pick(pyri_run_factory, restricted):
    r = pyri_run_factory(restricted=restricted)
    assert r.call("pick", "3") == "PICKED"
```

pyri-run's warnings, such as a procedure the sandbox would refuse, are `PyriRunWarning` warnings in pytest's
warnings summary. `-W error::pyri.sandbox.local_run.PyriRunWarning` (or `--pyri-strict`) makes them fail the test.

### Running a user module as a script

A user module can run one of its procedures when it is run as a script:

```python
@procedure
def go_home(speed: float = 50): ...


if __name__ == "__main__":
    from pyri.sandbox.local_run import run_main

    run_main(go_home)
```

```
python my_cell/user_modules/cell_utils.py --no-devices 25
```

`run_main` loads the module again as the user module `cell_utils` (the copy running as `__main__` isn't used, so other
modules that import it get the same module), runs the procedure with the arguments of the command line, and exits.
It takes the same options as `pyri-run`. The `if __name__ == "__main__":` block does nothing in the sandbox. PyRI
procedure files can't have one (the sandbox only allows the procedure's functions), so run them by name or file with
`pyri-run`.

## Differences from the sandbox

* Without `--restricted`, the sandbox's checks are a warning, and the checks it makes while a procedure runs are not
  made.
* The output goes to the terminal, not to the WebUI, and the WebUI doesn't highlight the running line or block.
* The sandbox runs one procedure at a time, but that doesn't cover `pyri-run`: a procedure running in the sandbox and
  one running in `pyri-run` can command the same robot. `pyri-run` warns when the sandbox is running a procedure as
  it starts.
* A user module in the folder replaces an installed package's module with the same name (with a warning), so a
  packaged module can be copied to a folder and debugged.
