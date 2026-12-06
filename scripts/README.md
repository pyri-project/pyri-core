# PyRI development scripts

Scripts for developing PyRI in a workspace folder that holds the PyRI repositories, one per subfolder (see
`pyri.repos` at the root of pyri-core). The scripts work on the workspace folder: the parent of the pyri-core
repository folder that holds this scripts folder.

PyRI requires Python 3.11 to 3.14. Each shell script has a `.bat` version for Windows.

## Workspace setup

On Windows, `setup_pyri_workspace.ps1` does the whole setup in one step: it clones the repositories, creates the venv, installs the packages and sets up the WebUI. It needs git and Python (the py
launcher from python.org). In an empty folder:

```
Invoke-WebRequest https://raw.githubusercontent.com/pyri-project/pyri-core/master/scripts/setup_pyri_workspace.ps1 -OutFile setup_pyri_workspace.ps1
powershell -ExecutionPolicy Bypass -File .\setup_pyri_workspace.ps1
```

Run it again to update: repositories with local changes are left alone. Options: `-PythonVersion 3.13`, `-Python
<path to python.exe>`, `-NoSimulator`, `-CloneOnly`. It also runs on Linux with PowerShell 7 (`pwsh`).

In an existing workspace:

```
create_python_venv          # create the venv in the workspace folder
init_workspace_packages     # install the workspace's PyRI packages (editable) and set up the WebUI
```

`init_workspace_packages` runs `pyri-cli dev --dev-install-runtime --dev-install-webui`. Run it again after changing a
`pyproject.toml` file, a browser package, or a `webui_resources.json` file. `uninstall_workspace_packages` removes
the PyRI packages from the venv.

## Running the services

`pyri-core --db-file=my_project.db` runs all the services. For debugging, run them one at a time instead:

- `run_<service>`: runs one service, for example `run_variable_storage` or `run_webui_server`
- `run_all`: runs each service in its own terminal tab (gnome-terminal on Linux, Windows Terminal on Windows)
- `add_default_devices`: adds the PyRI services to the device manager, which `pyri-core` otherwise does
- `launch.json`: VS Code launch configurations for the services. Copy it to the `.vscode` folder of the workspace.

The training simulator (`pip install robotraconteur-mini-training-sim`, then `robotraconteur-mini-training-sim`)
provides a robot, a gripper and a camera. Add them as the devices `robot`, `tool` and `camera` (`add_robot.py` adds
the robot).

## Python scripts

The Python scripts call the PyRI services directly, to try out or debug a feature. They connect to the services on
localhost, and expect the device names above:

- `load_*.py` save a procedure or program, and `execute_*.py` / `run_*.py` run it
- `test_*.py` exercise one service: jogging, motion, the camera viewer, vision, the devices states, ...
- `print_*.py`, `list_*.py`, `view_*.py` show the devices, globals and saved images
- `add_device.py`, `remove_device.py`, `remove_all_devices.py` and `delete_all_globals.py` change the project

The vision scripts (calibration, ArUco detection, template matching, saved images) use globals from a project: camera
calibrations, image sequences, templates and ROIs, with the names given in each script. Some scripts open windows to
show images, and some run until stopped with Ctrl-C.
