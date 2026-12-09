"""Tests of pyri-webui-resources that need no network access"""

import base64
import hashlib
import io
import json
import tarfile
from pathlib import Path, PurePosixPath

import pytest

import pyri.webui_resources as webui_resources
from pyri.webui_resources import install, plugins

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
    data = _npm_tarball(
        {
            "package/dist/a.js": b"a",
            "package/dist/sub/b.js": b"b",
            "package/dist/a.js.map": b"map",
            "package/README.md": b"readme",
            "package/../evil.js": b"evil",
        }
    )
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
    pkg = {
        "name": "@scope/pkg",
        "version": "1.0.0",
        "integrity": _integrity(data),
        "tarball": "https://registry.npmjs.org/@scope/pkg/-/pkg-1.0.0.tgz",
    }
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
    assert pip_args == [
        "--platform",
        "pyemscripten_2026_0_wasm32",
        "--python-version",
        "3.14",
        "--implementation",
        "cp",
        "--abi",
        "cp314",
        "--only-binary=:all:",
    ]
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
    code = cmd[2].replace(
        "from pip._internal.cli.main import main\nsys.exit(main(sys.argv[2:]))\n",
        "print(markers.Marker('sys_platform == \"emscripten\"').evaluate())\n",
    )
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


# -------- declarations (webui_resources.json)


def _npm(name, version="1.0.0", files=("dist/*",), **kw):
    return dict(
        name=name,
        version=version,
        files=list(files),
        tarball=f"https://registry.npmjs.org/{name}/-/{name.split('/')[-1]}-{version}.tgz",
        integrity=f"sha512-{name}-{version}",
        **kw,
    )


def _decl(package, version="1.0", **resources):
    return {
        "package": package,
        "version": version,
        "entry_point": package,
        "file": f"{package}.json",
        "resources": resources,
    }


SERVER = _decl(
    "pyri-webui-server",
    "0.4.0",
    browser_packages=["pyri-webui-browser"],
    pyodide=_npm("pyodide", "314.0.8"),
    npm=[_npm("vue", "2.7.16"), _npm("jquery")],
)


def test_validate_resources():
    plugins.validate_resources({"browser_packages": ["a-browser"], "npm": [_npm("x", note="why")]}, "t")
    for bad, match in [
        ([], "JSON object"),
        ({"other": 1}, "unknown keys"),
        ({"browser_packages": ["a>=1"]}, "package names"),
        ({"npm": [dict(_npm("x"), integrity="")]}, "integrity is missing"),
        ({"npm": [dict(_npm("x"), files=[])]}, "files is missing"),
        ({"npm": [dict(_npm("x"), extra=1)]}, "unknown keys"),
        ({"pyodide": _npm("notpyodide")}, "must be the npm package pyodide"),
    ]:
        with pytest.raises(Exception, match=match):
            plugins.validate_resources(bad, "t")


def test_merge_declarations():
    vision = _decl(
        "pyri-vision",
        "0.4.1",
        browser_packages=["pyri-vision-browser"],
        npm=[_npm("pixi.js", files=["dist/pixi.min.js"]), _npm("jquery", files=["src/*"], exclude=["*.map"])],
    )
    merged = plugins.merge_declarations([SERVER, vision])
    assert merged["pyodide"]["version"] == "314.0.8"
    assert [p["name"] for p in merged["npm"]] == ["jquery", "pixi.js", "vue"]
    jquery = merged["npm"][0]
    assert jquery["declared_by"] == ["pyri-webui-server", "pyri-vision"]
    assert jquery["select"] == [{"files": ["dist/*"], "exclude": []}, {"files": ["src/*"], "exclude": ["*.map"]}]
    # A file is installed if any declaration selects it
    assert install._selected(jquery, "dist/a.js") and install._selected(jquery, "src/a.js")
    assert install._selected(jquery, "dist/a.map") and not install._selected(jquery, "src/a.map")
    assert not install._selected(jquery, "README.md")
    # Browser packages are pinned to the declaring package's version
    assert {k: b["requirement"] for k, b in merged["browser_packages"].items()} == {
        "pyri-webui-browser": "pyri-webui-browser==0.4.0",
        "pyri-vision-browser": "pyri-vision-browser==0.4.1",
    }


