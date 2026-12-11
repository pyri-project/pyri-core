<p align="center">
<img src="./doc/figures/pyri_logo_web.svg" height="200"/>
</p>

# PyRI Robotics Programming Environment Core Module

*An open-source, Python-based programming environment for industrial robots, PLCs and other automation devices, with AI-assisted programming through the Model Context Protocol (MCP).*

The Python Restricted Industrial (PyRI) Robotics Programming Environment is designed to provide a simple, high-level programming environment for Open-Source ecosystems like Robot Raconteur and ROS. The objective is to allow engineers who are not software experts to access the powerful capabilities of these ecosystems. It provides a simple programming environment using Blockly, Restricted Python, and a top-level state machine. The Python Restricted Industrial Python dialect is a simplified subset of Python intended to be easier to use for novice programmers, to be more robust, and to be more verifiable than standard Python. This project also includes plans for a prototype teach pendant and runtime cabinet based on a Raspberry Pi, Surface Tablet, and NUC.

PyRI was originally developed as the "Open Source Teach Pendant Programming Environment" under ARM Institute project ARM-TECH-19-01, and has since grown into a general-purpose robotics programming environment.

![](doc/figures/readme/welcome_panel.png) ![](doc/figures/readme/jog_panel.png) ![](doc/figures/readme/pick_and_drop_blockly.png) ![](doc/figures/readme/pick_and_drop_pyri.png) ![](doc/figures/readme/camera_viewer_panel.png) ![](doc/figures/readme/pendant_prototype.jpg)

Demo video: https://www.youtube.com/watch?v=9KSYgGpG8mk

