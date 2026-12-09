"""pyri-webui-install: put the Pyodide runtime, the JavaScript packages, and the browser wheels in the WebUI static
data directory.

    pyri-webui-install [options] [packages ...] [-- pip options]
    pyri-webui-install --update-deps webui_resources.json

What to install comes from the installed packages: each declares the browser packages and the npm packages it needs in
a webui_resources.json file (see pyri.webui_resources.plugins). The browser packages are installed at the version of
the package that declares them.

packages: more Python packages for the browser, as pip requirements or local directories. They replace a declared
browser package with the same name, for example a local directory of pyri-vision-browser during development. Their
dependencies are included. Local directories are built into wheels. Options after -- are passed to pip, for example
--find-links.

--no-deps rebuilds only the local package directories given and replaces their wheels in an earlier install, keeping
the runtime, the JavaScript packages and the other wheels; no package index is used. Use it while editing browser
packages; run a full install after changing their dependencies or a webui_resources.json file.

The wheels are resolved by pip for Pyodide's Python version and platform. The Pyodide builds of packages with
compiled code (numpy, PyYAML, ...) come from Pyodide's package index on anaconda.org; Robot Raconteur and the pure
Python packages come from PyPI.
"""

import argparse
import base64
import fnmatch
import hashlib
import io
import json
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path, PurePosixPath

from . import INSTALL_MANIFEST, get_static_data_dir
from .plugins import canonical_name, declarations_summary, find_declarations, merge_declarations, validate_resources

PYODIDE_INDEX_URL = "https://pypi.anaconda.org/pyodide/simple"
PYPI_INDEX_URL = "https://pypi.org/simple"

# pip evaluates environment markers (sys_platform == "emscripten", ...) for the computer it runs on, even with
# --platform. This runs pip with the markers of the Pyodide runtime instead (argv[1]: the marker environment, JSON).
_PIP_WITH_MARKERS = """
import json, sys
env = json.loads(sys.argv[1])
import pip._vendor.packaging.markers as markers
markers.default_environment = lambda: dict(env)
from pip._internal.cli.main import main
sys.exit(main(sys.argv[2:]))
"""


def _log(msg):
    print(msg, flush=True)


# -------- npm packages


def _check_integrity(data, integrity, what):
    algo, _, expected = integrity.partition("-")
    assert algo in ("sha512", "sha384", "sha256"), f"Unsupported integrity {integrity} for {what}"
    actual = base64.b64encode(hashlib.new(algo, data).digest()).decode("ascii")
    if actual != expected:
        raise Exception(f"Integrity check failed for {what}: expected {integrity}, got {algo}-{actual}")


def _download_npm_tarball(pkg, downloads_dir: Path, offline):
    """The tarball bytes, from downloads_dir if downloaded before, checked against the pinned integrity"""
    what = f"{pkg['name']} {pkg['version']}"
    cached = downloads_dir / PurePosixPath(urllib.parse.urlparse(pkg["tarball"]).path).name
    if pkg["name"].startswith("@"):
        cached = cached.with_name(pkg["name"][1:].replace("/", "-") + "-" + pkg["version"] + ".tgz")
    if cached.is_file():
        data = cached.read_bytes()
        try:
            _check_integrity(data, pkg["integrity"], what)
            return data
        except Exception:
            cached.unlink()
    if offline:
        raise Exception(f"{what} is not downloaded, and --offline was given")
    _log(f"Downloading {what}")
    with urllib.request.urlopen(pkg["tarball"]) as f:
        data = f.read()
    _check_integrity(data, pkg["integrity"], what)
    downloads_dir.mkdir(parents=True, exist_ok=True)
    cached.write_bytes(data)
    return data


def _match(path, globs):
    # fnmatch's * also matches /, so "dist/**/*" and "dist/*" both match files under dist
    return any(fnmatch.fnmatchcase(path, g) or fnmatch.fnmatchcase(path, g.replace("**/", "")) for g in globs)


