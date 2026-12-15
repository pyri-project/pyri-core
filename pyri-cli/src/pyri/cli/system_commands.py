"""The live commands for the system: status, stop, device and config"""

from . import live


def add_arguments(subparsers):
    p = live.add_command(
        subparsers,
        "status",
        "Is PyRI up: the device manager, the core services and the active devices. Exits 0 when all are ready, 1 when "
        "some aren't, 3 when the device manager can't be reached",
        status,
    )
    p.add_argument(
        "--wait",
        type=float,
        default=None,
        metavar="S",
        help="Wait up to S seconds until the core services and the active devices are ready (exit 4 if they aren't)",
    )

    live.add_command(
        subparsers,
        "stop",
        "Stop everything: the procedures the sandbox runs and the main program. Never refused. (A run-local process "
        "runs outside the sandbox: stop it with Ctrl-C.)",
        stop,
    )

    d = subparsers.add_parser("device", help="The active devices: list, add, remove, and the detected devices")
    sub = d.add_subparsers(dest="device_command", required=True)
    p = live.add_command(sub, "list", "List the active devices", device_list)
    p.add_argument("--quiet", action="store_true", help="Also the quiet devices (PyRI's own services)")
    p = live.add_command(sub, "detected", "List the devices found by discovery, that can be added", device_detected)
    p.add_argument("query", nargs="*", help="Only those whose names and description have these words")
    p.add_argument("--services", action="store_true", help="Every detected service, the raw services too")
    p.add_argument("--quiet", action="store_true", help="Also the quiet services")
    p = live.add_command(
        sub,
        "add",
        "Add a device, by a detected device's identifier, a detected service, or a URL. Refused while the main "
        "program runs",
        device_add,
    )
    p.add_argument("nickname", help="The name procedures and the WebUI use for it, such as robot")
    src = p.add_mutually_exclusive_group(required=True)
    src.add_argument("--device", metavar="ID", help="A detected device's identifier (device detected's DEVICE)")
    src.add_argument("--url", help="A service's Robot Raconteur URL")
    src.add_argument("--node", help="With --service-name: a detected service's node (device detected --services)")
    p.add_argument("--service-name", help="With --node: the detected service's name")
    p.add_argument("--replace", action="store_true", help="Replace the device that has this nickname")
    p = live.add_command(sub, "remove", "Remove a device. Refused while the main program runs", device_remove)
    p.add_argument("nickname")
    p.add_argument("--force", action="store_true", help="Remove a quiet device (one of PyRI's own services)")

    c = subparsers.add_parser(
        "config", aliases=["conf"], help="The configurations: list them, show or change the current one"
    )
    sub = c.add_subparsers(dest="config_command", required=True)
    live.add_command(sub, "list", "List the configurations", config_list)
    live.add_command(sub, "current", "Print the current configuration", config_current)
    p = live.add_command(
        sub,
        "use",
        "Make a configuration current. This switches the active devices: refused while the main program runs",
        config_use,
    )
    p.add_argument("name")


# --- status and stop


def _print_status(out, s):
    out.fields(
        {
            "device manager": f"{s['device_manager']} ({'reachable' if s['reachable'] else 'not reachable'})",
            "ready": s["ready"],
        }
    )
    if s.get("error"):
        out.line(f"error: {s['error']}")
    if not s["reachable"]:
        return
    out.line()
    out.table([{"service": n, "status": v} for n, v in s["services"].items()], ["service", "status"])
    if s["devices"]:
        out.line()
        out.table(s["devices"], ["nickname", "device", "status"])


def status(client, args, out):
    from pyri.client import Timeout

    if args.wait is not None:
        try:
            s = client.wait_ready(args.wait)
        except Timeout as e:
            last = e.result
            out.data(last, lambda: _print_status(out, last))
            out.message(f"Error: {e}")
            return live.EXIT_TIMEOUT if last.get("reachable") else live.EXIT_UNREACHABLE
    else:
        s = client.status()
    out.data(s, lambda: _print_status(out, s))
    if not s["reachable"]:
        return live.EXIT_UNREACHABLE
    return live.EXIT_OK if s["ready"] else live.EXIT_FAILED


def stop(client, args, out):
    r = client.stop_all()
    for e in r["errors"]:
        out.message(f"Warning: {e}")

    def human():
        stopped = [w for w, k in (("the sandbox's procedures", "sandbox_stopped"), ("the main program", "program_stopped"))
                   if r[k]]  # fmt: skip
        out.line("Stopped " + " and ".join(stopped))

    out.data(r, human)
    return live.EXIT_OK


# --- device


def _flags(d):
    flags = list(d.get("display_flags") or [])
    if d.get("quiet"):
        flags.append("quiet")
    if d.get("raw_service"):
        flags.append("raw service")
    return flags


def device_list(client, args, out):
    devices = client.devices.list(args.quiet)
    rows = [dict(d, flags=_flags(d)) for d in devices]
    out.data(devices, lambda: out.table(rows, ["nickname", "device", "status", "flags"]))
    return live.EXIT_OK


def device_detected(client, args, out):
    found = client.devices.detected(args.services, args.quiet, " ".join(args.query) or None)
    rows = [dict(d, service=d["service_name"]) for d in found]
    out.data(found, lambda: out.table(rows, ["device", "service", "model", "added_as"]))
    return live.EXIT_OK


def device_add(client, args, out):
    if (args.node is None) != (args.service_name is None):
        out.message("Error: --node and --service-name go together")
        return live.EXIT_USAGE
    r = client.devices.add(
        args.nickname, args.device, url=args.url, node=args.node, service_name=args.service_name, replace=args.replace
    )
    if r.get("warning"):
        out.message(f"Warning: {r['warning']}")
    out.data(r, lambda: out.line(f"Added {args.nickname}: it connects in a few seconds (pyri-cli device list)"))
    return live.EXIT_OK


def device_remove(client, args, out):
    r = client.devices.remove(args.nickname, args.force)
    if r.get("warning"):
        out.message(f"Warning: {r['warning']}")
    out.data(r, lambda: out.line(f"Removed {args.nickname}"))
    return live.EXIT_OK


# --- config


def config_list(client, args, out):
    configs = client.configurations.list()
    rows = [dict(c, current="*" if c["is_current"] else "") for c in configs]
    out.data(configs, lambda: out.table(rows, ["current", "name", "doc"], ["", "NAME", "DOC"]))
    return live.EXIT_OK


def config_current(client, args, out):
    name = client.configurations.current()
    out.data({"current_configuration": name}, lambda: out.line(name or ""))
    return live.EXIT_OK if name else live.EXIT_FAILED


def config_use(client, args, out):
    r = client.configurations.use(args.name)
    if r.get("warning"):
        out.message(f"Warning: {r['warning']}")
    out.data(r, lambda: out.line(f"The current configuration is {args.name}"))
    return live.EXIT_OK
