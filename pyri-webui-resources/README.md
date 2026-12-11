## PyRI Robotics Programming Environment WebUI Resources

The WebUI runs in the browser on [Pyodide](https://pyodide.org). This package installs what the browser loads into
the WebUI static data directory, which `pyri-webui-server` serves:

- the Pyodide runtime (the `pyodide` npm package)
- the JavaScript packages (Vue, Bootstrap, Blockly, Monaco, Golden Layout, ...)
- the wheels of the Python packages that run in the browser, and their dependencies

### What is installed

The installed packages declare what they need in the browser, in a `webui_resources.json` file registered with a
`pyri.webui_resources` entry point. `pyri-webui-install` finds them, merges them, and installs the result:

```toml
# pyproject.toml of pyri-vision
[project.entry-points."pyri.webui_resources"]
pyri-vision = "pyri.vision"            # the Python package containing webui_resources.json
```

```json
{
  "browser_packages": ["pyri-vision-browser"],
  "npm": [
    {"name": "pixi.js", "version": "8.23.0", "files": ["dist/pixi.min.js"],
     "tarball": "https://registry.npmjs.org/pixi.js/-/pixi.js-8.23.0.tgz", "integrity": "sha512-..."}
  ]
}
```

- `browser_packages`: the packages that run in the browser. They are installed at the same version as the package
  that declares them, so the browser and server halves of a plugin always match.
- `npm`: npm packages, installed in `deps/<name>/` and served at `/deps/<name>/`. `files` and `exclude` are globs
  selecting the files to install. Packages that need different versions of the same npm package cannot be installed
  together: `pyri-webui-install` fails and names them.
- `pyodide`: the Pyodide runtime. Only `pyri-webui-server` declares it.

After adding an npm package or changing a version, fill in its tarball URL and integrity hash from the npm registry:

```sh
pyri-webui-install --update-deps src/pyri/vision/webui_resources.json
```

`pyri-webui-server` warns at startup when the installed packages declare something different from what was installed:
run `pyri-webui-install` again after installing, removing or upgrading a plugin.

### Install

```sh
pyri-webui-install
```

installs what the installed packages declare. Packages given on the command line are added, and replace a declared
browser package with the same name. For example, to use local source directories during development:

```sh
pyri-webui-install ../pyri-common ../pyri-webui-browser ../pyri-robotics-browser ../pyri-vision-browser
```

While editing browser packages, `--no-deps` rebuilds only the local package directories given and replaces their
wheels in the earlier install, in seconds and with no package index:

```sh
pyri-webui-install --no-deps ../pyri-common ../pyri-webui-browser
```

It leaves the runtime, the JavaScript packages and the other wheels as they are: run a full install after changing a
package's dependencies or a `webui_resources.json` file.

pip resolves the wheels for Pyodide's Python version and platform (`pyemscripten_2026_0_wasm32` for Pyodide 314). The
Pyodide builds of packages with compiled code come from Pyodide's index (https://pypi.anaconda.org/pyodide/simple);
the rest come from PyPI. Pure Python packages that only have an sdist are built into wheels.

The static data directory is the `--static-data-dir` option, else the `PYRI_WEBUI_STATIC_DATA_DIR` environment
variable, else the user data directory of `pyri-webui-server`. It is self-contained: copy it to a computer with no
internet access, or run `pyri-webui-install --offline` there with the downloaded files.