def _selected(pkg, path):
    """Whether a file of the npm package is installed. pkg has files and exclude, or (merged from several declarations)
    select: a list of {files, exclude}, of which any may select the file."""
    selections = pkg.get("select") or [{"files": pkg["files"], "exclude": pkg.get("exclude", [])}]
    return any(_match(path, s["files"]) and not _match(path, s.get("exclude", [])) for s in selections)


def _extract_npm_package(pkg, data, dest: Path):
    """Extract the package's selected files (see _selected) to dest, replacing it"""
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    dest_resolved = dest.resolve()
    count = 0
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
        for m in tar.getmembers():
            if not m.isfile():
                continue
            parts = PurePosixPath(m.name).parts
            # npm tarballs put the package in one top level directory, usually "package"
            rel = PurePosixPath(*parts[1:]) if len(parts) > 1 else None
            if rel is None or ".." in rel.parts:
                continue
            rel_s = str(rel)
            if not _selected(pkg, rel_s):
                continue
            target = dest.joinpath(*rel.parts)
            assert target.resolve().is_relative_to(dest_resolved), f"Invalid path in {pkg['name']}: {m.name}"
            target.parent.mkdir(parents=True, exist_ok=True)
            with tar.extractfile(m) as src, open(target, "wb") as out:
                shutil.copyfileobj(src, out)
            count += 1
    assert count > 0, f"No files selected from {pkg['name']}"
    return count


def install_runtime(static_dir: Path, deps, offline=False):
    """Install the Pyodide runtime and the JavaScript packages (deps: merge_declarations()). Returns (pyodide lock info,
    {name: version})."""
    downloads = static_dir / "downloads"

    pyodide = deps["pyodide"]
    n = _extract_npm_package(pyodide, _download_npm_tarball(pyodide, downloads, offline), static_dir / "pyodide")
    _log(f"Installed Pyodide {pyodide['version']} ({n} files)")

    installed = {}
    for pkg in deps["npm"]:
        n = _extract_npm_package(
            pkg, _download_npm_tarball(pkg, downloads, offline), static_dir.joinpath("deps", *pkg["name"].split("/"))
        )
        installed[pkg["name"]] = pkg["version"]
        _log(f"Installed {pkg['name']} {pkg['version']} ({n} files, for {', '.join(pkg['declared_by'])})")

    # The JavaScript packages that are no longer declared
    deps_dir = static_dir / "deps"
    if deps_dir.is_dir():
        wanted = {tuple(name.split("/")) for name in installed}
        for d in sorted(deps_dir.iterdir()):
            names = [(d.name,)] if not d.name.startswith("@") else [(d.name, s.name) for s in d.iterdir()]
            for name in names:
                if name not in wanted:
                    shutil.rmtree(deps_dir.joinpath(*name))
                    _log(f"Removed {'/'.join(name)}")
            if d.name.startswith("@") and not any(d.iterdir()):
                d.rmdir()

    # golden-layout 2.6.0 has no UMD bundle on npm, so this package has one
    if "golden-layout" in installed:
        import importlib.resources

        gl = importlib.resources.files(__package__).joinpath("files", "golden-layout.js").read_bytes()
        gl_dest = static_dir / "deps" / "golden-layout" / "dist" / "bundle" / "umd" / "golden-layout.js"
        gl_dest.parent.mkdir(parents=True, exist_ok=True)
        gl_dest.write_bytes(gl)

    return read_pyodide_info(static_dir), installed


def _read_pyodide_lock(static_dir: Path):
    return json.loads((static_dir / "pyodide" / "pyodide-lock.json").read_text(encoding="utf-8"))


def read_pyodide_info(static_dir: Path):
    return _read_pyodide_lock(static_dir)["info"]


def read_pyodide_compiled_packages(static_dir: Path):
    """The canonical names of the packages Pyodide builds with compiled code (numpy, PyYAML, ...). Their wheels for the
    browser come only from Pyodide's package index: they cannot be built here."""
    packages = _read_pyodide_lock(static_dir)["packages"]
    return {canonical_name(p["name"]) for p in packages.values() if not p["file_name"].endswith("-none-any.whl")}


