"""The main program: the program master's state machine, stored as the variable program/main.

The program has a file form, main.yaml, with no UUIDs: steps are named, and a jump names its target step. pyri-cli
exports and imports it, and pyri-mcp checks it out in this form.

    steps:
      - name: pick
        procedure: pick_part
        args: ["part1"]
        next:
          - {result: DEFAULT, op: next}
          - {result: failed, op: jump, target: retry}

The functions work with a plain form of the stored program: {"name", "steps": [{"name", "id" (the step's UUID, as text),
"procedure", "args", "next": [{"result", "op", "target_id"}], "extended"}], "extended"}. `extended` holds the stored
extended fields as they are, so that they are kept; the file doesn't show them.

`ProgramMaster` is the interface to the stored program and the program master service. `RRProgramMaster` implements it
as a Robot Raconteur client, found through the device manager. Tests use a fake. `MainProgram` has the logic the PyRI
clients share on top of it.
"""

import re
import time
import uuid
from typing import List, Optional, Protocol, Tuple

import yaml

from .connection import DeviceManagerConnection, call_rr
from .errors import Conflict, InvalidArgument, NotFound, ProcedureFailed, PyriError, Timeout, VariableNotFound
from .procedures import motion_refused
from .variables import RRVariableStore, VariableInfo

__all__ = [
    "PROGRAM_DEVICE",
    "MAIN_PROGRAM",
    "PROGRAM_DATATYPE",
    "PROGRAM_TAG",
    "STATE_FLAGS",
    "ProgramError",
    "ProgramMaster",
    "RRProgramMaster",
    "MainProgram",
    "state_to_dict",
    "program_to_file",
    "parse_program_file",
    "file_to_program",
    "same_program",
    "procedure_names",
]

PROGRAM_DEVICE = "program"
MAIN_PROGRAM = "main"
PROGRAM_DATATYPE = "tech.pyri.program_master.PyriProgram"
PROGRAM_TAG = "system:program"
NEW_PROGRAM_DOC = "Main program"

# tech.pyri.program_master.PyriProgramStepNextOpCode
OP_CODES = {"stop": 1, "next": 2, "jump": 3, "error": 4}
OP_NAMES = {v: k for k, v in OP_CODES.items()}

# tech.pyri.program_master.PyriProgramStateFlags
STATE_FLAGS = {
    "ready": 0x1,
    "error": 0x2,
    "stopped": 0x4,
    "running": 0x8,
    "stepping": 0x10,
    "paused": 0x20,
    "no_program_loaded": 0x40,
    "invalid_step": 0x80,
}

# As the WebUI's program editor checks them
STEP_NAME_RE = re.compile(r"[a-zA-Z](?:\w*[a-zA-Z0-9])?")
RESULT_RE = re.compile(r"\w+")
PROCEDURE_RE = re.compile(r"[a-zA-Z](?:\w*[a-zA-Z0-9])?(?:\.[a-zA-Z](?:\w*[a-zA-Z0-9])?)?")

# The next steps a new step gets in the WebUI
DEFAULT_NEXT = [{"result": "DEFAULT", "op": "next"}, {"result": "ERROR", "op": "error"}]

NEW_PROGRAM_FILE = """\
# The PyRI main program: the state machine the program master runs, one step after another.
# Each step runs a procedure with its args (strings). Its next rules choose what follows from the procedure's result
# ("DEFAULT" when it sets none, "ERROR" when it fails, or what it sets with proc_result_set): op is next, stop, error,
# or jump with a target step. A result with no rule takes the DEFAULT rule, or goes to the next step.
# Example:
#   steps:
#     - name: pick
#       procedure: pick_part
#       args: ["part1"]
#       next:
#         - {result: DEFAULT, op: next}
#         - {result: ERROR, op: error}
#         - {result: failed, op: jump, target: retry}
steps: []
"""


class ProgramError(InvalidArgument):
    """The program file is not valid. The message says where and why."""


class ProgramMaster(Protocol):
    def read_program(self, name: str) -> Tuple[dict, VariableInfo]:
        """The stored program (plain form) and its info. Raises VariableNotFound."""
        ...

    def write_program(self, name: str, program: dict, create: bool) -> None:
        """Store the program (plain form), creating the variable if create."""
        ...

    def state(self) -> dict:
        """The program master's state: see state_to_dict"""
        ...

    def call(self, op: str, *args) -> None:
        """A program master function: run, step_one, pause, stop, clear_errors, setf_step_pointer_by_name,
        clear_step_pointer or reload_program"""
        ...


