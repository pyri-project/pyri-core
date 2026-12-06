"""Tests of pyri-webui-resources that need no network access"""

import base64
import hashlib
import io
import json
import tarfile
from pathlib import Path

import pytest

import pyri.webui_resources as webui_resources
from pyri.webui_resources import install

# The info of Pyodide 314.0.8's pyodide-lock.json
PYODIDE_INFO = {"abi_version": "2026_0", "arch": "wasm32", "platform": "emscripten_5_0_3", "python": "3.14.2"}


def _integrity(data):
    return "sha512-" + base64.b64encode(hashlib.sha512(data).digest()).decode("ascii")


def _npm_tarball(files):
    """An npm style tarball: files {path in the package: bytes} under the top level directory "package" """
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def test_webui_deps_pinned():
    deps = webui_resources.read_webui_deps()
    assert deps["pyodide"]["name"] == "pyodide"
    for pkg in [deps["pyodide"]] + deps["npm"]:
        assert pkg["version"], pkg
        assert pkg["files"], pkg
        assert pkg["tarball"].startswith("https://registry.npmjs.org/"), pkg
        assert pkg["integrity"].startswith("sha512-"), pkg


def test_get_static_data_dir(tmp_path, monkeypatch):
    assert webui_resources.get_static_data_dir(tmp_path) == tmp_path
    monkeypatch.setenv("PYRI_WEBUI_STATIC_DATA_DIR", str(tmp_path / "env"))
    assert webui_resources.get_static_data_dir() == tmp_path / "env"
    monkeypatch.delenv("PYRI_WEBUI_STATIC_DATA_DIR")
    assert webui_resources.get_static_data_dir().name == "pyri-webui-server"


def test_read_install_manifest(tmp_path):
    assert webui_resources.read_install_manifest(tmp_path) is None
    manifest = {"pyodide_version": "314.0.8", "wheels": ["a-1.0-py3-none-any.whl"]}
    (tmp_path / webui_resources.INSTALL_MANIFEST).write_text(json.dumps(manifest), encoding="utf-8")
    assert webui_resources.read_install_manifest(tmp_path) == manifest


def test_check_integrity():
    install._check_integrity(b"data", _integrity(b"data"), "test")
    with pytest.raises(Exception, match="Integrity check failed"):
        install._check_integrity(b"other", _integrity(b"data"), "test")


def test_extract_npm_package(tmp_path):
    data = _npm_tarball({
        "package/dist/a.js": b"a",
        "package/dist/sub/b.js": b"b",
        "package/dist/a.js.map": b"map",
        "package/README.md": b"readme",
        "package/../evil.js": b"evil",
    })
    dest = tmp_path / "deps" / "pkg"
    dest.mkdir(parents=True)
    (dest / "old.js").write_bytes(b"old")
    pkg = {"name": "pkg", "files": ["dist/**/*"], "exclude": ["*.map"]}
    assert install._extract_npm_package(pkg, data, dest) == 2
    files = sorted(p.relative_to(dest).as_posix() for p in dest.rglob("*") if p.is_file())
    assert files == ["dist/a.js", "dist/sub/b.js"]
    assert not (tmp_path / "deps" / "evil.js").exists()


def test_extract_npm_package_nothing_selected(tmp_path):
    data = _npm_tarball({"package/README.md": b"readme"})
    with pytest.raises(AssertionError, match="No files selected"):
        install._extract_npm_package({"name": "pkg", "files": ["dist/*"]}, data, tmp_path / "pkg")


def test_download_npm_tarball_offline(tmp_path):
    data = _npm_tarball({"package/index.js": b"x"})
    pkg = {"name": "@scope/pkg", "version": "1.0.0", "integrity": _integrity(data),
           "tarball": "https://registry.npmjs.org/@scope/pkg/-/pkg-1.0.0.tgz"}
    with pytest.raises(Exception, match="not downloaded"):
        install._download_npm_tarball(pkg, tmp_path, offline=True)
    # Scoped packages are cached as <scope>-<name>-<version>.tgz
    cached = tmp_path / "scope-pkg-1.0.0.tgz"
    cached.write_bytes(data)
    assert install._download_npm_tarball(pkg, tmp_path, offline=True) == data
    # A cached tarball that fails the integrity check is removed
    cached.write_bytes(b"corrupt")
    with pytest.raises(Exception, match="not downloaded"):
        install._download_npm_tarball(pkg, tmp_path, offline=True)
    assert not cached.exists()


def test_pyodide_target():
    pip_args, markers, platform_tag, py = install.pyodide_target(PYODIDE_INFO)
    assert platform_tag == "pyemscripten_2026_0_wasm32"
    assert py == "3.14"
    assert pip_args == ["--platform", "pyemscripten_2026_0_wasm32", "--python-version", "3.14", "--implementation",
                        "cp", "--abi", "cp314", "--only-binary=:all:"]
    assert markers["sys_platform"] == "emscripten"
    assert markers["platform_release"] == "5.0.3"
    assert markers["python_full_version"] == "3.14.2"


def test_pip_markers_shim():
    """pip evaluates environment markers for Pyodide, not for this computer"""
    import subprocess
    _, markers, _, _ = install.pyodide_target(PYODIDE_INFO)
    cmd = install._pip_cmd(["--version"], markers)
    out = subprocess.run(cmd, capture_output=True, text=True, check=True).stdout
    assert out.startswith("pip ")
    code = cmd[2].replace("from pip._internal.cli.main import main\nsys.exit(main(sys.argv[2:]))\n",
                          "print(markers.Marker('sys_platform == \"emscripten\"').evaluate())\n")
    out = subprocess.run(cmd[:2] + [code] + cmd[3:], capture_output=True, text=True, check=True).stdout
    assert out.strip() == "True"


def test_unavailable_packages():
    output = """\
ERROR: Could not find a version that satisfies the requirement urdf-parser-py (from versions: none)
ERROR: No matching distribution found for urdf-parser-py
"""
    assert install._unavailable_packages(output) == {"urdf-parser-py"}
    output = """\
ERROR: Cannot install a and b because these package versions have conflicting dependencies.
The following packages have no matching distributions available for your environment:
    pkg-one
    pkg_two
Something else
"""
    assert install._unavailable_packages(output) == {"pkg-one", "pkg_two"}
    assert install._unavailable_packages("Successfully resolved") == set()


def test_download_wheels_local(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    wheel = src / "my_pkg-1.0-py3-none-any.whl"
    wheel.write_bytes(b"wheel")
    wheels_dir = tmp_path / "wheels"
    wheels_dir.mkdir()
    (wheels_dir / "stale-0.1-py3-none-any.whl").write_bytes(b"stale")
    entries = [{"download_info": {"url": wheel.as_uri()}}]
    assert install.download_wheels(entries, wheels_dir) == [wheel.name]
    assert sorted(p.name for p in wheels_dir.iterdir()) == [wheel.name]
    assert (wheels_dir / wheel.name).read_bytes() == b"wheel"


def test_wheel_filename_unquoted():
    entry = {"download_info": {"url": "https://example.invalid/files/a%2Bb-1.0-py3-none-any.whl"}}
    assert install._wheel_filename(entry) == "a+b-1.0-py3-none-any.whl"
