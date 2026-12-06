"""Tests of pyri-cli's argument handling"""

import pytest

from pyri.cli import __main__ as cli


def test_webui_install_forwards_all_arguments(monkeypatch):
    from pyri.webui_resources import install
    calls = []
    monkeypatch.setattr(install, "main", lambda argv: calls.append(argv))
    cli.main(["webui-install", "--static-data-dir", "/s", "pkg", "--", "--find-links", "/w"])
    assert calls == [["--static-data-dir", "/s", "pkg", "--", "--find-links", "/w"]]


def test_dev_install_webui(monkeypatch, tmp_path):
    from pyri.cli import dev
    (tmp_path / "pyri-x-browser").mkdir()
    (tmp_path / "pyri-x-browser" / "pyproject.toml").write_text(
        '[project]\nname = "pyri-x-browser"\nkeywords = ["pyri-webui-browser-package"]\n')
    (tmp_path / "pyri-x").mkdir()
    (tmp_path / "pyri-x" / "pyproject.toml").write_text('[project]\nname = "pyri-x"\nkeywords = []\n')
    # A subfolder without keywords, or without a [project] table
    (tmp_path / "other").mkdir()
    (tmp_path / "other" / "pyproject.toml").write_text('[project]\nname = "other"\n')
    (tmp_path / "tool-only").mkdir()
    (tmp_path / "tool-only" / "pyproject.toml").write_text('[tool.x]\ny = 1\n')
    monkeypatch.chdir(tmp_path)
    calls = []
    monkeypatch.setattr(dev.subprocess, "check_call", lambda cmd: calls.append(cmd))
    cli.main(["dev", "--dev-install-webui", "--", "--no-build-isolation"])
    assert calls[0][1:3] == ["-m", "pyri.webui_resources.install"]
    assert calls[0][3:] == [str(tmp_path / "pyri-x-browser"), "--", "--no-build-isolation"]


def test_dev_finds_packages_in_repositories(monkeypatch, tmp_path):
    """pyri-cli dev finds the packages in the subfolders of the workspace (single package repositories) and in their
    subfolders (repositories with several packages), but not inside a package or the venv"""
    from pyri.cli import dev

    def package(path, name):
        path.mkdir(parents=True)
        (path / "pyproject.toml").write_text(f'[project]\nname = "{name}"\nkeywords = ["pyri-runtime-package"]\n')

    package(tmp_path / "pyri-core" / "pyri-common", "pyri-common")
    package(tmp_path / "pyri-core" / "pyri-core", "pyri-core")
    (tmp_path / "pyri-core" / "scripts").mkdir()
    package(tmp_path / "pyri-example-plugin", "pyri-example-plugin")
    # A folder inside a package, and the venv, are not searched
    package(tmp_path / "pyri-example-plugin" / "nested", "nested")
    package(tmp_path / "venv" / "x", "in-venv")
    monkeypatch.chdir(tmp_path)
    calls = []
    monkeypatch.setattr(dev.subprocess, "check_call", lambda cmd: calls.append(cmd))
    cli.main(["dev", "--dev-install-runtime"])
    assert sorted(calls[0][4:]) == ["pyri-common", "pyri-core", "pyri-example-plugin"]
    assert sorted(calls[1][3:]) == sorted(f"-e{p}" for p in [tmp_path / "pyri-core" / "pyri-common",
                                                             tmp_path / "pyri-core" / "pyri-core",
                                                             tmp_path / "pyri-example-plugin"])


def test_dev_package_in_two_folders(monkeypatch, tmp_path):
    """An old clone of a merged repository next to the new one is an error, not a silent choice"""
    for path in [tmp_path / "pyri-common", tmp_path / "pyri-core" / "pyri-common"]:
        path.mkdir(parents=True)
        (path / "pyproject.toml").write_text('[project]\nname = "pyri-common"\nkeywords = ["pyri-runtime-package"]\n')
    monkeypatch.chdir(tmp_path)
    with pytest.raises(SystemExit, match="pyri-common is in two folders"):
        cli.main(["dev", "--dev-install-runtime"])
