"""Download the JavaScript the Blockly compiler runs in QuickJS, and vendor it into src/pyri/sandbox/blockly_js.

    python tools/update_blockly_js.py

The packages come from the npm registry tarballs, so Node.js and npm are not needed. Each tarball is checked against
the registry's sha512 integrity hash. Change the versions below to update.
"""

import base64
import hashlib
import io
import json
import shutil
import tarfile
import urllib.request
from pathlib import Path

# npm package -> (version, {file in the package: file in blockly_js})
PACKAGES = {
    "blockly": (
        "13.5.0",
        {
            "package/blockly_compressed.js": "blockly_compressed.js",
            "package/blocks_compressed.js": "blocks_compressed.js",
            "package/python_compressed.js": "python_compressed.js",
            "package/msg/en.js": "msg_en.js",
            "package/LICENSE": "LICENSE-blockly.txt",
        },
    ),
    "@xmldom/xmldom": (
        "0.9.12",
        {
            "package/lib/conventions.js": "xmldom/conventions.js",
            "package/lib/dom.js": "xmldom/dom.js",
            "package/lib/dom-parser.js": "xmldom/dom-parser.js",
            "package/lib/entities.js": "xmldom/entities.js",
            "package/lib/errors.js": "xmldom/errors.js",
            "package/lib/grammar.js": "xmldom/grammar.js",
            "package/lib/index.js": "xmldom/index.js",
            "package/lib/sax.js": "xmldom/sax.js",
            "package/LICENSE": "LICENSE-xmldom.txt",
        },
    ),
}

OUT_DIR = Path(__file__).resolve().parent.parent / "src" / "pyri" / "sandbox" / "blockly_js"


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
