<p align="center">
<img src="./pyri-core/doc/figures/pyri_logo_web.svg" height="200"/>
</p>

# PyRI Robotics Programming Environment

*An open-source, Python-based programming environment for industrial robots, PLCs and other automation devices, with AI-assisted programming through the Model Context Protocol (MCP).*

The Python Restricted Industrial (PyRI) Robotics Programming Environment provides a simple, high-level programming environment for Open-Source ecosystems like Robot Raconteur and ROS, using Blockly, Restricted Python, and a top-level state machine. See the [pyri-core package README](pyri-core/README.md) for an introduction, screenshots and a demo video.

PyRI was originally developed as the "Open Source Teach Pendant Programming Environment" under ARM Institute project ARM-TECH-19-01, and has since grown into a general-purpose robotics programming environment.

PyRI runs on Linux and Windows, with Python 3.11 to 3.14. Install it from PyPI:

```
python -m pip install pyri-core pyri-device-manager pyri-devices-states pyri-program-master pyri-sandbox pyri-variable-storage pyri-webui-server pyri-robotics pyri-vision
pyri-webui-install
pyri-core --db-file=my_project.db
```

Then open http://localhost:8000 in Firefox or Chrome. See [Install](pyri-core/README.md) for the details, and the training simulator to try it out.

## AI-Assisted Programming

PyRI works with AI coding assistants such as Claude Code through [pyri-mcp](https://github.com/pyri-project/pyri-mcp), an optional [Model Context Protocol](https://modelcontextprotocol.io) server. An assistant connected to a running PyRI system can list the procedures, globals and sandbox functions, check out a PyRI procedure or user module, edit it, write it back and see the sandbox's diagnostics, and run procedures and read their results.

The assistant helps engineers write programs; it isn't part of the running system. What it writes are ordinary PyRI procedures and user modules, stored in the project, that engineers can read, review and run like any other. Running a procedure from the assistant runs it on the connected system, so do that with the training simulator, not with real hardware.

PyRI doesn't need pyri-mcp or any AI service to work.

## Repository

This repository holds the PyRI services, the WebUI and the tools. Each package is in its own folder and is released on PyPI on its own:

| Folder | Package |
|---|---|
| [pyri-common](pyri-common) | Utilities and plugin interfaces shared by the other packages, including in the browser |
| [pyri-variable-storage](pyri-variable-storage) | Variable storage service: the project's globals, procedures and programs |
| [pyri-device-manager](pyri-device-manager) | Device manager service |
| [pyri-devices-states](pyri-devices-states) | Devices states service: the state of the devices, for the WebUI and the programs |
| [pyri-sandbox](pyri-sandbox) | Sandbox service: runs the procedures (PyRI dialect and Blockly) |
| [pyri-program-master](pyri-program-master) | Program master service: runs the main program |
| [pyri-webui-server](pyri-webui-server) | WebUI server |
| [pyri-webui-browser](pyri-webui-browser) | WebUI, runs in the browser with Pyodide |
| [pyri-webui-resources](pyri-webui-resources) | `pyri-webui-install`: sets up the files the WebUI loads in the browser |
| [pyri-core](pyri-core) | `pyri-core`: runs all the services, and the main documentation |
| [pyri-cli](pyri-cli) | `pyri-cli`: command line tool, including the development workspace commands |
| [scripts](scripts) | Development scripts, and examples that call the services |

The robotics and vision packages are in [pyri-robotics](https://github.com/pyri-project/pyri-robotics) and [pyri-vision](https://github.com/pyri-project/pyri-vision). The integration and browser tests are in [pyri-integration-tests](https://github.com/pyri-project/pyri-integration-tests).

To set up a development workspace with all the repositories, see [development_env_setup.md](pyri-core/doc/development_env_setup.md). [pyri.repos](pyri.repos) lists the repositories.

## Documentation

* WebUI Interface Documentation: [InterfaceMenuDocumentation.md](pyri-core/doc/InterfaceMenuDocumentation.md)
* User Programming Guide: [user_programming_guide.md](pyri-core/doc/user_programming_guide.md)
* Running Procedures Locally (pyri-run): [running_procedures_locally.md](pyri-core/doc/running_procedures_locally.md)
* Teach Pendant Construction Instructions: [TeachPendantConstructionInstructions.md](pyri-core/doc/TeachPendantConstructionInstructions.md)

Blocks and Functions Reference:

* Standard Blockly Blocks: [standard_blocks.md](pyri-core/doc/standard_blocks.md)
* Util: [util_blocks_functions.md](pyri-core/doc/util_blocks_functions.md)
* Globals: [globals_blocks_functions.md](pyri-core/doc/globals_blocks_functions.md)
* Time: [time_blocks_functions.md](pyri-core/doc/time_blocks_functions.md)
* Linalg: [linalg_blocks_functions.md](pyri-core/doc/linalg_blocks_functions.md)
* Geometry: [geometry_blocks_functions.md](pyri-core/doc/geometry_blocks_functions.md)
* Robotics: [robot_blocks_functions.md](https://github.com/pyri-project/pyri-robotics/blob/master/pyri-robotics/doc/robot_blocks_functions.md)
* Vision: [vision_blocks_functions.md](https://github.com/pyri-project/pyri-vision/blob/master/pyri-vision/doc/vision_blocks_functions.md)
* Tesseract: [tesseract_blocks_functions.md](https://github.com/pyri-project/pyri-tesseract-planning/blob/master/doc/tesseract_blocks_functions.md)

Development Reference:

* Software Architecture: [pyri_software_architecture.md](pyri-core/doc/pyri_software_architecture.md)
* Development Environment Setup: [development_env_setup.md](pyri-core/doc/development_env_setup.md)
* Extension Development Guide: [plugin_development.md](pyri-core/doc/plugin_development.md)
* PyRI Dialect Specification: [pyri_dialect_specification.md](pyri-core/doc/pyri_dialect_specification.md)

## Acknowledgment

This work was supported in part by Subaward No. ARM-TEC-19-01-F-24 from the Advanced Robotics for Manufacturing ("ARM") Institute under Agreement Number W911NF-17-3-0004 sponsored by the Office of the Secretary of Defense. ARM Project Management was provided by Christopher Adams. The views and conclusions contained in this document are those of the authors and should not be interpreted as representing the official policies, either expressed or implied, of either ARM or the Office of the Secretary of Defense of the U.S. Government. The U.S. Government is authorized to reproduce and distribute reprints for Government purposes, notwithstanding any copyright notation herein.

This work was supported in part by the New York State Empire State Development Division of Science, Technology and Innovation (NYSTAR) under contract C160142.

![](pyri-core/doc/figures/arm_logo.jpg) ![](pyri-core/doc/figures/nys_logo.jpg)

PyRI is developed by Rensselaer Polytechnic Institute, Wason Technology, LLC, and contributors.