# -------- wheels


def pyodide_target(info):
    """pip target options and marker environment for the Pyodide runtime, from its pyodide-lock.json info"""
    py_full = info["python"]
    py = ".".join(py_full.split(".")[:2])
    platform_tag = f"pyemscripten_{info['abi_version']}_{info['arch']}"
    abi = "cp" + py.replace(".", "")
    emscripten_version = info["platform"].removeprefix("emscripten_").replace("_", ".")
    markers = {
        "implementation_name": "cpython",
        "implementation_version": py_full,
        "os_name": "posix",
        "platform_machine": info["arch"],
        "platform_release": emscripten_version,
        "platform_system": "Emscripten",
        "platform_version": "#1",
        "python_full_version": py_full,
        "platform_python_implementation": "CPython",
        "python_version": py,
        "sys_platform": "emscripten",
    }
    pip_args = [
        "--platform",
        platform_tag,
        "--python-version",
        py,
        "--implementation",
        "cp",
        "--abi",
        abi,
        "--only-binary=:all:",
    ]
    return pip_args, markers, platform_tag, py


def check_indexes(urls, timeout=20):
    """Raise an exception naming the package indexes that do not respond within timeout seconds. pip waits on an index
    that does not respond, with no output, for minutes."""
    failed = []
    for url in urls:
        try:
            with urllib.request.urlopen(url.rstrip("/") + "/", timeout=timeout) as f:
                f.read(1)
        except urllib.error.HTTPError:
            pass  # The server responded
        except Exception as e:
            reason = getattr(e, "reason", None) or e
            failed.append(f"{url} ({reason})")
    if failed:
        raise Exception(
            "These package indexes are not responding: "
            + ", ".join(failed)
            + ". Try again later, or install without them: --offline, with the wheels from an earlier install given "
            "to pip (-- --find-links DIR)"
        )


def _pip_cmd(args, markers=None):
    if markers is None:
        return [sys.executable, "-m", "pip"] + args
    return [sys.executable, "-c", _PIP_WITH_MARKERS, json.dumps(markers)] + args


def _run_pip(args, markers=None):
    subprocess.check_call(_pip_cmd(args, markers))


def _unavailable_packages(pip_output):
    """The packages pip found no usable distribution for (with only sdists, for example)"""
    names = set()
    lines = pip_output.splitlines()
    for i, line in enumerate(lines):
        m = re.search(r"No matching distribution found for ([A-Za-z0-9._-]+)", line)
        if m:
            names.add(m.group(1))
        if "no matching distributions available for your environment" in line:
            for line2 in lines[i + 1 :]:
                if not line2.startswith(" ") or not line2.strip():
                    break
                names.add(line2.strip())
    return names


def _build_local_wheels(dirs, out_dir: Path, pip_args):
    """Build wheels of local package directories. Returns {directory: wheel path}."""
    ret = {}
    for d in dirs:
        before = set(out_dir.glob("*.whl"))
        _log(f"Building wheel of {d}")
        _run_pip(["wheel", "--no-deps", "--wheel-dir", str(out_dir), str(d.resolve())] + pip_args)
        new = set(out_dir.glob("*.whl")) - before
        assert len(new) == 1, f"Expected one wheel from {d}, got {new}"
        wheel = new.pop()
        assert wheel.name.endswith("-none-any.whl"), f"{wheel.name} is not a pure Python wheel"
        ret[d] = wheel
    return ret


def _requirement_name(req):
    m = re.match(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)", req)
    return canonical_name(m.group(1)) if m else None


