"""What the installed packages need in the browser: their webui_resources.json files.

A package declares its browser resources with an entry point in the "pyri.webui_resources" group, naming its Python
package (a module, without an attribute), and a webui_resources.json file in that package:

    [project.entry-points."pyri.webui_resources"]
    pyri-vision = "pyri.vision"

    {
      "browser_packages": ["pyri-vision-browser"],
      "npm": [{"name": "pixi.js", "version": "8.23.0", "files": ["dist/pixi.min.js"],
               "tarball": "https://registry.npmjs.org/...", "integrity": "sha512-..."}]
    }

browser_packages: the packages that run in the browser (Pyodide). They are installed at the version of the declaring
package, so the browser and server halves of a plugin always match.
npm: npm packages, installed in deps/<name>/ of the static data directory and served at /deps/<name>/. files and
exclude select the files to install (globs relative to the package). Each entry may have a "note" (ignored). Run
pyri-webui-install --update-deps <file> to fill in tarball and integrity after changing a version.
pyodide: the Pyodide runtime, an npm package entry. Exactly one package declares it (pyri-webui-server).

The file is found without importing the package, so the installer does not need the package's dependencies.
"""

import importlib.metadata
import importlib.util
import json
import re
from pathlib import Path

ENTRY_POINT_GROUP = "pyri.webui_resources"
RESOURCES_FILE = "webui_resources.json"

_NPM_KEYS = {"name", "version", "files", "exclude", "tarball", "integrity", "note"}


def canonical_name(name: str) -> str:
    """The normalized name of a Python package (PEP 503)"""
    return re.sub(r"[-_.]+", "-", name).lower()


def _resources_file(module: str) -> Path:
    # find_spec imports the parent packages (for "pyri.vision", the "pyri" namespace package) but not the module
    spec = importlib.util.find_spec(module)
    if spec is None:
        raise Exception(f"Module {module} not found")
    if spec.submodule_search_locations:
        dirs = [Path(d) for d in spec.submodule_search_locations]
    else:
        dirs = [Path(spec.origin).parent]
    for d in dirs:
        if (d / RESOURCES_FILE).is_file():
            return d / RESOURCES_FILE
    raise Exception(f"{RESOURCES_FILE} not found in {module} ({', '.join(str(d) for d in dirs)})")


def validate_resources(resources, what):
    """Check the contents of a webui_resources.json file. what names it in the messages."""
    if not isinstance(resources, dict):
        raise Exception(f"{what}: expected a JSON object")
    unknown = set(resources) - {"browser_packages", "npm", "pyodide", "note"}
    if unknown:
        raise Exception(f"{what}: unknown keys {sorted(unknown)}")
    browser_packages = resources.get("browser_packages", [])
    if not isinstance(browser_packages, list) or not all(
        isinstance(p, str) and re.fullmatch(r"[A-Za-z0-9._-]+", p) for p in browser_packages
    ):
        raise Exception(
            f"{what}: browser_packages must be a list of package names (the version is the declaring package's)"
        )
    npm = resources.get("npm", [])
    if not isinstance(npm, list):
        raise Exception(f"{what}: npm must be a list")
    for pkg in npm + ([resources["pyodide"]] if "pyodide" in resources else []):
        if not isinstance(pkg, dict):
            raise Exception(f"{what}: npm packages must be objects")
        name = pkg.get("name", "?")
        unknown = set(pkg) - _NPM_KEYS
        if unknown:
            raise Exception(f"{what}: npm package {name}: unknown keys {sorted(unknown)}")
        for key in ("name", "version", "tarball", "integrity"):
            if not isinstance(pkg.get(key), str) or not pkg[key]:
                raise Exception(
                    f"{what}: npm package {name}: {key} is missing (run pyri-webui-install "
                    f"--update-deps to fill in tarball and integrity)"
                )
        for key in ("files", "exclude"):
            if key in pkg and not (isinstance(pkg[key], list) and all(isinstance(g, str) for g in pkg[key])):
                raise Exception(f"{what}: npm package {name}: {key} must be a list of globs")
        if not pkg.get("files"):
            raise Exception(f"{what}: npm package {name}: files is missing")
    if "pyodide" in resources and resources["pyodide"]["name"] != "pyodide":
        raise Exception(f"{what}: the pyodide entry must be the npm package pyodide")


