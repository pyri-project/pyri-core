"""Blockly procedures in a hierarchical form, for people and AI to read and edit as text (YAML), and back to Blockly
JSON, the stored form.

    procedure: pick_and_place
    params: [slot]
    body:
      - robot_movej:
          SPEED: 100
          WAIT: true
          JOINT_VECTOR: {global_variable_get: {NAME: home_pose}}
      - controls_if:
          branches:
            - if: {logic_compare: {OP: EQ, A: {variables_get: {VAR: slot}}, B: {math_number: {NUM: 1}}}}
              do:
                - text_print: {TEXT: {text: {TEXT: one}}}
          else: []

- A block is a mapping with one key, its type, whose value maps its fields and inputs by name (upper case, as in
  Blockly): a field is a scalar, a value input is a block, a statement input is a list of blocks. A variable field
  (VAR) is the variable's name.
- Lower case keys are not fields or inputs: comment (the block's comment text), shadow (true for a shadow block),
  extra_state (a mutator's state, when it is not one of the forms below), extra (other Blockly properties, kept as
  they are, such as inline or collapsed).
- controls_if has branches ([{if: block, do: [blocks]}]) and else (a list, absent if there is no else).
  lists_create_with and text_join have items (a list of blocks, null for an empty slot). Their extraState comes from
  these. The blocks whose extraState Blockly derives from their fields (DERIVED_EXTRA_STATE) have none in the tree.
- The procedure's definition block is the file itself: procedure (its name), params, comment, body (its statements),
  returns (procedures_defreturn's return value). Other top-level blocks, not in the procedure, are in detached (a
  list of statement lists). variables lists the workspace variables that no block uses.
- Block ids, variable ids and positions are not in the tree. from_tree takes them from the stored procedure when a
  block is at the same place with the same type (so breakpoints on blocks are kept), and makes new ones otherwise.
- An input that has both a block and a shadow block keeps only the block.

Used by pyri-mcp, and meant for the VS Code extension and the variable snapshots.
"""

import json
import random
import string
from typing import Dict, List, Optional, Set, Tuple

PROCEDURE_DEFS = ("procedures_defnoreturn", "procedures_defreturn")

# The statement inputs and variable fields of the standard Blockly blocks. The PyRI blocks have neither.
STATEMENT_INPUTS: Dict[str, Set[str]] = {
    "controls_repeat_ext": {"DO"},
    "controls_repeat": {"DO"},
    "controls_whileUntil": {"DO"},
    "controls_for": {"DO"},
    "controls_forEach": {"DO"},
    "procedures_defnoreturn": {"STACK"},
    "procedures_defreturn": {"STACK"},
}
VARIABLE_FIELDS: Dict[str, Set[str]] = {
    "variables_get": {"VAR"},
    "variables_set": {"VAR"},
    "controls_for": {"VAR"},
    "controls_forEach": {"VAR"},
    "math_change": {"VAR"},
}

# Blocks whose extraState Blockly derives from their fields when it loads them (such as lists_getIndex, a statement
# when its MODE is REMOVE): the tree leaves it out
DERIVED_EXTRA_STATE = {
    "math_on_list",
    "math_number_property",
    "lists_getIndex",
    "lists_setIndex",
    "lists_getSublist",
    "lists_split",
    "text_getSubstring",
    "text_charAt",
}
# Blocks with a list of value inputs ADD0, ADD1, ... and extraState {"itemCount"}: the tree has items
ITEM_LIST_BLOCKS = ("lists_create_with", "text_join")

SPECIAL_KEYS = ("comment", "shadow", "extra_state", "extra")
_BLOCK_KEYS = ("type", "id", "x", "y", "fields", "inputs", "next", "extraState", "icons")
_TREE_KEYS = ("procedure", "params", "comment", "body", "returns", "detached", "variables", "extra")

_ID_CHARS = string.ascii_letters + string.digits + "!#$%()*+,-./:;=?@[]^_`{|}~"


class BlocklyTreeError(ValueError):
    """The tree (or the Blockly JSON) is not valid. The message says where."""