def resolve_wheels(
    packages,
    info,
    pip_args,
    work_dir: Path,
    index_url=None,
    extra_index_urls=None,
    declared=None,
    pyodide_compiled=(),
):
    """Resolve packages and their dependencies for the Pyodide runtime. declared: {canonical name: requirement} of
    the declared browser packages; a package in packages with the same name replaces the declared one.
    pyodide_compiled: the canonical names of the packages that only come from Pyodide's index (see
    read_pyodide_compiled_packages); they are never built from source. Returns pip's install report entries."""
    target_args, markers, _, _ = pyodide_target(info)

    reqs = []
    given = set()
    local_dirs = [Path(p) for p in packages if Path(p).is_dir()]
    local_wheels = _build_local_wheels(local_dirs, work_dir / "local", pip_args) if local_dirs else {}
    for p in packages:
        if Path(p).is_dir():
            wheel = local_wheels[Path(p)]
            name = wheel.name.split("-")[0]
            reqs.append(f"{name} @ {wheel.resolve().as_uri()}")
            given.add(canonical_name(name))
        else:
            reqs.append(p)
            given.add(_requirement_name(p))
    for name, req in (declared or {}).items():
        if name not in given:
            reqs.append(req)
    if not reqs:
        raise Exception("No browser packages to install: no installed package declares any, and none were given")

    if index_url is None:
        index_url = PYODIDE_INDEX_URL
    if extra_index_urls is None:
        extra_index_urls = [PYPI_INDEX_URL]
    index_args = ["--index-url", index_url]
    for u in extra_index_urls:
        index_args += ["--extra-index-url", u]

    # Packages with only an sdist on the indexes are built into wheels here, if they are pure Python
    sdist_dir = work_dir / "sdist"
    sdist_dir.mkdir(parents=True, exist_ok=True)
    built = set()
    report = work_dir / "report.json"
    # The packages pip cannot find are read from its output, so it must not be quiet
    resolve_args = [a for a in pip_args if a not in ("-q", "--quiet", "-qq", "-qqq")]
    while True:
        cmd = _pip_cmd(
            ["install", "--dry-run", "--ignore-installed", "--report", str(report)]
            + target_args
            + index_args
            + ["--find-links", str(sdist_dir)]
            + resolve_args
            + reqs,
            markers,
        )
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode == 0:
            return json.loads(report.read_text(encoding="utf-8"))["install"]
        unavailable = _unavailable_packages(res.stdout + res.stderr) - built
        if not unavailable:
            sys.stderr.write(res.stdout + res.stderr)
            raise Exception("Could not resolve the browser wheels (pip output above)")
        compiled = sorted(n for n in unavailable if canonical_name(n) in pyodide_compiled)
        if compiled:
            sys.stderr.write(res.stdout + res.stderr)
            raise Exception(
                f"pip found no Pyodide wheel of {', '.join(compiled)} (pip output above). Pyodide builds "
                f"{'these packages' if len(compiled) > 1 else 'this package'} itself, and the wheels come from its "
                f"package index ({index_url}): check that the index is reachable and has them for "
                f"{target_args[1]}"
            )
        for name in sorted(unavailable):
            _log(f"{name} has no wheel for Pyodide; building it from source")
            before = set(sdist_dir.glob("*.whl"))
            try:
                _run_pip(["wheel", "--no-deps", "--wheel-dir", str(sdist_dir)] + index_args + pip_args + [name])
            except subprocess.CalledProcessError:
                sys.stderr.write(res.stdout + res.stderr)
                raise Exception(f"Could not build {name}, which has no wheel for Pyodide")
            for w in set(sdist_dir.glob("*.whl")) - before:
                if not w.name.endswith("-none-any.whl"):
                    w.unlink()
                    raise Exception(f"{name} has compiled code and no wheel for Pyodide")
            built.add(name)


def _wheel_filename(entry):
    return urllib.parse.unquote(PurePosixPath(urllib.parse.urlparse(entry["download_info"]["url"]).path).name)


