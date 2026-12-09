from sanic import Sanic
from sanic import response as res
from .webui_resource_router import PyriWebUIResourceRouteHandler
from .blockly_router import PryiWebUIBlocklyBlocksRouteHandler
from .sandbox_functions_router import PryiWebUISandboxFunctionsRouteHandler
from .sandbox_lists_client import SandboxListsClient
from pyri.plugins.webui_server import get_webui_server_plugin_factories
from pyri.webui_resources import get_static_data_dir, read_install_manifest
from pyri.webui_resources.plugins import changed_declarations
from pathlib import Path
import urllib.parse
import asyncio
import sys
import mimetypes
import socket
import logging

_logger = logging.getLogger(__name__)


def check_install_current(manifest, static_dir):
    """Warn if the installed packages declare different browser resources than pyri-webui-install installed, for
    example a plugin installed or upgraded after it ran. Returns the differences."""
    try:
        changes = changed_declarations(manifest)
    except Exception as e:
        changes = [f"Could not read the browser resources the installed packages declare: {e}"]
    if changes:
        _logger.warning(
            "The WebUI static data directory %s does not match the installed packages. Run "
            "pyri-webui-install again, or the WebUI may not work:\n  %s",
            static_dir,
            "\n  ".join(changes),
        )
    return changes


class PyriWebUIServer:
    def __init__(self, device_manager_url: str, host: str = "0.0.0.0", port: int = 8000, static_data_dir: Path = None):
        static_dir = get_static_data_dir(static_data_dir)
        manifest = read_install_manifest(static_dir)
        if manifest is None or "wheels" not in manifest:
            raise Exception(f"The WebUI static data directory {static_dir} is not set up. Run pyri-webui-install.")
        # Shown by the WebUI's startup error box (webui_bootstrap.js): stale browser packages are a common cause
        self._install_changes = check_install_current(manifest, static_dir)

        self._manifest = manifest
        self._host = host
        self._port = port
        self._app = Sanic("pyri_webui")
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        self._stop_event = asyncio.Event()
        self._socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._socket.bind((host, port))

        # Workaround for invalid js mimetime on Windows
        if mimetypes.guess_type("test.js")[0] != "text/javascript":
            _mimetype_db = mimetypes.__dict__["_db"]
            _mimetype_db.add_type("text/javascript", ".js", True)
            _mimetype_db.add_type("text/jsx", ".jsx", True)
            assert mimetypes.guess_type("test.js")[0] == "text/javascript"
            assert mimetypes.guess_type("test.jsx")[0] == "text/jsx"
        # Pyodide's files
        mimetypes.add_type("application/wasm", ".wasm")
        mimetypes.add_type("text/javascript", ".mjs")

        self._sandbox_lists = SandboxListsClient(device_manager_url)

        blockly_block_handler = PryiWebUIBlocklyBlocksRouteHandler(self._sandbox_lists)
        self._app.add_route(blockly_block_handler.handler, "/blockly_blocks/<path:path>", name="blockly_blocks")
        self._blockly_block_names = blockly_block_handler.get_block_names()

        sandbox_function_handler = PryiWebUISandboxFunctionsRouteHandler(self._sandbox_lists)
        self._app.add_route(
            sandbox_function_handler.handler, "/sandbox_functions/<path:path>", name="sandbox_functions"
        )
        self._sandbox_function_names = sandbox_function_handler.get_function_names()

        plugin_route_factories = get_webui_server_plugin_factories()

        self._route_plugin_names = []

        for plugin_route_factory in plugin_route_factories:
            r_name = plugin_route_factory.get_plugin_name()
            r = plugin_route_factory.get_plugin_route_handler()
            self._app.add_route(r, f"/plugins/{r_name}/<path:path>", name=f"plugin_{r_name}")
            self._route_plugin_names.append(r_name)

        # Pyodide, the JavaScript packages and the browser wheels, installed by pyri-webui-install
        self._app.static("/pyodide", str(static_dir / "pyodide"), name="pyodide")
        self._app.static("/deps", str(static_dir / "deps"), name="deps")
        self._app.static("/wheels", str(static_dir / "wheels"), name="wheels")

        self._app.add_route(self.config_req_handler, "/config", name="config")
        main_handler = PyriWebUIResourceRouteHandler(__package__)
        self._app.add_route(main_handler.handler, "/", name="main")
        self._app.add_route(main_handler.handler, "/<path:[A-Za-z0-9_]+(?:\\.[A-Za-z0-9_]+)*>", name="main2")

        self._device_manager_url = device_manager_url

    def config_req_handler(self, request):

        dev_url = self._device_manager_url
        if dev_url.startswith("rr+tcp://localhost"):
            dev_url = dev_url.replace("localhost", urllib.parse.urlsplit("//" + request.host).hostname, 1)
        ret = {
            "device_manager_url": dev_url,
            "pyodide_version": self._manifest.get("pyodide_version"),
            "wheels": self._manifest["wheels"],
            "blockly_block_names": self._blockly_block_names,
            "sandbox_function_names": self._sandbox_function_names,
            "plugin_names": self._route_plugin_names,
            # How the static data directory differs from the installed packages ([] if it matches)
            "install_changes": list(self._install_changes),
        }

        return res.json(ret)

    async def _run_server(self):
        server = await self._app.create_server(self._host, self._port, return_asyncio_server=True, sock=self._socket)
        await server.startup()
        await server.before_start()
        await server.after_start()
        await server.start_serving()
        await self._stop_event.wait()
        await server.before_stop()
        server.close()
        await server.wait_closed()
        await server.after_stop()

    @property
    def port(self):
        """The port the server listens on (the port chosen by the OS if 0 was given)"""
        return self._socket.getsockname()[1]

    def run(self):
        try:
            self._loop.run_until_complete(self._run_server())
        finally:
            self._sandbox_lists.close()

    def stop(self):
        self._loop.call_soon_threadsafe(lambda: self._stop_event.set())
