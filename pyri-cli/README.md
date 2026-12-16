<p align="center">
<img src="./docs/figures/pyri_logo_web.svg" height="200"/>
</p>

# PyRI Robotics Programming Environment Command Line Interface

`pyri-cli` is a command line tool to manage, develop, and interact with the PyRI Robotics Programming Environment.

## Installation

Python 3.11 to 3.14 is required.

```
python -m pip install pyri-cli
```

## Usage

```
pyri-cli status [--wait S]                      is PyRI up
pyri-cli stop                                   stop the sandbox's procedures and the main program
pyri-cli device list|detected|add|remove        the active devices
pyri-cli config list|current|use NAME           the configurations
pyri-cli procedure list|run|stop|copy|rename|delete|export|import
pyri-cli output [--run N] [--tail N] [--follow] the sandbox's output
pyri-cli program state|run|step|pause|stop|clear-errors|goto|export|import
pyri-cli global list|get|set|delete|formats|export|import
pyri-cli tool list|show|run                     the plugins' and user modules' tools
pyri-cli db formats|export|import|check         the variable database as files for git
pyri-cli db git status|settings|snapshot|history|import|set-token|clear-token
                                                snapshots in git, kept by the PyRI service
pyri-cli run-local ...                          procedures from folders, as plain Python (pyri-run)
pyri-cli webui-install ...                      the WebUI's browser files
pyri-cli dev ...                                workspace development
```

