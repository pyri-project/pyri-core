# User Modules

A user module is a single Python file that adds sandbox functions (with optional Blockly blocks) and procedures,
without writing a plugin package. Procedures call a module's functions and procedures like the built-in ones.

User modules are normal Python: unlike procedures, they can import packages and use any Python feature. Use them
for helpers that are awkward in the restricted PyRI dialect, such as computations with NumPy or code shared between
procedures.

> **Trust:** a user module runs with the full rights of the sandbox service. At this time, anyone who can write
> variables can add a user module, and so can run any code on the computer that runs the sandbox. Only give access
> to the variable storage to people you trust.

## Where user modules are kept

* **In the variable storage:** device `user_module`, tag `user_module:python`, datatype string. The variable name is
  the module name. Create and edit them in the PyRI VS Code extension, under "User Modules"; the WebUI doesn't edit
  them. The PyRI MCP server can also read and write them.
* **In a package:** declare the module with an entry point in the group `pyri.user_modules`. The entry point's name
  is the module name. See `example_user_module.py` in
  [pyri-example-plugin](https://github.com/pyri-project/pyri-example-plugin):

  ```toml
  [project.entry-points."pyri.user_modules"]
  example_cell = "pyri_example_plugin.example_user_module"
  ```

Module names use lowercase letters, digits and `_`, start with a letter and don't end with `_`. A module can't have
the name of a procedure or a sandbox function. A module in the variable storage isn't loaded if a package has a
module with the same name.

To copy stored modules and procedures between systems, or keep them in git, use `pyri-cli procedure export` and
`pyri-cli procedure import` (see the [pyri-cli README](https://github.com/pyri-project/pyri-core/tree/master/pyri-cli)): they
write and read a folder with one file per procedure and module. `pyri-run` runs the procedures and modules of such a
folder as plain Python, so they can be debugged with any Python debugger (see
[running_procedures_locally.md](running_procedures_locally.md)).

Stored modules are loaded fresh for every procedure run, so an edit applies to the next run, and nothing a module
keeps in its own variables survives from one run to the next. Keep data in global variables. Package modules are
imported once, like plugins.

## Writing a user module

```python
import numpy as np
from pyri.user_module import sandbox_function, procedure, blockly_category
from pyri.sandbox_functions.sandbox_functions import proc_result_set
from pyri.robotics.sandbox_functions import robot_movej, robot_set_active_robot
from pyri_user_modules import cell_config

blockly_category("Cell", 120)


@sandbox_function(
    category="Cell",
    fields=("SLOT",),
    blockly={
        "type": "cell_slot_joints",
        "message0": "joints for slot %1",
        "args0": [{"type": "field_number", "name": "SLOT", "value": 0, "min": 0}],
        "output": None,
        "colour": 120,
    },
)
def cell_slot_joints(slot: int):
    """The joint target of a tray slot, in radians"""
    return np.deg2rad(cell_config.SLOT_JOINTS_DEG[slot]).tolist()


@procedure
def goto_slot(slot: int = 0):
    """Move the robot over a tray slot. The result is NO_SLOT for an unknown slot."""
    if slot not in cell_config.SLOT_JOINTS_DEG:
        proc_result_set("NO_SLOT")
        return
    robot_set_active_robot("robot")
    robot_movej(cell_slot_joints(slot), 50, True)
    print(f"at slot {slot}")
```

* `@sandbox_function` marks a function that procedures call by its name, like a plugin's sandbox function:
  `cell_slot_joints(2)`. Pass `name=` to use another name. With `blockly=`, the function also gets a Blockly block;
  `fields` names the block inputs or fields that give the function's arguments, in order, and `category` is the
  toolbox category. This works like `add_blockly_block` in a plugin ([plugin_development.md](plugin_development.md)).
* `@procedure` marks a procedure. Procedures call it as `module.name(...)`, such as `cell_utils.goto_slot(2)`, and it
  runs on its own as `cell_utils.goto_slot`: from the Procedures list in the WebUI, as a step of the main program, or
  with `execute_procedure`. Its parameters must be annotated `str`, `int`, `float` or `bool`, because a run passes
  its arguments as strings and they are converted by the annotation. The Procedures list and program steps run a
  procedure without arguments, so give its parameters default values, such as `slot: int = 0`, if it is to run from
  there. Arguments that are left out take their default values, and in Blockly the call block comes from the toolbox
  with the default values filled in.
* `blockly_category(name, colour)` adds a toolbox category for the module's blocks.
* Modules import each other with `from pyri_user_modules import other_module`, or with
  `import_user_module("other_module")` from `pyri.user_module`.
* `print()` writes to the procedure output, like `print` in a procedure.
* The services of the run (device manager, the action runner, the procedure's variables) are in
  `pyri.sandbox_context.PyriSandboxContext`, as for plugin functions. Sandbox functions of the plugins can be imported
  from their modules, as above.

When a module fails to load, the error is shown in the procedure output when a procedure runs, and as problems in
VS Code. Procedures that don't use the module still run.

### Physical actions

A sandbox function that moves hardware can be marked with `@sandbox_function(physical=True)`, or with
`@physical_action` from `pyri.sandbox_context`. Runs that must not move anything, such as read tools
(below), refuse a marked function: it raises `PhysicalActionNotAllowedError` before doing anything. Plugins
mark theirs the same way; pyri-robotics marks its motions and the gripper.

### Tools

`@tool` makes a function a tool that PyRI's clients can list and run, such as the PyRI MCP server (pyri-mcp), where
Claude calls it. Plugins give tools the same way (the `pyri.plugins.tools` plugin type):

```python
from typing import Literal
from pyri.user_module import tool


@tool(kind="read")
def part_count(bin: Literal["a", "b"] = "a") -> int:
    """How many parts are in a bin"""
    return cell_config.PART_COUNTS[bin]


@tool(kind="run")
def present_part(slot: int = 0) -> dict:
    """Move the robot over a slot and open the gripper"""
    goto_slot(slot)
    ...
    return {"slot": slot}
```

* It is named `module.name`, such as `cell_utils.part_count`; `name=` gives another name (lowercase letters, digits
  and `_`). A module named like a plugin's tools (`robotics`, `vision`) gets a problem, and its tools aren't
  loaded.
* `kind` is `read` (changes nothing), `run` (moves hardware or runs something) or `write` (changes stored data).
  A read tool runs with physical actions refused. In pyri-mcp, Claude runs read tools with `plugin_read` and the
  others with `plugin_action`, so its permission prompts differ.
* Parameters and the result are JSON types: `str`, `int`, `float`, `bool`, `None`, lists and dicts of them,
  `Optional`, `Literal` and `Any`. `Annotated[float, "Percent of full speed"]` describes a parameter. The arguments
  are checked against the hints before the function runs. The docstring is the description users and models read.
* It runs in the sandbox as a run of its own, named `tool:module.name`, like a procedure: with its own run number and
  output, and stopped by the stop button and `stop_all`. Only one run happens at a time, so it is refused while a
  procedure runs. The debugger doesn't pause it.

## Procedures calling procedures

A procedure calls another procedure by its name, and a module's procedure as `module.name`:

```python
def pick_and_place():
    setup_cell()
    cell_utils.goto_slot(3)
    if proc_last_result_get() == "NO_SLOT":
        print("no such slot")
```

In Blockly, the "Procedures" toolbox category has a call block for each procedure, with a sub-category for each user
module.

* A procedure doesn't return data. Its only result is its result code (`proc_result_set`, `"SUCCESS"` if it doesn't
  set one), which the main program uses to choose the next step. After a call, `proc_last_result_get()` (the "last
  procedure result" block) gives the called procedure's result code, like a process's return code. To pass data back,
  use a sandbox function, which returns values normally, or a global variable.
* Calling a procedure doesn't change the caller's own result: only the procedure that the run started with sets the
  run's result.
* The active robot, active tool and similar settings (such as `robot_set_active_robot`) are shared: a procedure can
  set up the cell for the procedure that called it. Note that this also means a called procedure that changes them
  changes them for its caller.
* Errors name the procedures that were running, such as `failed in main > cell_utils.goto_slot`, and each output line
  carries the name of the procedure that printed it.
* Calls can be nested 64 deep.
* Helper functions in a PyRI procedure's source can be called from that procedure, but not from other procedures.