def new_id() -> str:
    """A new block or variable id, as Blockly makes them"""
    return "".join(random.choice(_ID_CHARS) for _ in range(20))


def is_statement_input(block_type: str, name: str, statement_inputs=None) -> bool:
    if block_type == "controls_if":
        return name == "ELSE" or (name.startswith("DO") and name[2:].isdigit())
    s = (statement_inputs or STATEMENT_INPUTS).get(block_type)
    return s is not None and name in s


def is_variable_field(block_type: str, name: str, variable_fields=None) -> bool:
    s = (variable_fields or VARIABLE_FIELDS).get(block_type)
    return s is not None and name in s


def _comment_text(block: dict) -> Tuple[Optional[str], Optional[dict]]:
    """(the comment's text, the other icons) of a serialized block"""
    icons = dict(block.get("icons") or {})
    c = icons.pop("comment", None)
    text = c.get("text") if isinstance(c, dict) else None
    return text, (icons or None)


# --- Blockly JSON to the tree


class _ToTree:
    def __init__(self, doc: dict, statement_inputs=None):
        self.var_names = {v["id"]: v["name"] for v in doc.get("variables", []) or []}
        self.used_vars = set()
        self.statement_inputs = statement_inputs
        # path -> (type, id) of every block, for from_tree to keep the ids
        self.ids: Dict[str, Tuple[str, str]] = {}

    def chain(self, block: Optional[dict], path: str) -> list:
        ret = []
        i = 0
        while block is not None:
            ret.append(self.block(block, f"{path}[{i}]"))
            nxt = block.get("next")
            block = nxt.get("block") if isinstance(nxt, dict) else None
            i += 1
        return ret

    def _input_block(self, inp) -> Tuple[Optional[dict], bool]:
        if not isinstance(inp, dict):
            return None, False
        if inp.get("block") is not None:
            return inp["block"], False
        if inp.get("shadow") is not None:
            return inp["shadow"], True
        return None, False

    def block(self, b: dict, path: str, shadow: bool = False) -> dict:
        t = b.get("type")
        if not isinstance(t, str) or not t:
            raise BlocklyTreeError(f"{path}: a block has no type")
        path = f"{path}.{t}"
        self.ids[path] = (t, b.get("id"))
        body = {}
        fields = b.get("fields") or {}
        inputs = b.get("inputs") or {}
        extra_state = b.get("extraState")

        for k, v in fields.items():
            if isinstance(v, dict) and "id" in v:
                name = self.var_names.get(v["id"], v.get("name"))
                if name is None:
                    raise BlocklyTreeError(f"{path}.{k}: the variable {v['id']} is not in the workspace")
                self.used_vars.add(name)
                body[k] = name
            else:
                body[k] = v

        if t == "controls_if":
            n = 1 + int((extra_state or {}).get("elseIfCount", 0) or 0)
            branches = []
            for i in range(n):
                cond, cs = self._input_block(inputs.get(f"IF{i}"))
                br = {"if": self.block(cond, f"{path}.branches[{i}].if", cs) if cond is not None else None}
                do, _ = self._input_block(inputs.get(f"DO{i}"))
                br["do"] = self.chain(do, f"{path}.branches[{i}].do")
                branches.append(br)
            body["branches"] = branches
            if (extra_state or {}).get("hasElse"):
                e, _ = self._input_block(inputs.get("ELSE"))
                body["else"] = self.chain(e, f"{path}.else")
            extra_state = None
        elif t in ITEM_LIST_BLOCKS:
            n = int((extra_state or {}).get("itemCount", 0) or 0)
            items = []
            for i in range(n):
                ib, s = self._input_block(inputs.get(f"ADD{i}"))
                items.append(self.block(ib, f"{path}.items[{i}]", s) if ib is not None else None)
            body["items"] = items
            extra_state = None
        else:
            for k, inp in inputs.items():
                ib, s = self._input_block(inp)
                if ib is None:
                    continue
                if is_statement_input(t, k, self.statement_inputs):
                    body[k] = self.chain(ib, f"{path}.{k}")
                else:
                    body[k] = self.block(ib, f"{path}.{k}", s)

        if extra_state is not None and t not in DERIVED_EXTRA_STATE:
            body["extra_state"] = extra_state
        comment, icons = _comment_text(b)
        if comment is not None:
            body["comment"] = comment
        if shadow:
            body["shadow"] = True
        extra = {k: v for k, v in b.items() if k not in _BLOCK_KEYS}
        if icons:
            extra["icons"] = icons
        if extra:
            body["extra"] = extra
        return {t: body}


