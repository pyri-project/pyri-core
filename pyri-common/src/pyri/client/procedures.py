"""Procedures: the stored ones (PyRI Python and Blockly), the user modules' procedures, and runs in the sandbox.

`Procedures` has the logic the PyRI clients share, on top of a VariableStore and a Sandbox. `ProcedureRun` is a run
started in the sandbox: wait for it, stop it, or use it in a ``with`` block, which stops it when the block is left by
an exception or Ctrl-C.
"""

import re
from typing import Callable, List, Optional

from .errors import (
    Conflict,
    InvalidArgument,
    MotionNotAllowed,
    ProcedureFailed,
    PyriError,
    ServiceUnavailable,
    Timeout,
    VariableNotFound,
)
from .sandbox import STOP_TIMEOUT, Sandbox, SandboxRun, check_procedure_name, params_to_strings, procedure_result
from .variables import VariableStore, and_filter

__all__ = [
    "PROCEDURE_DEVICE",
    "PYRI_TAG",
    "BLOCKLY_TAG",
    "USER_MODULE_DEVICE",
    "USER_MODULE_TAG",
    "Procedures",
    "ProcedureRun",
    "check_name",
    "check_module_name",
    "procedure_kind",
    "motion_refused",
]

PROCEDURE_DEVICE = "procedure"
PYRI_TAG = "procedure:pyri"
BLOCKLY_TAG = "procedure:blockly"
USER_MODULE_DEVICE = "user_module"
USER_MODULE_TAG = "user_module:python"

_NAME_RE = re.compile(r"[a-zA-Z][a-zA-Z0-9_]*")
_MODULE_NAME_RE = re.compile(r"[a-z][a-z0-9_]*")
MODULE_PROCEDURE_RE = re.compile(r"[a-z][a-z0-9_]*\.[a-zA-Z][a-zA-Z0-9_]*")


def check_name(name: str) -> None:
    """Raises InvalidArgument if name can't be a stored procedure's name"""
    if not isinstance(name, str) or not _NAME_RE.fullmatch(name):
        raise InvalidArgument(
            f"Invalid procedure name {name!r}: it must start with a letter, followed by letters, digits and _"
        )


def check_module_name(name: str) -> None:
    """Raises InvalidArgument if name can't be a user module's name"""
    if not isinstance(name, str) or not _MODULE_NAME_RE.fullmatch(name) or name.endswith("_"):
        raise InvalidArgument(
            f"Invalid user module name {name!r}: it must start with a lowercase letter, followed by lowercase "
            "letters, digits and _, and not end with _"
        )


def procedure_kind(tags) -> str:
    """pyri, blockly, or unknown (a variable of the procedure device that isn't a procedure)"""
    if BLOCKLY_TAG in tags:
        return "blockly"
    if PYRI_TAG in tags:
        return "pyri"
    return "unknown"


def motion_refused(what: str) -> MotionNotAllowed:
    """The error for an operation that can move hardware and wasn't given allow_motion"""
    return MotionNotAllowed(
        f"{what} can move hardware: pass allow_motion=True (pyri-cli: --allow-motion) to allow it. Nothing was started"
    )


class ProcedureRun:
    """A procedure run in the sandbox. Use it in a ``with`` block to stop the run if the block is left by an exception
    or Ctrl-C (KeyboardInterrupt):

        with client.procedures.start("pick", "part1", allow_motion=True) as run:
            result = run.wait_result(timeout=60)

    run_number: the sandbox's number for the run, which its output carries (None if it didn't start)."""

    def __init__(self, name: str, run: SandboxRun):
        self.name = name
        self._run = run

    @property
    def run_number(self) -> Optional[int]:
        return self._run.run_number

    @property
    def running(self) -> bool:
        return self._run.result()["status"] == "running"

    def wait(self, timeout: Optional[float] = None) -> bool:
        """Wait up to timeout seconds (None: until it ends) for the run to end. Returns whether it ended."""
        if timeout is not None:
            return self._run.wait(timeout)
        while not self._run.wait(3600.0):
            pass
        return True

    def stop(self, timeout: float = STOP_TIMEOUT) -> bool:
        """Stop the run, and wait up to timeout seconds for it to end. Returns whether it ended."""
        return self._run.abort(timeout)

    def result(self) -> dict:
        """The run's result so far: {name, status (running, success, failed or stopped), result_code, printed, error,
        run_number, and diagnostics (other error output) if there was any}"""
        ret = procedure_result(self.name, self._run)
        if self._run.result()["status"] == "stopped":
            ret["status"] = "stopped"
        return ret

    def wait_result(self, timeout: Optional[float] = None) -> dict:
        """Wait for the run to end and return its result (see result()). If it doesn't end in timeout seconds, it is
        stopped and Timeout is raised. If it failed or was stopped, ProcedureFailed is raised; both carry the result.
        Ctrl-C (KeyboardInterrupt) stops the run, then is raised again."""
        try:
            ended = self.wait(timeout)
        except BaseException:
            self.stop()
            raise
        if not ended:
            stopped = self.stop()
            r = procedure_result(self.name, self._run, timeout, stopped)
            raise Timeout(r["error"], r, stopped)
        r = self.result()
        if r["status"] != "success":
            what = "was stopped" if r["status"] == "stopped" else "failed"
            raise ProcedureFailed(f"Procedure {self.name} {what}: {r['error']}", r)
        return r

    def __enter__(self) -> "ProcedureRun":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        if exc_type is not None and self._run.result()["status"] == "running":
            self.stop()