def state_to_dict(
    flags: int,
    active_program: str,
    current_step_name: str,
    extended: Optional[dict] = None,
    current_step_id: Optional[str] = None,
) -> dict:
    """The program master's state: {flags (names, see STATE_FLAGS), active_program, current_step (its name, or None),
    current_step_id, running, stepping, and procedure_paused and procedure_pause_reason while a step's procedure is
    paused in the debugger}. current_step_id: the step pointer's UUID as text (None if it has
    none); MainProgram.state names its step"""
    ret = {
        "flags": [n for n, f in STATE_FLAGS.items() if flags & f],
        "active_program": active_program or "",
        "current_step": current_step_name or None,
        "current_step_id": current_step_id,
    }
    ret["running"] = "running" in ret["flags"] and "stopped" not in ret["flags"]
    ret["stepping"] = "stepping" in ret["flags"]
    if extended and extended.get("procedure_paused"):
        ret["procedure_paused"] = True
        ret["procedure_pause_reason"] = extended.get("procedure_pause_reason") or ""
    return ret


# --- The file


class _FlowDict(dict):
    pass


class _FlowList(list):
    pass


class _Dumper(yaml.SafeDumper):
    def increase_indent(self, flow=False, indentless=False):
        # Indent the steps list under its key, as the documented examples are
        return super().increase_indent(flow, False)


_Dumper.add_representer(_FlowDict, lambda d, v: d.represent_mapping("tag:yaml.org,2002:map", v, flow_style=True))
_Dumper.add_representer(_FlowList, lambda d, v: d.represent_sequence("tag:yaml.org,2002:seq", v, flow_style=True))


def _quoted_str(dumper, v):
    # Arguments and results are always strings: quote the ones that would read back as another type
    try:
        plain = bool(v) and "\n" not in v and yaml.safe_load(v) == v
    except yaml.YAMLError:
        plain = False
    style = None if plain else '"'
    return dumper.represent_scalar("tag:yaml.org,2002:str", v, style=style)


_Dumper.add_representer(str, _quoted_str)


def program_to_file(program: Optional[dict]) -> str:
    """The file form (main.yaml) of a stored program (None: a new, empty program)"""
    if program is None or not program.get("steps"):
        return NEW_PROGRAM_FILE
    by_id = {s["id"]: s["name"] for s in program["steps"]}
    steps = []
    for s in program["steps"]:
        d = {"name": s["name"], "procedure": s["procedure"]}
        if s.get("args"):
            d["args"] = _FlowList(s["args"])
        nxt = []
        for n in s.get("next", []):
            nd = _FlowDict(result=n["result"], op=n["op"])
            if n["op"] == "jump":
                nd["target"] = by_id.get(n.get("target_id"), "")
            nxt.append(nd)
        d["next"] = nxt
        steps.append(d)
    return yaml.dump({"steps": steps}, Dumper=_Dumper, sort_keys=False, allow_unicode=True, width=120)


def _where(path, step_index=None, step_name=None):
    if step_index is None:
        return path
    if step_name:
        return f"{path}, step {step_index + 1} ({step_name})"
    return f"{path}, step {step_index + 1}"


def _arg_text(v, where):
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float, str)):
        return str(v)
    raise ProgramError(f"{where}: args must be strings or numbers, not {v!r}")