def to_tree(doc, statement_inputs=None) -> dict:
    """The tree of a Blockly procedure (Blockly JSON serialization, as a dict or str)"""
    return _to_tree(doc, statement_inputs)[0]


def _to_tree(doc, statement_inputs=None):
    if isinstance(doc, str):
        try:
            doc = json.loads(doc)
        except ValueError as e:
            raise BlocklyTreeError(f"Not Blockly JSON: {e}") from e
    if not isinstance(doc, dict):
        raise BlocklyTreeError("Not Blockly JSON: a JSON object is expected")
    top = ((doc.get("blocks") or {}).get("blocks")) or []
    defs = [b for b in top if isinstance(b, dict) and b.get("type") in PROCEDURE_DEFS]
    if len(defs) != 1:
        raise BlocklyTreeError(
            f"A Blockly procedure has one procedure definition block at its top level, not {len(defs)}"
        )
    conv = _ToTree(doc, statement_inputs)
    d = defs[0]
    conv.ids["procedure"] = (d["type"], d.get("id"))
    tree = {"procedure": (d.get("fields") or {}).get("NAME", "")}
    params = [p.get("name") for p in ((d.get("extraState") or {}).get("params") or [])]
    conv.used_vars.update(params)
    if params:
        tree["params"] = params
    comment, icons = _comment_text(d)
    if comment is not None:
        tree["comment"] = comment
    stack, _ = conv._input_block((d.get("inputs") or {}).get("STACK"))
    tree["body"] = conv.chain(stack, "body")
    if d["type"] == "procedures_defreturn":
        r, rs = conv._input_block((d.get("inputs") or {}).get("RETURN"))
        tree["returns"] = conv.block(r, "returns", rs) if r is not None else None
    extra = {k: v for k, v in d.items() if k not in _BLOCK_KEYS}
    extra_state = {k: v for k, v in (d.get("extraState") or {}).items() if k != "params"}
    if extra_state:
        extra["extraState"] = extra_state
    if icons:
        extra["icons"] = icons
    if extra:
        tree["extra"] = extra
    detached = [conv.chain(b, f"detached[{i}]") for i, b in enumerate(b for b in top if b is not d)]
    if detached:
        tree["detached"] = detached
    unused = [v["name"] for v in doc.get("variables", []) or [] if v["name"] not in conv.used_vars]
    if unused:
        tree["variables"] = unused
    return tree, conv


# --- The tree to Blockly JSON


