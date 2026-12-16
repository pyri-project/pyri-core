"""In-memory fakes of the PyRI services, for unit tests of code that uses pyri.client (pyri-cli's, pyri-mcp's, and a
script's). They implement the interfaces of pyri.client's modules (VariableStore, Sandbox, ProgramMaster, System,
GitService) with only what the tests need. They are test helpers: they may change in any release.

    store = example_store()
    client = PyriClient(store, FakeSandbox(store), FakeProgramMaster(store), FakeSystem(store), git=FakeGitService())
"""

import itertools
import threading

from .errors import PyriError, ServiceUnavailable, VariableNotFound
from .variables import VariableInfo

__all__ = [
    "FakeStore",
    "FakeRun",
    "FakeSandbox",
    "FakeProgramMaster",
    "FakeSystem",
    "FakeOutput",
    "FakeGitService",
    "example_store",
]


class FakeStore:
    """An in-memory variable storage. Filters support only what the tests use: AND of equality and $in on device and
    tags, and name equality."""

    def __init__(self):
        self.vars = {}
        self._clock = itertools.count(1)
        self._uids = itertools.count(1)
        self.calls = []

    def _now(self):
        return f"2026-12-08T00:00:00.{next(self._clock):09d}Z"

    def put(self, device, name, value, tags, datatype="string", doc="doc", uid=None):
        """Add or overwrite a variable. Overwriting keeps its uid, as the variable storage does"""
        if uid is None:
            prev = self.vars.get((device, name))
            uid = prev[1].uid if prev is not None else f"{next(self._uids):016d}"
        self.vars[(device, name)] = (
            value,
            VariableInfo(
                device=device, name=name, datatype=datatype, tags=list(tags), doc=doc, updated_on=self._now(), uid=uid
            ),
        )

    def rename(self, device, name, new_name):
        """rename_variable: the same variable (uid kept) under a new name"""
        value, info = self.vars.pop((device, name))
        self.put(device, new_name, value, info.tags, info.datatype, info.doc, uid=info.uid)

    def _match(self, info, f):
        for k, v in f.items():
            if k == "$and":
                if not all(self._match(info, x) for x in v):
                    return False
                continue
            actual = getattr(info, k)
            if isinstance(v, dict) and "$in" in v:
                vals = actual if isinstance(actual, list) else [actual]
                if not any(x in v["$in"] for x in vals):
                    return False
            elif isinstance(actual, list):
                if v not in actual:
                    return False
            elif actual != v:
                return False
        return True

    def query_variables_info(self, filter):
        self.calls.append(("query", filter))
        return [info for _, info in self.vars.values() if self._match(info, filter)]

    def get_variable(self, device, name):
        if (device, name) not in self.vars:
            raise VariableNotFound(f"Variable {name} not found")
        return self.vars[(device, name)]

    def get_variable_info_by_uid(self, uid):
        for _, info in self.vars.values():
            if info.uid == uid:
                return info
        raise VariableNotFound(f"No variable has the uid {uid!r}")

    def add_string_variable(self, device, name, src, tags, doc):
        self.calls.append(("add", device, name, tuple(tags), doc))
        if (device, name) in self.vars:
            raise PyriError(f"Variable {name} already exists")
        self.put(device, name, src, tags, doc=doc)

    def set_string_variable(self, device, name, src):
        self.calls.append(("set", device, name))
        value, info = self.get_variable(device, name)
        self.put(device, name, src, info.tags, doc=info.doc)

    def rename_variable(self, device, name, new_name):
        self.calls.append(("rename", device, name, new_name))
        self.get_variable(device, name)
        if (device, new_name) in self.vars:
            raise PyriError(f"Variable {new_name} already exists")
        self.rename(device, name, new_name)

    def delete_variable(self, device, name):
        self.calls.append(("delete", device, name))
        self.get_variable(device, name)
        del self.vars[(device, name)]


