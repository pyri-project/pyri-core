# Driving PyRI from Python (pyri.client)

`pyri.client` drives a running PyRI from a Python script: check that it is up, run procedures and the main program,
read and set global variables, change devices and configurations, and run the plugins' tools. It has the operations
of `pyri-cli` (see the [pyri-cli README](../../pyri-cli/README.md)), which is built on it, and returns the same dicts
that `pyri-cli --json` prints. It is installed with `pyri-common`.

Use it for test benches, CI jobs that check a cell, and scripts that run a cell from another program. To run
procedures from files in your own process, for debugging, see [running procedures locally](running_procedures_locally.md)
instead.

## An example

```python
import sys

import pyri.client
from pyri.client import ProcedureFailed, PyriError, Timeout


def main():
    with pyri.client.connect() as client:
        client.wait_ready(timeout=120)

        client.globals.set("part_count", 0)
        try:
            result = client.procedures.run("pick_part", "3", timeout=120, allow_motion=True)
        except Timeout as e:
            print(f"pick_part took too long, and was stopped: {e.result['printed']}")
            return 4
        except ProcedureFailed as e:
            print(f"pick_part failed: {e.result['error']}")
            return 1
        print(result["result_code"], result["printed"])
        print("parts:", client.globals.value("part_count"))
        return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except PyriError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)
```

## Connecting

```python
client = pyri.client.connect(url=None, identifier=None, timeout=10, max_jog_speed=25)
```

* `url`: the device manager's Robot Raconteur URL. `identifier`: find the device manager by discovery instead, by its
  identifier (such as `pyri_device_manager`). With neither, the environment variables `PYRI_DEVICE_MANAGER_URL` and
  `PYRI_DEVICE_MANAGER_IDENTIFIER` are used, then `rr+tcp://localhost:59902?service=device_manager`.
* `timeout`: seconds to wait for a connection.
* `max_jog_speed`: the fastest jog the tools may make, in percent of the robot's limits.

Nothing connects until the first call, so `connect()` works while PyRI starts: call `wait_ready()` to wait for it. Use
the client in a `with` block, or call `close()`, to stop the tool actions it started.

The calls are blocking, and safe to make from several threads.

## Moving hardware: allow_motion

The operations that can move hardware need `allow_motion=True`: `procedures.start()` and `procedures.run()`,
`program.run()` and `program.step()`, and `tools.run()` of a tool whose kind is `run`. Without it they raise
`MotionNotAllowed` and start nothing. pyri.client can't tell whether a procedure moves anything, so procedure and
program runs always need it. Reading, stopping and changing variables don't.

## The client

`client.status()` returns whether PyRI is up: `{device_manager, reachable, services, devices, ready}`, where
`services` maps the core services (`variable_storage`, `devices_states`, `sandbox`, `program_master`) to their status
(`ready`, `error`, `connected`, `disconnected` or `missing`), and `devices` lists the other active devices.
`client.wait_ready(timeout=60)` waits until everything is ready and returns the status, or raises `Timeout`.

`client.stop_all()` stops the tool actions of this client, every procedure the sandbox runs, and the main program. It
returns `{actions_stopped, sandbox_stopped, program_stopped, errors}`.

`client.output(follow=False, tail=None, run=None)` returns the sandbox's output, as a list of entries
`{output_number, type, time, procedure, run_number, text, call_path}`. `type` is `output` (what a procedure printed),
`error`, `status`, `info`, `debug` or `generic`. The sandbox keeps the last 10000 entries. `run` keeps the entries of
one run, `tail` the last ones. With `follow=True` it returns an iterator that yields the kept entries, then new ones
as they come, until it is closed.

The other operations are grouped in attributes.

### client.procedures