class _FromTree:
    def __init__(self, old_ids, old_vars, variable_fields=None):
        self.old_ids = old_ids or {}
        self.old_vars = old_vars or {}
        self.variable_fields = variable_fields
        self.vars: Dict[str, str] = {}
        self.used_ids = set()
        # block id -> its path in the tree, for error messages
        self.paths: Dict[str, str] = {}

    def var_id(self, name: str) -> str:
        if name not in self.vars:
            self.vars[name] = self.old_vars.get(name) or new_id()
        return self.vars[name]

    def block_id(self, path: str, t: str) -> str:
        old = self.old_ids.get(path)
        bid = old[1] if old is not None and old[0] == t and old[1] and old[1] not in self.used_ids else None
        while bid is None or bid in self.used_ids:
            bid = new_id()
        self.used_ids.add(bid)
        self.paths[bid] = path
        return bid

    def chain(self, blocks, path: str) -> Optional[dict]:
        if blocks is None:
            return None
        if not isinstance(blocks, list):
            raise BlocklyTreeError(f"{path}: a list of statement blocks is expected, not {blocks!r}")
        first = None
        prev = None
        for i, b in enumerate(blocks):
            j = self.block(b, f"{path}[{i}]")
            if j.get("shadow_"):
                raise BlocklyTreeError(f"{path}[{i}]: a statement block can't be a shadow")
            if prev is None:
                first = j
            else:
                prev["next"] = {"block": j}
            prev = j
        return first

    def _input(self, j: dict) -> dict:
        if j.pop("shadow_", False):
            return {"shadow": j}
        return {"block": j}

    def block(self, b, path: str) -> dict:
        if not isinstance(b, dict) or len(b) != 1:
            raise BlocklyTreeError(
                f"{path}: a block is a mapping with one key, its type, such as {{math_number: {{NUM: 1}}}}; not {b!r}"
            )
        [(t, body)] = b.items()
        if not isinstance(t, str) or not t or t in SPECIAL_KEYS:
            raise BlocklyTreeError(f"{path}: {t!r} is not a block type")
        path = f"{path}.{t}"
        if body is None:
            body = {}
        if not isinstance(body, dict):
            raise BlocklyTreeError(f"{path}: a block's fields and inputs are a mapping, not {body!r}")
        j = {"type": t, "id": self.block_id(path, t)}
        fields = {}
        inputs = {}
        extra_state = body.get("extra_state")

        if t == "controls_if":
            branches = body.get("branches")
            if not isinstance(branches, list) or not branches:
                raise BlocklyTreeError(f"{path}: controls_if needs branches: a list of {{if: block, do: [blocks]}}")
            for i, br in enumerate(branches):
                if not isinstance(br, dict) or set(br) - {"if", "do"}:
                    raise BlocklyTreeError(f"{path}.branches[{i}]: a branch is {{if: block, do: [blocks]}}")
                if br.get("if") is not None:
                    inputs[f"IF{i}"] = self._input(self.block(br["if"], f"{path}.branches[{i}].if"))
                do = self.chain(br.get("do") or [], f"{path}.branches[{i}].do")
                if do is not None:
                    inputs[f"DO{i}"] = {"block": do}
            extra_state = {}
            if len(branches) > 1:
                extra_state["elseIfCount"] = len(branches) - 1
            if "else" in body:
                extra_state["hasElse"] = True
                e = self.chain(body["else"] or [], f"{path}.else")
                if e is not None:
                    inputs["ELSE"] = {"block": e}
            extra_state = extra_state or None
            known = {"branches", "else"}
        elif t in ITEM_LIST_BLOCKS:
            items = body.get("items", [])
            if not isinstance(items, list):
                raise BlocklyTreeError(f"{path}: {t} needs items: a list of blocks")
            for i, it in enumerate(items):
                if it is not None:
                    inputs[f"ADD{i}"] = self._input(self.block(it, f"{path}.items[{i}]"))
            extra_state = {"itemCount": len(items)}
            known = {"items"}
        else:
            known = set()

        for k, v in body.items():
            if k in SPECIAL_KEYS or k in known:
                continue
            if not isinstance(k, str) or not k:
                raise BlocklyTreeError(f"{path}: invalid key {k!r}")
            if isinstance(v, list):
                c = self.chain(v, f"{path}.{k}")
                if c is not None:
                    inputs[k] = {"block": c}
            elif isinstance(v, dict):
                inputs[k] = self._input(self.block(v, f"{path}.{k}"))
            elif is_variable_field(t, k, self.variable_fields):
                if not isinstance(v, str) or not v:
                    raise BlocklyTreeError(f"{path}.{k}: a variable's name is expected, not {v!r}")
                fields[k] = {"id": self.var_id(v)}
            else:
                fields[k] = v

        if extra_state is not None:
            j["extraState"] = extra_state
        if fields:
            j["fields"] = fields
        if inputs:
            j["inputs"] = inputs
        extra = dict(body.get("extra") or {})
        icons = dict(extra.pop("icons", None) or {})
        if body.get("comment") is not None:
            icons["comment"] = {"text": str(body["comment"]), "pinned": False, "height": 80, "width": 160}
        if icons:
            j["icons"] = icons
        for k, v in extra.items():
            if k in _BLOCK_KEYS:
                raise BlocklyTreeError(f"{path}.extra: {k} can't be set in extra")
            j[k] = v
        if body.get("shadow"):
            j["shadow_"] = True
        return j