class FakeRun:
    """A sandbox run (pyri.client.sandbox.SandboxRun). result: its result once it ends. block: it runs until release
    is set or it is aborted."""

    def __init__(self, result=None, run_number=1, block=False):
        self.run_number = run_number
        self._result = dict(result or {"status": "success", "value": "SUCCESS", "printed": ["ran"], "error": None})
        self.release = threading.Event()
        self.aborted = threading.Event()
        self.waits = []
        if not block:
            self.release.set()

    def wait(self, timeout):
        self.waits.append(timeout)
        return self.release.wait(timeout)

    def abort(self, timeout):
        if not self.release.is_set():
            self.aborted.set()
            self._result = {"status": "stopped", "value": None, "printed": ["partial"], "error": "OperationAborted"}
            self.release.set()
        return True

    def result(self):
        if not self.release.is_set():
            return {"status": "running", "value": None, "printed": ["partial"], "error": None}
        return dict(self._result)


class FakeSandbox:
    """The sandbox's lists, from the fake store: a user module "fails to load" if its source contains "BROKEN".
    Runs are recorded and answered from `runs`."""

    def __init__(self, store):
        self.store = store
        self.runs = []
        self.run_result = None
        self.available = True
        # Runs wait until last_run.release is set (or they are aborted)
        self.block_runs = False
        self.last_run = None
        # The sandbox's tools (getf_tools), and their results by name
        self.sandbox_subtools = []
        self.subtool_results = {}
        # The output readers open_output returned, and the output so far: add entries with put_output
        self.outputs = []
        self.history = []

    def _check(self):
        if not self.available:
            raise ServiceUnavailable("Could not connect to the PyRI sandbox")

    def _modules(self):
        return {
            info.name: value
            for (device, _), (value, info) in sorted(self.store.vars.items())
            if device == "user_module" and "user_module:python" in info.tags
        }

    def procedures(self):
        self._check()
        ret = []
        for (device, name), (value, info) in sorted(self.store.vars.items()):
            if device == "procedure":
                kind = "blockly" if "procedure:blockly" in info.tags else "pyri"
                ret.append({"name": name, "kind": kind, "module": None, "parameters": [], "doc": ""})
        for m, src in self._modules().items():
            if "BROKEN" in src:
                continue
            for line in src.splitlines():
                if line.startswith("def ") and "@procedure" in src:
                    fn = line[4 : line.index("(")]
                    ret.append(
                        {
                            "name": f"{m}.{fn}",
                            "kind": "module",
                            "module": m,
                            "parameters": [{"name": "n", "type": "int"}],
                            "doc": "",
                        }
                    )
        return ret

    def sandbox_functions(self):
        self._check()
        return [
            {"name": "global_variable_add", "full_signature": "global_variable_add(global_name, ...)", "docstring": ""},
            {"name": "um_helper", "full_signature": "um_helper(x)", "docstring": "A user module helper\n\nMore."},
            {"name": "um_move", "full_signature": "um_move()", "docstring": "Move it", "physical": True},
        ]

    def user_module_diagnostics(self):
        self._check()
        return [
            {
                "message": f'User module "{m}" failed to load: BROKEN',
                "text": f'User module "{m}" failed to load:\nBROKEN',
                "source_type": "user_module",
                "source_name": m,
                "line": next(i + 1 for i, line in enumerate(src.splitlines()) if "BROKEN" in line),
                "column": 0,
                "related": [],
            }
            for m, src in self._modules().items()
            if "BROKEN" in src
        ]

    def start_procedure(self, name, params):
        self._check()
        self.runs.append((name, list(params)))
        self.last_run = FakeRun(self.run_result, run_number=len(self.runs), block=self.block_runs)
        return self.last_run

    def tools(self):
        self._check()
        return list(self.sandbox_subtools)

    def start_tool(self, name, arguments):
        self._check()
        self.runs.append((name, dict(arguments)))
        result = self.subtool_results.get(name, {"status": "success", "value": "null", "printed": [], "error": None})
        self.last_run = FakeRun(result, run_number=len(self.runs), block=self.block_runs)
        return self.last_run

    def compile_blockly(self, blockly_json):
        """Problems for a block of type bad_block (named by its id), a warning for text_print with no TEXT"""
        import json as _json

        self._check()
        self.compiled = _json.loads(blockly_json)
        problems, warnings = [], []

        def walk(v):
            if isinstance(v, dict):
                if v.get("type") == "bad_block":
                    problems.append(f'block "{v["id"]}" (bad_block): there is no block type "bad_block"')
                if v.get("type") == "text_print" and "TEXT" not in (v.get("inputs") or {}):
                    warnings.append(f'block "{v["id"]}" (text_print): its input TEXT is empty')
                for x in v.values():
                    walk(x)
            elif isinstance(v, list):
                for x in v:
                    walk(x)

        walk(self.compiled)
        return {"python": None if problems else "def p():\n    pass\n", "problems": problems, "warnings": warnings}

    def blockly_block_catalog(self):
        self._check()
        return [
            {"type": "text_print", "category": "Text", "output": False, "statement": True, "text": "print ?",
             "tooltip": "Print text", "fields": [], "inputs": [{"name": "TEXT", "kind": "value"}]},
            {"type": "robot_movej", "category": "Robotics", "output": False, "statement": True,
             "text": "move to ? speed 100 wait", "doc": "Move the robot\n\nIn radians",
             "fields": [{"name": "SPEED", "kind": "number", "default": 100}, {"name": "WAIT", "kind": "checkbox"}],
             "inputs": [{"name": "JOINT_VECTOR", "kind": "value", "check": None}], "sandbox_function": "robot_movej"},
        ]  # fmt: skip

    def stop_all(self):
        self._check()
        self.stopped = getattr(self, "stopped", 0) + 1

    def open_output(self, first_output_number=None):
        self._check()
        out = FakeOutput()
        if first_output_number is not None:
            out.put([e for e in self.history if e["output_number"] >= first_output_number])
        self.outputs.append(out)
        return out

    def put_output(self, entries):
        """Add output entries (dicts, as pyri.client.sandbox.output_entry makes; output_number is set) to the history
        and give them to every open output reader"""
        entries = [dict(e, output_number=len(self.history) + i + 1) for i, e in enumerate(entries)]
        self.history.extend(entries)
        for out in self.outputs:
            out.put(entries)


