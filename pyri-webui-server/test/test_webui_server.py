"""Tests of pyri-webui-server: the server runs in a thread on 127.0.0.1 and serves a static data directory made by the
test, so no install of Pyodide or network access is needed"""

import importlib.metadata
import json
import subprocess
import sys
import threading
import urllib.error
import urllib.request

import pytest

from pyri.webui_resources import INSTALL_MANIFEST

WHEEL = "my_pkg-1.0-py3-none-any.whl"
MANIFEST = {
    "pyodide_version": "314.0.8",
    "python_version": "3.14.2",
    "platform_tag": "pyemscripten_2026_0_wasm32",
    "deps": {"blockly": "13.5.0"},
    "wheels": [WHEEL],
}
DEVICE_MANAGER_URL = "rr+tcp://localhost:59902?service=device_manager"


@pytest.fixture(scope="module")
def static_dir(tmp_path_factory):
    d = tmp_path_factory.mktemp("static")
    (d / "pyodide").mkdir()
    (d / "pyodide" / "pyodide.js").write_text("// pyodide", encoding="utf-8")
    (d / "pyodide" / "pyodide.asm.wasm").write_bytes(b"\0asm")
    (d / "deps" / "blockly").mkdir(parents=True)
    (d / "deps" / "blockly" / "blockly.min.js").write_text("// blockly", encoding="utf-8")
    (d / "wheels").mkdir()
    (d / "wheels" / WHEEL).write_bytes(b"wheel")
    (d / INSTALL_MANIFEST).write_text(json.dumps(MANIFEST), encoding="utf-8")
    return d


@pytest.fixture(scope="module")
def server_url(static_dir):
    from pyri.webui_server.webui_server import PyriWebUIServer

    started = threading.Event()
    state = {}

    def run():
        try:
            server = PyriWebUIServer(DEVICE_MANAGER_URL, "127.0.0.1", 0, static_dir)
            state["server"] = server
        except Exception as e:
            state["error"] = e
            raise
        finally:
            started.set()
        server.run()

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    assert started.wait(30)
    if "error" in state:
        raise state["error"]
    server = state["server"]
    url = f"http://127.0.0.1:{server.port}"
    yield url
    server.stop()
    thread.join(15)
    assert not thread.is_alive(), "The server did not stop"


def get(url, path):
    """(status, content type, body)"""
    for _ in range(50):
        try:
            with urllib.request.urlopen(url + path, timeout=10) as f:
                return f.status, f.headers.get("Content-Type"), f.read()
        except urllib.error.HTTPError as e:
            return e.code, e.headers.get("Content-Type"), e.read()
        except urllib.error.URLError:
            # The server may still be starting
            import time

            time.sleep(0.2)
    raise AssertionError(f"Could not connect to {url}")


def test_index(server_url):
    status, content_type, body = get(server_url, "/")
    assert status == 200
    assert content_type.startswith("text/html")
    assert b"/pyodide/pyodide.js" in body


def test_static_page(server_url):
    status, content_type, body = get(server_url, "/webui_bootstrap.js")
    assert status == 200
    assert content_type.startswith("text/javascript")


def test_config(server_url, static_dir):
    status, content_type, body = get(server_url, "/config")
    assert status == 200
    config = json.loads(body)
    # localhost is replaced by the host the browser connected to
    assert config["device_manager_url"] == "rr+tcp://127.0.0.1:59902?service=device_manager"
    assert config["pyodide_version"] == "314.0.8"
    assert config["wheels"] == [WHEEL]
    for k in ("blockly_block_names", "sandbox_function_names", "plugin_names"):
        assert isinstance(config[k], list)
    # The test's manifest does not match the installed packages: the WebUI's error box shows the differences
    from pyri.webui_server.webui_server import check_install_current

    assert config["install_changes"] == check_install_current(MANIFEST, static_dir)
    assert config["install_changes"]


def test_installed_files(server_url):
    assert get(server_url, "/pyodide/pyodide.js")[2] == b"// pyodide"
    status, content_type, body = get(server_url, "/pyodide/pyodide.asm.wasm")
    assert status == 200 and content_type == "application/wasm" and body == b"\0asm"
    assert get(server_url, "/deps/blockly/blockly.min.js")[2] == b"// blockly"
    assert get(server_url, f"/wheels/{WHEEL}")[2] == b"wheel"


def test_not_found(server_url):
    assert get(server_url, "/no_such_file.html")[0] == 404
    assert get(server_url, "/wheels/no_such.whl")[0] == 404
    assert get(server_url, "/pyodide/../" + INSTALL_MANIFEST)[0] in (400, 404)


def test_not_installed(tmp_path):
    from pyri.webui_server.webui_server import PyriWebUIServer

    with pytest.raises(Exception, match="pyri-webui-install"):
        PyriWebUIServer(DEVICE_MANAGER_URL, "127.0.0.1", 0, tmp_path)


def test_version():
    out = subprocess.run(
        [sys.executable, "-m", "pyri.webui_server", "--version"], capture_output=True, text=True, check=True
    ).stdout
    assert importlib.metadata.version("pyri-webui-server") in out


def test_check_install_current(tmp_path, caplog):
    from pyri.webui_resources.plugins import declarations_summary, find_declarations
    from pyri.webui_server.webui_server import check_install_current

    current = {"plugins": declarations_summary(find_declarations())}
    assert "pyri-webui-server" in current["plugins"]
    with caplog.at_level("WARNING"):
        assert check_install_current(current, tmp_path) == []
    assert caplog.records == []
    stale = {"plugins": dict(current["plugins"], **{"pyri-removed": {"version": "1.0", "resources": {}}})}
    with caplog.at_level("WARNING"):
        assert check_install_current(stale, tmp_path) == ["pyri-removed 1.0 was removed"]
    assert "Run pyri-webui-install again" in caplog.text and "pyri-removed 1.0 was removed" in caplog.text


def test_webui_resources_declared():
    """pyri-webui-server declares Pyodide and the WebUI's JavaScript packages"""
    from pyri.webui_resources.plugins import find_declarations, merge_declarations

    server = [d for d in find_declarations() if d["package"] == "pyri-webui-server"]
    merged = merge_declarations(server)
    assert merged["pyodide"]["name"] == "pyodide"
    assert {"vue", "bootstrap", "golden-layout", "monaco-editor"} <= {p["name"] for p in merged["npm"]}
    # The same version as the declaring package
    version = importlib.metadata.version("pyri-webui-server")
    assert merged["browser_packages"]["pyri-webui-browser"]["requirement"] == f"pyri-webui-browser=={version}"