| Call | Returns |
| --- | --- |
| `list(filter=None, modules=True)` | `[{name, uid, kind, doc, tags, updated_on, parameters, error}]`: the stored procedures (and the user modules' procedures); `filter` is a MongoDB-style query on the variables |
| `get(name)` | `{name, uid, kind, doc, tags, updated_on, source}` |
| `run(name, *args, timeout=None, allow_motion=False)` | the result (below), when the run ends |
| `start(name, *args, allow_motion=False)` | a `ProcedureRun` |
| `stop()` | stops every procedure the sandbox runs |
| `copy(name, new_name)`, `rename(name, new_name)`, `delete(name)` | `{name, ...}` |

`name` is a stored procedure, or `module.function` for a user module procedure. The arguments are passed as strings,
as the WebUI passes them; a user module procedure converts them to its parameters' types.

A run's result is `{name, status, result_code, printed, error, run_number}`: `status` is `success`, `failed`,
`stopped` or `running`, `result_code` the procedure's result (`SUCCESS` unless it called `proc_result_set`), and
`printed` the lines it printed. `run()` raises `ProcedureFailed` if the procedure raised or was stopped, and `Timeout`
if it didn't end in `timeout` seconds (it is then stopped); both carry the result as `e.result`.

`start()` returns a `ProcedureRun`, for a run you watch yourself: `run_number`, `running`, `wait(timeout)`,
`stop()`, `result()` (the result so far) and `wait_result(timeout)`. In a `with` block, the run is stopped if the block
is left by an exception, Ctrl-C included:

```python
with client.procedures.start("scan_part", allow_motion=True) as run:
    for entry in client.output(follow=True, run=run.run_number):
        print(entry["text"])
        if not run.running:
            break
```

### client.program

The main program, the steps the program master runs.

| Call | Does |
| --- | --- |
| `state()` | the program master's state, with the step names |
| `run(allow_motion=False)`, `step(allow_motion=False)` | run from the step pointer, or run one step |
| `pause()`, `stop()`, `clear_errors()`, `goto(step)` | the WebUI's controls |
| `wait(timeout=None)` | wait until it stops; `ProcedureFailed` if it stopped with an error, `Timeout` (and it is stopped) if it still runs |
| `export_text()` | the program as `main.yaml` text |
| `import_text(text, dry_run=False, while_running=False)` | replace the program from `main.yaml` text; `ProgramError` if the text isn't valid |

The controls return the new state.

### client.globals

| Call | Returns |
| --- | --- |
| `list(filter=None, quiet=False)` | the variables and their bundles |
| `info(name)` | `{name, uid, datatype, doc, tags, per_configuration, configuration, updated_on}` |
| `get(name, configuration=None)` | the info, and the value as `"value"` |
| `value(name, configuration=None)` | the value only |
| `set(name, value, configuration=None, create=None)` | sets a variable of a simple type; `create="double"` (a datatype) creates it if it doesn't exist |
| `delete(*names)` | `[{name, deleted}]` |

Values are JSON-compatible data: numbers in radians and meters, arrays as lists, structures as dicts. `set()` takes
strings, bools, numbers and their arrays; other types are imported from files with `pyri-cli global import`.

### client.devices and client.configurations

| Call | Returns |
| --- | --- |
| `devices.list(quiet=False)` | `[{nickname, device, status, display_flags, tags}]`: the active devices |
| `devices.detected(services=False, query=None)` | the devices found by discovery, that can be added |
| `devices.add(nickname, device=None, url=None, node=None, service_name=None, replace=False)` | adds a device |
| `devices.remove(nickname, force=False)` | removes a device |
| `devices.info(nickname)` | the device's info |
| `configurations.list()` | `[{name, doc, is_current, created_on}]` |
| `configurations.current()` | the current configuration's name |
| `configurations.use(name)` | makes a configuration current (this switches the active devices) |

Adding and removing devices and changing the configuration are refused (`Conflict`) while the main program runs.

### client.tools

The tools of the installed plugins and of the user modules, the ones the MCP server offers: reading a robot's state,
moving and jogging, capturing images.

| Call | Returns |
| --- | --- |
| `list(query=None, plugin=None)` | `[{name, kind, runs_in, summary}]`; `kind` is `read`, `write`, `run` or `stop` |
| `show(name)` | `{name, kind, runs_in, description, input_schema}` |
| `run(name, arguments=None, timeout=None, allow_motion=False, **kwargs)` | `{tool, status, result}` |
| `stop_actions()` | stops this client's background actions (jogs) |

```python
state = client.tools.run("robotics.get_robot_state", robot="robot")["result"]
print(state["joint_position_deg"])
```

An image in a result is a `pyri.plugins.tools.ToolImage` (`data`, `mime_type`).

### client.database_git

Database snapshots in git, kept by the variable storage service on the PyRI computer with its own remote, branch,
author and token (the WebUI's Git dialog, and `pyri-cli db git`).

| Call | Returns |
| --- | --- |
| `status()` | `{enabled, git_found, configured, lfs_found, message}` |
| `settings()` | `{remote_url, branch, author_name, author_email, token_username, lfs, include_timestamps, has_token}` |
| `configure(**changes)` | changes those settings, keeps the others; returns the settings |
| `set_token(token)`, `clear_token()` | the access token for an https remote; it can't be read back |
| `snapshot(message, push=True, lfs=None, include_timestamps=None, timeout=None)` | `{commit, nothing_to_commit, pushed, added, changed, deleted, warnings}` |
| `history(count=50)` | `[{id, message, author, author_email, time, entries}]`, newest first |
| `import_commit(commit, select=(), overwrite=False, prune=False, dry_run=False, timeout=None)` | `{ok, dry_run, applied, entries, warnings}` |

A snapshot or an import can take minutes: `timeout` is in seconds, with no limit by default. `import_commit` stores
nothing unless `ok`: no entry has an error, and none differs from the database without `overwrite`. Each entry is
`{path, table, device, name, action, message, files}`, with `action` one of `added`, `changed`, `unchanged`,
`deleted`, `skipped` or `error`.

```python
result = client.database_git.snapshot("Nightly backup")
print(result["commit"], "pushed" if result["pushed"] else "not pushed")
```

## Errors

Every error is a `PyriError`, with a message that says what went wrong:

| Error | When |
| --- | --- |
| `ServiceUnavailable` | the device manager, or a service the call needs, can't be reached |
| `NotFound` (and `VariableNotFound`) | what was named doesn't exist |
| `Conflict` | the call conflicts with PyRI's state: the name is taken, the main program is running |
| `InvalidArgument` (and `ProgramError`) | an argument isn't valid |
| `MotionNotAllowed` | the call can move hardware, and `allow_motion=True` wasn't given; nothing was started |
| `Timeout` | a run or a wait didn't finish in time; `e.result` is the result so far, `e.stopped` whether the run stopped |
| `ProcedureFailed` | a procedure, the main program or a tool ended with an error or was stopped; `e.result` |

## Testing scripts without PyRI

`pyri.client.testing` has fakes of the services (`FakeStore`, `FakeSandbox`, `FakeProgramMaster`, `FakeSystem`), for
unit tests of code that uses a `PyriClient`:

```python
from pyri.client import PyriClient
from pyri.client.testing import FakeProgramMaster, FakeSandbox, FakeSystem, example_store

store = example_store()
client = PyriClient(store, FakeSandbox(store), FakeProgramMaster(store), FakeSystem(store))
assert client.globals.value("count") == [3.0]
```

The fakes follow the services loosely: test against a running PyRI too.
