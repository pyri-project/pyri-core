"""The files the PyRI WebUI serves to the browser: the Pyodide runtime, the JavaScript packages, and the wheels of the
Python packages that run in the browser.

pyri-webui-install (pyri.webui_resources.install) puts them in the static data directory, and pyri-webui-server
serves them from there. The directory is self-contained, so it can be copied to a computer with no internet access.

Layout of the static data directory:

    pyodide/            the Pyodide runtime (the npm package)
    deps/<package>/     the JavaScript packages (selected files of the npm packages)
    wheels/             the wheels for the browser
    downloads/          the downloaded npm tarballs, so the installer can run again offline
    webui-install.json  what is installed: see read_install_manifest()
"""

import json
import os
from pathlib import Path

INSTALL_MANIFEST = "webui-install.json"


def get_static_data_dir(static_data_dir=None) -> Path:
    """The static data directory: static_data_dir if given, else the PYRI_WEBUI_STATIC_DATA_DIR environment variable,
    else the user data directory of pyri-webui-server"""
    if static_data_dir is not None:
        return Path(static_data_dir)
    env = os.environ.get("PYRI_WEBUI_STATIC_DATA_DIR")
    if env:
        return Path(env)
    import platformdirs
    return Path(platformdirs.user_data_dir(appname="pyri-webui-server", appauthor="pyri-project", roaming=False))


def read_install_manifest(static_data_dir=None):
    """The install manifest, or None if pyri-webui-install has not run. A dict with:

    pyodide_version, python_version, platform_tag: the Pyodide runtime and the wheel platform it needs
    deps: {npm package name: version}
    wheels: the wheel file names in the wheels directory, for the browser to load
    """
    p = get_static_data_dir(static_data_dir) / INSTALL_MANIFEST
    if not p.is_file():
        return None
    return json.loads(p.read_text(encoding="utf-8"))


def read_webui_deps():
    """The pinned Pyodide runtime and JavaScript packages (webui_deps.json)"""
    import importlib.resources
    return json.loads(importlib.resources.files(__package__).joinpath("webui_deps.json").read_text(encoding="utf-8"))
