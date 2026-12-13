"""The pyri.plugins.mcp_tools plugin type: loading and checking plugins' MCP subtools"""

import pytest

from pyri.plugins import mcp_tools
from pyri.plugins.mcp_tools import McpTool, PyriMcpToolsPluginFactory


def _read(ctx, robot: str = "robot") -> dict:
    """Read something"""
    return {"robot": robot}


def _move(target: list) -> None:
    """Move somewhere"""


class _Factory(PyriMcpToolsPluginFactory):
    def __init__(self, name, prefix, tools):
        self.name = name
        self.prefix = prefix
        self.tools = tools

    def get_plugin_name(self):
        return self.name

    def get_tool_prefix(self):
        return self.prefix

    def get_tools(self):
        return self.tools


@pytest.fixture
def factories(monkeypatch):
    found = []
    monkeypatch.setattr(mcp_tools, "get_mcp_tools_plugin_factories", lambda: list(found))
    return found


def test_get_all_mcp_tools(factories):
    factories.append(
        _Factory(
            "pyri-test",
            "test",
            [McpTool("read_state", _read, "read", "client"), McpTool("move", _move, "run", "sandbox")],
        )
    )
    tools = mcp_tools.get_all_mcp_tools()
    assert sorted(tools) == ["test.move", "test.read_state"]
    assert tools["test.move"].runs_in == "sandbox" and tools["test.move"].function is _move


@pytest.mark.parametrize(
    "prefix, tool",
    [
        ("Bad-Prefix", McpTool("ok", _read, "read", "client")),
        ("test", McpTool("Bad.Name", _read, "read", "client")),
        ("test", McpTool("ok", _read, "delete", "client")),
        ("test", McpTool("ok", _read, "read", "server")),
        ("test", McpTool("ok", "not callable", "read", "client")),
    ],
)
def test_bad_plugin_is_skipped(factories, caplog, prefix, tool):
    """A plugin with a bad prefix or subtool is skipped and logged; the other plugins still load"""
    factories.append(_Factory("pyri-bad", prefix, [tool]))
    factories.append(_Factory("pyri-good", "good", [McpTool("read_state", _read, "read", "client")]))
    tools = mcp_tools.get_all_mcp_tools()
    assert list(tools) == ["good.read_state"]
    assert "pyri-bad" in caplog.text


def test_duplicate_names_warn(factories):
    factories.append(_Factory("a", "test", [McpTool("read_state", _read, "read", "client")]))
    factories.append(_Factory("b", "test", [McpTool("read_state", _move, "read", "client")]))
    with pytest.warns(UserWarning, match="test.read_state"):
        tools = mcp_tools.get_all_mcp_tools()
    assert tools["test.read_state"].function is _move


def test_background_action_and_context_defaults():
    from pyri.plugins.mcp_tools import McpBackgroundAction, McpToolContext

    calls = []
    a = McpBackgroundAction(lambda: calls.append("run") or 1, lambda: calls.append("stop"))
    assert a.run() == 1 and a.progress is None
    a.stop()
    assert calls == ["run", "stop"]
    assert McpToolContext().max_jog_speed == 100.0


def test_mcp_image():
    from pyri.plugins.mcp_tools import McpImage

    i = McpImage(bytearray(b"\xff\xd8\xff"))
    assert i.data == b"\xff\xd8\xff" and i.mime_type == "image/jpeg"
