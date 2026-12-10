from typing import List, Any, Dict
import RobotRaconteur as RR
from RobotRaconteurCompanion.Util import DateTimeUtil as rr_datetime_util
from RobotRaconteurCompanion.Util import IdentifierUtil as rr_ident_util
import json
import threading
import time
from pyri.device_manager_client import _DeviceManagerConnectFilter
from pyri.util.variable_storage import new_variable_definition
from pyri.util.device_tags import parse_device_tags, is_quiet_device_tags, QUIET_VARIABLE_TAG


def _get_all_candidate_urls(service_info, node):
    # TODO: Check that url nodeid and nodename match service_info

    try:
        node_info = node.GetDetectedNodeCacheInfo(service_info.NodeID)
    except:
        return service_info.ConnectionURL

    ret = []
    for u in node_info.ConnectionURL:
        u = u.replace("&service=RobotRaconteurServiceIndex", "")
        u = u.replace("service=RobotRaconteurServiceIndex&", "")
        ret.append(f"{u}&service={service_info.Name}")

    return ret


def _service_info_to_pyri_device_info(
    service_info, pyri_device_info_type, ident_util: rr_ident_util.IdentifierUtil, node
):

    # TODO: strict type checking of incoming data
    ret = pyri_device_info_type()
    ret.node = ident_util.CreateIdentifier(service_info.NodeName, str(service_info.NodeID))
    ret.service_name = service_info.Name
    ret.urls = _get_all_candidate_urls(service_info, node)  # service_info.ConnectionURL
    ret.root_object_type = service_info.RootObjectType
    if service_info.RootObjectImplements is not None:
        ret.root_object_implements = list(service_info.RootObjectImplements)
    ret.tags = []
    if service_info.Attributes is not None:
        a = service_info.Attributes
        if "device" in a:
            ret.device = ident_util.StringToIdentifier(a["device"].data)
        if "parent_device" in a:
            ret.parent_device = ident_util.StringToIdentifier(a["parent_device"].data)
        if "manufacturer" in a:
            try:
                ret.manufacturer = ident_util.StringToIdentifier(a["manufacturer"].data)
            except:
                pass
        if "model" in a:
            try:
                ret.model = ident_util.StringToIdentifier(a["model"].data)
            except:
                pass
        if "serial_number" in a:
            ret.serial_number = a["serial_number"].data
        if "user_description" in a:
            ret.user_description = a["user_description"].data
        if "tags" in a:
            try:
                ret.tags = parse_device_tags(a["tags"].data)
            except Exception:
                pass

    return ret