def parse_program_file(text: str, path: str = "main.yaml") -> List[dict]:
    """The steps of a program file: [{name, procedure, args, next: [{result, op, target}]}]. Checks the structure,
    the names, that step names are unique, and that every jump has a target that exists."""
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as e:
        mark = getattr(e, "problem_mark", None)
        line = f", line {mark.line + 1}" if mark is not None else ""
        problem = getattr(e, "problem", None) or str(e)
        raise ProgramError(f"{path}{line}: {problem}") from e
    if data is None:
        data = {}
    if not isinstance(data, dict):
        raise ProgramError(f"{path}: the file must be a mapping with a steps list")
    unknown = set(data) - {"steps"}
    if unknown:
        raise ProgramError(f"{path}: unknown keys {sorted(unknown)}: the file has only steps")
    raw_steps = data.get("steps") or []
    if not isinstance(raw_steps, list):
        raise ProgramError(f"{path}: steps must be a list")

    steps = []
    names = set()
    for i, s in enumerate(raw_steps):
        w = _where(path, i)
        if not isinstance(s, dict):
            raise ProgramError(f"{w}: a step must be a mapping with name, procedure, args and next")
        unknown = set(s) - {"name", "procedure", "args", "next"}
        name = s.get("name")
        if not isinstance(name, str) or not STEP_NAME_RE.fullmatch(name):
            raise ProgramError(
                f"{w}: invalid step name {name!r}: letters, digits and _, starting with a letter and not ending with _"
            )
        w = _where(path, i, name)
        if unknown:
            raise ProgramError(f"{w}: unknown keys {sorted(unknown)}: a step has name, procedure, args and next")
        if name in names:
            raise ProgramError(f"{w}: there is already a step named {name}: step names must be unique")
        names.add(name)
        procedure = s.get("procedure")
        if not isinstance(procedure, str) or not PROCEDURE_RE.fullmatch(procedure):
            raise ProgramError(
                f"{w}: invalid procedure name {procedure!r}: a stored procedure's name, or module.procedure for a "
                "user module procedure"
            )
        args = s.get("args") or []
        if not isinstance(args, list):
            raise ProgramError(f"{w}: args must be a list")
        args = [_arg_text(a, w) for a in args]
        if any(a.strip() == "" for a in args):
            raise ProgramError(f"{w}: args can't be empty strings")
        raw_next = s.get("next")
        if raw_next is None:
            raw_next = []
        if not isinstance(raw_next, list):
            raise ProgramError(f"{w}: next must be a list of {{result, op, target}}")
        nxt = []
        results = set()
        for n in raw_next:
            if not isinstance(n, dict) or set(n) - {"result", "op", "target"}:
                raise ProgramError(f"{w}: each next rule is {{result, op}}, with target when op is jump, not {n!r}")
            result = n.get("result")
            if not isinstance(result, str) or not RESULT_RE.fullmatch(result):
                raise ProgramError(f"{w}: invalid result {result!r}: letters, digits and _, such as DEFAULT")
            if result.lower() in results:
                raise ProgramError(f"{w}: two next rules for the result {result} (results ignore case)")
            results.add(result.lower())
            op = n.get("op")
            if op not in OP_CODES:
                raise ProgramError(f"{w}: invalid op {op!r}: next, jump, stop or error")
            target = n.get("target")
            if op == "jump":
                if not isinstance(target, str) or not target:
                    raise ProgramError(f"{w}: the jump for {result} needs a target step")
            elif target is not None:
                raise ProgramError(f"{w}: target is only for op jump (result {result}, op {op})")
            nxt.append({"result": result, "op": op, "target": target})
        steps.append({"name": name, "procedure": procedure, "args": args, "next": nxt})

    for i, s in enumerate(steps):
        for n in s["next"]:
            if n["op"] == "jump" and n["target"] not in names:
                raise ProgramError(f"{_where(path, i, s['name'])}: the jump target {n['target']} is not a step")
    return steps


def file_to_program(text: str, stored: Optional[dict], path: str = "main.yaml", name: str = MAIN_PROGRAM) -> dict:
    """The plain program a program file gives. A step keeps the UUID (and extended fields) of the stored step with its
    name, so that the program master's step pointer stays on it; new steps get new UUIDs."""
    steps = parse_program_file(text, path)
    old = {s["name"]: s for s in (stored or {}).get("steps", [])}
    ids = {}
    for s in steps:
        o = old.get(s["name"])
        ids[s["name"]] = o["id"] if o is not None else str(uuid.uuid4())
    ret_steps = []
    for s in steps:
        o = old.get(s["name"]) or {}
        old_next = {n["result"].lower(): n for n in o.get("next", [])}
        nxt = []
        for n in s["next"]:
            nd = {
                "result": n["result"],
                "op": n["op"],
                "target_id": ids[n["target"]] if n["op"] == "jump" else None,
            }
            on = old_next.get(n["result"].lower())
            if on is not None and on.get("extended"):
                nd["extended"] = on["extended"]
            nxt.append(nd)
        sd = {"name": s["name"], "id": ids[s["name"]], "procedure": s["procedure"], "args": s["args"], "next": nxt}
        if o.get("extended"):
            sd["extended"] = o["extended"]
        ret_steps.append(sd)
    ret = {"name": (stored or {}).get("name") or name, "steps": ret_steps}
    if stored and stored.get("extended"):
        ret["extended"] = stored["extended"]
    return ret