def test_merge_declarations_conflicts():
    with pytest.raises(Exception, match="No installed package declares the Pyodide runtime"):
        plugins.merge_declarations([_decl("a", npm=[_npm("x")])])
    with pytest.raises(Exception, match="More than one package declares the Pyodide runtime: pyri-webui-server, b"):
        plugins.merge_declarations([SERVER, _decl("b", pyodide=_npm("pyodide"))])
    with pytest.raises(Exception, match="b needs npm package vue 3.5.0, but pyri-webui-server needs 2.7.16"):
        plugins.merge_declarations([SERVER, _decl("b", npm=[_npm("vue", "3.5.0")])])
    with pytest.raises(Exception, match="different tarball or integrity"):
        plugins.merge_declarations([SERVER, _decl("b", npm=[dict(_npm("vue", "2.7.16"), integrity="sha512-x")])])
    with pytest.raises(
        Exception, match="b needs pyri-webui-browser==2.0, but pyri-webui-server needs pyri-webui-browser==0.4.0"
    ):
        plugins.merge_declarations([SERVER, _decl("b", "2.0", browser_packages=["pyri-webui-browser"])])


def test_find_declarations(tmp_path, monkeypatch):
    from importlib.metadata import EntryPoint

    pkg = tmp_path / "pyri_test_decl_pkg"
    pkg.mkdir()
    # The module must not be imported to read its declarations
    (pkg / "__init__.py").write_text("raise RuntimeError('imported')\n")
    (pkg / "webui_resources.json").write_text(json.dumps({"browser_packages": ["pyri-test-browser"]}))
    monkeypatch.syspath_prepend(str(tmp_path))
    eps = [
        EntryPoint("pyri-test", "pyri_test_decl_pkg", plugins.ENTRY_POINT_GROUP),
        EntryPoint("pyri-test", "pyri_test_decl_pkg", plugins.ENTRY_POINT_GROUP),
    ]
    monkeypatch.setattr(plugins.importlib.metadata, "entry_points", lambda group: eps)
    decls = plugins.find_declarations()
    assert len(decls) == 1
    assert decls[0]["package"] == "pyri-test"
    assert decls[0]["resources"] == {"browser_packages": ["pyri-test-browser"]}
    assert decls[0]["file"] == str(pkg / "webui_resources.json")

    (pkg / "webui_resources.json").write_text("{bad json")
    with pytest.raises(Exception, match="invalid JSON"):
        plugins.find_declarations()
    (pkg / "webui_resources.json").unlink()
    with pytest.raises(Exception, match="webui_resources.json not found in pyri_test_decl_pkg"):
        plugins.find_declarations()
    monkeypatch.setattr(
        plugins.importlib.metadata,
        "entry_points",
        lambda group: [EntryPoint("x", "pyri_test_decl_pkg:attr", plugins.ENTRY_POINT_GROUP)],
    )
    with pytest.raises(Exception, match="must name a module"):
        plugins.find_declarations()


def test_changed_declarations():
    vision = _decl("pyri-vision", "0.4.0", browser_packages=["pyri-vision-browser"])
    manifest = {"plugins": plugins.declarations_summary([SERVER, vision])}
    assert plugins.changed_declarations(manifest, [SERVER, vision]) == []
    assert plugins.changed_declarations({}, [SERVER])[0].endswith("older pyri-webui-install")
    robotics = _decl("pyri-robotics", "0.4.0")
    assert plugins.changed_declarations(manifest, [SERVER, robotics]) == [
        "pyri-robotics 0.4.0 was installed",
        "pyri-vision 0.4.0 was removed",
    ]
    assert plugins.changed_declarations(manifest, [SERVER, dict(vision, version="0.5.0")]) == [
        "pyri-vision changed from version 0.4.0 to 0.5.0"
    ]
    changed = dict(vision, resources={"browser_packages": []})
    assert plugins.changed_declarations(manifest, [SERVER, changed]) == [
        "The webui_resources.json of pyri-vision changed"
    ]


