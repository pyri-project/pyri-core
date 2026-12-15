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
usage: pyri-cli [-h] {webui-install,dev,procedure,proc,globals} ...

PyRI Robotics Programming Environment Command Line Interface

positional arguments:
  {webui-install,dev,procedure,proc,globals}
    webui-install       Install the WebUI's browser files (the same as pyri-webui-install)
    dev                 Development utility commands
    procedure (proc)    Export and import procedures and user modules as a folder of files
    globals             Import and export global variables as files

options:
  -h, --help            show this help message and exit
```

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
* `--device-manager-url URL`: the device manager to connect to, by default
  `rr+tcp://localhost:59902?service=device_manager`.
* `--timeout SECONDS`: the connection timeout, by default 10.

`export` refuses a folder that isn't empty, unless `--force` is given. `import` skips the procedures and modules that
exist, unless `--overwrite` is given (they keep their identity, so references to them still work). `--dry-run` checks
the files and shows what would be imported, without storing anything. A tag that the target PyRI doesn't define is
left out with a warning.

### pyri-cli run-local

`pyri-cli run-local` is `pyri-run` (installed with `pyri-sandbox`): it runs the procedures and user modules of an
export folder as plain Python in its own process, not in the PyRI sandbox, against the devices of a running PyRI, so
they can be debugged with any Python debugger.

```
pyri-cli run-local -p my_cell pick 3
```

See [running_procedures_locally.md](https://github.com/pyri-project/pyri-core/blob/master/pyri-core/doc/running_procedures_locally.md).

### pyri-cli globals

Import and export global variables as files. The variable storage service does the conversion, so the formats are
the ones its plugins provide (see the pyri-variable-storage README): Robot Raconteur JSON (`rr-json`, or
`rr-json-b64` with numbers in base64, which keeps every bit), `txt` and `csv`.

```
pyri-cli globals formats [--type DATATYPE ...]
pyri-cli globals export FILE [--name NAME ...] [--format ID] [--b64] [--robdefs] [--force]
pyri-cli globals import FILE [--name NAME ...] [--as NAME] [--type DATATYPE] [--format ID] [--overwrite] [--dry-run]
                             [--one-variable] [--doc TEXT] [--tag TAG ...] [--persistence P] [--protection P]
```

All take `--device-manager-url`, `--timeout` and `--device` (default `globals`).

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
pyri-cli globals export all_globals.json --b64
pyri-cli globals export target.csv --name target
pyri-cli globals import all_globals.json --dry-run
pyri-cli globals import measurements.csv --as measurements --type double[*] --doc "From the scanner"
pyri-cli globals import other_robot_values.json --dry-run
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
