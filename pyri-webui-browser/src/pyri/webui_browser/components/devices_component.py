from pyri.webui_browser import dialogs
from typing import List, Dict, Callable, Any
import importlib.resources
import js
import traceback
from RobotRaconteurCompanion.Util.IdentifierUtil import IdentifierUtil
from RobotRaconteur.RobotRaconteurPythonUtil import SplitQualifiedName

from RobotRaconteur.Client import *
from .. import util
from ..util import to_js2

from ..pyri_vue import PyriVue, VueComponent, vue_register_component, vue_data, vue_method
from ..variable_changes import VariableChangeWatcher
from .. import configuration_ui
from ..variable_tags_ui import load_tag_styles, edit_variable_tags
from pyri.util.device_tags import device_visible, is_quiet_device_tags

import asyncio

# A service whose root object implements it is a device
DEVICE_TYPE = "com.robotraconteur.device.Device"


@VueComponent
class PyriDevicesComponent(PyriVue):
    # Devices (robots, tools, cameras) belong to the current configuration: the selector switches between them
    vue_template = (
        importlib.resources.files(__package__)
        .joinpath("devices_component.html")
        .read_text(encoding="utf-8")
        .replace("<!-- CONFIGURATION_DROPDOWN -->", configuration_ui.CONFIGURATION_DROPDOWN_HTML)
    )

    vue_components = {"BootstrapTable": js.window.BootstrapTable}

    active_device_names = vue_data(lambda: [])
    configurations = vue_data(lambda: [])
    configuration = vue_data(lambda: "")
    detected_devices = vue_data(lambda: [])
    # Show the quiet devices (display:quiet, such as PyRI's own services) in the devices list. A quiet device that
    # is not ready always shows
    show_quiet = vue_data(lambda: False)
    # Show the quiet devices (tagged pyri.quiet by their services) in the Add Device list
    add_show_quiet = vue_data(lambda: False)
    # The Add Device list: "devices" (the services that implement Device) or "services" (all the services)
    add_mode = vue_data(lambda: "devices")
    # Add by URL is checking the URL
    add_url_busy = vue_data(lambda: False)
    selected_device_info = vue_data(lambda: [])
    device_list_columns = vue_data(
        lambda vue: [
            {"field": "select", "checkbox": True},
            {"title": "Nickname", "field": "nickname"},
            {
                "title": "Device Name",
                "field": "device_name",
            },
            {"title": "Device Types", "field": "types"},
            {
                "title": "Status",
                "field": "status",
                "formatter": lambda value, row, index, field: f'<span class="{"device_status_text_" + value}"></span>',
            },
            {"title": "State Flags", "field": "state_flags"},
            {"title": "Tags", "field": "tags", "escape": False},
            {
                "title": "Action",
                "field": "actions",
                "searchable": False,
                "formatter": lambda a, b, c, d: (
                    """<a class="device_list_info" title="Device Info" @click=""><i class="fas fa-2x fa-info-circle"></i></a>&nbsp;
                                                <a class="device_list_tags" title="Edit Tags"><i class="fas fa-2x fa-tags"></i></a>&nbsp;
                                                <a class="device_list_remove" title="Remove Device" @click="device_remove(nickname)"><i class="fas fa-2x fa-trash"></i></a>"""
                ),
                "events": {
                    "click .device_list_info": js.Function.new(
                        "vue_this", "return (function (e, value, row, d) { vue_this.device_info(row.nickname); })"
                    )(vue),
                    "click .device_list_tags": js.Function.new(
                        "vue_this", "return (function (e, value, row, d) { vue_this.device_tags(row.nickname); })"
                    )(vue),
                    "click .device_list_remove": js.Function.new(
                        "vue_this", "return (function (e, value, row, d) { vue_this.device_remove(row.nickname); })"
                    )(vue),
                },
            },
        ]
    )

    device_list_options = vue_data(
        lambda: {
            "showColumns": False,
            "showToggle": True,
            "search": True,
            "showSearchClearButton": True,
            "showRefresh": False,
            "cardView": True,
            "toolbar": "#device_list_toolbar",
        }
    )

    device_list = vue_data(lambda: [])
    add_device_columns = vue_data(
        lambda vue: [
            {"title": "Device", "field": "device"},
            {
                "title": "Parent Device",
                "field": "parent_device",
            },
            {"title": "Manufacturer", "field": "manufacturer"},
            {"title": "Model", "field": "model"},
            {"title": "Serial Number", "field": "serial_number"},
            {"title": "User Description", "field": "user_description"},
            {"title": "Service Name", "field": "service_name"},
            {"title": "URLs", "field": "urls"},
            {"title": "Root Object Type", "field": "root_object_type"},
            {"title": "Root Object Implements", "field": "root_object_implements"},
            {"title": "Tags", "field": "tags"},
            {
                "title": "Action",
                "field": "action",
                "formatter": lambda a, b, c, d: (
                    '<a href="javascript:" class="device_panel_add_device"><i class="fas fs-4x fa-plus-circle"></i></a>'
                ),
                "events": {
                    "click .device_panel_add_device": js.Function.new(
                        "vue_this", "return (function (e, value, row, d) { vue_this.add_device_selected(row.device); })"
                    )(vue)
                },
            },
        ]
    )

    add_service_columns = vue_data(
        lambda vue: [
            {"title": "Service Name", "field": "service_name"},
            {"title": "Node", "field": "node"},
            {"title": "Root Object Type", "field": "root_object_type"},
            {"title": "Root Object Implements", "field": "root_object_implements"},
            {"title": "Device", "field": "device"},
            {"title": "Notes", "field": "notes"},
            {"title": "URLs", "field": "urls"},
            {"title": "Tags", "field": "tags"},
            {
                "title": "Action",
                "field": "action",
                "formatter": lambda a, b, c, d: (
                    '<a href="javascript:" class="device_panel_add_service"><i class="fas fs-4x fa-plus-circle"></i></a>'
                ),
                "events": {
                    "click .device_panel_add_service": js.Function.new(
                        "vue_this",
                        "return (function (e, value, row, d) "
                        "{ vue_this.add_service_selected(row.node, row.service_name, row.anonymous_node); })",
                    )(vue)
                },
            },
        ]
    )

    selected_device_info_columns = vue_data(
        lambda: [
            {"title": "Device", "field": "device"},
            {
                "title": "Parent Device",
                "field": "parent_device",
            },
            {"title": "Manufacturer", "field": "manufacturer"},
            {"title": "Model", "field": "model"},
            {"title": "Serial Number", "field": "serial_number"},
            {"title": "User Description", "field": "user_description"},
            {"title": "Service Name", "field": "service_name"},
            {"title": "URLs", "field": "urls"},
            {"title": "Root Object Type", "field": "root_object_type"},
            {"title": "Root Object Implements", "field": "root_object_implements"},
            {"title": "Tags", "field": "tags"},
        ]
    )

    add_device_options = vue_data(
        lambda: {
            "search": True,
            "showSearchClearButton": True,
            "showToggle": True,
            "showColumns": False,
            "cardView": True,
            "showRefresh": False,
            # No toolbar option: the toolbar stays above the table, which the Devices/Services switch replaces
        }
    )

    selected_device_options = vue_data(
        lambda: {
            "search": True,
            "showSearchClearButton": True,
            "showToggle": True,
            "showColumns": False,
            "cardView": True,
            "showRefresh": False,
        }
    )

    def __init__(self):
        super().__init__()
        self._variable_changes = None
        self._styles = None
        # The variable tags of the devices (of their device_manager variables): nickname -> tags
        self._device_tags = {}
        # Rebuild the devices table on the next update (the tags or Show quiet changed)
        self._rebuild = True
        # The Add Device rows (with "quiet"), before the Show quiet filter
        self._detected_rows = []
        # The last URL of Add by URL
        self._last_url = ""

    async def refresh_configurations(self):
        configs, current = await configuration_ui.load_configurations(self.core)
        self.configurations = to_js2(configs)
        self.configuration = current

    @vue_method
    async def configuration_select(self, name):
        await configuration_ui.select_configuration(self.core, name)

    @vue_method
    async def configuration_add(self, *args):
        await configuration_ui.add_configuration(self.core)

    @vue_method
    async def configuration_delete(self, *args):
        await configuration_ui.delete_configuration(self.core)

    @vue_method
    async def refresh_device_add(self, *args):
        try:
            dev_manager = self.core.device_manager.device_manager.GetDefaultClient()
            mode = str(self.add_mode)
            if mode == "services":
                detected_devices = await dev_manager.async_getf_detected_services(None)
            else:
                detected_devices = await dev_manager.async_getf_detected_devices(None)
            vue_devs = []
            ident_util = IdentifierUtil(client_obj=dev_manager)
            for d in detected_devices:
                tags = list(getattr(d, "tags", None) or [])
                implements = list(d.root_object_implements or [])
                is_device = DEVICE_TYPE in implements or d.root_object_type == DEVICE_TYPE
                anonymous_node = d.node is None or not d.node.name
                notes = []
                if is_device:
                    notes.append("device")
                if anonymous_node:
                    notes.append("anonymous node")
                d2 = {
                    "node": ident_util.IdentifierToString(d.node),
                    "anonymous_node": anonymous_node,
                    "notes": ", ".join(notes),
                    "quiet": is_quiet_device_tags(tags),
                    "tags": ", ".join(tags),
                    "device": ident_util.IdentifierToString(d.device),
                    "parent_device": ident_util.IdentifierToString(d.parent_device),
                    "manufacturer": ident_util.IdentifierToString(d.manufacturer),
                    "model": ident_util.IdentifierToString(d.model),
                    "serial_number": d.serial_number,
                    "user_description": d.user_description,
                    "service_name": d.service_name,
                    "urls": "<br>".join(d.urls),
                    "root_object_type": d.root_object_type,
                    "root_object_implements": "<br>".join(implements),
                }
                vue_devs.append(d2)

            if str(self.add_mode) != mode:
                # The user switched the list while it was loading
                return
            self._detected_rows = vue_devs
            self.show_add_rows()
        except:
            traceback.print_exc()
            dialogs.alert(f"Refresh add device failed:\n\n{traceback.format_exc()}")

    @vue_method
    def show_add_rows(self, *args):
        """Fill the Add Device table from the devices last detected, without the quiet ones unless Show quiet"""
        show_quiet = bool(self.add_show_quiet)
        self.detected_devices = to_js2([d for d in self._detected_rows if show_quiet or not d["quiet"]])

    @vue_method
    async def set_add_mode(self, mode):
        if str(self.add_mode) == mode:
            return
        self.add_mode = mode
        self._detected_rows = []
        self.detected_devices = to_js2([])
        await self.refresh_device_add()

    @vue_method
    def toggle_add_show_quiet(self, *args):
        self.add_show_quiet = not bool(self.add_show_quiet)
        self.show_add_rows()

    @vue_method
    def toggle_show_quiet(self, *args):
        self.show_quiet = not bool(self.show_quiet)
        self._rebuild = True

    async def refresh_device_tags(self, retries=0):
        """Read the tags of the devices' variables, and rebuild the devices table. Right after loading, the variable
        storage may not be connected yet: retry (once a second) up to retries times"""
        for attempt in range(retries + 1):
            try:
                db = self.core.device_manager.get_device_subscription("variable_storage").GetDefaultClient()
                self._styles = await load_tag_styles(self.core, db)
                infos = await db.async_query_variables_info('{"device": "device_manager"}', None)
                self._device_tags = {i.name: list(i.tags or []) for i in infos}
                self._rebuild = True
                return
            except Exception:
                if attempt == retries:
                    traceback.print_exc()
                    return
            await asyncio.sleep(1)

    async def device_manager_changed(self):
        await self.refresh_configurations()
        await self.refresh_device_tags()

    @vue_method
    async def device_tags(self, nickname):
        try:
            if await edit_variable_tags(self.core, "device_manager", nickname):
                await self.refresh_device_tags()
        except Exception:
            traceback.print_exc()

    def _tags_html(self, nickname):
        tags = self._device_tags.get(nickname, [])
        if self._styles is None:
            return " ".join(tags)
        return self._styles.tags_html(tags)

    @vue_method
    def device_add(self, evt):
        self.bv_modal.show("add-device-modal")
        self.core.create_task(self.refresh_device_add())

    @vue_method
    async def add_device_selected(self, selected_device):
        try:
            self.bv_modal.hide("add-device-modal")
            nickname = await self._prompt_nickname()
            if nickname is None:
                return
            dev_manager = self.core.device_manager.device_manager.GetDefaultClient()
            ident_util = IdentifierUtil(client_obj=dev_manager)
            dev = ident_util.StringToIdentifier(selected_device)
            await dev_manager.async_add_device(dev, nickname, [], None)
        except:
            traceback.print_exc()
            dialogs.alert(f"Add device failed:\n\n{traceback.format_exc()}")

    async def _prompt_nickname(self):
        nickname = await dialogs.prompt("Enter a nickname for the device")
        if nickname is None or not nickname.strip():
            return None
        return nickname.strip()

    @vue_method
    async def add_service_selected(self, node, service_name, anonymous_node=False):
        try:
            self.bv_modal.hide("add-device-modal")
            if anonymous_node:
                ok = await dialogs.confirm(
                    f"The node of the service {service_name} has no name: its NodeID may change when it restarts, "
                    "and then PyRI can no longer connect to it.\n\nTo connect by host and port instead, use Add by "
                    "URL with a URL without nodeid (such as rr+tcp://host:port?service=name).\n\nAdd it anyway?",
                    ok_text="Add anyway",
                )
                if not ok:
                    return
            nickname = await self._prompt_nickname()
            if nickname is None:
                return
            dev_manager = self.core.device_manager.device_manager.GetDefaultClient()
            ident_util = IdentifierUtil(client_obj=dev_manager)
            await dev_manager.async_add_service(ident_util.StringToIdentifier(node), service_name, nickname, [], None)
        except Exception:
            traceback.print_exc()
            dialogs.alert(f"Add service failed:\n\n{traceback.format_exc()}")

    @vue_method
    async def add_by_url(self, *args):
        """Add a service by its URL: the device manager connects to it and describes it, the user confirms, then
        names it"""
        if self.add_url_busy:
            return
        url = await dialogs.prompt(
            "Robot Raconteur URL of the service (such as rr+tcp://host:port?service=name)", default=self._last_url
        )
        if url is None or not url.strip():
            return
        url = url.strip()
        self._last_url = url
        dev_manager = self.core.device_manager.device_manager.GetDefaultClient()
        self.add_url_busy = True
        try:
            check = await dev_manager.async_check_service_url(url, None)
        except Exception as e:
            # The device manager's message says what is wrong (an expected error: no traceback)
            await dialogs.alert(f"Could not add {url}:\n\n{getattr(e, 'message', None) or e}")
            return
        finally:
            self.add_url_busy = False

        ident_util = IdentifierUtil(client_obj=dev_manager)
        info = check.info
        if check.is_device:
            kind = f"Device {ident_util.IdentifierToString(info.device)}: it is added as a device"
        else:
            kind = "Raw service (not a device)"
        lines = [
            kind,
            "",
            f"Service: {info.service_name}",
            f"Type: {info.root_object_type}",
        ]
        if info.root_object_implements:
            lines.append(f"Implements: {', '.join(info.root_object_implements)}")
        lines.append(f"Node: {ident_util.IdentifierToString(info.node)}")
        if info.tags:
            lines.append(f"Tags: {', '.join(info.tags)}")
        warnings = list(check.warnings or [])
        if warnings:
            lines += ["", "Warnings:"] + [f"- {w}" for w in warnings]
        if not await dialogs.confirm("\n".join(lines), ok_text="Add"):
            return
        nickname = await self._prompt_nickname()
        if nickname is None:
            return
        try:
            self.bv_modal.hide("add-device-modal")
            await dev_manager.async_add_service_url(url, nickname, [], None)
        except Exception as e:
            traceback.print_exc()
            await dialogs.alert(f"Could not add {url}:\n\n{getattr(e, 'message', None) or e}")

    @vue_method
    async def device_info(self, dev_name):
        try:
            dev_manager = self.core.device_manager.device_manager.GetDefaultClient()
            d = await dev_manager.async_getf_device_info(dev_name, None)
            vue_devs = []
            ident_util = IdentifierUtil(client_obj=dev_manager)

            d2 = {
                "device": ident_util.IdentifierToString(d.device),
                "parent_device": ident_util.IdentifierToString(d.parent_device),
                "manufacturer": ident_util.IdentifierToString(d.manufacturer),
                "model": ident_util.IdentifierToString(d.model),
                "serial_number": d.serial_number,
                "user_description": d.user_description,
                "service_name": d.service_name,
                "urls": "<br>".join(d.urls),
                "root_object_type": d.root_object_type,
                "root_object_implements": "<br>".join(d.root_object_implements or []),
                "tags": ", ".join(getattr(d, "tags", None) or []),
            }
            vue_devs.append(d2)

            self.selected_device_info = to_js2(vue_devs)
            self.bv_modal.show("device-info-modal")
        except:
            traceback.print_exc()
            dialogs.alert(f"Get device info failed:\n\n{traceback.format_exc()}")

    @vue_method
    async def device_remove(self, dev_name):
        ret = await dialogs.confirm(f"Remove device {dev_name}?")
        if not ret:
            return
        try:
            dev_manager = self.core.device_manager.device_manager.GetDefaultClient()
            await dev_manager.async_remove_device(dev_name, None)
        except:
            traceback.print_exc()
            dialogs.alert(f"Device remove failed:\n\n{traceback.format_exc()}")

    @vue_method
    async def device_remove_selected(self, *args):

        b_device_table = self.refs.device_list
        selections = b_device_table.getSelections()
        dev_names = []
        count = len(selections)
        for i in range(count):
            t = selections[i]
            dev_names.append(t.nickname)

        if len(dev_names) == 0:
            return

        dev_names_text = ", ".join(dev_names)
        ret = await dialogs.confirm(f"Remove devices {dev_names_text}?")
        if not ret:
            return
        try:
            dev_manager = self.core.device_manager.device_manager.GetDefaultClient()
            for dev_name in dev_names:
                await dev_manager.async_remove_device(dev_name, None)
        except:
            traceback.print_exc()
            dialogs.alert(f"Device remove failed:\n\n{traceback.format_exc()}")

    @vue_method
    def implemented_types(self, nickname):

        implemented_types = None
        device_infos = None

        try:
            device_infos = self.core.device_infos[nickname]
        except KeyError:
            return ""
        try:
            implemented_types = [SplitQualifiedName(device_infos["device_info"].root_object_type)[1]]
            root_object_implements = device_infos["device_info"].root_object_implements
            if root_object_implements is not None:
                implemented_types += [SplitQualifiedName(r)[1] for r in root_object_implements]

        except:
            return ""
        return ", ".join(implemented_types)

    def _device_name(self, devices_states, nickname):
        """The device's name, or for a raw service (no device identifier) its service name"""
        try:
            device = devices_states.devices_states[nickname].device
            if device is not None and device.name:
                return device.name
        except Exception:
            pass
        try:
            return self.core.device_infos[nickname]["device_info"].service_name or ""
        except Exception:
            return ""

    def core_ready(self):
        super().core_ready()

        self.core.create_task(self.run())
        self.core.create_task(self.refresh_device_tags(retries=60))
        # Configuration changes pass any filter
        # And device changes, such as their tags
        self._variable_changes = VariableChangeWatcher(
            self.core, '{"device": "device_manager"}', self.device_manager_changed
        )
        self._variable_changes.start()

    def before_destroy(self):
        super().before_destroy()
        if self._variable_changes is not None:
            self._variable_changes.stop()
            self._variable_changes = None

    async def run(self):
        await asyncio.sleep(0.1)

        last_devices = set()

        device_table = []

        while True:
            try:
                devices_states = self.core.devices_states
                show_quiet = bool(self.show_quiet)
                # The devices the table shows: a quiet device only while it is not ready, unless Show quiet
                new_devices = set()
                for d in self.core.active_device_names:
                    try:
                        status = util.device_status_name(devices_states, d)
                    except Exception:
                        status = "disconnected"
                    if device_visible(self._device_tags.get(d), status, show_quiet):
                        new_devices.add(d)
                table_updated = False
                if new_devices != last_devices or self._rebuild:
                    self._rebuild = False
                    # TODO: Remove old code
                    # getattr(self.vue,"$data").active_device_names = to_js2(new_devices)
                    # last_devices = set(new_devices)
                    # for d in last_devices:
                    #     try:
                    #         getattr(self.vue,"$data").device_names[d] = devices_states.devices_states[d].device.name
                    #         getattr(self.vue,"$data").device_state_flags[d] = util.device_state_flags(devices_states, d)
                    #     except:
                    #         pass
                    last_devices = set(new_devices)
                    new_table = []
                    for d in sorted(last_devices):
                        d1 = {
                            "nickname": d,
                            "device_name": "",
                            "types": "",
                            "status": "disconnected",
                            "state_flags": "",
                            "tags": self._tags_html(d),
                            "select": False,
                        }

                        d1["device_name"] = self._device_name(devices_states, d)
                        try:
                            d1["state_flags"] = util.device_state_flags(devices_states, d)
                        except:
                            pass
                        new_table.append(d1)
                    self.device_list = to_js2(new_table)
                    device_table = new_table
                    table_updated = True

                if not table_updated:
                    b_device_table = self.refs.device_list

                    for i in range(len(device_table)):
                        t = device_table[i]
                        d = t["nickname"]
                        try:
                            new_status = util.device_status_name(devices_states, d)
                            if t["status"] != new_status:
                                b_device_table.updateCell(to_js2({"index": i, "field": "status", "value": new_status}))
                                t["status"] = new_status

                            new_flags = util.device_state_flags(devices_states, d)
                            if t["state_flags"] != new_flags:
                                b_device_table.updateCell(
                                    to_js2({"index": i, "field": "state_flags", "value": new_flags})
                                )
                                t["state_flags"] = new_flags
                        except:
                            traceback.print_exc()

                        try:
                            d_name = self._device_name(devices_states, d)
                            if t["device_name"] != d_name:
                                b_device_table.updateCell(to_js2({"index": i, "field": "device_name", "value": d_name}))
                                t["device_name"] = d_name
                        except:
                            pass

                        try:
                            implemented_types = self.implemented_types(d)
                            if t["types"] != implemented_types:
                                b_device_table.updateCell(
                                    to_js2({"index": i, "field": "types", "value": implemented_types})
                                )
                                t["types"] = implemented_types
                        except:
                            traceback.print_exc()
                            pass

                        # new_flags[d] = ""
                        # new_status[d] = "error"

                # getattr(self.vue,"$data").active_device_status = to_js2(new_status)

                # getattr(self.vue,"$data").device_state_flags = to_js2(new_flags)

            except:
                traceback.print_exc()
                self.device_list = to_js2([])
                # Rebuild the table on the next update, not only when the devices change
                last_devices = set()
                device_table = []

            await asyncio.sleep(0.5)


def register_vue_components():
    vue_register_component("pyri-devices", PyriDevicesComponent)