Get started with PyRI by installing it with pip. See [Documentation](#documentation) for the available documentation. It is highly recommended that the Robot Raconteur training simulator be installed and used to learn to use the software.

PyRI runs on Linux and Windows, with Python 3.11 to 3.14. To install, run the following commands in a new directory. On Linux:

```
python3 -m venv venv
source venv/bin/activate
python -m pip install --upgrade pip

python -m pip install pyri-core pyri-device-manager pyri-devices-states pyri-program-master pyri-sandbox pyri-variable-storage pyri-webui-server pyri-robotics pyri-vision

pyri-webui-install
```

On Windows, use `py -m venv venv` and `venv\Scripts\activate` instead of the first two commands.

`pyri-robotics` and `pyri-vision` are optional: leave out the ones you don't need.

`pyri-webui-install` sets up the files the WebUI loads in the browser: it downloads the Pyodide runtime and the JavaScript packages, and the browser packages (`pyri-webui-browser`, `pyri-robotics-browser`, `pyri-vision-browser`) that match the installed PyRI packages. Run it again after installing, removing or upgrading a PyRI package. It needs internet access; see [pyri-webui-resources](https://github.com/pyri-project/pyri-core/tree/master/pyri-webui-resources) for installing on a computer without internet access.

PyRI is now installed. To run, execute:

```
pyri-core --db-file=my_project.db
```

Use Firefox or Chrome to open http://localhost:8000 to see the user interface.


The PyRI software is designed to work with Robot Raconteur device drivers, and Robot Raconteur proxy services for ROS devices. See https://github.com/robotraconteur/robotraconteur-directory for a directory of available drivers.


To install the training simulator, a simulated UR5e robot with a vacuum gripper, an overhead camera and blocks to pick up, run:

```
python -m pip install robotraconteur-mini-training-sim
robotraconteur-mini-training-sim
```

See https://github.com/robotraconteur/robotraconteur-mini-training-sim for more information. It is highly recommended that the training simulator be used to learn the PyRI software.

## AI-Assisted Programming

PyRI works with AI coding assistants such as Claude Code through [pyri-mcp](https://github.com/pyri-project/pyri-mcp), an optional [Model Context Protocol](https://modelcontextprotocol.io) server. An assistant connected to a running PyRI system can list the procedures, globals and sandbox functions, check out a PyRI procedure or user module, edit it, write it back and see the sandbox's diagnostics, and run procedures and read their results.

The assistant helps engineers write programs; it isn't part of the running system. What it writes are ordinary PyRI procedures and user modules, stored in the project, that engineers can read, review and run like any other. Running a procedure from the assistant runs it on the connected system, so do that with the training simulator, not with real hardware.

PyRI doesn't need pyri-mcp or any AI service to work.

## Documentation

* WebUI Interface Documentation: [InterfaceMenuDocumentation.md](doc/InterfaceMenuDocumentation.md)
* User Programming Guide: [user_programming_guide.md](doc/user_programming_guide.md)
* Tags, Bundles and Configurations: [tags_bundles_configurations.md](doc/tags_bundles_configurations.md)
* Teach Pendant Construction Instructions: [TeachPendantConstructionInstructions.md](doc/TeachPendantConstructionInstructions.md)

Blocks and Functions Reference:

* Standard Blockly Blocks: [standard_blocks.md](doc/standard_blocks.md)
* Util: [util_blocks_functions.md](doc/util_blocks_functions.md)
* Globals: [globals_blocks_functions.md](doc/globals_blocks_functions.md)
* Time: [time_blocks_functions.md](doc/time_blocks_functions.md)
* Linalg: [linalg_blocks_functions.md](doc/linalg_blocks_functions.md)
* Geometry: [geometry_blocks_functions.md](doc/geometry_blocks_functions.md)
* Robotics: [robot_blocks_functions.md](https://github.com/pyri-project/pyri-robotics/blob/master/pyri-robotics/doc/robot_blocks_functions.md)
* Vision: [vision_blocks_functions.md](https://github.com/pyri-project/pyri-vision/blob/master/pyri-vision/doc/vision_blocks_functions.md)
* Tesseract: [tesseract_blocks_functions.md](https://github.com/pyri-project/pyri-tesseract-planning/blob/master/doc/tesseract_blocks_functions.md)

Development Reference:

* Software Architecture: [pyri_software_architecture.md](doc/pyri_software_architecture.md)
* Development Environment Setup: [development_env_setup.md](doc/development_env_setup.md)
* Extension Development Guide: [plugin_development.md](doc/plugin_development.md)
* PyRI Dialect Specification: [pyri_dialect_specification.md](doc/pyri_dialect_specification.md)

## pyri-core Service

The `pyri-core` package contained in this repository contains the `pyri-core` service. This service is used to launch the other microservices that make up the teach pendant runtime. See [pyri_software_architecture.md](doc/pyri_software_architecture.md) for more information on how this works.

`pyri-core` runs the services with [drekar-launch](https://github.com/johnwason/drekar-launch), and the services wait for the shutdown request with [drekar-launch-process](https://github.com/johnwason/drekar-launch-process). Each service's output is echoed to the terminal (unless `--quiet` is given) and saved in a log directory, which `pyri-core` prints when it starts.

Command line example:

    pyri-core --db-file=my_project.db

Command line arguments:

| Option | Type | Required | Description |
| ---    | ---  | ---      | ---         |
| `--db-file=` | File | Either `--db-file` or `--db-url` | The file to store the user database in using SQLite format |
| `--db-url=`  | SQLAlchemy URL | Either `--db-file` or `--db-url` | The SQLAlchemy URL of the database to use |
| `--no-add-default-devices` | Flag | No | Disable adding default devices to a new project database |
| `--quiet` | Flag | No | Do not echo the services' output to the terminal |
| `--gui` | Flag | No | Show a small window with a button to stop PyRI |

The database file to store the user program must be specified as `--db-file` or `--db-url`. The `--db-url` option can use an arbitrary database supported by SQLAlchemy. Other extension packages may add additional command line options to `pyri-core`. Check the documentation for each package for more information.

## PyRI Packages

PyRI's packages are in three repositories. Each package is in its own folder, and is released on PyPI on its own.

[pyri-core](https://github.com/pyri-project/pyri-core): the services, the WebUI, and the tools

* `pyri-common`: [pyri-common](https://github.com/pyri-project/pyri-core/tree/master/pyri-common)
* `pyri-variable-storage`: [pyri-variable-storage](https://github.com/pyri-project/pyri-core/tree/master/pyri-variable-storage)
* `pyri-device-manager`: [pyri-device-manager](https://github.com/pyri-project/pyri-core/tree/master/pyri-device-manager)
* `pyri-devices-states`: [pyri-devices-states](https://github.com/pyri-project/pyri-core/tree/master/pyri-devices-states)
* `pyri-sandbox`: [pyri-sandbox](https://github.com/pyri-project/pyri-core/tree/master/pyri-sandbox)
* `pyri-program-master`: [pyri-program-master](https://github.com/pyri-project/pyri-core/tree/master/pyri-program-master)
* `pyri-webui-server`: [pyri-webui-server](https://github.com/pyri-project/pyri-core/tree/master/pyri-webui-server)
* `pyri-webui-browser`: [pyri-webui-browser](https://github.com/pyri-project/pyri-core/tree/master/pyri-webui-browser)
* `pyri-webui-resources`: [pyri-webui-resources](https://github.com/pyri-project/pyri-core/tree/master/pyri-webui-resources)
* `pyri-core`: [pyri-core](https://github.com/pyri-project/pyri-core/tree/master/pyri-core)
* `pyri-cli`: [pyri-cli](https://github.com/pyri-project/pyri-core/tree/master/pyri-cli) (command line tool, including the development workspace commands)
* Development scripts and examples to try out the services: [scripts](https://github.com/pyri-project/pyri-core/tree/master/scripts)

[pyri-robotics](https://github.com/pyri-project/pyri-robotics) (optional): robots and tools

* `pyri-robotics`: [pyri-robotics](https://github.com/pyri-project/pyri-robotics/tree/master/pyri-robotics)
* `pyri-robotics-browser`: [pyri-robotics-browser](https://github.com/pyri-project/pyri-robotics/tree/master/pyri-robotics-browser)

[pyri-vision](https://github.com/pyri-project/pyri-vision) (optional): cameras and computer vision

* `pyri-vision`: [pyri-vision](https://github.com/pyri-project/pyri-vision/tree/master/pyri-vision)
* `pyri-vision-browser`: [pyri-vision-browser](https://github.com/pyri-project/pyri-vision/tree/master/pyri-vision-browser)

Other optional packages, not yet updated for PyRI 0.4:

* `pyri-tesseract-planning`: https://github.com/pyri-project/pyri-tesseract-planning
* `pyri-tesseract-planning-browser`: https://github.com/pyri-project/pyri-tesseract-planning-browser

Development:

* `pyri-example-plugin`: https://github.com/pyri-project/pyri-example-plugin
* Integration and browser tests: https://github.com/pyri-project/pyri-integration-tests

Teach Pendant Device:

* CAD files and drawings: https://github.com/pyri-project/pyri-teach-pendant-device

## Acknowledgment

This work was supported in part by Subaward No. ARM-TEC-19-01-F-24 from the Advanced Robotics for Manufacturing ("ARM") Institute under Agreement Number W911NF-17-3-0004 sponsored by the Office of the Secretary of Defense. ARM Project Management was provided by Christopher Adams. The views and conclusions contained in this document are those of the authors and should not be interpreted as representing the official policies, either expressed or implied, of either ARM or the Office of the Secretary of Defense of the U.S. Government. The U.S. Government is authorized to reproduce and distribute reprints for Government purposes, notwithstanding any copyright notation herein.

This work was supported in part by the New York State Empire State Development Division of Science, Technology and Innovation (NYSTAR) under contract C160142.

![](doc/figures/arm_logo.jpg) ![](doc/figures/nys_logo.jpg)

PyRI is developed by Rensselaer Polytechnic Institute, Wason Technology, LLC, and contributors.