def _comparable(program: Optional[dict]):
    """What the file shows of a program (no ids, other than through jumps)"""
    if program is None:
        return None
    by_id = {s["id"]: s["name"] for s in program.get("steps", [])}
    return [
        (
            s["name"],
            s["procedure"],
            tuple(s.get("args", [])),
            tuple(
                (n["result"], n["op"], by_id.get(n.get("target_id")) if n["op"] == "jump" else None)
                for n in s.get("next", [])
            ),
        )
        for s in program.get("steps", [])
    ]


def same_program(stored: Optional[dict], text: str) -> bool:
    """True if the stored program is what the file says"""
    try:
        return _comparable(stored) == _comparable(file_to_program(text, stored))
    except ProgramError:
        return False


def procedure_names(program: dict) -> List[str]:
    return sorted({s["procedure"] for s in program.get("steps", [])})


# --- The Robot Raconteur client


class RRProgramMaster:
    """The program master service and the stored program, through the PyRI device manager"""

    # How long the controls wait for the program master to publish its new state
    STATE_SETTLE = 0.3

    def __init__(self, connection: DeviceManagerConnection):
        self.connection = connection

    def _client(self):
        return self.connection.client("program_master", "the PyRI program master")

    def _storage(self):
        return self.connection.client("variable_storage", "the PyRI variable storage")

    @staticmethod
    def _uuid_text(u) -> str:
        import numpy as np

        b = np.asarray(u["uuid_bytes"]).tobytes()
        return str(uuid.UUID(bytes=b))

    def read_program(self, name: str):
        c = self._storage()
        v = call_rr(lambda: c.getf_variable(PROGRAM_DEVICE, name))
        info = RRVariableStore.info_from_rr(v.info)
        if info.datatype != PROGRAM_DATATYPE:
            raise Conflict(f"program/{name} is a {info.datatype}, not a program ({PROGRAM_DATATYPE})")
        p = v.value.data
        steps = []
        for s in p.steps or []:
            steps.append(
                {
                    "name": s.step_name,
                    "id": self._uuid_text(s.step_id),
                    "procedure": s.procedure_name,
                    "args": list(s.procedure_args or []),
                    "next": [
                        {
                            "result": n.result,
                            "op": OP_NAMES.get(int(n.op_code), "error"),
                            "target_id": self._uuid_text(n.jump_target) if int(n.op_code) == OP_CODES["jump"] else None,
                            "extended": n.extended or None,
                        }
                        for n in (s.next or [])
                    ],
                    "extended": s.extended or None,
                }
            )
        return {"name": p.name, "steps": steps, "extended": p.extended or None}, info

    def write_program(self, name: str, program: dict, create: bool) -> None:
        import RobotRaconteur as RR
        from RobotRaconteur.Client import RRN
        from RobotRaconteurCompanion.Util.UuidUtil import UuidUtil
        from pyri.util.variable_storage import new_variable_definition

        pm = self._client()
        uuid_util = UuidUtil(client_obj=pm)

        def new(t):
            return RRN.NewStructure(f"tech.pyri.program_master.{t}", pm)

        def rr_uuid(text):
            return uuid_util.UuidFromPyUuid(uuid.UUID(text) if text else uuid.UUID(int=0))

        p = new("PyriProgram")
        p.name = program.get("name") or name
        p.extended = program.get("extended") or {}
        p.steps = []
        for s in program["steps"]:
            st = new("PyriProgramStep")
            st.step_name = s["name"]
            st.step_id = rr_uuid(s["id"])
            st.procedure_name = s["procedure"]
            st.procedure_args = list(s.get("args", []))
            st.extended = s.get("extended") or {}
            st.next = []
            for n in s.get("next", []):
                nx = new("PyriProgramStepNext")
                nx.result = n["result"]
                nx.op_code = OP_CODES[n["op"]]
                nx.jump_target = rr_uuid(n.get("target_id"))
                nx.extended = n.get("extended") or {}
                st.next.append(nx)
            p.steps.append(st)

        c = self._storage()
        value = RR.VarValue(p, PROGRAM_DATATYPE)
        if create:
            d = new_variable_definition(
                RRN, c, PROGRAM_DEVICE, name, PROGRAM_DATATYPE, value, [PROGRAM_TAG], persistence="const",
                doc=NEW_PROGRAM_DOC,
            )  # fmt: skip
            call_rr(lambda: c.add_variable3(d, False))
        else:
            call_rr(lambda: c.setf_variable_value(PROGRAM_DEVICE, name, value))

    def state(self) -> dict:
        c = self._client()
        s, _ = call_rr(c.program_state.PeekInValue)
        extended = {}
        for k, v in (s.extended or {}).items():
            d = getattr(v, "data", v)
            if k == "procedure_paused":
                try:
                    d = bool(d[0])
                except (TypeError, IndexError):
                    d = bool(d)
            extended[k] = d
        step_id = self._uuid_text(s.current_step)
        if step_id == str(uuid.UUID(int=0)):
            step_id = None
        return state_to_dict(int(s.program_state_flags), s.active_program, s.current_step_name, extended, step_id)

    def call(self, op: str, *args) -> None:
        c = self._client()
        call_rr(lambda: getattr(c, op)(*args))
        time.sleep(self.STATE_SETTLE)