def find_declarations():
    """The webui_resources.json files of the installed packages, sorted by package name: a list of dicts with
    package (the distribution name), version, entry_point, file and resources"""
    found = {}
    for ep in importlib.metadata.entry_points(group=ENTRY_POINT_GROUP):
        if ep.attr:
            raise Exception(
                f"Entry point {ep.name} = {ep.value} in {ENTRY_POINT_GROUP} must name a module, not an attribute"
            )
        dist = ep.dist
        package = dist.name if dist is not None else ep.name
        key = canonical_name(package)
        if key in found:
            # The same package found twice (in two places on the path): the first one is the one imported
            continue
        f = _resources_file(ep.module)
        what = f"{RESOURCES_FILE} of {package} ({f})"
        try:
            resources = json.loads(f.read_text(encoding="utf-8"))
        except ValueError as e:
            raise Exception(f"{what}: invalid JSON: {e}") from e
        validate_resources(resources, what)
        found[key] = {
            "package": package,
            "version": dist.version if dist is not None else None,
            "entry_point": ep.name,
            "file": str(f),
            "resources": resources,
        }
    return [found[k] for k in sorted(found)]


def _npm_identity(pkg):
    return pkg["version"], pkg["tarball"], pkg["integrity"]


def merge_declarations(declarations):
    """Merge the declarations of find_declarations(). Returns a dict with:

    pyodide: the Pyodide runtime entry
    npm: the npm packages, sorted by name. Each has "select": a list of {files, exclude}, one per declaring package (a
        file is installed if any of them selects it), and "declared_by".
    browser_packages: {canonical name: {"name", "requirement", "declared_by"}}

    Raises an exception, naming the packages, if they need different versions of the same npm or browser package, or
    if not exactly one declares Pyodide."""
    pyodide = [d for d in declarations if "pyodide" in d["resources"]]
    if not pyodide:
        raise Exception(
            f"No installed package declares the Pyodide runtime in its {RESOURCES_FILE}. Is "
            f"pyri-webui-server installed?"
        )
    if len(pyodide) > 1:
        raise Exception(
            f"More than one package declares the Pyodide runtime: {', '.join(d['package'] for d in pyodide)}"
        )
    pyodide_entry = dict(pyodide[0]["resources"]["pyodide"], declared_by=[pyodide[0]["package"]])

    npm = {}
    for d in declarations:
        for pkg in d["resources"].get("npm", []):
            select = {"files": pkg["files"], "exclude": pkg.get("exclude", [])}
            m = npm.get(pkg["name"])
            if m is None:
                npm[pkg["name"]] = {
                    "name": pkg["name"],
                    "version": pkg["version"],
                    "tarball": pkg["tarball"],
                    "integrity": pkg["integrity"],
                    "select": [select],
                    "declared_by": [d["package"]],
                }
                continue
            if _npm_identity(m) != _npm_identity(pkg):
                raise Exception(
                    f"{d['package']} needs npm package {pkg['name']} {pkg['version']}, but "
                    f"{', '.join(m['declared_by'])} needs {m['version']}"
                    + (" (with a different tarball or integrity)" if m["version"] == pkg["version"] else "")
                    + ". Only one version can be installed."
                )
            m["select"].append(select)
            m["declared_by"].append(d["package"])

    browser = {}
    for d in declarations:
        for name in d["resources"].get("browser_packages", []):
            key = canonical_name(name)
            requirement = f"{name}=={d['version']}" if d["version"] else name
            b = browser.get(key)
            if b is None:
                browser[key] = {"name": name, "requirement": requirement, "declared_by": [d["package"]]}
                continue
            if b["requirement"] != requirement:
                raise Exception(
                    f"{d['package']} needs {requirement}, but {', '.join(b['declared_by'])} needs {b['requirement']}"
                )
            b["declared_by"].append(d["package"])

    return {"pyodide": pyodide_entry, "npm": [npm[k] for k in sorted(npm)], "browser_packages": browser}


def declarations_summary(declarations):
    """What the install manifest records about the declarations, to see later whether they changed:
    {package: {"version", "resources"}}"""
    return {d["package"]: {"version": d["version"], "resources": d["resources"]} for d in declarations}


def changed_declarations(manifest, declarations=None):
    """Messages about the differences between the packages declaring browser resources now and when
    pyri-webui-install ran (manifest: read_install_manifest()). Empty if nothing changed."""
    if declarations is None:
        declarations = find_declarations()
    installed = manifest.get("plugins")
    if installed is None:
        return ["The WebUI static data directory was set up by an older pyri-webui-install"]
    now = declarations_summary(declarations)
    msgs = []
    for p in sorted(set(now) - set(installed)):
        msgs.append(f"{p} {now[p]['version']} was installed")
    for p in sorted(set(installed) - set(now)):
        msgs.append(f"{p} {installed[p]['version']} was removed")
    for p in sorted(set(now) & set(installed)):
        if now[p]["version"] != installed[p]["version"]:
            msgs.append(f"{p} changed from version {installed[p]['version']} to {now[p]['version']}")
        elif now[p]["resources"] != installed[p]["resources"]:
            msgs.append(f"The {RESOURCES_FILE} of {p} changed")
    return msgs
