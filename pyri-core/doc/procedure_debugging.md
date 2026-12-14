# Debugging Procedures

PyRI shows where a procedure is running, and can pause it, step through it and show its variables. This works for
Python procedures, Blockly procedures and stored user modules (the modules edited in VS Code, see
[user_modules.md](user_modules.md)).

* The **WebUI** procedure editors highlight the running line or block. They also have a **Step** button, a banner with
  **Continue** and **Stop** while the procedure is paused, and a read-only **Variables** pane.
* **VS Code** (the PyRI extension) has full debugging through VS Code's own debugger: breakpoints in procedures, user
  modules and Blockly blocks, step over, into and out, the call stack, variables, and pausing on exceptions.

To debug procedures and user modules outside the sandbox, as plain Python with any Python debugger, run them from a
folder with `pyri-run` (see [running_procedures_locally.md](running_procedures_locally.md)).

Debugging needs the sandbox to run on Python 3.12 or newer. On Python 3.11 the procedures run and stop as before, but
nothing is highlighted and the debug controls are hidden.

## Pausing does not hold the robot

**Pausing a procedure pauses only the code.** There is no way to pause a robot that works for every robot vendor, so
the debugger never tries to hold motion:

* A pause takes effect between statements. A move that is already running (such as `robot_movej`, or an asynchronous
  move started earlier) runs to completion while the code is paused.
* **Stop All** is still the only way to halt the robot. It also stops a paused procedure.

The paused banner in the WebUI and the status bar in VS Code say "robot motion is not held" as a reminder.

## Where the procedure is running

Whenever a procedure runs in the sandbox, from an editor, the procedure list, the program (main state machine) or any
other client, every open editor of a procedure or user module that is on the call stack highlights:

* the line or block running now (yellow),
* the lines in callers where they called out (a lighter highlight), when the procedure calls another procedure or a
  user module,
* the line or block of an error (red, with the error message), until the next run or an edit.

## WebUI: Step, Continue and Variables

The Python and Blockly procedure editors have a **Step** button next to Run and Stop All. What it does depends on the
procedure's state:

* **Not running:** saves the procedure if it has changes, then runs it paused before its first statement. In a Blockly
  procedure the first pause is on the procedure's own block.
* **Running:** pauses at the next line or block.
* **Paused:** runs to the next line (Python) or block (Blockly). Calls to other procedures, user modules and sandbox
  functions are stepped over.

While the procedure is paused, the editor shows a banner, "Paused at `<procedure>:<line>`: robot motion is not held",
with three buttons:

* **Continue** runs the procedure on.
* **Step** is the same as the toolbar's Step.
* **Stop** stops all procedures and the program, as Stop All does.

When the pause comes from a debugger in VS Code (a breakpoint or an exception), the banner adds "(by debugger)". The
banner's Continue and Stop work for those pauses too, so an operator can always let a paused run go on or stop it.

Below the banner, the **Variables** pane shows the local variables of the procedure in this editor, read only. Click
the arrow of a list, dictionary or object to see one more level. In Blockly procedures the variables have their Blockly
names, even when the generated Python uses a different name (for a name with a space, or one that is a Python word).

The program (Main) panel shows a banner with Continue and Stop when the procedure of the current step is paused.

## VS Code: the PyRI debugger

Run **PyRI: Attach Debugger** from the Command Palette, or the debug button in the PyRI Procedures view, or start the
"PyRI: Attach to the sandbox" configuration (debug type `pyri`) from the Run and Debug view. A `launch.json` entry:

```json
{
    "type": "pyri",
    "request": "attach",
    "name": "PyRI: Attach to the sandbox"
}
```

The debugger attaches to the sandbox. It does not start anything: every procedure run, from VS Code, the WebUI or the
program, stops at its breakpoints while it is attached.

* **Breakpoints:** click in the margin of a procedure (`pyri:/procedures/<name>.py`) or user module
  (`pyri:/user_modules/<name>.py`). A breakpoint on a line with no code is shown as unverified. In the Blockly editor,
  right-click a block and choose **Add Breakpoint**; the block gets a red dashed outline. A breakpoint on a user
  module's top-level line hits when the module loads at the start of a run.
* **Stepping:** Continue, Step Over, Step Into, Step Out and Pause work as usual. Blockly procedures step block by
  block. Stepping into a call to another procedure or a stored user module goes into it; sandbox functions, plugins
  and the Python libraries are stepped over. Step Out stops at the caller's next line.
* **Call stack and variables:** the call stack shows the procedures and user module functions (Blockly frames show
  their current block). The Variables view shows the locals of each frame, and the globals of user module frames.
* **Exceptions:** in the Breakpoints view, "Uncaught Exceptions" (on by default) pauses where an error ends the
  procedure, so its variables can be inspected before the run reports the error. "Raised Exceptions" pauses wherever
  procedure or user module code raises an exception, even one it catches.

**Breakpoints apply only while the debugger is attached.** VS Code keeps them in the workspace, but the sandbox forgets
them when the debugger detaches, and 30 seconds after VS Code stops answering (if it crashes or the connection drops).
A breakpoint left behind by a developer never stops an operator's run. When the debugger detaches while the procedure
is paused at one of its breakpoints, the procedure continues. A pause from the WebUI's Step stays.

## Limits

* Only the procedure's own thread is debugged. Code that a user module runs in threads it starts, or in Robot
  Raconteur callbacks, is not highlighted and does not stop at breakpoints.
* User modules installed as Python packages (the `pyri.user_modules` entry point) are not debugged by the PyRI
  debugger: use debugpy (below).
* There is no expression console, and variables cannot be changed.

## Turning debugging off

A production cell may turn the debugger off: start the sandbox with `--disable-debug`, or set the environment variable
`PYRI_SANDBOX_DISABLE_DEBUG=1`. Highlighting and Stop All still work; the debug controls are hidden in the WebUI, and
VS Code cannot attach.

## Plugin developers: debugpy

Plugin code (sandbox functions, Blockly function implementations, user modules installed as packages) runs in the
sandbox service as normal Python, so VS Code's Python debugger (debugpy) debugs it. Run the sandbox under debugpy
with pyri-core's `--debugpy-service` option (needs `pip install debugpy`):

```
pyri-core --debugpy-service sandbox
```

The sandbox then listens for a debugger on `127.0.0.1:5678` (`--debugpy-service sandbox:5679` picks another port).
Attach to it from VS Code with the Python Debugger extension:

```json
{
    "type": "debugpy",
    "request": "attach",
    "name": "PyRI sandbox (debugpy)",
    "connect": { "host": "127.0.0.1", "port": 5678 },
    "justMyCode": false
}
```

Set breakpoints in the plugin's source files and run a procedure that calls the plugin. The PyRI debugger can be
attached at the same time: the two use separate Python monitoring tools, so PyRI breakpoints in the procedure and
debugpy breakpoints in the plugin both hit.
