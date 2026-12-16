"""The live global variable commands: list, get, set and delete (export, import and formats are in
variables_transfer.py)"""

import json

from . import live


def add_arguments(global_sub):
    """global_sub: the global group's subparsers"""
    sub = global_sub
    p = live.add_command(sub, "list", "List the global variables and their bundles", list_)
    p.add_argument("--filter", default=None, metavar="JSON", help="A MongoDB-style query on the variables")
    p.add_argument("--quiet", action="store_true", help="Also the quiet variables and bundles")

    p = live.add_command(
        sub,
        "get",
        "Print a variable's value (strings, bools, numbers and their arrays; with --json, any type as JSON). For "
        "images and other structures, use global export",
        get,
    )
    p.add_argument("name")
    p.add_argument("--configuration", default=None, help="A per-configuration variable's value in this configuration")

    p = live.add_command(
        sub,
        "set",
        "Set a variable of a simple type: a string, a bool (true/false), a number, or numbers separated by commas "
        "(an array) or as JSON. Other types: use global import",
        set_,
    )
    p.add_argument("name")
    p.add_argument("value")
    p.add_argument("--configuration", default=None, help="Set a per-configuration variable's value in this one")
    p.add_argument(
        "--create",
        default=None,
        metavar="TYPE",
        help="Create the variable with this datatype (such as double, double[] or string) if it doesn't exist",
    )

    p = live.add_command(sub, "delete", "Delete global variables", delete)
    p.add_argument("names", nargs="+", metavar="name")


def list_(client, args, out):
    entries = client.globals.list(args.filter, args.quiet)

    def human():
        rows = []
        for e in entries:
            if e["kind"] == "bundle":
                rows.append({"name": e["name"], "datatype": f"bundle of {len(e['members'])}", "doc": ""})
            else:
                rows.append({"name": e["name"], "datatype": e["datatype"], "doc": e.get("doc", "")})
        out.table(rows, ["name", "datatype", "doc"])

    out.data(entries, human)
    return live.EXIT_OK


def _value_text(datatype, value):
    from pyri.util.simple_values import is_simple_datatype

    if not is_simple_datatype(datatype):
        return None
    if datatype == "string":
        return value
    if isinstance(value, list) and len(value) == 1 and not datatype.endswith("]"):
        value = value[0]
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, list):
        return json.dumps(value) if any(isinstance(x, list) for x in value) else ", ".join(str(x) for x in value)
    return str(value)


def get(client, args, out):
    from pyri.util.simple_values import is_simple_datatype

    if not out.json:
        info = client.globals.info(args.name)
        if not is_simple_datatype(info["datatype"]):
            out.message(
                f"{args.name} is a {info['datatype']}: write it to a file with pyri-cli global export, or use --json"
            )
            out.fields(info, ["name", "datatype", "doc", "tags", "updated_on"])
            return live.EXIT_OK
    g = client.globals.get(args.name, args.configuration)
    out.data(g, lambda: out.line(_value_text(g["datatype"], g.get("value"))))
    return live.EXIT_OK


def set_(client, args, out):
    r = client.globals.set(args.name, args.value, args.configuration, create=args.create)
    verb = "Created" if r.get("created") else "Set"
    out.data(r, lambda: out.line(f"{verb} {args.name}"))
    return live.EXIT_OK


def delete(client, args, out):
    done = []
    try:
        for n in args.names:
            done.extend(client.globals.delete(n))
            out.line(f"Deleted {n}")
    finally:
        if out.json:
            out.data(done)
    return live.EXIT_OK