def test_update_resources_file(tmp_path):
    f = tmp_path / "webui_resources.json"
    f.write_text(
        json.dumps(
            {
                "pyodide": {"name": "pyodide", "version": "1.0", "files": ["*"]},
                "npm": [{"name": "x", "version": "2.0", "files": ["dist/*"], "note": "kept"}],
            }
        )
    )
    install.update_resources_file(
        f, registry_dist=lambda name, version: (f"https://t/{name}-{version}.tgz", f"sha512-{name}{version}")
    )
    data = json.loads(f.read_text())
    assert data["pyodide"]["tarball"] == "https://t/pyodide-1.0.tgz"
    assert data["npm"] == [
        {
            "name": "x",
            "version": "2.0",
            "files": ["dist/*"],
            "note": "kept",
            "tarball": "https://t/x-2.0.tgz",
            "integrity": "sha512-x2.0",
        }
    ]


def _cached_npm(downloads, name, version, files):
    """An npm package entry whose tarball is in the downloads directory, for an offline install"""
    data = _npm_tarball({"package/" + k: v for k, v in files.items()})
    pkg = _npm(name, version, files=["*"])
    pkg["integrity"] = _integrity(data)
    downloads.mkdir(parents=True, exist_ok=True)
    cached = downloads / PurePosixPath(pkg["tarball"]).name
    if name.startswith("@"):
        cached = downloads / (name[1:].replace("/", "-") + "-" + version + ".tgz")
    cached.write_bytes(data)
    return pkg


def test_install_runtime_offline(tmp_path):
    static = tmp_path / "static"
    downloads = static / "downloads"
    lock = json.dumps({"info": PYODIDE_INFO}).encode()
    server = _decl(
        "pyri-webui-server",
        "0.4.0",
        pyodide=_cached_npm(downloads, "pyodide", "314.0.8", {"pyodide-lock.json": lock}),
        npm=[
            _cached_npm(downloads, "golden-layout", "2.6.0", {"dist/a.js": b"a"}),
            _cached_npm(downloads, "@scope/pkg", "1.0.0", {"index.js": b"x"}),
        ],
    )
    # Packages no longer declared are removed
    for old in ["old-pkg", "@scope/old", "@gone/pkg"]:
        (static / "deps" / old).mkdir(parents=True)
    info, installed = install.install_runtime(static, plugins.merge_declarations([server]), offline=True)
    assert info == PYODIDE_INFO
    assert installed == {"golden-layout": "2.6.0", "@scope/pkg": "1.0.0"}
    files = sorted(p.relative_to(static / "deps").as_posix() for p in (static / "deps").rglob("*") if p.is_file())
    assert files == ["@scope/pkg/index.js", "golden-layout/dist/a.js", "golden-layout/dist/bundle/umd/golden-layout.js"]
    assert sorted(p.name for p in (static / "deps").iterdir()) == ["@scope", "golden-layout"]


def test_resolve_wheels_declared(tmp_path, monkeypatch):
    """Declared browser packages are added to the packages given, which replace declared ones with the same name"""
    calls = []

    def fake_run(cmd, capture_output, text):
        calls.append(cmd)
        report = Path(cmd[cmd.index("--report") + 1])
        report.write_text(json.dumps({"install": []}))
        return type("R", (), {"returncode": 0, "stdout": "", "stderr": ""})()

    monkeypatch.setattr(install.subprocess, "run", fake_run)
    declared = {"pyri-webui-browser": "pyri-webui-browser==0.4.0", "pyri-vision-browser": "pyri-vision-browser==0.4.0"}
    install.resolve_wheels(["Pyri_Vision_Browser>=0.3", "other"], PYODIDE_INFO, [], tmp_path, declared=declared)
    assert calls[0][-3:] == ["Pyri_Vision_Browser>=0.3", "other", "pyri-webui-browser==0.4.0"]
    with pytest.raises(Exception, match="No browser packages to install"):
        install.resolve_wheels([], PYODIDE_INFO, [], tmp_path, declared={})


def test_read_pyodide_compiled_packages(tmp_path):
    (tmp_path / "pyodide").mkdir()
    lock = {
        "info": PYODIDE_INFO,
        "packages": {
            "numpy": {"name": "numpy", "file_name": "numpy-2.4.6-cp314-cp314-pyemscripten_2026_0_wasm32.whl"},
            "pyyaml": {"name": "PyYAML", "file_name": "pyyaml-6.0.3-cp314-cp314-pyemscripten_2026_0_wasm32.whl"},
            "packaging": {"name": "packaging", "file_name": "packaging-25.0-py3-none-any.whl"},
        },
    }
    (tmp_path / "pyodide" / "pyodide-lock.json").write_text(json.dumps(lock))
    assert install.read_pyodide_compiled_packages(tmp_path) == {"numpy", "pyyaml"}