class DeviceManager(object):
    def __init__(
        self, variable_storage_url, variable_storage_identifier, device_info=None, node: RR.RobotRaconteurNode = None
    ):
        self._lock = threading.RLock()
        if node is None:
            self._node = RR.RobotRaconteurNode.s
        else:
            self._node = node
        self.device_info = device_info
        self._pyri_device_info_type = self._node.GetStructureType("tech.pyri.device_manager.PyriDeviceInfo")
        self._device_not_found = self._node.GetExceptionType("tech.pyri.device_manager.DeviceNotFound")

        self._datetime_util = rr_datetime_util.DateTimeUtil(self._node)
        self._ident_util = rr_ident_util.IdentifierUtil(self._node)

        filter_ = RR.ServiceSubscriptionFilter()
        filter_.TransportSchemes = ["rr+tcp"]
        self._discovery = self._node.SubscribeServiceInfo2("com.robotraconteur.device.Device", filter_)

        self._discovery.ServiceDetected += self._service_detected
        self._discovery.ServiceLost += self._service_lost

        self.device_added = RR.EventHook()
        self.device_removed = RR.EventHook()
        self.device_updated = RR.EventHook()
        self.device_detected = RR.EventHook()
        self.device_lost = RR.EventHook()

        if variable_storage_url is not None:
            self._variable_storage = self._node.SubscribeService(variable_storage_url)
        else:
            if variable_storage_identifier is None:
                variable_storage_identifier = "pyri_variable_storage"
            filter = _DeviceManagerConnectFilter(self._node, variable_storage_identifier)
            self._variable_storage = self._node.SubscribeServiceByType(
                "tech.pyri.variable_storage.VariableStorage", filter.get_filter()
            )

        self._closed = False
        self._watch_thread = threading.Thread(target=self._watch_configuration_thread, daemon=True)
        self._watch_thread.start()

    def _service_detected(self, sub, sub_id, service_info2):
        dev_info = _service_info_to_pyri_device_info(
            service_info2, self._pyri_device_info_type, self._ident_util, self._node
        )
        if dev_info.device is not None:
            self.device_detected.fire(dev_info.device)

    def _service_lost(self, sub, sub_id, service_info2):
        dev_info = _service_info_to_pyri_device_info(
            service_info2, self._pyri_device_info_type, self._ident_util, self._node
        )
        if dev_info.device is not None:
            self.device_lost.fire(dev_info.device)

    def getf_detected_devices(self):
        with self._lock:
            ret_local = []
            ret_other = []
            devices = self._discovery.GetDetectedServiceInfo2()

            local_prefix = ["rr+local", "rr+hardware", "rr+intra"]

            for d in devices.values():
                d2 = _service_info_to_pyri_device_info(d, self._pyri_device_info_type, self._ident_util, self._node)
                # Check if device is local by checking if any url has rr+local, rr+hardware, or rr+intra prefix.
                if any(any(u.startswith(p) for p in local_prefix) for u in d2.urls):
                    ret_local.append(d2)
                else:
                    ret_other.append(d2)

            return ret_local + ret_other

    def getf_active_devices(self):
        """The active devices of the current configuration. An active device is a per-configuration variable of the
        device manager: a device without a value in the current configuration (such as a real robot in the sim
        configuration) is not active. A plain variable (from before configurations) is active in every one"""
        with self._lock:
            var_storage = self._variable_storage.GetDefaultClient()
            device_var_names = var_storage.filter_variables("device_manager", ".*", ["system:active_device"])
            current = var_storage.getf_current_configuration()
            active_devs_vars = []
            for v_name in device_var_names:
                try:
                    v = var_storage.getf_variable_value_for_configuration("device_manager", v_name, current)
                except RR.RobotRaconteurException as e:
                    if "VariableConfigurationValueNotFound" in (e.errorname or "") or "VariableNotFound" in (
                        e.errorname or ""
                    ):
                        continue
                    raise
                active_devs_vars.append(v.data)

            return active_devs_vars

    def _watch_configuration_thread(self):
        # When the current configuration changes, the active devices change: fire the events, so that the clients
        # (DeviceManagerClient) refresh
        while not self._closed:
            gen = None
            try:
                var_storage = self._variable_storage.GetDefaultClient()
                configuration_change = self._node.GetConstants("tech.pyri.variable_storage", var_storage)[
                    "VariableChangeType"
                ]["configuration"]
                gen = var_storage.getf_variable_changes(json.dumps({"device": "device_manager"}))
                before = {d.nickname: d for d in self.getf_active_devices()}
                while not self._closed:
                    res = gen.Next()
                    if not res.complete or any(c.change_type == configuration_change for c in res.changes):
                        after = {d.nickname: d for d in self.getf_active_devices()}
                        self._fire_device_changes(before, after)
                        before = after
            except Exception:
                if self._closed:
                    return
                time.sleep(1)
            finally:
                if gen is not None:
                    try:
                        gen.Close()
                    except Exception:
                        pass

    def _fire_device_changes(self, before, after):
        for nickname in before:
            if nickname not in after:
                self.device_removed.fire(nickname)
        for nickname, d in after.items():
            if nickname not in before:
                self.device_added.fire(d.device, nickname)
            else:
                self.device_updated.fire(nickname)

    def getf_detected_device_info(self, device_ident):

        devices = self.getf_detected_devices()

        # TODO: More efficient search for device
        for d in devices:
            if self._ident_util.IsIdentifierAny(d.device):
                continue
            if self._ident_util.IsIdentifierMatch(device_ident, d.device):
                return d
        raise self._device_not_found(f"Device {self._ident_util.IdentifierToString(device_ident)} not found")

    def getf_device_info(self, nickname):
        with self._lock:
            var_storage = self._variable_storage.GetDefaultClient()
            device_info = var_storage.getf_variable_value("device_manager", nickname).data
            return device_info

    def _add_device_variable(self, device_ident, nickname, associated_devices, replace):
        var_storage = self._variable_storage.GetDefaultClient()
        var_consts = self._node.GetConstants("tech.pyri.variable_storage", var_storage)
        variable_persistence = var_consts["VariablePersistence"]
        device_info = self.getf_detected_device_info(device_ident)
        device_info.nickname = nickname
        device_info.associated_devices = associated_devices or []
        value = RR.VarValue(device_info, "tech.pyri.device_manager.PyriDeviceInfo")
        # A device (robot, tool, camera) belongs to the current configuration, so a cell can have real and sim
        # devices with the same nicknames. PyRI's own services are needed in every configuration
        per_configuration = not str(device_info.root_object_type).startswith("tech.pyri.")
        # A quiet device (tagged pyri.quiet by its service, such as PyRI's own services) is hidden in the devices
        # list while it is ready
        tags = ["system:active_device"]
        if is_quiet_device_tags(device_info.tags):
            tags.append(QUIET_VARIABLE_TAG)
        if nickname in var_storage.getf_variable_names("device_manager"):
            info = var_storage.getf_variable_info("device_manager", nickname)
            if info.per_configuration and info.configuration not in var_storage.getf_variable_configurations(
                "device_manager", nickname
            ):
                # The nickname is used in another configuration: add the device to this one
                var_storage.setf_variable_value("device_manager", nickname, value)
                return
            if not replace:
                raise RR.InvalidOperationException(f"Device {nickname} already exists")
            if info.per_configuration:
                var_storage.setf_variable_value("device_manager", nickname, value)
                return
            # Replace: keep the tags the user gave the device
            current_tags = list(var_storage.getf_variable_tags("device_manager", nickname) or [])
            tags = current_tags + [t for t in tags if t not in current_tags]
        var_storage.add_variable3(
            new_variable_definition(
                self._node,
                var_storage,
                "device_manager",
                nickname,
                "tech.pyri.device_manager.PyriDeviceInfo",
                value,
                tags,
                persistence=variable_persistence["const"],
                per_configuration=per_configuration,
            ),
            replace,
        )

    def add_device(self, device_ident, nickname, associated_devices):
        # TODO: check device name format
        with self._lock:
            self._add_device_variable(device_ident, nickname, associated_devices, False)
            self._node.PostToThreadPool(lambda: self.device_added.fire(device_ident, nickname))

    def replace_device(self, device_ident, nickname, associated_devices):
        with self._lock:
            self._add_device_variable(device_ident, nickname, associated_devices, True)
            self._node.PostToThreadPool(lambda: self.device_updated.fire(nickname))

    def remove_device(self, nickname):
        """Remove the device from the current configuration (from every configuration for a plain variable)"""
        with self._lock:
            var_storage = self._variable_storage.GetDefaultClient()
            info = var_storage.getf_variable_info("device_manager", nickname)
            configs = var_storage.getf_variable_configurations("device_manager", nickname)
            if info.per_configuration and info.configuration not in configs:
                raise self._device_not_found(f"Device {nickname} is not in the configuration {info.configuration}")
            if info.per_configuration and any(c != info.configuration for c in configs):
                var_storage.delete_variable_value_for_configuration("device_manager", nickname, info.configuration)
            else:
                var_storage.delete_variable("device_manager", nickname)
            self._node.PostToThreadPool(lambda: self.device_removed.fire(nickname))

    def close(self):
        self._closed = True
        with self._lock:
            self._discovery.Close()