`pyri-cli COMMAND --help` describes each command and its options. To do the same from a Python script, use
[pyri.client](https://github.com/pyri-project/pyri-core/blob/master/pyri-core/doc/python_client.md), which
`pyri-cli` is built on. `proc`, `conf` and `globals` are short or old
names of `procedure`, `config` and `global`.

### Connecting to PyRI

The commands that work on a running PyRI take the same options:

* `--device-manager-url URL`: the device manager's Robot Raconteur URL. By default the `PYRI_DEVICE_MANAGER_URL`
  environment variable, else `rr+tcp://localhost:59902?service=device_manager`.
* `--device-manager-identifier ID`: find the device manager by discovery instead, by its identifier (such as
  `pyri_device_manager`), or with the `PYRI_DEVICE_MANAGER_IDENTIFIER` environment variable.
* `--connect-timeout S`: how long to wait for a connection, by default 10 seconds.
* `--json`: print the result as one JSON document on standard output, for scripts. Messages and warnings always go to
  standard error, so standard output stays parseable.

Commands that can move hardware need `--allow-motion`: `procedure run`, `program run`, `program step`, a `tool run`
of a tool whose kind is `run`, and `run-local` unless it runs with `--no-devices`. Without it they start nothing and
exit with code 2. Stopping is never refused.

Exit codes:

| Code | Meaning |
| --- | --- |
| 0 | Done; a procedure or program run succeeded |
| 1 | The operation failed: a procedure raised, a variable doesn't exist, a change was refused |
| 2 | Usage error, or `--allow-motion` missing |
| 3 | PyRI not reachable: the device manager or a service the command needs |
| 4 | Timeout: a run or a wait didn't finish in time (the run was stopped) |
| 5 | `run-local --fail-on-result`: the procedure completed, but its result isn't `SUCCESS` |
| 130 | Interrupted with Ctrl-C (the run was stopped) |

A CI job, for example:

```
export PYRI_DEVICE_MANAGER_URL=rr+tcp://cell1:59902?service=device_manager
pyri-cli status --wait 120
pyri-cli procedure import my_cell --overwrite
pyri-cli program import my_cell/main.yaml
pyri-cli procedure run home_robot --allow-motion --timeout 60
pyri-cli program run --allow-motion --wait --timeout 600
pyri-cli global get parts_done --json
```

### pyri-cli status, stop, device and config

* `status` prints whether the device manager is reachable, the state of PyRI's core services (variable storage,
  devices states, sandbox, program master) and of each active device. It exits 0 when everything is ready, 1 when
  something isn't, 3 when the device manager can't be reached. `--wait S` waits up to S seconds until everything is
  ready (exit 4 if it isn't): the first thing a script runs after starting PyRI.
* `stop` stops the procedures the sandbox runs and the main program. It doesn't stop a `run-local` process, which runs
  outside the sandbox: stop that with its Ctrl-C.
* `device list [--quiet]` lists the active devices (`--quiet` also PyRI's own services). `device detected [WORDS]
  [--services]` lists the devices found by discovery. `device add NICKNAME --device ID` (or `--url URL`, or `--node
  NODE --service-name NAME`) adds one, `--replace` to replace the device with that nickname; `device remove NICKNAME`
  removes one. Adding and removing are refused while the main program runs.
* `config list`, `config current` and `config use NAME` list the configurations, print the current one and change it.

### pyri-cli procedure run, and the other procedure commands

`procedure run NAME [ARG...] --allow-motion` runs a stored procedure (or a user module's, as `module.function`) in the
PyRI sandbox, as the WebUI's Run button does, and waits for it. It prints what the procedure printed, then its result
code on standard error. It exits 0 when the procedure succeeded and 1 when it raised (the error on standard error).
`--timeout S` stops the run after S seconds (exit 4), and Ctrl-C stops it (exit 130). `--follow` prints the output as
it comes instead of at the end. The arguments are strings, as in the WebUI; put `--` before ones that start with `-`.

`procedure list [--modules] [--filter JSON]` lists the stored procedures (and the user modules' ones). `procedure
stop` stops the sandbox's procedures. `procedure copy`, `rename` and `delete` change the stored procedures.

`output` prints the sandbox's output: what procedures printed, and their errors. The sandbox keeps the last 10000
entries. `--run N` only shows run N (as `procedure run --json` gives `run_number`), `--tail N` the last N entries, and
`--follow` keeps printing new output until Ctrl-C (with `--json`, one JSON object per line).

`procedure run` and `run-local` are not the same: `procedure run` runs a stored procedure in the running sandbox
service, where the WebUI sees it and `stop` stops it; `run-local` runs procedures from files in its own process, for
debugging and tests (see below).

### pyri-cli program

The main program, the steps the program master runs:

* `program state` prints the program master's state and the steps.
* `program run --allow-motion` runs it from its step pointer. With `--wait`, it waits until the program stops, and
  exits 1 if it stopped with an error; `--timeout S` and Ctrl-C stop it (exit 4 and 130).
* `program step --allow-motion`, `pause`, `stop`, `clear-errors` and `goto STEP` are the WebUI's buttons.
* `program export FILE` writes it as a `main.yaml` file (`-` for standard output): step names, procedures, arguments
  and jumps by step name. `program import FILE` replaces it from one (`--dry-run` to check it first); steps keep the
  identity of the stored steps with the same names. Import is refused while the program runs, unless
  `--while-running`.

### pyri-cli global

* `global list [--filter JSON] [--quiet]` lists the global variables and their bundles.
* `global get NAME` prints a value: a string, a bool, a number, or numbers separated by commas. With `--json`, any type
  as JSON. For images and other structures, use `global export`.
* `global set NAME VALUE` sets a variable of a simple type: a string, `true` or `false`, a number, or numbers
  separated by commas or as JSON (an array). `--create TYPE` creates the variable if it doesn't exist, such as
  `--create double` or `--create double[]`. `--configuration NAME` gets or sets a per-configuration variable's value
  in that configuration.
* `global delete NAME...` deletes variables.
* `global formats`, `global export` and `global import` work with files (see below).

### pyri-cli tool

The tools of the plugins (such as `robotics.get_robot_state` or `robotics.move_joints`) and of the user modules: the
same ones the MCP server offers.

* `tool list [WORDS] [--plugin NAME]` lists them, with their kind: `read`, `write`, `run` (can move hardware) or
  `stop`.
* `tool show NAME` describes one and its arguments.
* `tool run NAME --arg NAME=VALUE ... ` (or `--args JSON`) runs one and prints its result. A value is read as JSON if
  it is valid JSON, else as a string. Tools whose kind is `run` need `--allow-motion`; `--max-jog-speed PERCENT`
  limits jogs (default 25). `--out FILE` saves an image the result has (`.png` or `.jpg`). `--timeout S` and Ctrl-C
  stop the tool.

### pyri-cli webui-install

`pyri-cli webui-install` is the same command as `pyri-webui-install` from
[pyri-webui-resources](https://github.com/pyri-project/pyri-core/tree/master/pyri-webui-resources), and takes the same arguments. It installs
what the WebUI loads in the browser into the WebUI static data directory, which `pyri-webui-server` serves:

- the Pyodide runtime and the JavaScript packages (Vue, Bootstrap, Blockly, Monaco, ...), downloaded from npm
- the browser packages (`pyri-webui-browser`, `pyri-robotics-browser`, ...) and their dependencies, as wheels for
  Pyodide

You don't list the packages: each installed PyRI package declares what it needs in the browser (a
`webui_resources.json` file), and the browser packages are installed at the same version as the package that declares
them. Run it again after installing, removing or upgrading a PyRI package; `pyri-webui-server` warns at startup when
the installed packages don't match what was installed.

```
pyri-cli webui-install
```

Packages given on the command line are added, and replace a declared browser package with the same name. Options
after `--` are passed to pip.

The static data directory is `%LOCALAPPDATA%\pyri-project\pyri-webui-server` on Windows and
`$HOME/.local/share/pyri-webui-server` on Linux. Use the `--static-data-dir` option or the `PYRI_WEBUI_STATIC_DATA_DIR`
environment variable to use another directory; the environment variable must also be set when PyRI runs. See the
[pyri-webui-resources README](https://github.com/pyri-project/pyri-core/tree/master/pyri-webui-resources) for the details, and for
installing on a computer without internet access (`--offline`).

### pyri-cli procedure

`pyri-cli procedure export` (or `pyri-cli proc export`) writes the procedures and user modules of a running PyRI to a folder, one file each, so they can be kept in
git, reviewed, edited and copied to another PyRI. `pyri-cli procedure import` stores them back.

```
pyri-cli procedure export my_cell
pyri-cli procedure import my_cell
```

The folder has:

```
my_cell/
  pyri_export.json                 the manifest: each item's kind, language, tags and description
  procedures/pick.py               a PyRI (Python) procedure
  procedures/place.blockly.json    a Blockly procedure
  user_modules/cell_utils.py       a user module
```

`import` works without `pyri_export.json` too: the items then come from the file names, with no extra tags. A PyRI
procedure file must define a function with the procedure's name, a Blockly file must have a procedure block with
that name, and a user module must be valid Python with a valid module name. Files that fail these checks are reported
and not imported, and the exit code is then 1.

Options (for both commands):

* `--name NAME`: only this procedure or user module. Repeat it for several.
* `--procedures` or `--user-modules`: only one kind.
* The connection options above (`--device-manager-url`, `--device-manager-identifier`, `--connect-timeout`).

`export` refuses a folder that isn't empty, unless `--force` is given. `import` skips the procedures and modules that
exist, unless `--overwrite` is given (they keep their identity, so references to them still work). `--dry-run` checks
the files and shows what would be imported, without storing anything. A tag that the target PyRI doesn't define is
left out with a warning.

### pyri-cli run-local

`pyri-cli run-local` is `pyri-run` (installed with `pyri-sandbox`): it runs the procedures and user modules of an
export folder as plain Python in its own process, not in the PyRI sandbox, against the devices of a running PyRI, so
they can be debugged with any Python debugger.

```
pyri-cli run-local -p my_cell --allow-motion pick 3
pyri-cli run-local -p my_cell --no-devices test_logic
```

See [running_procedures_locally.md](https://github.com/pyri-project/pyri-core/blob/master/pyri-core/doc/running_procedures_locally.md).

### pyri-cli global formats, export and import

Import and export global variables as files. The variable storage service does the conversion, so the formats are
the ones its plugins provide (see the pyri-variable-storage README): Robot Raconteur JSON (`rr-json`, or
`rr-json-b64` with numbers in base64, which keeps every bit), `txt` and `csv`.

```
pyri-cli global formats [--type DATATYPE ...]
pyri-cli global export FILE [--name NAME ...] [--format ID] [--b64] [--robdefs] [--force]
pyri-cli global import FILE [--name NAME ...] [--as NAME] [--type DATATYPE] [--format ID] [--overwrite] [--dry-run]
                            [--one-variable] [--doc TEXT] [--tag TAG ...] [--persistence P] [--protection P]
```

All take the connection options and `--device` (default `globals`).

* `export` writes the variables named with `--name`, or all. The format comes from `--format`, else the file's
  extension (`.json` is `rr-json`; add `--b64` for `rr-json-b64`). An existing file is replaced only with `--force`.
  `-` writes to standard output.
* `import` reads a file. `--name` imports only those variables of the file, `--as` names the variable of a file of
  one variable, and `--type` gives the datatype (needed for txt and csv, such as `--type double[*]`). Existing
  variables are skipped unless `--overwrite`. `--dry-run` shows what would happen. If a variable has an error,
  nothing is imported, and the exit code is 1.
* Files from other Robot Raconteur programs: plain JSON without `$type` needs `--type`; a `varvalue{string}` map that
  isn't a PyRI export imports as one variable per entry, or as one variable with `--one-variable`. `--doc`, `--tag`
  (repeatable; `--tag ''` for none), `--persistence` (`temporary`, `normal`, `persistent`) and `--protection`
  (`private`, `read_only`, `read_write`) set the imported variables' details, replacing the file's.

```
pyri-cli global export all_globals.json --b64
pyri-cli global export target.csv --name target
pyri-cli global import all_globals.json --dry-run
pyri-cli global import measurements.csv --as measurements --type double[*] --doc "From the scanner"
pyri-cli global import other_robot_values.json --dry-run
```

### pyri-cli db and db git

`pyri-cli db` writes the whole variable database (procedures, user modules, globals, images, configurations, tags) as a
folder of files for git, and imports it back. `db export --commit` and `db export/import --repo` run git on this
computer. `pyri-cli db git` does what the WebUI's Git dialog does instead: the variable storage service takes the
snapshot, commits and pushes it with its own settings and token, lists the history, and imports from a commit. See
[database_tree.md](https://github.com/pyri-project/pyri-core/blob/master/pyri-core/doc/database_tree.md).

```
pyri-cli db git snapshot -m "Tuned the pick offsets"
pyri-cli db git history
pyri-cli db git import 3f2a9c1 -s globals/pick_offset --overwrite
```

### pyri-cli dev

The `dev` subcommand helps with developing in a workspace folder containing the PyRI repositories, one per subfolder.

```
usage: pyri-cli dev [-h] [--dev-install-runtime] [--dev-install-webui]

options:
  -h, --help            show this help message and exit
  --dev-install-runtime
                        Editable install runtime packages
  --dev-install-webui   Install the WebUI with the browser packages of the workspace
```

The `dev` subcommand runs in the workspace folder, which holds the PyRI repositories. It reads the `pyproject.toml`
file of each repository, or of each folder of a repository with several packages (such as `pyri-core/pyri-common`),
and uses the keywords `pyri-runtime-package` and `pyri-webui-browser-package` to find the runtime and browser
packages:

- `--dev-install-runtime` installs the runtime packages in the current environment, as editable installs.
- `--dev-install-webui` runs `pyri-webui-install` with the browser packages of the workspace, which are built into
  wheels and replace the released ones. Other options are passed to `pyri-webui-install`: with `--no-deps`, only
  the workspace's browser packages are rebuilt and replaced, with no runtime, JavaScript packages or dependencies, and
  no package index (fast, while editing).

Example, on Linux:

```
python3 -m venv venv
source venv/bin/activate
python -m pip install --upgrade pip

python -m pip install vcstool
vcs import --input https://raw.githubusercontent.com/pyri-project/pyri-core/master/pyri.repos

python -m pip install -e pyri-core/pyri-common -e pyri-core/pyri-webui-resources -e pyri-core/pyri-cli

pyri-cli dev --dev-install-runtime --dev-install-webui
```

On Windows, activate the environment with `venv\Scripts\activate` instead, or run
`scripts/setup_pyri_workspace.ps1` of the pyri-core repository, which does all of this.

Because the runtime packages are editable installs, changes to them apply at once. Run
`pyri-cli dev --dev-install-runtime` again after changing a `pyproject.toml` file (dependencies or entry points). The
browser packages are packed into wheels for the browser, so run `pyri-cli dev --dev-install-webui` again after
changing them, or after changing a `webui_resources.json` file.

## Acknowledgment

This work was supported in part by Subaward No. ARM-TEC-21-01-F-19 from the Advanced Robotics for Manufacturing ("ARM") Institute under Agreement Number W911NF-17-3-0004 sponsored by the Office of the Secretary of Defense. ARM Project Management was provided by Christopher Adams. The views and conclusions contained in this document are those of the authors and should not be interpreted as representing the official policies, either expressed or implied, of either ARM or the Office of the Secretary of Defense of the U.S. Government. The U.S. Government is authorized to reproduce and distribute reprints for Government purposes, notwithstanding any copyright notation herein.

This work was supported in part by the New York State Empire State Development Division of Science, Technology and Innovation (NYSTAR) under contract C160142.

![](docs/figures/arm_logo.jpg) ![](docs/figures/nys_logo.jpg)

PyRI is developed by Rensselaer Polytechnic Institute, Wason Technology, LLC, and contributors.
