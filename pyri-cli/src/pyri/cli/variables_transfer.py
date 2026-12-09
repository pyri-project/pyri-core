"""pyri-cli globals: import and export global variables as files.

The variable storage service does the conversion (export_variables and import_variables), so the formats are the
ones its plugins provide: Robot Raconteur JSON (rr-json, or rr-json-b64 with numbers in base64), txt and csv, and
any a plugin adds. "pyri-cli globals formats" lists them.

    pyri-cli globals export all.json                       every global, in one file
    pyri-cli globals export x.csv --name x                 one global as csv
    pyri-cli globals export pose.json --name pose --b64    numbers in base64: every bit kept
    pyri-cli globals import all.json --dry-run             check, and show what would change
    pyri-cli globals import data.csv --as m --type double[*]
    pyri-cli globals import values.json --one-variable     a map of values from elsewhere, as one global
"""

import os
import sys
from pathlib import Path

from .transfer import DEFAULT_DEVICE_MANAGER_URL, TransferError, connect_variable_storage

DEFAULT_DEVICE = "globals"


def add_arguments(subparsers):
    g = subparsers.add_parser("globals", help="Import and export global variables as files")
    sub = g.add_subparsers(dest="globals_command", required=True)

    def common(p):
        p.add_argument(
            "--device-manager-url",
            default=DEFAULT_DEVICE_MANAGER_URL,
            help=f"Robot Raconteur URL of the device manager (default {DEFAULT_DEVICE_MANAGER_URL})",
        )
        p.add_argument("--timeout", type=float, default=10, help="Connection timeout in seconds (default 10)")
        p.add_argument("--device", default=DEFAULT_DEVICE, help=f"The variables' device (default {DEFAULT_DEVICE})")

    f = sub.add_parser("formats", help="List the file formats")
    f.add_argument("--type", action="append", default=None, help="Only formats that can export this datatype")
    common(f)

    e = sub.add_parser("export", help="Export global variables to a file")
    e.add_argument("file", help="The file to write ('-' for standard output)")
    e.add_argument("--name", action="append", default=None, help="Only this variable (repeatable; default all)")
    e.add_argument("--format", default=None, help="The format id (default: from the file's extension, else rr-json)")
    e.add_argument("--b64", action="store_true", help="JSON with numbers in base64 (the rr-json-b64 format)")
    e.add_argument("--robdefs", action="store_true", help="JSON: include the service definitions of the types")
    e.add_argument("--force", action="store_true", help="Replace the file if it exists")
    common(e)

    i = sub.add_parser("import", help="Import global variables from a file")
    i.add_argument("file", help="The file to read")
    i.add_argument("--name", action="append", default=None, help="Only this variable of the file (repeatable)")
    i.add_argument("--as", dest="as_name", default="", help="The name for a file of one variable")
    i.add_argument(
        "--type", dest="datatype", default="", help="The datatype (needed for txt, csv and JSON without $type)"
    )
    i.add_argument("--format", default=None, help="The format id (default: from the file's extension)")
    i.add_argument("--overwrite", action="store_true", help="Replace variables that exist")
    i.add_argument("--dry-run", action="store_true", help="Check the file and show what would be imported")
    i.add_argument(
        "--one-variable",
        action="store_true",
        help="A JSON map of values (varvalue{string}, not a PyRI export): import it as one variable, not one per entry",
    )
    i.add_argument("--doc", default=None, help="The documentation of the imported variables (replaces the file's)")
    i.add_argument(
        "--tag",
        action="append",
        default=None,
        help="A tag of the imported variables (repeatable; replaces the file's tags). --tag '' for none",
    )
    i.add_argument("--persistence", choices=["temporary", "normal", "persistent"], default=None)
    i.add_argument("--protection", choices=["private", "read_only", "read_write"], default=None)
    common(i)


def main(args, var_storage=None, node=None, out=print):
    """Run a globals command. var_storage and node: a client and node to use instead of connecting (for tests).
    Returns the exit code"""
    try:
        if var_storage is None:
            import RobotRaconteur as RR

            with RR.ClientNodeSetup(argv=[]):
                client = connect_variable_storage(args.device_manager_url, args.timeout)
                return _run(args, client, RR.RobotRaconteurNode.s, out)
        return _run(args, var_storage, node, out)
    except TransferError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1


def _formats(var_storage, datatypes=()):
    if not hasattr(var_storage, "getf_variable_formats"):
        raise TransferError("The variable storage service is too old to import and export files: update PyRI")
    try:
        return list(var_storage.getf_variable_formats(list(datatypes)))
    except AttributeError:
        raise TransferError("The variable storage service is too old to import and export files: update PyRI")