def download_wheels(install, wheels_dir: Path):
    """Download (or copy, for local files) the resolved wheels to wheels_dir, checking the hashes pip reports, and
    remove other wheels. Returns the wheel file names."""
    wheels_dir.mkdir(parents=True, exist_ok=True)
    names = []
    for entry in install:
        info = entry["download_info"]
        url = info["url"]
        name = _wheel_filename(entry)
        assert name.endswith(".whl"), f"Not a wheel: {url}"
        dest = wheels_dir / name
        hashes = info.get("archive_info", {}).get("hashes", {})
        expected = hashes.get("sha256")
        if url.startswith("file:"):
            src = Path(urllib.request.url2pathname(urllib.parse.urlparse(url).path))
            shutil.copyfile(src, dest)
        elif not (dest.is_file() and expected and hashlib.sha256(dest.read_bytes()).hexdigest() == expected):
            _log(f"Downloading {name}")
            with urllib.request.urlopen(url) as f:
                data = f.read()
            if expected and hashlib.sha256(data).hexdigest() != expected:
                raise Exception(f"Hash mismatch for {url}")
            dest.write_bytes(data)
        names.append(name)
    for w in wheels_dir.glob("*.whl"):
        if w.name not in names:
            w.unlink()
    return names


def install_no_deps(static_data_dir=None, packages=None, pip_args=()):
    """Rebuild the wheels of local package directories and replace them in an earlier install. Nothing else changes:
    no runtime, JavaScript packages or dependencies are installed, and no package index is used."""
    static_dir = get_static_data_dir(static_data_dir)
    manifest_path = static_dir / INSTALL_MANIFEST
    wheels_dir = static_dir / "wheels"
    if not manifest_path.is_file() or not wheels_dir.is_dir():
        raise Exception(f"--no-deps updates an earlier install, and {static_dir} has none: install without --no-deps")
    dirs = [Path(p) for p in packages or []]
    not_dirs = [str(p) for p in dirs if not p.is_dir()]
    if not_dirs:
        raise Exception(f"--no-deps takes local package directories: {', '.join(not_dirs)} isn't one")
    if not dirs:
        raise Exception("--no-deps needs the local package directories to rebuild")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    names = list(manifest.get("wheels") or [w.name for w in wheels_dir.glob("*.whl")])
    with tempfile.TemporaryDirectory() as tmp:
        built = _build_local_wheels(dirs, Path(tmp), list(pip_args))
        for wheel in built.values():
            name = canonical_name(wheel.name.split("-")[0])
            for old in [n for n in names if canonical_name(n.split("-")[0]) == name]:
                names.remove(old)
                if old != wheel.name:
                    (wheels_dir / old).unlink(missing_ok=True)
            shutil.copyfile(wheel, wheels_dir / wheel.name)
            names.append(wheel.name)
            _log(f"  {wheel.name}")
    manifest["wheels"] = names
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    _log(f"Replaced {len(dirs)} wheels in {static_dir} (dependencies not updated)")
    return manifest


def install(
    static_data_dir=None,
    packages=None,
    pip_args=(),
    skip_runtime=False,
    skip_wheels=False,
    offline=False,
    index_url=None,
    extra_index_urls=None,
):
    static_dir = get_static_data_dir(static_data_dir)
    static_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = static_dir / INSTALL_MANIFEST
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.is_file() else {}

    declarations = find_declarations()
    for d in declarations:
        _log(f"{d['package']} {d['version']}: {d['file']}")
    merged = merge_declarations(declarations)

    if not skip_runtime:
        info, deps = install_runtime(static_dir, merged, offline=offline)
        manifest["deps"] = deps
    else:
        info = read_pyodide_info(static_dir)

    _, _, platform_tag, py = pyodide_target(info)
    manifest["pyodide_version"] = merged["pyodide"]["version"]
    manifest["python_version"] = info["python"]
    manifest["platform_tag"] = platform_tag

    if not skip_wheels:
        pip_args = list(pip_args)
        if offline:
            pip_args.append("--no-index")
        else:
            check_indexes([index_url or PYODIDE_INDEX_URL] + (extra_index_urls or [PYPI_INDEX_URL]))
        with tempfile.TemporaryDirectory() as tmp:
            declared = {k: b["requirement"] for k, b in merged["browser_packages"].items()}
            entries = resolve_wheels(
                packages or [],
                info,
                pip_args,
                Path(tmp),
                index_url,
                extra_index_urls,
                declared,
                read_pyodide_compiled_packages(static_dir),
            )
            manifest["wheels"] = download_wheels(entries, static_dir / "wheels")
        for w in manifest["wheels"]:
            _log(f"  {w}")
        _log(f"Installed {len(manifest['wheels'])} wheels for Python {py} ({platform_tag})")

    if not skip_runtime and not skip_wheels:
        # What the installed packages declared, so pyri-webui-server can tell when it changes
        manifest["plugins"] = declarations_summary(declarations)
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    _log(f"WebUI static data directory: {static_dir}")
    return manifest


