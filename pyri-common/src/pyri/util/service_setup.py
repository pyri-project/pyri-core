import RobotRaconteur as RR
import argparse

import RobotRaconteurCompanion as RRC
from pyri.device_manager_client import DeviceManagerClient
from RobotRaconteurCompanion.Util.InfoFileLoader import InfoFileLoader
from RobotRaconteurCompanion.Util.AttributesUtil import AttributesUtil
from RobotRaconteurCompanion.Util.RobotUtil import RobotUtil
from RobotRaconteurCompanion.Util.GeometryUtil import GeometryUtil
from pyri.util.robotraconteur import add_default_ws_origins
from pyri.plugins import robdef as robdef_plugins

import importlib.resources
import io
import sys
import os
import drekar_launch_process


def fix_device_info_extended(device_info):
    """Wrap the plain lists of DeviceInfo.extended in VarValues. RobotRaconteurCompanion's InfoParser puts the tags of
    an info file (tags: [pyri.quiet]) in extended["tags"] as a plain list of Identifier VarValues, but extended is a
    varvalue{string}: packing the device_info property then fails, and crashed the service (a segfault in
    _PackMessageElement on Python 3.14) when a client read it. Call it after AttributesUtil, which reads the plain list"""
    extended = getattr(device_info, "extended", None)
    if not extended:
        return
    for k, v in list(extended.items()):
        if isinstance(v, list):
            extended[k] = RR.VarValue(v, "varvalue{list}")


import importlib.metadata

PyriService_NodeSetup_Default_Flags = (
    RR.RobotRaconteurNodeSetupFlags_SERVER_DEFAULT | RR.RobotRaconteurNodeSetupFlags_TCP_TRANSPORT_IPV4_DISCOVERY
)
PyriService_NodeSetup_Default_AllowedOverride = RR.RobotRaconteurNodeSetupFlags_SERVER_DEFAULT_ALLOWED_OVERRIDE


class PyriServiceNodeSetup(RR.RobotRaconteurNodeSetup):
    def __init__(
        self,
        node_name,
        tcp_port,
        flags=PyriService_NodeSetup_Default_Flags,
        allowed_overrides=PyriService_NodeSetup_Default_AllowedOverride,
        node=None,
        argv=None,
        rr_config=None,
        extra_service_defs=(),
        device_info_type="com.robotraconteur.device.DeviceInfo",
        device_info_arg=None,
        default_info=None,
        arg_parser=None,
        display_description="PyRI Generic Service",
        no_standard_robdef=False,
        no_device_manager=False,
        device_manager_autoconnect=True,
        register_plugin_robdef=False,
        distribution_name=None,
        version=None,
    ):

        # Initialize node setup superclass
        super().__init__(node_name, tcp_port, flags, allowed_overrides, node, argv, rr_config)

        # If passed node is None, assume default node
        if node is None:
            node = RR.RobotRaconteurNode.s

        # Set up and parse arguments
        if arg_parser is None:
            arg_parser = argparse.ArgumentParser(description=display_description)
        if device_info_arg is None:
            arg_parser.add_argument(
                "--device-info-file",
                type=argparse.FileType("r"),
                default=None,
                required=False,
                help="Info file for service",
            )

        arg_parser.add_argument(
            "--device-manager-url",
            type=str,
            default=None,
            required=False,
            help="Robot Raconteur URL for device manager service",
        )
        arg_parser.add_argument(
            "--device-manager-identifier",
            type=str,
            default=None,
            required=False,
            help="Robot Raconteur identifier for device manager service",
        )
        arg_parser.add_argument(
            "--pyri-webui-server-port",
            type=int,
            default=8000,
            help="The PyRI WebUI port for websocket origin (default 8000)",
        )

        if version is not None:
            arg_parser.add_argument("-V", "--version", action="version", version=f"%(prog)s {version}")
        elif distribution_name is not None:
            version1 = importlib.metadata.version(distribution_name)
            arg_parser.add_argument("-V", "--version", action="version", version=f"%(prog)s {version1}")

        args, _ = arg_parser.parse_known_args()
        self._argparse_results = args

        if not no_standard_robdef:
            # Register standard service types
            RRC.RegisterStdRobDefServiceTypes(node)

        if register_plugin_robdef:
            # Register all plugin robdef if requested
            robdef_plugins.register_all_plugin_robdefs(node)

        # Register additional passed service types
        extra_defs = []
        for d in extra_service_defs:
            if isinstance(d, tuple):
                packg, res = d
                extra_defs.append(importlib.resources.files(packg).joinpath(res).read_text(encoding="utf-8"))
            elif isinstance(d, io.TextIOBase):
                extra_defs.append(d.read())
            else:
                extra_defs.append(d)
        if len(extra_defs) > 0:
            node.RegisterServiceTypes(extra_defs)

        if device_info_arg is None:
            device_info_arg = "device-info-file"

        device_info_arg_res = getattr(args, device_info_arg.replace("-", "_"))
        if device_info_arg_res is None:
            if isinstance(default_info, tuple):
                info_packg, info_res = default_info
                device_info_text = importlib.resources.files(info_packg).joinpath(info_res).read_text(encoding="utf-8")
            elif isinstance(d, io.TextIOBase):
                device_info_text = default_info.read()
            else:
                device_info_text = default_info
        else:
            with device_info_arg_res:
                device_info_text = device_info_arg_res.read()

        info_loader = InfoFileLoader(node)
        any_device_info, device_ident_fd = info_loader.LoadInfoFileFromString(
            device_info_text, device_info_type, "device"
        )
        if device_info_type == "com.robotraconteur.device.DeviceInfo":
            device_info = any_device_info
        else:
            device_info = any_device_info.device_info

        attributes_util = AttributesUtil(node)
        device_attributes = attributes_util.GetDefaultServiceAttributesFromDeviceInfo(device_info)
        fix_device_info_extended(device_info)

        add_default_ws_origins(self.tcp_transport, args.pyri_webui_server_port)

        if not no_device_manager:
            self._device_manager = DeviceManagerClient(
                device_manager_url=args.device_manager_url,
                device_manager_identifier=args.device_manager_identifier,
                node=node,
                autoconnect=device_manager_autoconnect,
            )
        else:
            self._device_manager = None

        self._device_info = device_info
        self._any_device_info = any_device_info
        self._device_ident_fd = device_ident_fd
        self._device_attributes = device_attributes
        self.node = node

    @property
    def device_manager(self):
        return self._device_manager

    @property
    def device_info_struct(self):
        return self._device_info

    @property
    def info_struct(self):
        return self._any_device_info

    @property
    def argparse_results(self):
        return self._argparse_results

    def wait_exit(self):
        drekar_launch_process.wait_exit()

    def wait_exit_callback(self, callback):
        drekar_launch_process.wait_exit_callback(callback)

    def wait_exit_stop_loop(self, loop):
        drekar_launch_process.wait_exit_stop_loop(loop)

    def register_service(self, service_name, service_obj_type, service_obj):
        ctx = self.node.RegisterService(service_name, service_obj_type, service_obj)
        ctx.SetServiceAttributes(self._device_attributes)
        return ctx
