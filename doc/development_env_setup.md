# Development Workspace Configuration

## Preparation

PyRI runs on Linux and Windows, with Python 3.11 to 3.14. The Python packages it uses, including Robot Raconteur, are installed from PyPI as wheels, so no compiler or Node.js is needed.

### Windows

Download and install Python from https://www.python.org/downloads/ and Git from https://git-scm.com/download/win

### Linux

On Ubuntu or Debian, run:

    sudo apt install python3-pip python3-venv git

## Prepare Workspace

On Linux:

```
python3 -m venv venv
source venv/bin/activate
python -m pip install --upgrade pip

python -m pip install vcstool
vcs import --input https://raw.githubusercontent.com/pyri-project/pyri-core/master/pyri.repos

python -m pip install -e pyri-common -e pyri-webui-resources -e pyri-cli

pyri-cli dev --dev-install-runtime --dev-install-webui
```

On Windows, use `py -m venv venv` and `venv\Scripts\activate` instead of the first two commands.

`--dev-install-runtime` installs the runtime packages of the workspace as editable installs. `--dev-install-webui` runs `pyri-webui-install` with the browser packages of the workspace: it downloads the Pyodide runtime and the JavaScript packages the installed packages declare, and builds the browser packages into wheels for the browser.

Because an editable install is used, any changes to the runtime packages will be immediately applied. If a `pyproject.toml` file is changed (dependencies or entry points), run `pyri-cli dev --dev-install-runtime` again. For the browser packages, rerun `pyri-cli dev --dev-install-webui` to pack the wheels for the browser when the packages are modified, or when a `webui_resources.json` file is changed.

The integration and browser tests are in `pyri-integration-tests`, and run in podman: see its README.

## Run PyRI

To run PyRI, use:

```
pyri-core --db-file=my_project.db
```

Each service can be started individually for debugging purposes.

## Debugging with VS Code

PyRI can be debugged with VS Code. Be sure to select the Python interpreter of the `venv` directory using the `Select Python Interpreter` task https://code.visualstudio.com/docs/python/environments Use the [`launch.json`](https://github.com/johnwason/pyri-scripts/blob/master/launch.json) file from the [pyri-scripts](https://github.com/johnwason/pyri-scripts) repository to configure the launch profiles for the PyRI service nodes: copy it to the `.vscode` directory of the workspace folder.

## Updating

To update PyRI, change to the project root directory and run:

```
vcs pull
pyri-cli dev --dev-install-runtime --dev-install-webui
```
