"""Picker items and code snippets for the name pickers (no browser needed).

name_sources reads the names from the services and shows the picker; this module turns what it read into picker items
(dicts with name, detail and group, see dialogs.select_name) and builds the code the sandbox editor inserts.
"""

import json

# The name rule of global variables, procedures and program steps
NAME_REGEX = r"^[a-zA-Z](?:\w*[a-zA-Z0-9])?$"
NAME_HINT = "A name starts with a letter, has only letters, digits and underscores, and does not end with an underscore"

# Robot Raconteur data type -> the datatype argument of global_variable_add
_ADD_DATATYPES = {"double": "number", "double[]": "array", "double[*]": "matrix", "string": "string"}

# VariablePersistence enum value -> the persistence argument of global_variable_add
_PERSISTENCE = {0: "temporary", 1: "normal", 2: "persistent", 3: "constant"}


def _tag_text(tags):
    return " ".join(t for t in tags if t != "display:quiet")


def global_items(infos):
    """Items for global variable infos (VariableInfo, or anything with name, datatype and tags). The variables tagged
    display:quiet go last, in a "Quiet" group."""
    shown = []
    quiet = []
    for info in sorted(infos, key=lambda i: i.name):
        tags = list(info.tags or [])
        detail = info.datatype or ""
        tag_text = _tag_text(tags)
        if tag_text:
            detail = f"{detail}  {tag_text}" if detail else tag_text
        item = {"name": info.name, "detail": detail}
        if "display:quiet" in tags:
            item["group"] = "Quiet"
            quiet.append(item)
        else:
            shown.append(item)
    return shown + quiet


def procedure_items(infos):
    """Items for procedure infos: the detail says Blockly or PyRI"""
    items = []
    for info in sorted(infos, key=lambda i: i.name):
        tags = list(info.tags or [])
        kind = "Blockly" if "procedure:blockly" in tags else "PyRI" if "procedure:pyri" in tags else ""
        items.append({"name": info.name, "detail": kind})
    return items


def tag_items(infos):
    """The tags of the variables, without their params (a tag without a param matches any param), with the number of
    variables that have each"""
    counts = {}
    for info in infos:
        for t in info.tags or []:
            base = t.split("=", 1)[0]
            counts[base] = counts.get(base, 0) + 1
    return [{"name": t, "detail": f"{n} variable{'s' if n != 1 else ''}"} for t, n in sorted(counts.items())]


def device_items(devices):
    """devices: (nickname, type text) pairs"""
    return [{"name": n, "detail": t or ""} for n, t in sorted(devices)]


def step_items(steps):
    """steps: (step name, procedure name) pairs of the program"""
    return [{"name": n, "detail": p or ""} for n, p in steps]


def quote(name):
    """The name as a Python string literal"""
    return json.dumps(str(name))


def _literal(value):
    """value as Python source, or None if it has no simple literal"""
    if getattr(value, "shape", None) == ():
        value = value.item()  # A numpy scalar (numpy 2 shows np.float64(1.5))
    if value is None or isinstance(value, bool):
        return repr(value)
    if isinstance(value, (int, float)):
        return repr(value)
    if isinstance(value, str):
        return json.dumps(value)
    tolist = getattr(value, "tolist", None)
    if tolist is not None:
        value = tolist()
    if isinstance(value, (list, tuple)):
        flat = value
        while flat and isinstance(flat[0], (list, tuple)):
            flat = [x for row in flat for x in row]
        if all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in flat):
            return repr(list(value))
    return None


GLOBAL_SNIPPET_KINDS = [
    ("get", "Get the value: global_variable_get(name)"),
    ("set", "Set the value: global_variable_set(name, value)"),
    ("name", 'The name only: "name"'),
    ("add", "Create it with the same settings: global_variable_add(...)"),
    ("delete", "Delete it: global_variable_delete(name)"),
]


def can_add(info):
    """Whether global_variable_add can create a variable of info's datatype"""
    return info is not None and (info.datatype or "") in _ADD_DATATYPES


def global_snippet(kind, name, info=None, value=None):
    """The code the sandbox editor's Globals button inserts. kind: one of GLOBAL_SNIPPET_KINDS. For "add", info is
    the variable's VariableInfo (datatype, persistence, tags) and value its current value: the snippet creates a
    variable like it."""
    q = quote(name)
    if kind == "get":
        return f"global_variable_get({q})"
    if kind == "set":
        return f"global_variable_set({q}, value)"
    if kind == "name":
        return q
    if kind == "delete":
        return f"global_variable_delete({q})"
    if kind == "add":
        if not can_add(info):
            raise ValueError(f"global_variable_add can't create a variable of type {getattr(info, 'datatype', None)}")
        datatype = _ADD_DATATYPES[info.datatype]
        try:
            pers = _PERSISTENCE.get(int(info.persistence), "normal")
        except (TypeError, ValueError):
            pers = "normal"
        if datatype == "number" and getattr(value, "shape", None) == (1,):
            value = value[0]  # A scalar read from the variable storage may come as an array of one element
        lit = _literal(value)
        tags = list(info.tags or [])
        args = [q, quote(datatype), lit if lit is not None else "None", quote(pers), "None"]
        if tags:
            args.append(f"tags={json.dumps(tags)}")
        code = f"global_variable_add({', '.join(args)})"
        if lit is None:
            code += "  # TODO: the value"
        return code
    raise ValueError(f"Unknown snippet kind {kind}")
