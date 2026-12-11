from typing import List, Any, Dict
import RobotRaconteur as RR
from RobotRaconteurCompanion.Util import DateTimeUtil as rr_datetime_util
from RobotRaconteurCompanion.Util import IdentifierUtil as rr_ident_util
import json
import urllib.parse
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


DEVICE_TYPE = "com.robotraconteur.device.Device"
"""The Robot Raconteur type of a device: a service whose root object implements it is a device"""

_SERVICE_INDEX_TYPE = "RobotRaconteurServiceIndex.ServiceIndex"

# The URL schemes a service added by URL may use: the device manager, devices states and clients on other machines
# connect to it. rr+local, rr+intra and rr+hardware only work on the machine (or in the process) of the service
_URL_SCHEMES = ("rr+tcp", "rrs+tcp", "rr+ws", "rrs+ws", "rr+wss", "rrs+wss")

# How long to wait to connect to a service added by URL, in seconds
_URL_CONNECT_TIMEOUT = 5
# The longest wait of getf_active_devices_wait, in seconds: below the Robot Raconteur request timeout (15 s)
_ACTIVE_DEVICES_MAX_WAIT = 10


def is_device_type(root_object_type, root_object_implements):
    """True if a service's root object is a device (implements com.robotraconteur.device.Device)"""
    return root_object_type == DEVICE_TYPE or DEVICE_TYPE in (root_object_implements or [])


def _fill_from_attributes(ret, attributes, ident_util: rr_ident_util.IdentifierUtil):
    """Fill the device fields of a PyriDeviceInfo from the service attributes of a service (as Robot Raconteur
    Companion's AttributesUtil sets them for a device): a dict of VarValues"""
    ret.tags = []
    if attributes is None:
        return
    a = attributes
    if "device" in a:
        try:
            ret.device = ident_util.StringToIdentifier(a["device"].data)
        except Exception:
            pass
    if "parent_device" in a:
        try:
            ret.parent_device = ident_util.StringToIdentifier(a["parent_device"].data)
        except Exception:
            pass
    if "manufacturer" in a:
        try:
            ret.manufacturer = ident_util.StringToIdentifier(a["manufacturer"].data)
        except Exception:
            pass
    if "model" in a:
        try:
            ret.model = ident_util.StringToIdentifier(a["model"].data)
        except Exception:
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
    else:
        ret.root_object_implements = []
    _fill_from_attributes(ret, service_info.Attributes, ident_util)

    return ret


def check_url_syntax(url):
    """Check the URL of a service added by URL, before connecting. Returns the parsed URL and its query parameters;
    raises ValueError with the reason"""
    url = (url or "").strip()
    if not url:
        raise ValueError("the URL is empty")
    u = urllib.parse.urlparse(url)
    if u.scheme in ("rr+local", "rr+intra", "rr+hardware"):
        raise ValueError(f"{u.scheme} URLs only work on the machine of the service: use a network URL (such as rr+tcp)")
    if u.scheme not in _URL_SCHEMES:
        raise ValueError(
            f"unknown URL scheme '{u.scheme}': expected one of {', '.join(_URL_SCHEMES)} (such as "
            "rr+tcp://host:port?service=name)"
        )
    if not u.hostname:
        raise ValueError("the URL has no host")
    query = urllib.parse.parse_qs(u.query)
    if not query.get("service", [""])[0]:
        raise ValueError("the URL has no service parameter (such as ?service=name)")
    return u, query


