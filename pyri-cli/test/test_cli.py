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