def test_resolve_wheels_pyodide_compiled_not_built(tmp_path, monkeypatch):
    """A package that only Pyodide's index has is not built from source when pip cannot find it, for example when the
    index is down: building numpy from its sdist runs for a long time and cannot give a wheel for the browser"""
    built = []

    def fake_run(cmd, capture_output, text):
        return type("R", (), {"returncode": 1, "stdout": "", "stderr": "No matching distribution found for NumPy"})()

    monkeypatch.setattr(install.subprocess, "run", fake_run)
    monkeypatch.setattr(install, "_run_pip", lambda args, markers=None: built.append(args))
    with pytest.raises(Exception, match=r"no Pyodide wheel of NumPy .*pypi\.anaconda\.org.*pyemscripten_2026_0_wasm32"):
        install.resolve_wheels(["x"], PYODIDE_INFO, [], tmp_path, pyodide_compiled={"numpy"})
    assert built == []


def test_check_indexes(monkeypatch):
    calls = []

    class Response(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass

    def fake_urlopen(url, timeout):
        calls.append((url, timeout))
        if "down" in url:
            raise install.urllib.error.URLError(TimeoutError("timed out"))
        if "missing" in url:
            raise install.urllib.error.HTTPError(url, 404, "Not Found", {}, None)
        return Response(b"<html>")

    monkeypatch.setattr(install.urllib.request, "urlopen", fake_urlopen)
    install.check_indexes(["https://ok.example/simple", "https://missing.example/simple/"], timeout=5)
    assert calls == [("https://ok.example/simple/", 5), ("https://missing.example/simple/", 5)]
    with pytest.raises(Exception, match=r"not responding: https://down\.example/simple \(timed out\)\. .*--offline"):
        install.check_indexes(["https://ok.example/simple", "https://down.example/simple"])


def test_install_no_deps(tmp_path, monkeypatch):
    # Replaces the wheels of the local packages given in an earlier install; the others stay, no index is used
    static = tmp_path / "static"
    (static / "wheels").mkdir(parents=True)
    old = ["pyri_common-0.5.0-py3-none-any.whl", "numpy-2.2.5-cp314-cp314-pyemscripten_2026_0_wasm32.whl"]
    for w in old:
        (static / "wheels" / w).write_bytes(b"old")
    (static / webui_resources.INSTALL_MANIFEST).write_text(json.dumps({"wheels": old, "deps": {"vue": "2.7.16"}}))
    pkg = tmp_path / "pyri-common"
    pkg.mkdir()

    def fake_build(dirs, out_dir, pip_args):
        out_dir.mkdir(parents=True, exist_ok=True)
        w = out_dir / "pyri_common-0.5.1-py3-none-any.whl"
        w.write_bytes(b"new")
        return {dirs[0]: w}

    monkeypatch.setattr(install, "_build_local_wheels", fake_build)
    monkeypatch.setattr(install, "check_indexes", lambda *a, **k: pytest.fail("an index was used"))
    install.main(["--no-deps", "--static-data-dir", str(static), str(pkg)])
    wheels = sorted(p.name for p in (static / "wheels").iterdir())
    assert wheels == ["numpy-2.2.5-cp314-cp314-pyemscripten_2026_0_wasm32.whl", "pyri_common-0.5.1-py3-none-any.whl"]
    assert (static / "wheels" / "pyri_common-0.5.1-py3-none-any.whl").read_bytes() == b"new"
    manifest = json.loads((static / webui_resources.INSTALL_MANIFEST).read_text())
    assert sorted(manifest["wheels"]) == wheels and manifest["deps"] == {"vue": "2.7.16"}
    # Only local directories, and only over an earlier install
    with pytest.raises(Exception, match="local package directories"):
        install.main(["--no-deps", "--static-data-dir", str(static), "pyri-common"])
    with pytest.raises(Exception, match="earlier install"):
        install.main(["--no-deps", "--static-data-dir", str(tmp_path / "empty"), str(pkg)])
