## PyRI Open Source Teach Pendant WebUI Resources

The WebUI runs in the browser on [Pyodide](https://pyodide.org). This package installs what the browser loads into
the WebUI static data directory, which `pyri-webui-server` serves:

- the Pyodide runtime (the `pyodide` npm package)
- the JavaScript packages (Vue, Bootstrap, Blockly, Monaco, Golden Layout, ...)
- the wheels of the Python packages that run in the browser, and their dependencies

The Pyodide and JavaScript package versions are pinned, with their npm integrity hashes, in
`src/pyri/webui_resources/webui_deps.json`. To change them, edit and run `tools/update_webui_deps.py`.

### Install

```sh
pyri-webui-install
```

installs `pyri-webui-browser`, `pyri-robotics-browser` and `pyri-vision-browser` and their dependencies. To install
other packages, or local source directories:

```sh
pyri-webui-install ../pyri-common ../pyri-webui-browser ../pyri-robotics-browser ../pyri-vision-browser my-plugin-browser
```

pip resolves the wheels for Pyodide's Python version and platform (`pyemscripten_2026_0_wasm32` for Pyodide 314). The
Pyodide builds of packages with compiled code come from Pyodide's index (https://pypi.anaconda.org/pyodide/simple);
the rest come from PyPI. Pure Python packages that only have an sdist are built into wheels.

The static data directory is the `--static-data-dir` option, else the `PYRI_WEBUI_STATIC_DATA_DIR` environment
variable, else the user data directory of `pyri-webui-server`. It is self-contained: copy it to a computer with no
internet access, or run `pyri-webui-install --offline` there with the downloaded files.
