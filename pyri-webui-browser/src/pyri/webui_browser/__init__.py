from . import dialogs
from typing import Dict, Any, Optional
from .plugins.panel import get_all_webui_browser_panels_infos, get_all_webui_default_browser_panels
from .plugins.component import register_all_webui_browser_components
from .plugins.plugin_init import plugin_init_all_webui_plugins
import js
from RobotRaconteur.Client import *
from pyri.device_manager_client import DeviceManagerClient
import traceback
from pyri.util.robotraconteur import robotraconteur_data_to_plain
import jinja2
from .js_loader import JsLoader
from .host import WebUIBrowserHost
import importlib.resources
from .util import to_js2
import time
import asyncio

# The tasks started with PyriWebUIBrowser.create_task that have not finished: see create_task
_running_tasks = set()


def fill_rr_url_template(url):
    hostname = js.window.location.hostname
    t = jinja2.Template(url)
    url2 = t.render({"HOSTNAME": hostname})
    print(f"Connecting to device_manager service with url: {url2}")
    return url2


def show_load_error(title: str, details: str, message: str = None) -> None:
    """Show a message box over the page that the WebUI failed, with the details (a stack trace). It is
    pyriShowLoadError in pyri-webui-server's webui_bootstrap.js, which works before anything else is loaded."""
    try:
        if message is None:
            js.pyriShowLoadError(title, details)
        else:
            js.pyriShowLoadError(title, details, message)
    except Exception:
        # An older pyri-webui-server without pyriShowLoadError: at least the console has the error
        traceback.print_exc()
        print(f"{title}\n{details}")