class FakeOutput:
    """An output reader of FakeSandbox.open_output: Next() returns the entries put since the last call, waiting up to
    timeout seconds for some ([] after that, as the sandbox's heartbeat)"""

    def __init__(self, timeout=0.2):
        self._timeout = timeout
        self._cond = threading.Condition()
        self._entries = []
        self.closed = False

    def put(self, entries):
        with self._cond:
            self._entries.extend(entries)
            self._cond.notify_all()

    def Next(self):
        with self._cond:
            if self.closed:
                raise PyriError("closed")
            self._cond.wait_for(lambda: self._entries or self.closed, self._timeout)
            ret, self._entries = self._entries, []
            return ret

    def Close(self):
        with self._cond:
            self.closed = True
            self._cond.notify_all()


class FakeProgramMaster:
    """The program master, with the program stored in the fake store. state flags follow the calls"""

    def __init__(self, store):
        self.store = store
        self.calls = []
        self.flags = ["ready", "stopped"]
        self.current_step = None
        self.available = True

    def _check(self):
        if not self.available:
            raise ServiceUnavailable("Could not connect to the PyRI program master")

    def read_program(self, name):
        import copy

        value, info = self.store.get_variable("program", name)
        if info.datatype != "tech.pyri.program_master.PyriProgram":
            raise PyriError("not a program")
        return copy.deepcopy(value), info

    def write_program(self, name, program, create):
        import copy

        self.calls.append(("write", name, create))
        if create:
            if ("program", name) in self.store.vars:
                raise PyriError(f"Variable {name} already exists")
            doc = "Main program"
        else:
            _, info = self.store.get_variable("program", name)
            doc = info.doc
        self.store.put(
            "program", name, copy.deepcopy(program), ["system:program"], "tech.pyri.program_master.PyriProgram", doc
        )

    def state(self):
        from .program import STATE_FLAGS, state_to_dict

        self._check()
        flags = 0
        for f in self.flags:
            flags |= STATE_FLAGS[f]
        step_id = None
        if self.current_step is not None and ("program", "main") in self.store.vars:
            prog = self.store.vars[("program", "main")][0]
            step_id = next((s["id"] for s in prog["steps"] if s["name"] == self.current_step), None)
        return state_to_dict(flags, "main", "", None, step_id)

    def call(self, op, *args):
        self._check()
        self.calls.append((op, *args))
        if op == "run":
            self.flags = ["ready", "running"]
        elif op == "stop":
            self.flags = ["ready", "stopped"]
        elif op == "setf_step_pointer_by_name":
            self.current_step = args[0]


