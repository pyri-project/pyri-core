<p align="center">
<img src="./doc/figures/pyri_logo_web.svg" height="200"/>
</p>

# PyRI Robotics Programming Environment Sandbox

This package is part of the PyRI project. See https://github.com/pyri-project/pyri-core#documentation for documentation. This package is included in the `pyri-robotics-superpack` Conda package.

The `pyri-sandbox` package contains the sandbox service which executes user procedures in the Restricted Python Environment. It is also able to compile Blockly programs to Python for execution.

## Service

This service is started automatically by `pyri-core`, and does not normally need to be started manually.

The `pyri-variable-storage` service must be running before use. See https://github.com/pyri-project/pyri-core/tree/master/pyri-variable-storage

Standalone service command line example:

```
pyri-sandbox-service
```

The `pyri-variable-storage` and `pyri-device-manager` services must be running before use.

Command line options:

| Option | Type | Required | Description |
| ---    | ---  | ---      | ---         |
| `--device-manager-url=` | Robot Raconteur URL | No | Robot Raconteur URL of device manager service |
| `--device-manager-identifier=` | Identifier | No | Robot Raconteur device identifier in string format for device manager service |
| `--device-info-file=` | File | No | Robot Raconteur `DeviceInfo` YAML file. Defaults to contents of `pyri_sandbox_default_info.yml` |

This service may use any standard `--robotraconteur-*` service node options.

This service uses the `DeviceManagerClient`, which needs to connect to the device manager service to find other devices. This can be done using discovery based on a Robot Raconteur device identifier, or using a specified Robot Raconteur URL. If neither is specified, the `DeviceManagerClient` will search for the identifier named `pyri_device_manager` on the local machine.

## Blockly Compiler

Blockly procedures are compiled to Python by Blockly and its Python generator, running in the QuickJS JavaScript
engine ([quickjs-ng](https://pypi.org/project/quickjs-ng/)) inside the sandbox service. Node.js is not needed.

The JavaScript is in `src/pyri/sandbox/blockly_js`:

- Blockly and [@xmldom/xmldom](https://github.com/xmldom/xmldom), vendored from the npm registry by
  `python tools/update_blockly_js.py`. Change the versions in that script to update them.
- `pyri_env.js`: the parts of a browser environment that Blockly needs and QuickJS does not have
- `pyri_blockly_compile.js`: defines the PyRI blocks and compiles a procedure

To try changes to the JavaScript without reinstalling, set `PYRI_SANDBOX_BLOCKLY_COMPILER_DIR` (or the
`--blockly-compiler-dir` option) to a directory with the same files.

A Blockly procedure in JSON format can be compiled from the command line:

```
python -m pyri.sandbox.blockly_compiler my_procedure.json
```

## Development Setup

See https://github.com/pyri-project/pyri-core for information on overall development environment configuration.

## Acknowledgment

This work was supported in part by Subaward No. ARM-TEC-19-01-F-24 from the Advanced Robotics for Manufacturing ("ARM") Institute under Agreement Number W911NF-17-3-0004 sponsored by the Office of the Secretary of Defense. ARM Project Management was provided by Christopher Adams. The views and conclusions contained in this document are those of the authors and should not be interpreted as representing the official policies, either expressed or implied, of either ARM or the Office of the Secretary of Defense of the U.S. Government. The U.S. Government is authorized to reproduce and distribute reprints for Government purposes, notwithstanding any copyright notation herein.

This work was supported in part by the New York State Empire State Development Division of Science, Technology and Innovation (NYSTAR) under contract C160142.

![](doc/figures/arm_logo.jpg) ![](doc/figures/nys_logo.jpg)

PyRI is developed by Rensselaer Polytechnic Institute, Wason Technology, LLC, and contributors.
