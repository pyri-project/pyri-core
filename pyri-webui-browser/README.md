<p align="center">
<img src="./doc/figures/pyri_logo_web.svg" height="200"/>
</p>

# PyRI Robotics Programming Environment WebUI Browser Package

This package is part of the PyRI project. See https://github.com/pyri-project/pyri-core#documentation for documentation. This package is included in the `pyri-robotics-superpack` Conda package.

The `pyri-webui-browser` package contains the core WebUI Pyodide software, and the core WebUI panels.

**This package is not installed using `pip` or used on the host machine**. It must be installed into the WebUI server `wheels` directory. See https://github.com/pyri-project/pyri-core/tree/master/pyri-webui-server#static-data-directory

## WebUI Panels

This package contains the following WebUI panels:

* Welcome
* Devices
* Program
  * Main (state machine)
  * Procedure List
  * Globals List
  * Output

## Showing the WebUI in another program

By default the WebUI runs in a browser tab served by `pyri-webui-server`, with the panels in Golden Layout. Another
program can show the same panels in its own way with a subclass of `pyri.webui_browser.PyriWebUIBrowser`, as the
PyRI VS Code extension does. The class lists its overridable methods in sections:

- the parts: `create_js_loader`, `create_device_manager_client`, `resolve_service_url`
- the startup phases, which `run()` calls in this order: `install_page_guards`, `init_plugins`,
  `register_plugin_components`, `register_layout_component` (the Vue component holding the panels),
  `load_plugin_default_panels`, `connect_core_services`, `show_initial_panel`, `hide_loading_screen`
- used at any time: `show_error`, `open_procedure` (open a procedure in another editor)

Each default is the browser WebUI's behavior, and an override may call `super()` to extend it. The other methods
(`run`, `create_task`, `update` and `update_devices` are marked `@final`) and the properties are the API the plugins
use, and are not meant to be overridden. `test/test_webui_browser_api.py` pins the overridable methods and the order
of the phases: a new phase is added as a new method with the browser's behavior as its default.

## Acknowledgment

This work was supported in part by Subaward No. ARM-TEC-19-01-F-24 from the Advanced Robotics for Manufacturing ("ARM") Institute under Agreement Number W911NF-17-3-0004 sponsored by the Office of the Secretary of Defense. ARM Project Management was provided by Christopher Adams. The views and conclusions contained in this document are those of the authors and should not be interpreted as representing the official policies, either expressed or implied, of either ARM or the Office of the Secretary of Defense of the U.S. Government. The U.S. Government is authorized to reproduce and distribute reprints for Government purposes, notwithstanding any copyright notation herein.

This work was supported in part by the New York State Empire State Development Division of Science, Technology and Innovation (NYSTAR) under contract C160142.

![](doc/figures/arm_logo.jpg) ![](doc/figures/nys_logo.jpg)

PyRI is developed by Rensselaer Polytechnic Institute, Wason Technology, LLC, and contributors.