def url_warnings(parsed_url, query):
    """The warnings of a service added by URL (it is still added)"""
    warnings = []
    pins_node = bool(query.get("nodeid", [""])[0] or query.get("nodename", [""])[0])
    if not pins_node:
        warnings.append(
            "The URL has no nodeid or nodename: it connects to whatever node is at "
            f"{parsed_url.hostname}:{parsed_url.port or ''}".rstrip(":")
        )
    host = parsed_url.hostname or ""
    if host == "localhost" or host.startswith("127.") or host == "::1":
        warnings.append("The URL uses localhost: only PyRI services on the same machine as the service can connect")
    return warnings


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
        self._pyri_url_service_check_type = self._node.GetStructureType("tech.pyri.device_manager.PyriUrlServiceCheck")
        # All the services (an empty list of types): the devices, and the raw services (that are not devices)
        self._discovery = self._node.SubscribeServiceInfo2([], filter_)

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
        if not is_device_type(service_info2.RootObjectType, service_info2.RootObjectImplements):
            return
        dev_info = _service_info_to_pyri_device_info(
            service_info2, self._pyri_device_info_type, self._ident_util, self._node
        )
        if dev_info.device is not None:
            self.device_detected.fire(dev_info.device)

    def _service_lost(self, sub, sub_id, service_info2):
        if not is_device_type(service_info2.RootObjectType, service_info2.RootObjectImplements):
            return
        dev_info = _service_info_to_pyri_device_info(
            service_info2, self._pyri_device_info_type, self._ident_util, self._node
        )
        if dev_info.device is not None:
            self.device_lost.fire(dev_info.device)

    def _detected_infos(self, only_devices):
        """The detected services (only the devices if only_devices), the local ones first"""
        with self._lock:
            ret_local = []
            ret_other = []
            services = self._discovery.GetDetectedServiceInfo2()

            local_prefix = ["rr+local", "rr+hardware", "rr+intra"]

            for d in services.values():
                if d.RootObjectType == _SERVICE_INDEX_TYPE:
                    continue
                if only_devices and not is_device_type(d.RootObjectType, d.RootObjectImplements):
                    continue
                d2 = _service_info_to_pyri_device_info(d, self._pyri_device_info_type, self._ident_util, self._node)
                # Check if device is local by checking if any url has rr+local, rr+hardware, or rr+intra prefix.
                if any(any(u.startswith(p) for p in local_prefix) for u in d2.urls):
                    ret_local.append(d2)
                else:
                    ret_other.append(d2)

            return ret_local + ret_other

    def getf_detected_devices(self):
        return self._detected_infos(True)

    def getf_detected_services(self):
        """All the detected services: the devices and the raw services (that are not devices)"""
        return self._detected_infos(False)

    def getf_detected_service_info(self, node_ident, service_name):
        for d in self._detected_infos(False):
            if d.service_name != service_name:
                continue
            if self._ident_util.IsIdentifierMatch(node_ident, d.node):
                return d
        raise self._device_not_found(
            f"Service {service_name} of node {self._ident_util.IdentifierToString(node_ident)} not found"
        )

    def _is_addable_device(self, info):
        """True if the service is a device that has a device identifier: it is added as a device"""
        return (
            is_device_type(info.root_object_type, info.root_object_implements)
            and info.device is not None
            and not self._ident_util.IsIdentifierAny(info.device)
        )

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

    def getf_active_devices_wait(self, timeout):
        """Same as getf_active_devices, but waits up to timeout seconds for the variable storage connection, for
        example just after the services start. The wait is capped below the Robot Raconteur request timeout"""
        if timeout < 0 or timeout > _ACTIVE_DEVICES_MAX_WAIT:
            timeout = _ACTIVE_DEVICES_MAX_WAIT
        # Wait outside the lock: the other calls go on meanwhile
        res, _ = self._variable_storage.TryGetDefaultClientWait(timeout)
        if not res:
            raise RR.ConnectionException("The device manager is not connected to the variable storage")
        return self.getf_active_devices()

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

    def _add_info_variable(self, device_info, nickname, associated_devices, replace):
        """Add (or replace) the device manager variable of a device or service, from its info"""
        var_storage = self._variable_storage.GetDefaultClient()
        var_consts = self._node.GetConstants("tech.pyri.variable_storage", var_storage)
        variable_persistence = var_consts["VariablePersistence"]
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

    def _add_info(self, device_info, nickname, associated_devices, replace):
        with self._lock:
            self._add_info_variable(device_info, nickname, associated_devices, replace)
            if replace:
                self._node.PostToThreadPool(lambda: self.device_updated.fire(nickname))
            else:
                device = device_info.device
                self._node.PostToThreadPool(lambda: self.device_added.fire(device, nickname))

    def add_device(self, device_ident, nickname, associated_devices):
        # TODO: check device name format
        self._add_info(self.getf_detected_device_info(device_ident), nickname, associated_devices, False)

    def replace_device(self, device_ident, nickname, associated_devices):
        self._add_info(self.getf_detected_device_info(device_ident), nickname, associated_devices, True)

    def _add_service(self, node_ident, service_name, nickname, associated_devices, replace):
        info = self.getf_detected_service_info(node_ident, service_name)
        if self._is_addable_device(info):
            # A device is added as a device, whichever list it was picked from
            info = self.getf_detected_device_info(info.device)
        self._add_info(info, nickname, associated_devices, replace)

    def add_service(self, node_ident, service_name, nickname, associated_devices):
        """Add a detected service by its node and service name. A device is added as a device (as add_device)"""
        self._add_service(node_ident, service_name, nickname, associated_devices, False)

    def replace_service(self, node_ident, service_name, nickname, associated_devices):
        self._add_service(node_ident, service_name, nickname, associated_devices, True)

    def _connect_url(self, url, timeout):
        """Connect to the service at a URL, waiting up to timeout seconds"""
        done = threading.Event()
        result = {}

        def handler(obj, err):
            result["obj"] = obj
            result["err"] = err
            done.set()

        self._node.AsyncConnectService(url, None, None, None, handler, int(timeout * 1000))
        if not done.wait(timeout + 1):
            raise RR.OperationFailedException(f"Could not connect to {url}: timed out after {timeout} s")
        if result["err"] is not None:
            err = result["err"]
            msg = getattr(err, "message", None) or str(err)
            raise RR.OperationFailedException(
                f"Could not connect to {url}: {msg} (services that need a user name and password are not supported)"
            )
        return result["obj"]

    def _url_service_info(self, url):
        """Connect to the service at a URL and describe it: (PyriDeviceInfo, warnings). The info has urls=[url]"""
        try:
            parsed, query = check_url_syntax(url)
        except ValueError as e:
            raise RR.InvalidArgumentException(f"Invalid URL: {e}")
        url = url.strip()
        obj = self._connect_url(url, _URL_CONNECT_TIMEOUT)
        try:
            obj_type = obj.rrinnerstub.RR_objecttype
            service_def_name = obj_type.GetServiceDefinition().Name
            implements = []
            for imp in obj_type.Implements:
                implements.append(imp if "." in imp else f"{service_def_name}.{imp}")

            info = self._pyri_device_info_type()
            info.root_object_type = f"{service_def_name}.{obj_type.Name}"
            info.root_object_implements = implements
            info.service_name = query["service"][0]
            info.urls = [url]
            node_name = self._node.GetServiceNodeName(obj) or ""
            info.node = self._ident_util.CreateIdentifier(node_name, str(self._node.GetServiceNodeID(obj)))
            try:
                attributes = self._node.GetServiceAttributes(obj)
            except Exception:
                attributes = None
            _fill_from_attributes(info, attributes, self._ident_util)

            if is_device_type(info.root_object_type, info.root_object_implements):
                # A device without the service attributes (not set up with Robot Raconteur Companion): its device
                # info has the identifier
                if info.device is None or self._ident_util.IsIdentifierAny(info.device):
                    try:
                        d = obj.device_info
                        for f in ("device", "parent_device", "manufacturer", "model"):
                            if getattr(info, f) is None and getattr(d, f) is not None:
                                setattr(info, f, getattr(d, f))
                        if not info.serial_number and d.serial_number:
                            info.serial_number = d.serial_number
                        if not info.user_description and d.user_description:
                            info.user_description = d.user_description
                    except Exception:
                        pass
        finally:
            try:
                self._node.DisconnectService(obj)
            except Exception:
                pass

        return info, url_warnings(parsed, query)

    def _discovered_device(self, info):
        """The detected device of a service added by URL, or None if discovery does not see it"""
        try:
            return self.getf_detected_device_info(info.device)
        except Exception:
            return None

    def check_service_url(self, url):
        """Connect to the service at a URL and describe it, without adding it"""
        info, warnings = self._url_service_info(url)
        ret = self._pyri_url_service_check_type()
        ret.info = info
        ret.is_device = self._is_addable_device(info)
        ret.discovered = ret.is_device and self._discovered_device(info) is not None
        if ret.is_device and not ret.discovered:
            warnings.append("The device is not discovered: it is added with this URL")
        ret.warnings = warnings
        return ret

    def add_service_url(self, url, nickname, associated_devices):
        """Add the service at a URL (after checking it again). A device that discovery sees is added as a device (as
        add_device); any other service is added with the URL"""
        info, _ = self._url_service_info(url)
        if self._is_addable_device(info):
            discovered = self._discovered_device(info)
            if discovered is not None:
                info = discovered
        self._add_info(info, nickname, associated_devices, False)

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
