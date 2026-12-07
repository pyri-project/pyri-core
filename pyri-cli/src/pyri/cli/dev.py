import argparse
import subprocess
from pathlib import Path
import sys
import tomllib


def _package_dirs(workspace):
    """The folders that may hold a package: the subfolders of the workspace (the repositories) and their subfolders
    (the packages of a repository with several, such as pyri-core). Hidden folders and the venv are skipped."""

    def subdirs(d):
        return sorted(p for p in d.iterdir() if p.is_dir() and not p.name.startswith(".") and p.name != "venv")

    dirs = []
    for repo in subdirs(workspace):
        dirs.append(repo)
        if not (repo / "pyproject.toml").is_file():
            dirs.extend(subdirs(repo))
    return dirs


def _find_packages_with_keyword(kwd):
    runtime_packages = dict()

    for d in _package_dirs(Path(".").absolute()):
        toml_path = d / "pyproject.toml"
        if (toml_path).is_file():
            with open(toml_path, "rb") as f:
                py_toml = tomllib.load(f)

            project = py_toml.get("project", {})
            py_name = project.get("name")
            # Not every subfolder is a PyRI package (pyri-integration-tests, the training simulator, ...)
            py_kwds = project.get("keywords", [])

            if kwd in py_kwds:
                if py_name in runtime_packages:
                    raise SystemExit(
                        f"Package {py_name} is in two folders: {runtime_packages[py_name]} and {d}. The "
                        f"workspace may have an old clone of a repository that was merged into "
                        f"another (see pyri.repos in pyri-core): remove the old clone."
                    )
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
    subprocess.check_call(
        [sys.executable, "-m", "pyri.webui_resources.install"] + [str(p) for p in webui_packages.values()] + argv2
    )


def main(args, argv2):

    if args.dev_install_runtime:
        dev_install_runtime(args, argv2)

    if args.dev_install_webui:
        dev_install_webui(args, argv2)