def from_tree(tree, stored=None, variable_fields=None, statement_inputs=None) -> dict:
    """The Blockly JSON (a dict) of a tree. stored: the stored procedure's Blockly JSON (dict or str), whose block
    ids, variable ids and positions are kept where the tree has the same blocks"""
    return from_tree_with_paths(tree, stored, variable_fields, statement_inputs)[0]


def from_tree_with_paths(tree, stored=None, variable_fields=None, statement_inputs=None):
    """(Blockly JSON, {block id: path in the tree}): the paths name the blocks in error messages"""
    if not isinstance(tree, dict):
        raise BlocklyTreeError("A Blockly procedure is a mapping with procedure, params and body")
    unknown = set(tree) - set(_TREE_KEYS)
    if unknown:
        raise BlocklyTreeError(f"Unknown keys {sorted(unknown)}: a procedure has {', '.join(_TREE_KEYS)}")
    name = tree.get("procedure")
    if not isinstance(name, str) or not name:
        raise BlocklyTreeError("procedure: the procedure's name is missing")

    old_ids, old_vars, old_pos = {}, {}, []
    if stored is not None:
        try:
            if isinstance(stored, str):
                stored = json.loads(stored)
            _, sconv = _to_tree(stored, statement_inputs)
            old_ids = sconv.ids
            old_vars = {v["name"]: v["id"] for v in stored.get("variables", []) or []}
            old_pos = [(b.get("x"), b.get("y")) for b in stored["blocks"]["blocks"]]
            sdef = [b for b in stored["blocks"]["blocks"] if b.get("type") in PROCEDURE_DEFS][0]
            others = [(b.get("x"), b.get("y")) for b in stored["blocks"]["blocks"] if b is not sdef]
            old_pos = [(sdef.get("x"), sdef.get("y"))] + others
        except (BlocklyTreeError, KeyError, IndexError, TypeError, ValueError):
            old_ids, old_vars, old_pos = {}, {}, []

    conv = _FromTree(old_ids, old_vars, variable_fields)
    params = tree.get("params") or []
    if not isinstance(params, list) or not all(isinstance(p, str) and p for p in params):
        raise BlocklyTreeError("params: a list of parameter names")
    def_type = "procedures_defreturn" if "returns" in tree else "procedures_defnoreturn"
    d = {"type": def_type, "id": conv.block_id("procedure", def_type)}
    x, y = old_pos[0] if old_pos else (20, 20)
    d["x"], d["y"] = x if x is not None else 20, y if y is not None else 20
    extra = dict(tree.get("extra") or {})
    extra_state = dict(extra.pop("extraState", None) or {})
    if params:
        extra_state["params"] = [{"name": p, "id": conv.var_id(p)} for p in params]
    if extra_state:
        d["extraState"] = extra_state
    d["fields"] = {"NAME": name}
    inputs = {}
    body = conv.chain(tree.get("body") or [], "body")
    if body is not None:
        inputs["STACK"] = {"block": body}
    if tree.get("returns") is not None:
        inputs["RETURN"] = conv._input(conv.block(tree["returns"], "returns"))
    if inputs:
        d["inputs"] = inputs
    icons = dict(extra.pop("icons", None) or {})
    if tree.get("comment") is not None:
        icons["comment"] = {"text": str(tree["comment"]), "pinned": False, "height": 80, "width": 160}
    if icons:
        d["icons"] = icons
    d.update(extra)

    top = [d]
    detached = tree.get("detached") or []
    if not isinstance(detached, list):
        raise BlocklyTreeError("detached: a list of statement lists")
    for i, chain in enumerate(detached):
        c = conv.chain(chain if isinstance(chain, list) else [chain], f"detached[{i}]")
        if c is None:
            continue
        x, y = old_pos[i + 1] if i + 1 < len(old_pos) else (None, None)
        c["x"] = x if x is not None else 20
        c["y"] = y if y is not None else 200 + 100 * i
        top.append(c)
    for v in tree.get("variables") or []:
        if not isinstance(v, str) or not v:
            raise BlocklyTreeError(f"variables: a list of names, not {v!r}")
        conv.var_id(v)
    doc = {"blocks": {"languageVersion": 0, "blocks": top}}
    if conv.vars:
        doc["variables"] = [{"name": n, "id": i} for n, i in conv.vars.items()]
    return doc, conv.paths


