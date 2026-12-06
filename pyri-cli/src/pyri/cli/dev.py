import argparse
import subprocess
from pathlib import Path
import sys
import tomllib

def _find_packages_with_keyword(kwd):
    runtime_packages = dict()

    cwd = Path('.').absolute()
    for d in cwd.iterdir():
        toml_path = d / "pyproject.toml"
        if (toml_path).is_file():
            with open(toml_path, "rb") as f:
                py_toml = tomllib.load(f)

            project = py_toml.get("project", {})
            py_name = project.get("name")
            # Not every subfolder is a PyRI package (pyri-integration-tests, the training simulator, ...)
            py_kwds = project.get("keywords", [])

            if kwd in py_kwds:
                runtime_packages[py_name] = d
    print(f"Discovered packages {list(runtime_packages.keys())} for keyword {kwd}")
    return runtime_packages

def dev_install_runtime(args, argv2):

    runtime_packages = _find_packages_with_keyword("pyri-runtime-package")

    subprocess.check_call([sys.executable, "-mpip", "uninstall", "-y"] + list(runtime_packages.keys()))
    subprocess.check_call([sys.executable, "-mpip", "install"] + [f"-e{p}" for p in runtime_packages.values()])

def dev_install_webui(args, argv2):

    webui_packages = _find_packages_with_keyword("pyri-webui-browser-package")
    assert len(webui_packages) > 0, "No webui packages found!"

    # pyri-webui-install installs what the installed packages declare; the workspace's browser packages replace the
    # declared ones with the same name. It runs in a new process, to see the packages --dev-install-runtime just
    # installed.
    subprocess.check_call([sys.executable, "-m", "pyri.webui_resources.install"]
                          + [str(p) for p in webui_packages.values()] + argv2)

def main(args, argv2):

    if args.dev_install_runtime:
        dev_install_runtime(args, argv2)

    if args.dev_install_webui:
        dev_install_webui(args, argv2)
    

    