def _run(args, var_storage, node, out):
    cmd = args.globals_command
    if cmd == "formats":
        for f in _formats(var_storage, args.type or []):
            what = [w for w, ok in (("import", f.can_import), ("export", f.can_export)) if ok]
            notes = []
            if f.multiple:
                notes.append("several variables")
            if f.needs_datatype:
                notes.append("import needs --type")
            out(
                f"{f.format:14} {f.display_name} ({', '.join(f.extensions)}; {'/'.join(what)}"
                + (f"; {', '.join(notes)}" if notes else "")
                + ")"
            )
        return 0
    if cmd == "export":
        return _export(args, var_storage, out)
    return _import(args, var_storage, node, out)


def _export_format(args, formats):
    from pyri.util.variable_files import format_for_filename

    if args.format:
        return args.format
    fmt = None if args.file == "-" else format_for_filename(args.file, formats)
    fmt = fmt or "rr-json"
    if args.b64:
        if fmt != "rr-json":
            raise TransferError("--b64 is for JSON files")
        fmt = "rr-json-b64"
    return fmt


def _export(args, var_storage, out):
    import RobotRaconteur as RR

    from pyri.util.variable_files import receive_file

    formats = _formats(var_storage)
    fmt = _export_format(args, formats)
    info = {f.format: f for f in formats}.get(fmt)
    if info is None:
        raise TransferError(f"Unknown format {fmt!r}: see pyri-cli globals formats")
    path = None if args.file == "-" else Path(args.file)
    if path is not None and path.exists() and not args.force:
        raise TransferError(f"{path} exists: use --force to replace it")
    if path is None and info.binary:
        raise TransferError(f"{info.display_name} is binary: give a file")
    options = {"robdefs": RR.VarValue(True, "bool")} if args.robdefs else {}
    try:
        data, _ = receive_file(var_storage.export_variables(args.device, args.name or [], fmt, options))
    except (RR.RobotRaconteurException, ValueError) as e:
        raise TransferError(_message(e)) from None
    if path is None:
        sys.stdout.write(data.decode("utf-8"))
        return 0
    tmp = path.with_name(path.name + ".part")
    tmp.write_bytes(data)
    os.replace(tmp, path)
    n = len(args.name) if args.name else "all"
    out(f"Exported {n} variable(s) to {path} ({fmt}, {len(data)} bytes)")
    return 0


def _import(args, var_storage, node, out):
    import RobotRaconteur as RR

    from pyri.util.variable_files import (
        FILE_IS_MAP,
        FILE_NEEDS_DATATYPE,
        format_for_filename,
        import_options,
        import_summary_lines,
        result_flags,
        send_file,
    )

    formats = _formats(var_storage)
    path = Path(args.file)
    try:
        data = path.read_bytes()
    except OSError as e:
        raise TransferError(f"Can't read {path}: {e.strerror}") from None
    fmt = args.format or format_for_filename(path.name, formats, can_import=True)
    if fmt is None:
        raise TransferError(f"The format of {path.name} is unknown: give --format (see pyri-cli globals formats)")
    info = {f.format: f for f in formats}.get(fmt)
    if info is None:
        raise TransferError(f"Unknown format {fmt!r}: see pyri-cli globals formats")
    if info.needs_datatype and not args.datatype:
        raise TransferError(f"Importing {info.display_name} needs the datatype: give --type, such as --type double[]")
    if node is None:
        node = RR.RobotRaconteurNode.s
    options = import_options(
        split=False if args.one_variable else None,
        doc=args.doc,
        tags=None if args.tag is None else [t for t in args.tag if t],
        persistence=args.persistence,
        default_protection=args.protection,
    )
    try:
        gen = var_storage.import_variables(
            args.device, args.as_name, args.datatype, args.name or [], args.overwrite, args.dry_run, options
        )
        res = send_file(node, var_storage, gen, data, path.name, fmt, info.mime_type)
    except (RR.RobotRaconteurException, ValueError) as e:
        raise TransferError(_message(e)) from None
    for line in import_summary_lines(res):
        out(line)
    flags = result_flags(res)
    if flags.get(FILE_NEEDS_DATATYPE) and not args.datatype:
        out("The file doesn't say its datatype: give --type, such as --type double[]")
    if flags.get(FILE_IS_MAP) and not args.one_variable:
        out("The file is a map of values: one variable per entry (--one-variable imports it as one variable)")
    counts = {}
    for item in res.items:
        counts[item.action] = counts.get(item.action, 0) + 1
    if not res.ok:
        out(f"Nothing imported: {counts.get('error', 0)} error(s)")
        return 1
    verb = "Would add" if args.dry_run else "Added"
    verb2 = "would replace" if args.dry_run else "replaced"
    out(f"{verb} {counts.get('add', 0)}, {verb2} {counts.get('overwrite', 0)}, skipped {counts.get('skip', 0)}")
    return 0


def _message(e):
    lines = [x for x in str(e).splitlines() if x.strip()]
    return lines[-1] if lines else type(e).__name__