class PyriWebUIBrowser:
    def __init__(self, loop: "RobotRaconteur.WebLoop", config: Dict[str, Any], host: Optional[WebUIBrowserHost] = None):
        """host: what shows the WebUI (see host.py). The default is the browser WebUI, with Golden Layout."""
        self._loop = loop
        self._host = host if host is not None else WebUIBrowserHost()
        self._config = config
        self._layout = None
        self._seqno = 0
        self._device_manager = DeviceManagerClient(
            fill_rr_url_template(config["device_manager_url"]), autoconnect=False, tcp_ipv4_only=True
        )
        self._devices_states_obj_sub = None
        self._devices_states_wire_sub = None

        self._devices_states_value = None

        self._device_infos = dict()
        self._device_infos_update_running = False
        self._last_device_infos_refresh = 0.0

        self.js_loader = self._host.create_js_loader()
        # Set when the loading screen is hidden
        self._loaded = False

        self._vue_core = None

        def set_devices_states(state, devices_states):
            state.devices_states = devices_states

        def set_active_device_names(state, device_names):
            current_devices = []
            current_devices_js = state.active_device_names

            for i in range(current_devices_js.length):
                current_devices.append(current_devices_js[i])

            if set(current_devices) != set(device_names):
                state.active_device_names = device_names

        def set_device_infos(state, device_infos):
            state.device_infos = device_infos

    @property
    def loop(self):
        return self._loop

    def create_task(self, task):
        """Run a coroutine as a task, printing any exception. The task is kept until it finishes: asyncio holds only
        weak references to tasks, so an unreferenced task can be garbage collected while it waits, and silently stop
        (for example the update loop of a panel)."""

        async def create_task_w():
            try:
                await task
            except:
                traceback.print_exc()

        t = self._loop.create_task(create_task_w())
        _running_tasks.add(t)
        t.add_done_callback(_running_tasks.discard)
        return t

    @property
    def host(self) -> WebUIBrowserHost:
        return self._host

    @property
    def layout(self):
        return self._layout

    @property
    def seqno(self):
        return self._seqno

    @property
    def device_manager(self):
        return self._device_manager

    def register_plugin_components(self):
        register_all_webui_browser_components()

    async def init_plugins(self):
        await plugin_init_all_webui_plugins(self)

    async def load_plugin_default_panels(self, layout_config="default"):

        default_panels = get_all_webui_default_browser_panels(layout_config)
        for _, panel_config in default_panels:
            await self.layout.add_panel(panel_config)

    async def run(self):
        try:
            print("Running PyRI WebUI Browser")

            # Prevent navigation away from page
            js.window.onbeforeunload = js.Function.new('return ""')

            await self.init_plugins()

            from .core_app_vue import PyriWebUICoreAppVue

            self._vue_core = PyriWebUICoreAppVue(self, "#pyri-webui-browser-app")

            self.register_plugin_components()

            # The component that holds the panels: Golden Layout, unless the host has its own
            layout_component = self._host.register_layout_component()

            await self._vue_core.add_component(layout_component, "pyri-golden-layout")
            self._layout = await self._vue_core.get_ref_pyobj_wait("pyri-golden-layout", index=0)

            await self.load_plugin_default_panels("default")

            for i in range(100):
                if i > 50:
                    raise Exception(
                        "Could not connect to the devices states service (devices_states). Check that "
                        "pyri-core is running and that the devices_states service started."
                    )
                if "devices_states" in self._device_manager.get_device_names():
                    break
                await asyncio.sleep(0.1)
                await self.update_devices()

            self._device_manager.connect_device("variable_storage")
            self._device_manager.connect_device("devices_states")
            self._device_manager.connect_device("sandbox")
            self._device_manager.connect_device("program_master")

            self._devices_states_obj_sub = self._device_manager.get_device_subscription("devices_states")

            # Run infinite update loop
            try:
                await self._layout.select_panel("welcome")
            except:
                traceback.print_exc()

            await self.hide_loading_screen()
            self._loaded = True

            while True:
                await asyncio.sleep(0.1)
                await self.update()
        except Exception:
            if not self._loaded:
                show_load_error("Starting the WebUI failed", traceback.format_exc())
            else:
                show_load_error(
                    "The WebUI stopped because of an error",
                    traceback.format_exc(),
                    "The PyRI WebUI stopped updating because of an error. Reload the page to start it "
                    "again. The details below show where the error happened.",
                )

    async def update(self):
        try:
            self._seqno += 1

            if self._seqno % 150 == 0:
                self.create_task(self.update_devices())

            res, devices_states_obj = self._devices_states_obj_sub.TryGetDefaultClient()
            # print(f"devices states TryGetDefaultClient res: {res} {devices_states_obj}")
            if res:
                try:
                    devices_states, _ = await devices_states_obj.devices_states.AsyncPeekInValue(None)
                except:
                    traceback.print_exc()
                    res = False

            if res:
                self._devices_states_value = devices_states
                self._update_device_infos(devices_states)

            else:
                self._devices_states_value = None
        except:
            traceback.print_exc()

    async def update_devices(self):
        try:
            await asyncio.sleep(0.02)
            await self._device_manager.async_refresh_devices(1)
        except:
            traceback.print_exc()

    @property
    def devices_states(self):
        return self._devices_states_value

    @property
    def active_device_names(self):
        try:
            return list(self._devices_states_value.devices_states.keys())
        except AttributeError:
            return []

    @property
    def device_infos(self):
        return self._device_infos

    def _update_device_infos(self, devices_states):
        try:
            if self._device_infos_update_running:
                return

            update_devices = []

            # Forget the devices that were removed: a device added later with the same local name may be different
            for d in list(self._device_infos):
                if d not in devices_states.devices_states:
                    del self._device_infos[d]

            for d in devices_states.devices_states.keys():
                if d not in self._device_infos:
                    self._device_infos[d] = dict()

                if len(self._device_infos[d]) != 3:
                    update_devices.append(d)

            if len(update_devices) > 0:
                self.create_task(self._do_update_device_infos(update_devices))
        except:
            traceback.print_exc()

    async def _do_update_device_infos(self, local_device_names):
        try:
            self._device_infos_update_running = True
            states_connected, states = self._devices_states_obj_sub.TryGetDefaultClient()
            refresh_devices = False
            for d in local_device_names:
                if not "device_info" in self._device_infos[d]:
                    try:
                        self._device_infos[d]["device_info"] = self._device_manager.get_device_info(d)
                    except KeyError:
                        # The devices states service has the device before the device manager client refreshes its
                        # list of devices (every 15 seconds): refresh it now
                        refresh_devices = True
                        continue
                # The device may have been removed while this waited for the device infos
                devices_states = self._devices_states_value
                state = devices_states.devices_states.get(d) if devices_states is not None else None
                if state is not None and state.connected and states_connected:
                    if not "standard_info" in self._device_infos[d]:
                        try:
                            self._device_infos[d]["standard_info"] = await states.async_getf_standard_device_info(
                                d, None
                            )
                        except:
                            traceback.print_exc()

                    if not "extended_info" in self._device_infos[d]:
                        try:
                            self._device_infos[d]["extended_info"] = await states.async_getf_extended_device_info(
                                d, None
                            )
                        except:
                            traceback.print_exc()

            if refresh_devices and time.monotonic() - self._last_device_infos_refresh > 1.0:
                self._last_device_infos_refresh = time.monotonic()
                await self._device_manager.async_refresh_devices(1)
        finally:
            self._device_infos_update_running = False

    async def hide_loading_screen(self):
        await asyncio.sleep(0.25)
        js.jQuery("#loading_screen").fadeOut()
