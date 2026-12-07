"""Check installed PyRI packages, for CI: import every module of each package, and run each package's tests.

Usage: python check_packages.py PACKAGE_DIR...

Each package's tests run in their own pytest process, from the package folder: the packages' test files share names
(test/test_*.py), which pytest cannot collect together. Keep this file the same in the PyRI repositories."""

import importlib
import pkgutil
import subprocess
import sys
from pathlib import Path


def import_all(package_dir):
    """Import every module under src/: the pyri namespace package's subpackages, and any other top-level package"""
    src = Path(package_dir) / "src"
    for top in sorted(p for p in src.iterdir() if p.is_dir() and not p.name.endswith(".egg-info")):
        if (top / "__init__.py").is_file():
            packages = [top.name]
        else:
            # A namespace package (pyri): its subpackages
            packages = [f"{top.name}.{d.name}" for d in sorted(top.iterdir()) if (d / "__init__.py").is_file()]
        for name in packages:
            pkg = importlib.import_module(name)
            print("imported", name)
            for m in pkgutil.walk_packages(pkg.__path__, f"{name}."):
                importlib.import_module(m.name)
                print("imported", m.name)


def main():
    failed = []
    for package_dir in sys.argv[1:]:
        print(f"::group::{package_dir}", flush=True)
        try:
            import_all(package_dir)
        except Exception:
            import traceback
            traceback.print_exc()
            failed.append(f"{package_dir}: import")
        sys.stdout.flush()
        if (Path(package_dir) / "test").is_dir():
            # Exit code 5: no tests collected
            res = subprocess.call([sys.executable, "-m", "pytest", "-v", "-p", "no:cacheprovider", "test"],
                                  cwd=package_dir)
            if res not in (0, 5):
                failed.append(f"{package_dir}: tests")
        print("::endgroup::", flush=True)
    if failed:
        print("Failed:", ", ".join(failed))
        sys.exit(1)
    print("All packages passed")


if __name__ == "__main__":
    main()