class Procedures:
    """Stored procedures and user module procedures: listing, copying, renaming, deleting and running them. sandbox
    (optional, a Sandbox) gives the user modules' procedures, the parameters, and runs."""

    def __init__(self, store: VariableStore, sandbox: Optional[Sandbox] = None):
        self.store = store
        self.sandbox = sandbox

    def _need_sandbox(self) -> Sandbox:
        if self.sandbox is None:
            raise ServiceUnavailable("There is no connection to the PyRI sandbox")
        return self.sandbox

    def sandbox_procedures(self) -> Optional[List[dict]]:
        """The sandbox's procedures ([{name, kind, module, parameters, doc, error}]), or None if it can't be reached"""
        if self.sandbox is None:
            return None
        try:
            return self.sandbox.procedures()
        except (PyriError, ValueError):
            return None

    def diagnostics(self, keep: Callable[[dict], bool] = lambda d: True) -> dict:
        """{"diagnostics": [...]} from the sandbox (why user modules failed to load), or {"diagnostics_unavailable":
        why}"""
        if self.sandbox is None:
            return {"diagnostics_unavailable": "There is no connection to the PyRI sandbox"}
        try:
            return {"diagnostics": [d for d in self.sandbox.user_module_diagnostics() if keep(d)]}
        except (PyriError, ValueError) as e:
            return {"diagnostics_unavailable": f"Could not get the diagnostics from the PyRI sandbox: {e}"}

    def list(self, filter=None, modules: bool = True) -> List[dict]:
        """The stored procedures: [{name, uid, kind (pyri or blockly), doc, tags, updated_on, and, when the sandbox
        is reachable, parameters ([{name, type}]) and error (why it can't run)}], sorted by name. filter: a
        MongoDB-style query on the variables (dict or JSON text). modules: also the user modules' procedures, after
        them (with no filter only): {name (module.function), kind "module", module, doc, parameters}."""
        base = {"device": PROCEDURE_DEVICE, "tags": {"$in": [PYRI_TAG, BLOCKLY_TAG]}}
        infos = self.store.query_variables_info(and_filter(base, filter))
        sandbox_procs = self.sandbox_procedures()
        by_name = {p.get("name"): p for p in sandbox_procs or []}
        ret = []
        for info in sorted(infos, key=lambda i: i.name):
            p = {
                "name": info.name,
                "uid": info.uid,
                "kind": procedure_kind(info.tags),
                "doc": info.doc,
                "tags": list(info.tags),
                "updated_on": info.updated_on,
            }
            sp = by_name.get(info.name)
            if sp is not None and sp.get("kind") != "module":
                p["parameters"] = sp.get("parameters", [])
                if sp.get("error"):
                    p["error"] = sp["error"]
            ret.append(p)
        if modules and (filter is None or filter == {} or filter == ""):
            for sp in sandbox_procs or []:
                if sp.get("kind") == "module":
                    ret.append(
                        {
                            "name": sp["name"],
                            "kind": "module",
                            "module": sp.get("module"),
                            "doc": sp.get("doc", ""),
                            "parameters": sp.get("parameters", []),
                        }
                    )
        return ret

    def known_names(self) -> Optional[set]:
        """The names a program step can run: the stored procedures, and the user module procedures when the sandbox is
        reachable"""
        names = {i.name for i in self.store.query_variables_info({"device": PROCEDURE_DEVICE})}
        for sp in self.sandbox_procedures() or []:
            names.add(sp.get("name"))
        return names

    def _get(self, name: str):
        if isinstance(name, str) and MODULE_PROCEDURE_RE.fullmatch(name):
            raise InvalidArgument(f"{name} is a user module procedure: change its module, {name.split('.')[0]}")
        check_name(name)
        try:
            value, info = self.store.get_variable(PROCEDURE_DEVICE, name)
        except VariableNotFound:
            raise VariableNotFound(f"There is no procedure {name}") from None
        if procedure_kind(info.tags) == "unknown" or not isinstance(value, str):
            raise InvalidArgument(f"{name} is not a procedure (tags {info.tags})")
        return value, info

    def _check_free(self, name: str) -> None:
        check_name(name)
        try:
            self.store.get_variable(PROCEDURE_DEVICE, name)
        except VariableNotFound:
            return
        raise Conflict(f"Procedure {name} already exists")

    def get(self, name: str) -> dict:
        """A stored procedure: {name, uid, kind, doc, tags, updated_on, source} (a Blockly procedure's source is its
        Blockly JSON)"""
        value, info = self._get(name)
        return {
            "name": name,
            "uid": info.uid,
            "kind": procedure_kind(info.tags),
            "doc": info.doc,
            "tags": list(info.tags),
            "updated_on": info.updated_on,
            "source": value,
        }

    def copy(self, name: str, new_name: str) -> dict:
        """Copy a stored procedure, renaming its function. Returns {name, copied_from, kind}"""
        from pyri.util.procedures import rename_procedure_function

        value, info = self._get(name)
        self._check_free(new_name)
        src = rename_procedure_function(value, list(info.tags), name, new_name)
        self.store.add_string_variable(PROCEDURE_DEVICE, new_name, src, list(info.tags), info.doc)
        return {"name": new_name, "copied_from": name, "kind": procedure_kind(info.tags)}

    def rename(self, name: str, new_name: str) -> dict:
        """Rename a stored procedure and its function. It keeps its uid. Program steps and procedures that call it by
        the old name aren't changed. Returns {name, old_name, kind}"""
        from pyri.util.procedures import rename_procedure_function

        if name == new_name:
            raise InvalidArgument("The new name is the same as the old one")
        value, info = self._get(name)
        self._check_free(new_name)
        self.store.rename_variable(PROCEDURE_DEVICE, name, new_name)
        src = rename_procedure_function(value, list(info.tags), name, new_name)
        if src != value:
            self.store.set_string_variable(PROCEDURE_DEVICE, new_name, src)
        return {"name": new_name, "old_name": name, "kind": procedure_kind(info.tags)}

    def delete(self, name: str) -> dict:
        """Delete a stored procedure. Returns {name, deleted: True}"""
        self._get(name)
        self.store.delete_variable(PROCEDURE_DEVICE, name)
        return {"name": name, "deleted": True}

    # --- Runs

    def start(self, name: str, *args, allow_motion: bool = False) -> ProcedureRun:
        """Start a stored procedure or a user module procedure (module.function) in the sandbox, and return the run.
        args: strings, numbers or booleans, passed as strings (a user module procedure converts them to its
        parameters' types). A procedure can move hardware, so allow_motion must be True: without it, MotionNotAllowed
        is raised and nothing starts. Raises ProcedureFailed if the run couldn't start."""
        if not allow_motion:
            raise motion_refused(f"Running the procedure {name}")
        err = check_procedure_name(name)
        if err is not None:
            raise InvalidArgument(err)
        str_args = params_to_strings(args)
        run = self._need_sandbox().start_procedure(name, str_args)
        if run.run_number is None:
            r = procedure_result(name, run)
            raise ProcedureFailed(f"Procedure {name} didn't start: {r['error']}", r)
        return ProcedureRun(name, run)

    def run(self, name: str, *args, timeout: Optional[float] = None, allow_motion: bool = False) -> dict:
        """Run a procedure and wait for it: start() then ProcedureRun.wait_result(). Returns {name, status "success",
        result_code (the procedure's result, "SUCCESS" unless it set one), printed (the lines it printed), error None,
        run_number}. Raises ProcedureFailed (with .result) if it failed or was stopped, Timeout if it didn't end in
        timeout seconds (it is stopped), MotionNotAllowed without allow_motion. Ctrl-C stops it."""
        with self.start(name, *args, allow_motion=allow_motion) as run:
            return run.wait_result(timeout)

    def stop(self) -> None:
        """Stop every procedure the sandbox runs, whoever started it (the main program's step too)"""
        self._need_sandbox().stop_all()