# --- The logic the clients share


class MainProgram:
    """The main program: its state with step names, the controls, and its file form. program_master: a ProgramMaster.
    known_procedures() returns the names of the procedures steps can run (stored and user module ones), or None if
    they can't be listed; without it, imports don't warn about steps whose procedures don't exist."""

    def __init__(self, program_master: ProgramMaster, known_procedures=None, name: str = MAIN_PROGRAM):
        self.program_master = program_master
        self.known_procedures = known_procedures
        self.name = name

    # --- Reading and writing

    def read(self) -> Optional[dict]:
        """The stored program in its plain form, or None if there is none yet"""
        try:
            program, _ = self.program_master.read_program(self.name)
        except VariableNotFound:
            return None
        return program

    def export_text(self) -> str:
        """The stored program as main.yaml (an empty program's file if there is none yet)"""
        return program_to_file(self.read())

    def _state_or_error(self):
        try:
            return self.program_master.state(), None
        except PyriError as e:
            return None, str(e)

    def check_write(self, while_running: bool = False) -> dict:
        """Before the program is written: raises Conflict if it is running, unless while_running (the program master
        takes the change at its next step). Returns what after_write needs."""
        state, state_error = self._state_or_error()
        busy = state is not None and state["active_program"] == self.name and (state["running"] or state["stepping"])
        if busy and not while_running:
            raise Conflict(
                "The main program is running: the program master would take up the change at its next step. Stop "
                "(or pause) it first, or write it while it runs (while_running)"
            )
        return {"state": state, "state_error": state_error, "busy": busy}

    def after_write(self, check: dict) -> dict:
        """After the program was written: the program master reloads it, unless it runs. Returns {reloaded, and
        reload_error or message}"""
        state = check["state"]
        if state is None:
            return {
                "reloaded": False,
                "reload_error": "The program master wasn't reached, so it didn't reload the program: "
                f"{check['state_error']}",
            }
        if check["busy"]:
            return {"reloaded": False, "message": "The program is running: the program master reads it at each step"}
        if state["active_program"] != self.name:
            return {"reloaded": False}
        try:
            self.program_master.call("reload_program")
            return {"reloaded": True}
        except PyriError as e:
            return {"reloaded": False, "reload_error": str(e)}

    def unknown_procedures(self, program: Optional[dict] = None) -> List[str]:
        """Warnings for the steps of the program (default: the stored one) whose procedures don't exist"""
        if self.known_procedures is None:
            return []
        try:
            if program is None:
                program, _ = self.program_master.read_program(self.name)
            known = self.known_procedures()
        except PyriError:
            return []
        if known is None:
            return []
        return [
            f"Step {s['name']} runs {s['procedure']}, which doesn't exist (yet)"
            for s in program["steps"]
            if s["procedure"] not in known
        ]

    def import_text(self, text: str, dry_run: bool = False, while_running: bool = False, path: str = "main.yaml"):
        """Replace the program with a main.yaml text. Steps keep the UUIDs of the stored steps with the same names, so
        the step pointer stays put. Raises ProgramError (naming the line or the step) if the text isn't valid, and
        Conflict if the program runs, unless while_running.

        Returns {name, result: "created", "updated" or "unchanged" (with dry_run: what it would be), steps (their
        number), reloaded, and reload_error or message, warnings (steps whose procedures don't exist)}"""
        stored = self.read()
        program = file_to_program(text, stored, path, self.name)
        if stored is not None and same_program(stored, text):
            result = "unchanged"
        else:
            result = "created" if stored is None else "updated"
        ret = {"name": self.name, "result": result, "steps": len(program["steps"])}
        if dry_run:
            ret["dry_run"] = True
        elif result != "unchanged":
            check = self.check_write(while_running)
            self.program_master.write_program(self.name, program, stored is None)
            ret.update(self.after_write(check))
        warnings = self.unknown_procedures(program)
        if warnings:
            ret["warnings"] = warnings
        return ret

    # --- State and controls

    def state(self) -> dict:
        """The program master's state (see state_to_dict, without current_step_id), with the program's step names
        ("steps"; None if there is no program yet)"""
        ret = self.program_master.state()
        step_id = ret.pop("current_step_id", None)
        try:
            program, _ = self.program_master.read_program(self.name)
            ret["steps"] = [s["name"] for s in program["steps"]]
            if step_id is not None and ret["active_program"] == self.name:
                # The program master's current_step_name isn't set: the step pointer's UUID names the step
                ret["current_step"] = next((s["name"] for s in program["steps"] if s["id"] == step_id), None)
        except VariableNotFound:
            ret["steps"] = None
            ret["message"] = "There is no main program yet"
        except PyriError:
            pass
        return ret

    def control(self, op: str, *args) -> dict:
        """Call a program master function (run, step_one, pause, stop, clear_errors, setf_step_pointer_by_name,
        clear_step_pointer) and return the new state"""
        self.program_master.call(op, *args)
        return self.state()

    def run(self, allow_motion: bool = False) -> dict:
        """Run the main program from its step pointer. It can move hardware, so allow_motion must be True: without
        it, MotionNotAllowed is raised and nothing starts. Returns the new state (see state())."""
        if not allow_motion:
            raise motion_refused("Running the main program")
        return self.control("run")

    def step(self, allow_motion: bool = False) -> dict:
        """Run one step of the main program. Needs allow_motion=True, as run() does. Returns the new state."""
        if not allow_motion:
            raise motion_refused("Stepping the main program")
        return self.control("step_one")

    def pause(self) -> dict:
        """Pause the main program after its current step. Returns the new state."""
        return self.control("pause")

    def stop(self) -> dict:
        """Stop the main program (and its step's procedure). Returns the new state."""
        return self.control("stop")

    def clear_errors(self) -> dict:
        """Clear the program master's error state. Returns the new state."""
        return self.control("clear_errors")

    def wait(self, timeout: Optional[float] = None, poll: float = 0.2, stop_on_timeout: bool = True) -> dict:
        """Wait until the main program isn't running or stepping, and return its state. If it ended with an error
        (the "error" flag), ProcedureFailed is raised, with the state as its result. If it still runs after timeout
        seconds (None: no limit), it is stopped (unless stop_on_timeout is False) and Timeout is raised. Ctrl-C
        (KeyboardInterrupt) stops the program, then is raised again."""
        deadline = None if timeout is None else time.monotonic() + timeout
        try:
            while True:
                s = self.state()
                if not (s["running"] or s["stepping"]):
                    break
                if deadline is not None and time.monotonic() >= deadline:
                    stopped = False
                    if stop_on_timeout:
                        stopped = not self.stop()["running"]
                    raise Timeout(
                        f"The main program didn't stop in {timeout:g} s" + (" and was stopped" if stopped else ""),
                        s,
                        stopped,
                    )
                time.sleep(poll)
        except KeyboardInterrupt:
            self.stop()
            raise
        if "error" in s["flags"]:
            raise ProcedureFailed("The main program stopped with an error", s)
        return s

    def goto(self, step: str) -> dict:
        """Move the step pointer to a step, by name. Raises NotFound if the program has no such step."""
        program = self.read()
        names = [s["name"] for s in (program or {}).get("steps", [])]
        if step not in names:
            raise NotFound(
                f"The main program has no step {step}" + (f": its steps are {', '.join(names)}" if names else "")
            )
        return self.control("setf_step_pointer_by_name", step)