# -------- updating a webui_resources.json file

NPM_REGISTRY = "https://registry.npmjs.org"


def _registry_dist(name, version):
    with urllib.request.urlopen(f"{NPM_REGISTRY}/{name}/{version}") as f:
        dist = json.load(f)["dist"]
    return dist["tarball"], dist["integrity"]


def update_resources_file(path: Path, registry_dist=_registry_dist):
    """Fill in the tarball URL and integrity of each npm package of a webui_resources.json file from the npm registry,
    for the version given. Run it after adding a package or changing a version."""
    path = Path(path)
    resources = json.loads(path.read_text(encoding="utf-8"))
    pkgs = list(resources.get("npm", []))
    if "pyodide" in resources:
        pkgs.insert(0, resources["pyodide"])
    for pkg in pkgs:
        tarball, integrity = registry_dist(pkg["name"], pkg["version"])
        changed = (pkg.get("tarball"), pkg.get("integrity")) != (tarball, integrity)
        pkg["tarball"] = tarball
        pkg["integrity"] = integrity
        _log(f"{pkg['name']} {pkg['version']}: {integrity}{' (updated)' if changed else ''}")
    validate_resources(resources, str(path))
    path.write_text(json.dumps(resources, indent=2) + "\n", encoding="utf-8")
    _log(f"Wrote {path}")


def main(argv=None):
    if argv is None:
        argv = sys.argv[1:]
    pip_args = []
    if "--" in argv:
        i = argv.index("--")
        argv, pip_args = argv[:i], argv[i + 1 :]

    parser = argparse.ArgumentParser(
        prog="pyri-webui-install",
        description=__doc__.split("\n\n")[0],
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="\n\n".join(__doc__.split("\n\n")[1:]),
    )
    parser.add_argument("packages", nargs="*", help="More packages for the browser (requirements or local directories)")
    parser.add_argument(
        "--update-deps",
        metavar="FILE",
        default=None,
        help="Fill in the npm tarball URLs and integrity of a webui_resources.json file, then exit",
    )
    parser.add_argument(
        "--static-data-dir",
        default=None,
        help="Static data directory (default: PYRI_WEBUI_STATIC_DATA_DIR, else the user data "
        "directory of pyri-webui-server)",
    )
    parser.add_argument(
        "--skip-runtime",
        action="store_true",
        help="Do not install Pyodide and the JavaScript packages (they must already be installed)",
    )
    parser.add_argument("--skip-wheels", action="store_true", help="Do not install the browser wheels")
    parser.add_argument(
        "--no-deps",
        action="store_true",
        help="Only rebuild the local package directories given, and replace their wheels in an earlier install "
        "(no runtime, JavaScript packages or dependencies; no package index)",
    )
    parser.add_argument(
        "--offline",
        action="store_true",
        help="Use only downloaded npm tarballs, and pip --no-index (give --find-links after --)",
    )
    parser.add_argument("--index-url", default=None, help=f"Index for the Pyodide wheels (default {PYODIDE_INDEX_URL})")
    parser.add_argument(
        "--extra-index-url", action="append", default=None, help=f"Other indexes (default {PYPI_INDEX_URL})"
    )
    args = parser.parse_args(argv)

    if args.update_deps:
        update_resources_file(Path(args.update_deps))
        return

    if args.no_deps:
        install_no_deps(args.static_data_dir, args.packages, pip_args)
        return

    install(
        args.static_data_dir,
        args.packages,
        pip_args,
        args.skip_runtime,
        args.skip_wheels,
        args.offline,
        args.index_url,
        args.extra_index_url,
    )


if __name__ == "__main__":
    main()