class FakeSystem:
    """Values, tags and configurations from the fake store; two devices"""

    def __init__(self, store):
        self.store = store
        self.categories = [
            {"category": "kind", "doc": "", "cardinality": "one", "open_names": False, "bundle_attribute": False,
             "param_type": "none", "source": "pyri"},
            {"category": "bundle", "doc": "", "cardinality": "many", "open_names": True, "bundle_attribute": False,
             "param_type": "numbers", "source": "pyri"},
            {"category": "image_sequence", "doc": "", "cardinality": "many", "open_names": True,
             "bundle_attribute": True, "param_type": "none", "source": "pyri"},
            {"category": "display", "doc": "", "cardinality": "many", "open_names": False, "bundle_attribute": False,
             "param_type": "string", "source": "pyri"},
        ]  # fmt: skip
        self.definitions = {"kind": [{"category": "kind", "name": "joint_pose", "doc": "", "param_type": "none"}]}
        self.current = "sim"
        self.config_values = {}

    def get_value(self, device, name, configuration):
        value, info = self.store.get_variable(device, name)
        if configuration:
            if (name, configuration) not in self.config_values:
                raise PyriError(
                    f"tech.pyri.variable_storage.VariableConfigurationValueNotFound: no value for {configuration}"
                )
            return self.config_values[(name, configuration)], info
        return value, info

    def set_simple_value(self, device, name, value, configuration):
        _, info = self.store.get_variable(device, name)
        if info.datatype not in ("double", "double[]", "string"):
            raise PyriError(f"{name} is a {info.datatype}: only strings, bools, numbers and their arrays")
        if configuration:
            self.config_values[(name, configuration)] = value
        else:
            self.store.put(device, name, value, info.tags, info.datatype, info.doc)

    def add_simple_variable(self, device, name, datatype, value, doc):
        if datatype not in ("double", "double[]", "string", "int32", "bool"):
            from .errors import InvalidArgument

            raise InvalidArgument(f"{datatype} is not a simple type")
        if (device, name) in self.store.vars:
            raise PyriError(f"Variable {name} already exists")
        self.store.put(device, name, value, [], datatype, doc)

    def variable_configurations(self, device, name):
        return sorted(c for n, c in self.config_values if n == name)

    def tag_values(self, filter, category):
        counts = {}
        for (device, _), (_, info) in self.store.vars.items():
            if device != filter.get("device"):
                continue
            for t in info.tags:
                c, _, rest = t.partition(":")
                if c == category:
                    n = rest.split("=")[0]
                    counts[n] = counts.get(n, 0) + 1
        return counts

    def bundle_members(self, device, bundle):
        ret = []
        for (d, name), (_, info) in self.store.vars.items():
            for t in info.tags:
                if d == device and (t == f"bundle:{bundle}" or t.startswith(f"bundle:{bundle}=")):
                    ret.append({"name": name, "key": t.partition("=")[2]})
        return sorted(ret, key=lambda m: m["key"])

    def tag_categories(self):
        return self.categories

    def tag_definitions(self, category):
        return self.definitions.get(category, [])

    def update_tags(self, device, name, remove, add):
        value, info = self.store.get_variable(device, name)
        for t in add:
            c, _, n = t.partition(":")
            defined = [d["name"] for d in self.definitions.get(c, [])]
            if c == "kind" and n not in defined:
                raise PyriError(f"tech.pyri.variable_storage.VariableTagNotDefined: {t} is not defined")
        tags = [t for t in info.tags if t not in remove] + [t for t in add if t not in info.tags]
        self.store.put(device, name, value, tags, info.datatype, info.doc)

    def add_tag_definition(self, category, name, doc, param_type):
        self.definitions.setdefault(category, []).append(
            {"category": category, "name": name, "doc": doc, "param_type": param_type}
        )

    def configurations(self):
        return [{"name": n, "doc": "", "is_current": n == self.current} for n in ("real", "sim")]

    def set_current_configuration(self, name):
        self.current = name

    def devices(self):
        return [
            {"nickname": "robot", "device": "sim_robot", "status": "ready", "display_flags": ["enabled"], "tags": []},
            {"nickname": "variable_storage", "device": "pyri_variable_storage", "status": "ready",
             "display_flags": [], "tags": ["display:quiet"]},
            {"nickname": "raw", "device": "", "status": "connected", "display_flags": [], "tags": []},
        ] + [
            {"nickname": n, "device": d, "status": "connected", "display_flags": [], "tags": []}
            for n, d in getattr(self, "added", {}).items()
        ]  # fmt: skip

    def detected(self, services):
        def entry(device, service, model, tags=(), added_as=()):
            return {"device": device, "node": "node1", "service_name": service, "manufacturer": "acme",
                    "model": model, "serial_number": "", "user_description": "", "urls": [f"rr+tcp://h:1?service={service}"],
                    "root_object_type": "x.Robot", "implements": ["com.robotraconteur.device.Device"],
                    "is_device": bool(device), "tags": list(tags), "quiet": "pyri.quiet" in tags,
                    "added_as": list(added_as)}  # fmt: skip

        ret = [
            entry("sim_robot|aa", "robot", "sim arm", added_as=["robot"]),
            entry("sim_camera|bb", "camera", "sim cam"),
            entry("pyri_sandbox|cc", "sandbox", "sandbox", tags=["pyri.quiet"]),
        ]
        if services:
            ret.append(entry("", "raw_counter", ""))
        return ret

    def check_service_url(self, url):
        if "bad" in url:
            raise PyriError("Could not connect to " + url)
        return {"info": {"service_name": "s"}, "is_device": False, "discovered": False, "warnings": []}

    def add_device(self, nickname, device, node, service_name, url, associated_devices, replace):
        self.added = getattr(self, "added", {})
        self.add_calls = getattr(self, "add_calls", []) + [(nickname, device, node, service_name, url, replace)]
        self.added[nickname] = device or service_name or ""

    def remove_device(self, nickname):
        self.removed = getattr(self, "removed", []) + [nickname]

    def device_info(self, nickname):
        return {"nickname": nickname, "device_info": {"device": {"name": nickname}}}


