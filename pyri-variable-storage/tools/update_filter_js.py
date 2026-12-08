"""Download mingo, the JavaScript library the variable change filters run in QuickJS, and vendor it into
src/pyri/variable_storage/filter_js.

    python tools/update_filter_js.py

The package comes from the npm registry tarball, so Node.js and npm are not needed. The tarball is checked against
the registry's sha512 integrity hash. Change the version below to update. Keep it the same as the version
robotraconteur_mcp uses, so a filter behaves the same in both.
"""

import base64
import hashlib
import io
import json
import shutil
import tarfile
import urllib.request
from pathlib import Path

# npm package -> (version, {file in the package: file in filter_js})
PACKAGES = {
    "mingo": (
        "7.2.7",
        {
            "package/dist/mingo.min.js": "mingo.min.js",
            "package/LICENSE": "LICENSE-mingo.txt",
        },
    ),
}

OUT_DIR = Path(__file__).resolve().parent.parent / "src" / "pyri" / "variable_storage" / "filter_js"


def _get(url):
    with urllib.request.urlopen(url, timeout=60) as r:
        return r.read()


def main():
    versions = {}
    for name, (version, files) in PACKAGES.items():
        meta = json.loads(_get(f"https://registry.npmjs.org/{name}/{version}"))
        tarball = _get(meta["dist"]["tarball"])
        algo, expected = meta["dist"]["integrity"].split("-", 1)
        assert algo == "sha512", f"{name}: unexpected integrity algorithm {algo}"
        actual = base64.b64encode(hashlib.sha512(tarball).digest()).decode()
        if actual != expected:
            raise RuntimeError(f"{name} {version}: the tarball does not match the registry integrity hash")
        with tarfile.open(fileobj=io.BytesIO(tarball), mode="r:gz") as tar:
            for src, dest in files.items():
                out = OUT_DIR / dest
                out.parent.mkdir(parents=True, exist_ok=True)
                with tar.extractfile(src) as f, open(out, "wb") as o:
                    shutil.copyfileobj(f, o)
        versions[name] = version
        print(f"{name} {version}: {len(files)} files")
    (OUT_DIR / "versions.json").write_text(json.dumps(versions, indent=2) + "\n")


if __name__ == "__main__":
    main()