def same_blocks(a, b, statement_inputs=None) -> bool:
    """True if two Blockly procedures (JSON) have the same blocks, whatever their ids and positions"""
    try:
        return to_tree(a, statement_inputs) == to_tree(b, statement_inputs)
    except BlocklyTreeError:
        return False


def procedure_name(doc) -> Optional[str]:
    """The name in a Blockly procedure's definition block, or None"""
    try:
        return to_tree(doc).get("procedure")
    except BlocklyTreeError:
        return None


# --- YAML


def _yaml():
    import yaml

    class Dumper(yaml.SafeDumper):
        def increase_indent(self, flow=False, indentless=False):
            return super().increase_indent(flow, False)

    def is_leaf(v):
        """A block with only scalar fields: written on one line"""
        if not (isinstance(v, dict) and len(v) == 1):
            return False
        [(t, body)] = v.items()
        if not isinstance(t, str) or not isinstance(body, dict):
            return False
        return all(not isinstance(x, (dict, list)) or (isinstance(x, dict) and is_leaf(x)) for x in body.values())

    def represent_dict(d, v):
        flow = is_leaf(v) and len(json.dumps(v)) <= 80
        return d.represent_mapping("tag:yaml.org,2002:map", v.items(), flow_style=flow)

    def represent_list(d, v):
        flow = all(isinstance(x, str) for x in v) and len(v) <= 8
        return d.represent_sequence("tag:yaml.org,2002:seq", v, flow_style=flow)

    Dumper.add_representer(dict, represent_dict)
    Dumper.add_representer(list, represent_list)
    return yaml, Dumper


def dump_tree(tree: dict) -> str:
    """The tree as YAML text"""
    yaml, Dumper = _yaml()
    return yaml.dump(tree, Dumper=Dumper, sort_keys=False, allow_unicode=True, width=120)


def load_tree(text: str, path: str = "<procedure>") -> dict:
    """A tree from YAML (or JSON) text"""
    import yaml

    try:
        tree = yaml.safe_load(text)
    except yaml.YAMLError as e:
        mark = getattr(e, "problem_mark", None)
        line = f", line {mark.line + 1}" if mark is not None else ""
        raise BlocklyTreeError(f"{path}{line}: {getattr(e, 'problem', None) or e}") from e
    if not isinstance(tree, dict):
        raise BlocklyTreeError(f"{path}: a Blockly procedure is a mapping with procedure, params and body")
    return tree


def new_procedure_tree(name: str) -> dict:
    return {"procedure": name, "body": []}


def tree_block_types(tree) -> List[str]:
    """Every block type in a tree, in order"""
    out = []

    def walk(v):
        if isinstance(v, list):
            for x in v:
                walk(x)
        elif isinstance(v, dict):
            if len(v) == 1:
                [(k, body)] = v.items()
                if isinstance(k, str) and k not in SPECIAL_KEYS and isinstance(body, (dict, type(None))):
                    out.append(k)
                    for kk, x in (body or {}).items():
                        if kk not in ("extra", "extra_state"):
                            walk(x)
                    return
            for kk, x in v.items():
                if kk not in ("extra", "extra_state", "procedure", "params", "variables"):
                    walk(x)

    walk(tree)
    return out
