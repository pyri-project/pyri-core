"""pyri-core: start the PyRI services and add the default devices.

The services come from the installed plugins (the pyri.plugins.service_node_launch entry points). drekar-launch runs
them: it restarts them as configured, sends them a shutdown request on exit (they wait for it with
drekar-launch-process), and keeps them in a Windows job object or Linux cgroup so they do not outlive pyri-core.
"""

import argparse
import asyncio
import os
import sys
import traceback
from datetime import datetime
from pathlib import Path

import drekar_launch
import drekar_launch_process
import platformdirs
import RobotRaconteur as RR
from RobotRaconteur.Client import RRN
from RobotRaconteurCompanion.Util.IdentifierUtil import IdentifierUtil

from pyri.device_manager_client import _DeviceManagerConnectFilter
from pyri.plugins.service_node_launch import get_all_service_node_launches


DEBUGPY_DEFAULT_PORT = 5678


def parse_debugpy_services(values):
    """--debugpy-service values (NAME or NAME:PORT, or NAME:HOST:PORT) -> {service name: "host:port"}"""
    ret = {}
    for v in values or []:
        name, _, address = v.partition(":")
        if not address:
            address = f"127.0.0.1:{DEBUGPY_DEFAULT_PORT}"
        elif ":" not in address:
            address = f"127.0.0.1:{address}"
        ret[name] = address
    return ret


def service_node_launch_to_task(launch, parser_results, debugpy_address=None):
    """The drekar-launch task that runs a service: python -m <module_main> <args>. With debugpy_address
    ("host:port"), the service runs under debugpy, listening there for a debugger to attach (a plugin developer's
    VS Code Python debugger)"""
    env = os.environ.copy()
    # The service logs are written as the output arrives
    env["PYTHONUNBUFFERED"] = "1"
    debugpy_args = ["-m", "debugpy", "--listen", debugpy_address] if debugpy_address else []
    return drekar_launch.DrekarTask(
        name=launch.name,
        program=sys.executable,
        cwd=os.getcwd(),
        args=debugpy_args + ["-m", launch.module_main] + list(launch.prepare_service_args(parser_results)),
        restart=launch.restart,
        restart_backoff=launch.restart_backoff,
        tags=[],
        environment=env,
        start_delay=0,
        quit_on_terminate=False,
    )


async def add_default_devices(default_devices, exit_event, delay_seconds=5):
    """Add the default devices (identifier name, nickname) to the device manager, retrying until all are
    added"""
    if len(default_devices) == 0:
        return

    connect_filter = _DeviceManagerConnectFilter(RRN, "pyri_device_manager")
    device_manager_sub = RRN.SubscribeServiceByType(
        "tech.pyri.device_manager.DeviceManager", connect_filter.get_filter()
    )
    try:
        await asyncio.sleep(delay_seconds)
        while not exit_event.is_set():
            failed = await _try_add_default_devices(default_devices, device_manager_sub)
            if failed is not None and len(failed) == 0:
                # Keep the connection until PyRI exits: closing it now races with the device_added events of the
                # devices just added, and Robot Raconteur prints a traceback for an event that arrives as it closes
                await exit_event.wait()
                return
            print("Retrying add default devices...")
            await asyncio.sleep(5)
    finally:
        device_manager_sub.Close()


async def _try_add_default_devices(default_devices, device_manager_sub):
    """Returns the nicknames of the devices that could not be added, or None if the device manager is not
    connected"""
    res, c = device_manager_sub.TryGetDefaultClient()
    if not res:
        print("Warning: could not connect to device manager to add default devices")
        return None

    try:
        # Waits for the device manager to connect to the variable storage, just after the services start
        active_devices = await c.async_getf_active_devices_wait(5, None)
    except RR.ConnectionException as e:
        print(f"Warning: could not get the active devices to add default devices: {e.message}")
        return None
    active_device_names = [a.nickname for a in active_devices]

    ident_util = IdentifierUtil(client_obj=c)

    added_devices = []
    failed_devices = []
    for ident_name, nickname in default_devices:
        if nickname in active_device_names:
            continue
        try:
            d_ident = ident_util.CreateIdentifierFromName(ident_name)
            await c.async_add_device(d_ident, nickname, [], None)
            added_devices.append(nickname)
        except Exception as e:
            print(f"Warning: could not add default device {nickname}: {str(e)}")
            failed_devices.append(nickname)
    if len(added_devices) > 0:
        print(f"Added default devices: {added_devices}")
    return failed_devices


def main():
    core = None
    try:
        service_node_launches = []
        for launches in get_all_service_node_launches().values():
            service_node_launches.extend(launches)

        parser = argparse.ArgumentParser("PyRI Core Launcher")
        parser.add_argument(
            "--no-add-default-devices", action="store_true", default=False, help="Don't add default devices"
        )
        parser.add_argument("--quiet", action="store_true", help="Do not echo the services' output to the terminal")
        parser.add_argument("--gui", action="store_true", help="Show a window with a button to stop PyRI")
        parser.add_argument(
            "--debugpy-service",
            action="append",
            metavar="NAME[:PORT]",
            help="Run a service (such as sandbox) under debugpy, listening on 127.0.0.1:PORT (default "
            f"{DEBUGPY_DEFAULT_PORT}) for VS Code's Python debugger to attach: for debugging plugins. Needs debugpy "
            "installed. Can be given more than once, with different ports.",
        )
        for launch in service_node_launches:
            if launch.add_arg_parser_options is not None:
                launch.add_arg_parser_options(parser)

        parser_results, _ = parser.parse_known_args()

        debugpy_services = parse_debugpy_services(parser_results.debugpy_service)
        unknown = set(debugpy_services) - {launch.name for launch in service_node_launches}
        if unknown:
            parser.error(f"--debugpy-service: no service {', '.join(sorted(unknown))}")
        tasks = [
            service_node_launch_to_task(launch, parser_results, debugpy_services.get(launch.name))
            for launch in service_node_launches
        ]
        for name, address in debugpy_services.items():
            print(f"Service {name} runs under debugpy: attach a debugger to {address}")

        timestamp = datetime.now().strftime("pyri-core-%Y-%m-%d--%H-%M-%S")
        log_dir = Path(platformdirs.user_log_dir(appname="pyri-project")).joinpath(timestamp)
        log_dir.mkdir(parents=True, exist_ok=True)
        print(f"Service logs: {log_dir}")

        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        exit_event = asyncio.Event()

        core = drekar_launch.DrekarCore("pyri-core", tasks, exit_event, log_dir, not parser_results.quiet, loop)
        gui = None
        if parser_results.gui:
            gui = drekar_launch.DrekarGui("PyRI", core, exit_event)
            gui.start()

        loop.call_soon(core.start_all)
        if not parser_results.no_add_default_devices:
            default_devices = []
            for launch in service_node_launches:
                if launch.default_devices:
                    default_devices.extend(launch.default_devices)
            loop.create_task(add_default_devices(default_devices, exit_event))

        drekar_launch_process.wait_exit_callback(lambda: loop.call_soon_threadsafe(exit_event.set))
        print("Press Ctrl-C to exit")
        loop.run_until_complete(exit_event.wait())
        print("Exit received, stopping the services")
        core.stop_all()
        loop.run_until_complete(core.wait_all_stopped())
        if gui is not None:
            gui.close()
        print("Done")
    except Exception:
        traceback.print_exc()
        sys.exit(1)
    finally:
        if core is not None:
            core.close()


if __name__ == "__main__":
    main()
