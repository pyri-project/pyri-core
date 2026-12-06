"""Update src/pyri/webui_resources/webui_deps.json, the pinned Pyodide runtime and JavaScript packages of the WebUI.

Edit the versions below, then run: python tools/update_webui_deps.py

The tarball URL and sha512 integrity of each package come from the npm registry. pyri-webui-install downloads the
tarballs and checks the integrity, so the WebUI gets exactly these files.
"""

import json
import urllib.request
from pathlib import Path

REGISTRY = "https://registry.npmjs.org"

# The Pyodide runtime. The wheels for the browser must match its Python version and platform (from its
# pyodide-lock.json), so changing it can change the wheels pyri-webui-install selects.
PYODIDE = {"name": "pyodide", "version": "314.0.8", "files": ["*"],
           "exclude": ["*.d.ts", "*.map", "console*.html", "README.md"]}

# name, version, and the files to install (globs relative to the package). The WebUI uses Vue 2, BootstrapVue 2 and Bootstrap 4,
# so these are the newest releases that work with them: vue 2.7 is the last Vue 2, bootstrap 4.6 the last Bootstrap 4
# (BootstrapVue 2.23 needs ^4.6.1), and bootstrap-table 1.22 the last with a Vue 2 component (1.23 is Vue 3 only).
NPM_PACKAGES = [
    {"name": "@fortawesome/fontawesome-free", "version": "5.15.4", "files": ["css/**/*", "webfonts/**/*"]},
    {"name": "blockly", "version": "13.5.0", "files": ["blockly.min.js", "media/**/*"]},
    {"name": "bootstrap", "version": "4.6.2", "files": ["dist/**/*"]},
    {"name": "bootstrap-table", "version": "1.22.6", "files": ["dist/*", "dist/extensions/**/*"]},
    {"name": "bootstrap-vue", "version": "2.23.1", "files": ["dist/*"]},
    {"name": "cropperjs", "version": "1.5.11", "files": ["dist/**/*"]},
    {"name": "golden-layout", "version": "2.6.0", "files": ["dist/**/*"]},
    {"name": "jquery", "version": "3.8.0", "files": ["dist/*"]},
    {"name": "pixi.js", "version": "8.23.0", "files": ["dist/pixi.min.js"]},
    {"name": "monaco-editor", "version": "0.34.1", "files": ["dev/**/*"]},
    {"name": "vue", "version": "2.7.16", "files": ["dist/*"]},
]


def registry_dist(name, version):
    with urllib.request.urlopen(f"{REGISTRY}/{name}/{version}") as f:
        dist = json.load(f)["dist"]
    return dist["tarball"], dist["integrity"]


def main():
    out = {"pyodide": None, "npm": []}
    for p in [PYODIDE] + NPM_PACKAGES:
        tarball, integrity = registry_dist(p["name"], p["version"])
        entry = dict(p, tarball=tarball, integrity=integrity)
        print(f"{p['name']} {p['version']}: {integrity}")
        if p is PYODIDE:
            out["pyodide"] = entry
        else:
            out["npm"].append(entry)

    path = Path(__file__).parent.parent / "src" / "pyri" / "webui_resources" / "webui_deps.json"
    path.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {path}")


if __name__ == "__main__":
    main()
