<p align="center">
<img src="./docs/figures/pyri_logo_web.svg" height="200"/>
</p>

# PyRI Open Source Teach Pendant Command Line Interface

`pyri-cli` is a command line tool to manage, develop, and interact with the PyRI Open Source Teach Pendant.

## Installation

Python 3.11 to 3.14 is required.

```
python -m pip install pyri-cli
```

## Usage

```
usage: pyri-cli [-h] {webui-install,dev} ...

PyRI Open Source Teach Pendant Command Line Interface

positional arguments:
  {webui-install,dev}
    webui-install      Install the WebUI's browser files (the same as pyri-webui-install)
    dev                Development utility commands

options:
  -h, --help           show this help message and exit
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
  wheels and replace the released ones.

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