class FakeGitService:
    """The variable storage's git functions: snapshots are numbered commits of a fake tree (`tree`, path -> text, which
    tests change), and imports compare a commit's tree with `tree`"""

    def __init__(self):
        self.enabled = True
        self._settings = {"remote_url": "", "branch": "main", "author_name": "PyRI", "author_email": "",
                          "token_username": "", "lfs": False, "include_timestamps": False}  # fmt: skip
        self.token = None
        self.tree = {"globals/count": "3"}
        self.commits = []  # newest last: {id, message, tree, options}
        self.calls = []

    def status(self):
        return {"enabled": self.enabled, "git_found": True, "configured": bool(self._settings["remote_url"]),
                "lfs_found": False, "message": "" if self.enabled else "The service has no git folder"}  # fmt: skip

    def settings(self):
        return dict(self._settings, has_token=self.token is not None)

    def set_settings(self, settings):
        if "@" in settings["remote_url"]:
            raise PyriError("The remote URL must not have a user name or token")
        self._settings = {k: settings[k] for k in self._settings}

    def set_token(self, token):
        self.token = token

    def clear_token(self):
        self.token = None

    def snapshot(self, message, push, options, timeout):
        self.calls.append(("snapshot", message, push, dict(options), timeout))
        last = self.commits[-1]["tree"] if self.commits else {}
        changed = {k for k in self.tree if k in last and last[k] != self.tree[k]}
        added, deleted = set(self.tree) - set(last), set(last) - set(self.tree)
        if not (changed or added or deleted):
            return {"commit": self.commits[-1]["id"], "nothing_to_commit": True, "pushed": False, "added": 0,
                    "changed": 0, "deleted": 0, "warnings": []}  # fmt: skip
        cid = f"{len(self.commits) + 1:x}".ljust(40, "c")  # distinct starts, as short ids need
        self.commits.append({"id": cid, "message": message, "tree": dict(self.tree), "options": dict(options)})
        return {"commit": cid, "nothing_to_commit": False, "pushed": push and bool(self._settings["remote_url"]),
                "added": len(added), "changed": len(changed), "deleted": len(deleted), "warnings": []}  # fmt: skip

    def history(self, count):
        return [
            {"id": c["id"], "message": c["message"], "author": self._settings["author_name"], "author_email": "",
             "time": f"2026-12-15T10:00:{i:02d}Z", "entries": len(c["tree"])}
            for i, c in reversed(list(enumerate(self.commits)))
        ][:count]  # fmt: skip

    def import_commit(self, commit, select, overwrite, prune, dry_run, timeout):
        self.calls.append(("import", commit, list(select), overwrite, prune, dry_run, timeout))
        found = [c for c in self.commits if c["id"].startswith(commit)]
        if len(found) != 1:
            raise PyriError(f"No such commit: {commit}")
        tree = found[0]["tree"]
        entries = []
        for path in sorted(set(tree) | (set(self.tree) if prune else set())):
            if select and not any(path.startswith(s) for s in select):
                continue
            if path not in tree:
                action = "deleted"
            elif path not in self.tree:
                action = "added"
            else:
                action = "unchanged" if tree[path] == self.tree[path] else "changed"
            device, name = path.split("/", 1)
            entries.append({"path": path, "table": "variables", "device": device, "name": name, "action": action,
                            "message": "", "files": [path]})  # fmt: skip
        ok = overwrite or not any(e["action"] == "changed" for e in entries)
        todo = any(e["action"] in ("added", "changed", "deleted") for e in entries)
        applied = ok and not dry_run and todo
        if applied:
            for e in entries:
                if e["action"] == "deleted":
                    del self.tree[e["path"]]
                elif e["action"] in ("added", "changed"):
                    self.tree[e["path"]] = tree[e["path"]]
        return {"ok": ok, "dry_run": dry_run, "applied": applied, "entries": entries, "warnings": []}


def example_store() -> FakeStore:
    """A FakeStore with two procedures (hello, PyRI; blocks, Blockly), two globals (pose1, a joint pose; count) and a
    user module (cell, with the procedure cell.go)"""
    s = FakeStore()
    s.put("procedure", "hello", "def hello():\n    print('hello')\n", ["procedure:pyri"])
    s.put("procedure", "blocks", '{"blocks": {}}', ["procedure:blockly"])
    s.put("globals", "pose1", [0.0, 1.0], ["kind:joint_pose"], datatype="double[]")
    s.put("globals", "count", [3.0], [], datatype="double")
    s.put(
        "user_module",
        "cell",
        '"""Cell"""\nfrom pyri.user_module import procedure\n\n@procedure\ndef go(n: int):\n    pass\n',
        ["user_module:python"],
    )
    return s
