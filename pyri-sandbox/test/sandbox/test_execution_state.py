"""The execution state (where the running procedure is) and the stop trap of the sandbox"""

import json
import sys
import threading
import time
import types

import pytest
import RobotRaconteur as RR
import RobotRaconteurCompanion as RRC
from RestrictedPython import compile_restricted, compile_restricted_exec

from pyri.plugins import robdef as robdef_plugins
from pyri.sandbox import guards
from pyri.sandbox.execution_state import (
    HAS_MONITORING,
    RUN_STATE_COMPLETED,
    RUN_STATE_ERROR,
    RUN_STATE_IDLE,
    RUN_STATE_RUNNING,
    RUN_STATE_STOPPED,
    ExecutionTracker,
    PyriSandboxStoppedError,
)
from pyri.sandbox.pyri_sandbox import PyriSandbox, PyriSandboxExecutionStateGenerator
from pyri.sandbox.restricting_transformer import PyriRestrictingNodeTransformer
from pyri.sandbox.user_modules import UserModuleRegistry
from pyri.util.procedures import ACTION_STATUS_COMPLETE, ACTION_STATUS_RUNNING

needs_monitoring = pytest.mark.skipif(not HAS_MONITORING, reason="frames are tracked on Python 3.12+ only")

PROC_SRC = """\
def main():
    total = 0
    for i in range(3):
        total = total + helper(i)
    total = total + sum([0, 1, 4, 9])
    try:
        failing()
    except ValueError:
        total = total + 100
    return total

def helper(k):
    j = k * 2
    return j

def failing():
    raise ValueError("x")

def busy():
    n = 0
    while True:
        n = n + 1

def busy_pass():
    while True:
        pass

def busy_guarded():
    n = 0
    try:
        while True:
            try:
                n = n + 1
            except Exception:
                n = 0
    finally:
        cleaned.append(1)

def bare_except():
    n = 0
    while True:
        try:
            n = n + 1
        except:
            n = 0
"""

MODULE_SRC = """\
def spin():
    n = 0
    while True:
        n += 1
"""


def _compile_procedures(tracker, extra=None):
    code = compile_restricted(PROC_SRC, "<procedure main>", "exec", policy=PyriRestrictingNodeTransformer)
    tracker.instrument(code)
    extra = dict(extra or {})
    extra["cleaned"] = []
    g = {"__builtins__": guards.get_pyri_builtins_with_name_guard(list(extra))}
    g.update(extra)
    exec(code, g)
    return g


def _module(tracker):
    code = compile(MODULE_SRC, "<user_module m>", "exec")
    tracker.instrument(code)
    mod = types.ModuleType("pyri_user_modules.m")
    exec(code, mod.__dict__)
    return mod


class _Run:
    """Runs fn in a thread under the tracker, like ExecuteProcedureGenerator.Next"""

    def __init__(self, tracker, fn, *args):
        self.result = None
        self.exc = None
        self.tracker = tracker

        def body():
            tracker.begin_run("main", 1)
            state = RUN_STATE_ERROR
            try:
                self.result = fn(*args)
                state = RUN_STATE_COMPLETED
            except PyriSandboxStoppedError as e:
                self.exc = e
                state = RUN_STATE_STOPPED
            except BaseException as e:  # noqa: B036
                self.exc = e
            finally:
                tracker.end_run(state)

        self.thread = threading.Thread(target=body, daemon=True)
        self.thread.start()

    def join(self, timeout=5):
        self.thread.join(timeout)
        assert not self.thread.is_alive(), "the run did not finish"
        return self


@pytest.fixture
def tracker():
    t = ExecutionTracker()
    yield t
    t.stop()
    t.close()


def _wait_for(pred, timeout=5):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return True
        time.sleep(0.01)
    return False


# --- stop rules ---


@pytest.mark.parametrize("name", ["busy", "busy_pass", "busy_guarded", "bare_except"])
def test_stop_procedure(tracker, name):
    g = _compile_procedures(tracker)
    r = _Run(tracker, g[name])
    time.sleep(0.1)
    tracker.stop()
    r.join()
    assert isinstance(r.exc, PyriSandboxStoppedError), r.exc
    if name == "busy_guarded":
        assert g["cleaned"] == [1], "the finally block must run"


@pytest.mark.parametrize("name", ["busy", "busy_pass", "busy_guarded", "bare_except"])
def test_stop_settrace_fallback(monkeypatch, name):
    """Python 3.11 has no sys.monitoring: the stop trap uses sys.settrace, with the same stop rules"""
    from pyri.sandbox import execution_state

    monkeypatch.setattr(execution_state, "HAS_MONITORING", False)
    t = ExecutionTracker()
    try:
        for _ in range(10):
            g = _compile_procedures(t)
            r = _Run(t, g[name])
            time.sleep(0.02)
            t.stop()
            r.join()
            assert isinstance(r.exc, PyriSandboxStoppedError), r.exc
            if name == "busy_guarded":
                assert g["cleaned"] == [1], "the finally block must run"
            assert t.snapshot()["frames"] == []
    finally:
        t.close()


@pytest.mark.parametrize("monitoring", [True, False])
def test_stop_during_library_wait(monkeypatch, monitoring):
    """Stop during a wait in library code (threading) that stop wakes, as time_wait and action waits do. The stop is
    raised in procedure code, never inside the library, where it would break the library's state ("release unlocked
    lock" from threading.Condition)."""
    from pyri.sandbox import execution_state
    from pyri.sandbox_context import PyriSandboxActionRunner

    if monitoring and not HAS_MONITORING:
        pytest.skip("needs sys.monitoring")
    monkeypatch.setattr(execution_state, "HAS_MONITORING", monitoring)
    t = ExecutionTracker()
    try:
        for _ in range(10):
            runner = PyriSandboxActionRunner()
            code = compile_restricted(
                "def waiter():\n    x = 1\n    wait(30)\n    x = 2\n",
                "<procedure waiter>",
                "exec",
                policy=PyriRestrictingNodeTransformer,
            )
            t.instrument(code)
            g = {"__builtins__": guards.get_pyri_builtins_with_name_guard(["wait"]), "wait": runner.sleep}
            exec(code, g)
            r = _Run(t, g["waiter"])
            time.sleep(0.05)
            # As PyriSandboxExecutionGenerator._do_abort
            runner.abort()
            t.stop()
            r.join()
            assert isinstance(r.exc, (RR.OperationAbortedException, PyriSandboxStoppedError)), repr(r.exc)
    finally:
        t.close()


def test_stop_user_module(tracker):
    mod = _module(tracker)
    r = _Run(tracker, mod.spin)
    time.sleep(0.1)
    tracker.stop()
    r.join()
    assert isinstance(r.exc, PyriSandboxStoppedError), r.exc


def test_stop_runs_finally_every_time(tracker):
    """CPython leaves the NOP of an inner `try:` line outside the outer try's exception table: a stop raised there
    would skip the finally block"""
    for _ in range(30):
        g = _compile_procedures(tracker)
        r = _Run(tracker, g["busy_guarded"])
        time.sleep(0.02)
        tracker.stop()
        r.join()
        assert isinstance(r.exc, PyriSandboxStoppedError) and g["cleaned"] == [1]


def test_completed_run_is_not_stopped(tracker):
    g = _compile_procedures(tracker)
    r = _Run(tracker, g["main"]).join()
    assert r.exc is None and r.result == 1 * 0 + 2 + 4 + 14 + 100


# --- frames (3.12+) ---


@needs_monitoring
def test_frames_while_running(tracker):
    gate = threading.Event()
    seen = []

    def wait_here():
        # A sandbox function: not traced, the procedure frames show where it was called
        seen.append(tracker.snapshot())
        gate.wait(5)
        return 1

    g = _compile_procedures(tracker, {"wait_here": wait_here})
    src = "def outer():\n    a = 1\n    b = inner(a)\n    return b\n\ndef inner(x):\n    y = wait_here()\n    return x + y\n"
    code = compile_restricted(src, "<procedure outer>", "exec", policy=PyriRestrictingNodeTransformer)
    tracker.instrument(code)
    exec(code, g)
    r = _Run(tracker, g["outer"])
    assert _wait_for(lambda: seen)
    snap = seen[0]
    assert snap["run_state"] == RUN_STATE_RUNNING
    assert [(f["source_type"], f["source_name"], f["function_name"], f["line_number"]) for f in snap["frames"]] == [
        ("procedure", "outer", "outer", 3),
        ("procedure", "outer", "inner", 7),
    ]
    gate.set()
    r.join()
    assert r.result == 2
    end = tracker.snapshot()
    assert end["run_state"] == RUN_STATE_COMPLETED and end["frames"] == []


@needs_monitoring
def test_frames_kept_on_error(tracker):
    g = _compile_procedures(tracker)
    src = "def bad():\n    a = 1\n    failing()\n    return a\n"
    code = compile_restricted(src, "<procedure bad>", "exec", policy=PyriRestrictingNodeTransformer)
    tracker.instrument(code)
    exec(code, g)
    r = _Run(tracker, g["bad"]).join()
    assert isinstance(r.exc, ValueError)
    snap = tracker.snapshot()
    assert snap["run_state"] == RUN_STATE_ERROR
    assert [(f["source_name"], f["function_name"], f["line_number"]) for f in snap["frames"]] == [
        ("bad", "bad", 3),
        ("main", "failing", PROC_SRC.splitlines().index('    raise ValueError("x")') + 1),
    ]


@needs_monitoring
def test_caught_exception_does_not_leave_error_frames(tracker):
    """main() catches failing()'s error: after it completes there are no frames"""
    g = _compile_procedures(tracker)
    _Run(tracker, g["main"]).join()
    assert tracker.snapshot()["frames"] == []


@needs_monitoring
def test_frames_kept_on_stop(tracker):
    mod = _module(tracker)
    r = _Run(tracker, mod.spin)
    time.sleep(0.1)
    tracker.stop()
    r.join()
    snap = tracker.snapshot()
    assert snap["run_state"] == RUN_STATE_STOPPED
    assert [(f["source_type"], f["source_name"], f["function_name"]) for f in snap["frames"]] == [
        ("user_module", "m", "spin")
    ]


@needs_monitoring
def test_blockly_block_ids(tracker):
    seen = []
    g = _compile_procedures(tracker, {"look": lambda: seen.append(tracker.snapshot())})
    g["_begin_blockly_statement_"] = tracker.begin_blockly_statement
    g["_end_blockly_statement_"] = tracker.end_blockly_statement
    src = "\n".join(
        [
            "def blk():",
            "  _begin_blockly_statement_('loop')",
            "  for i in range(2):",
            "    _begin_blockly_statement_('inner')",
            "    look()",
            "    _end_blockly_statement_('inner')",
            "  _end_blockly_statement_('loop')",
            "  _begin_blockly_statement_('after')",
            "  look()",
            "  _end_blockly_statement_('after')",
            "  _end_blockly_statement_('never_begun')",
        ]
    )
    res = compile_restricted_exec(src, "<procedure blk>", policy=PyriRestrictingNodeTransformer)
    assert not res.errors, res.errors
    tracker.instrument(res.code)
    exec(res.code, g)
    r = _Run(tracker, g["blk"]).join()
    assert r.exc is None
    assert [s["frames"][-1]["block_ids"] for s in seen] == [["loop", "inner"], ["loop", "inner"], ["after"]]


@needs_monitoring
def test_other_thread_is_ignored(tracker):
    """Local events are per code object: the same procedure code running on another thread must not be tracked"""
    gate = threading.Event()
    g = _compile_procedures(tracker, {"wait_here": lambda: gate.wait(5)})
    src = "def waits():\n    wait_here()\n"
    code = compile_restricted(src, "<procedure waits>", "exec", policy=PyriRestrictingNodeTransformer)
    tracker.instrument(code)
    exec(code, g)
    r = _Run(tracker, g["waits"])
    assert _wait_for(lambda: len(tracker.snapshot()["frames"]) == 1)
    out = []
    t = threading.Thread(target=lambda: out.append(g["helper"](5)))
    t.start()
    t.join(2)
    assert out == [10]
    assert [f["function_name"] for f in tracker.snapshot()["frames"]] == ["waits"]
    gate.set()
    r.join()


@needs_monitoring
def test_fresh_code_traced_every_run(tracker):
    for _ in range(3):
        seen = []
        g = _compile_procedures(tracker, {"look": lambda: seen.append(tracker.snapshot())})
        src = "def once():\n    look()\n"
        code = compile_restricted(src, "<procedure once>", "exec", policy=PyriRestrictingNodeTransformer)
        tracker.instrument(code)
        exec(code, g)
        _Run(tracker, g["once"]).join()
        assert [f["function_name"] for f in seen[0]["frames"]] == ["once"]


@needs_monitoring
def test_settrace_left_alone(tracker):
    """The trap uses sys.monitoring: a normal debugger's settrace hook keeps working during a run"""
    seen = []

    def dummy_trace(frame, event, arg):
        return None

    def check():
        seen.append(sys.gettrace())

    g = _compile_procedures(tracker, {"check": check})
    src = "def traced():\n    check()\n"
    code = compile_restricted(src, "<procedure traced>", "exec", policy=PyriRestrictingNodeTransformer)
    tracker.instrument(code)
    exec(code, g)

    def run():
        sys.settrace(dummy_trace)
        try:
            return g["traced"]()
        finally:
            sys.settrace(None)

    _Run(tracker, run).join()
    assert seen == [dummy_trace]


def test_publish_delay_and_listeners(tracker):
    from pyri.sandbox.execution_state import MIN_PUBLISH_INTERVAL

    seq = tracker.seqno
    now = time.monotonic()
    # Idle and unchanged: wait for the heartbeat deadline, then send
    assert tracker.publish_delay(seq, now, now + 10, now) == pytest.approx(10)
    assert tracker.publish_delay(seq, now - 20, now - 1, now) == 0
    calls = []
    tracker.add_listener(lambda: calls.append(tracker.seqno))
    tracker.begin_run("x", 1)
    assert calls == [seq + 1]
    # Changed: at most every MIN_PUBLISH_INTERVAL
    assert tracker.publish_delay(seq, now, now + 10, now) == pytest.approx(MIN_PUBLISH_INTERVAL)
    assert tracker.publish_delay(seq, now - 1, now + 10, now) == 0
    # Running and unchanged: check again every MIN_PUBLISH_INTERVAL (lines don't call the listeners)
    assert tracker.publish_delay(tracker.seqno, now, now + 10, now) == pytest.approx(MIN_PUBLISH_INTERVAL)
    tracker.end_run(RUN_STATE_COMPLETED)
    assert len(calls) == 2


# --- restricting transformer and builtins ---


def _errors(body):
    src = "def p():\n" + "".join("    " + line + "\n" for line in body.splitlines())
    return compile_restricted_exec(src, policy=PyriRestrictingNodeTransformer).errors


@pytest.mark.parametrize(
    "clause",
    [
        "except BaseException:",
        "except GeneratorExit:",
        "except KeyboardInterrupt:",
        "except SystemExit:",
        "except (ValueError, SystemExit) as e:",
    ],
)
def test_except_forbidden_types(clause):
    errors = _errors(f"try:\n    a = 1\n{clause}\n    a = 2")
    assert any("is not allowed in procedures" in e for e in errors), errors


def test_bare_except_catches_exception_only():
    assert _errors("try:\n    a = 1\nexcept:\n    a = 2") == ()
    g = {"__builtins__": guards.get_pyri_builtins_with_name_guard([])}

    def raise_stop():
        raise PyriSandboxStoppedError()

    g["raise_stop"] = raise_stop
    src = "def p(f):\n    try:\n        f()\n    except:\n        return 'caught'\n    return 'not raised'\n"
    exec(compile_restricted(src, "<procedure p>", "exec", policy=PyriRestrictingNodeTransformer), g)
    assert g["p"](lambda: int("x")) == "caught"
    with pytest.raises(PyriSandboxStoppedError):
        g["p"](raise_stop)


def test_builtins_have_no_base_exceptions():
    b = guards.get_pyri_builtins_with_name_guard([])
    for name in ("BaseException", "GeneratorExit", "KeyboardInterrupt", "SystemExit"):
        assert name not in b
    assert "Exception" in b and "ValueError" in b


# --- through the sandbox service object ---


class _Info:
    def __init__(self, device, name, tags):
        self.device = device
        self.name = name
        self.uid = f"{device}/{name}"
        self.updated_on = [{"seconds": 0, "nanoseconds": 0}]
        self.tags = tags


class _Value:
    def __init__(self, data):
        self.data = data


class _FakeVariableStorage:
    """The variable storage calls a run makes: procedures and user modules by device and tag"""

    def __init__(self):
        self.vars = {}

    def add(self, device, name, tags, data):
        self.vars[(device, name)] = (list(tags), data)

    def _match(self, filt):
        devices = filt["device"]["$in"] if isinstance(filt.get("device"), dict) else [filt.get("device")]
        tags = filt.get("tags", {}).get("$in")
        for (d, n), (t, _) in sorted(self.vars.items()):
            if d in devices and (tags is None or any(x in t for x in tags)):
                yield d, n, t

    def query_variables(self, filt):
        return [_Info(d, n, t) for d, n, t in self._match(json.loads(filt))]

    def query_variables_info(self, filt):
        return self.query_variables(filt)

    def getf_variable_tags(self, device, name):
        return self.vars[(device, name)][0]

    def getf_variable_value(self, device, name):
        return _Value(self.vars[(device, name)][1])


class _FakeDeviceManager:
    def __init__(self, var_storage):
        self.var_storage = var_storage

    def get_device_client(self, name, timeout=None):
        assert name == "variable_storage"
        return self.var_storage


def _next(gen, timeout=15):
    """The generator's next value, through AsyncNext as Robot Raconteur calls it"""
    done = threading.Event()
    out = {}

    def handler(ret, err):
        out["ret"], out["err"] = ret, err
        done.set()

    gen.AsyncNext(handler)
    assert done.wait(timeout), "AsyncNext did not complete"
    if out["err"] is not None:
        raise out["err"]
    return out["ret"]


@pytest.fixture
def sandbox():
    node = RR.RobotRaconteurNode()
    node.Init(1)
    RRC.RegisterStdRobDefServiceTypes(node)
    robdef_plugins.register_all_plugin_robdefs(node)
    storage = _FakeVariableStorage()
    sb = PyriSandbox(_FakeDeviceManager(storage), node=node)
    sb.storage = storage
    yield sb
    sb.stop_all()
    sb._close()
    node.Shutdown()


GATE_MODULE = "gate_for_test_execution_state"


@pytest.fixture
def gate():
    mod = types.ModuleType(GATE_MODULE)
    mod.event = threading.Event()
    sys.modules[GATE_MODULE] = mod
    yield mod.event
    mod.event.set()
    del sys.modules[GATE_MODULE]


def _start(sandbox, name):
    gen = sandbox.execute_procedure(name, [])
    out = {}
    # The first status comes at once, before the procedure starts, with the run's number
    first = gen.Next()
    assert first.action_status == ACTION_STATUS_RUNNING and first.procedure_run_number > 0
    out["run_number"] = first.procedure_run_number

    def body():
        try:
            out["result"] = gen.Next()
            assert out["result"].action_status == ACTION_STATUS_COMPLETE
            assert out["result"].procedure_run_number == out["run_number"]
        except BaseException as e:  # noqa: B036
            out["exc"] = e

    t = threading.Thread(target=body, daemon=True)
    t.start()
    return t, out


@needs_monitoring
def test_service_python_procedure_and_user_module(sandbox, gate):
    sandbox.storage.add(
        "user_module",
        "cell",
        ["user_module:python"],
        f"import {GATE_MODULE}\nfrom pyri.user_module import procedure\n\n@procedure\ndef wait():\n"
        f"    ok = {GATE_MODULE}.event.wait(10)\n    return None\n",
    )
    sandbox.storage.add(
        "procedure", "main", ["procedure:pyri"], "def main():\n    a = 1\n    cell.wait()\n    print('done')\n"
    )
    state_gen = sandbox.getf_execution_state()
    first = _next(state_gen)
    assert first.run_state == RUN_STATE_IDLE
    t, out = _start(sandbox, "main")
    deadline = time.monotonic() + 10
    frames = []
    while time.monotonic() < deadline:
        s = _next(state_gen)
        frames = [(f.source_type, f.source_name, f.function_name, f.line_number) for f in s.frames]
        if len(frames) == 2:
            break
    assert s.run_state == RUN_STATE_RUNNING and s.procedure_name == "main"
    assert frames == [("procedure", "main", "main", 3), ("user_module", "cell", "wait", 6)]
    assert s.debug_supported is HAS_MONITORING
    gate.set()
    t.join(10)
    assert "result" in out, out
    s = _next(state_gen)
    while s.run_state == RUN_STATE_RUNNING:
        s = _next(state_gen)
    assert s.run_state == RUN_STATE_COMPLETED and len(s.frames) == 0
    state_gen.Close()


@needs_monitoring
def test_service_blockly_and_stop(sandbox):
    blockly = {
        "blocks": {
            "languageVersion": 0,
            "blocks": [
                {
                    "type": "procedures_defnoreturn",
                    "id": "proc",
                    "fields": {"NAME": "blk"},
                    "inputs": {
                        "STACK": {
                            "block": {
                                "type": "controls_whileUntil",
                                "id": "loop",
                                "fields": {"MODE": "WHILE"},
                                "inputs": {
                                    "BOOL": {"block": {"type": "logic_boolean", "id": "t", "fields": {"BOOL": "TRUE"}}},
                                    "DO": {
                                        "block": {
                                            "type": "variables_set",
                                            "id": "set",
                                            "fields": {"VAR": {"id": "v"}},
                                            "inputs": {
                                                "VALUE": {
                                                    "block": {"type": "math_number", "id": "n", "fields": {"NUM": 1}}
                                                }
                                            },
                                        }
                                    },
                                },
                            }
                        }
                    },
                }
            ],
        },
        "variables": [{"name": "count", "id": "v"}],
    }
    sandbox.storage.add("procedure", "blk", ["procedure:blockly"], json.dumps(blockly))
    t, out = _start(sandbox, "blk")
    seen = set()
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline and not {"loop", "set"} <= seen:
        s = sandbox._execution_state()
        for f in s.frames:
            if f.block_ids:
                seen.add(f.block_ids[-1])
        time.sleep(0.01)
    assert {"loop", "set"} <= seen, seen
    sandbox.stop_all()
    t.join(10)
    assert isinstance(out.get("exc"), RR.OperationAbortedException), out
    s = sandbox._execution_state()
    assert s.run_state == RUN_STATE_STOPPED
    assert [f.function_name for f in s.frames] == ["blk"]


def test_service_error_state(sandbox):
    sandbox.storage.add("procedure", "oops", ["procedure:pyri"], "def oops():\n    a = 1\n    b = a / 0\n")
    t, out = _start(sandbox, "oops")
    t.join(10)
    assert "exc" in out
    s = sandbox._execution_state()
    assert s.run_state == RUN_STATE_ERROR
    assert s.error_message.startswith("ZeroDivisionError")
    if HAS_MONITORING:
        assert [(f.function_name, f.line_number) for f in s.frames] == [("oops", 3)]


def test_execution_state_generator_close(sandbox):
    gen = sandbox.getf_execution_state()
    _next(gen)
    done = threading.Event()
    result = {}

    def handler(ret, err):
        result["ret"], result["err"] = ret, err
        done.set()

    # AsyncNext returns at once: the request waits with no thread
    t0 = time.monotonic()
    gen.AsyncNext(handler)
    assert time.monotonic() - t0 < 0.1 and not done.is_set()
    # Only one Next at a time
    with pytest.raises(RR.InvalidOperationException):
        _next(gen)
    time.sleep(0.2)
    gen.Close()
    assert done.wait(5)
    assert isinstance(result["err"], RR.StopIterationException)
    with pytest.raises(RR.StopIterationException):
        _next(gen)


def test_execution_state_generator_heartbeat(sandbox, monkeypatch):
    monkeypatch.setattr(PyriSandboxExecutionStateGenerator, "HEARTBEAT", 0.3)
    gen = sandbox.getf_execution_state()
    first = _next(gen)
    t0 = time.monotonic()
    again = _next(gen)
    assert 0.2 < time.monotonic() - t0 < 3
    assert again.seqno == first.seqno
    gen.Close()


def test_lists_wait_for_another_lister(sandbox):
    """While another call loads the user modules (no procedure running), the lists wait for it instead of returning
    the old lists without a new module"""
    from pyri.sandbox import user_modules

    json.loads(sandbox.getf_procedures())
    sandbox.storage.add(
        "user_module",
        "late_mod",
        ["user_module:python"],
        "from pyri.user_module import procedure\n\n@procedure\ndef hi():\n    pass\n",
    )
    user_modules._load_lock.acquire()
    threading.Timer(0.5, user_modules._load_lock.release).start()
    t0 = time.monotonic()
    names = [p["name"] for p in json.loads(sandbox.getf_procedures())]
    assert "late_mod.hi" in names
    assert 0.3 < time.monotonic() - t0 < 4


def test_service_stop_during_time_wait(sandbox):
    """Stop wakes time_wait at once, and the run ends stopped, not with the error time_wait raises"""
    sandbox.storage.add("procedure", "tw", ["procedure:pyri"], "def tw():\n    time_wait(30)\n    print('after')\n")
    t, out = _start(sandbox, "tw")
    assert _wait_for(lambda: sandbox._execution_state().run_state == RUN_STATE_RUNNING)
    time.sleep(0.3)
    t0 = time.monotonic()
    sandbox.stop_all()
    t.join(5)
    assert not t.is_alive()
    assert time.monotonic() - t0 < 2
    assert isinstance(out.get("exc"), RR.OperationAbortedException), out
    s = sandbox._execution_state()
    assert s.run_state == RUN_STATE_STOPPED, s.error_message


ACTIONS_MODULE = "actions_for_test_execution_state"


class _FailingGen:
    """A device action whose first step fails, as when the robot faults"""

    def AsyncNext(self, param, handler):
        threading.Thread(target=handler, args=(None, RR.OperationFailedException("robot fault")), daemon=True).start()

    def AsyncAbort(self, handler):
        pass


class _EndlessGen:
    """A device action that runs until it is aborted"""

    def __init__(self):
        self.aborted = threading.Event()

    def AsyncNext(self, param, handler):
        def run():
            if self.aborted.wait(10):
                handler(None, RR.OperationAbortedException("aborted"))
            else:
                handler(None, None)

        threading.Thread(target=run, daemon=True).start()

    def AsyncAbort(self, handler):
        self.aborted.set()


@pytest.fixture
def actions():
    from pyri.sandbox_context import PyriSandboxContext

    mod = types.ModuleType(ACTIONS_MODULE)
    mod.endless = []

    def start_failing(nickname):
        PyriSandboxContext.action_runner.run_action(nickname, _FailingGen(), False)

    def start_endless(nickname):
        g = _EndlessGen()
        mod.endless.append(g)
        PyriSandboxContext.action_runner.run_action(nickname, g, False)

    def blocking_call():
        from pyri.sandbox_context import cancel_scope

        cancelled = threading.Event()
        mod.blocking_cancelled = cancelled
        with cancel_scope(cancelled.set):
            if cancelled.wait(10):
                raise RR.OperationAbortedException("request cancelled")

    class Capture:
        def __init__(self):
            self.cancelled = threading.Event()

        def run(self):
            if self.cancelled.wait(10):
                raise RR.OperationAbortedException("capture cancelled")
            return "image"

        def cancel(self):
            self.cancelled.set()

    def capture():
        c = Capture()
        mod.capture = c
        return PyriSandboxContext.action_runner.run_call("camera", c)

    mod.start_failing = start_failing
    mod.start_endless = start_endless
    mod.blocking_call = blocking_call
    mod.capture_call = capture
    sys.modules[ACTIONS_MODULE] = mod
    yield mod
    del sys.modules[ACTIONS_MODULE]


def test_service_unwaited_action_error_fails_run(sandbox, actions):
    """A background action failed and the procedure never waited for it: the run ends with an error"""
    sandbox.storage.add(
        "user_module",
        "acts",
        ["user_module:python"],
        f"import {ACTIONS_MODULE}\nfrom pyri.user_module import procedure\n\n@procedure\ndef start():\n"
        f"    {ACTIONS_MODULE}.start_failing('robot')\n",
    )
    sandbox.storage.add(
        "procedure", "bg", ["procedure:pyri"], "def bg():\n    acts.start()\n    time_wait(0.3)\n    print('done')\n"
    )
    t, out = _start(sandbox, "bg")
    t.join(10)
    assert isinstance(out.get("exc"), RR.OperationFailedException), out
    s = sandbox._execution_state()
    assert s.run_state == RUN_STATE_ERROR
    assert 'device "robot" failed' in s.error_message and "robot fault" in s.error_message


def test_service_waited_action_error(sandbox, actions):
    """time_wait_for_completion raises the background action's error"""
    sandbox.storage.add(
        "user_module",
        "acts",
        ["user_module:python"],
        f"import {ACTIONS_MODULE}\nfrom pyri.user_module import procedure\n\n@procedure\ndef start():\n"
        f"    {ACTIONS_MODULE}.start_failing('robot')\n",
    )
    sandbox.storage.add(
        "procedure",
        "bgw",
        ["procedure:pyri"],
        "def bgw():\n    acts.start()\n    time_wait(0.3)\n    time_wait_for_completion('robot', 5)\n    print('done')\n",
    )
    t, out = _start(sandbox, "bgw")
    t.join(10)
    assert isinstance(out.get("exc"), RR.OperationFailedException), out
    s = sandbox._execution_state()
    assert s.run_state == RUN_STATE_ERROR
    assert s.error_message.startswith("OperationFailedException") and "robot fault" in s.error_message
    if HAS_MONITORING:
        assert [(f.function_name, f.line_number) for f in s.frames][0] == ("bgw", 4)


ACTS_MODULE_SRC = (
    f"import {ACTIONS_MODULE}\nfrom pyri.user_module import procedure\n\n@procedure\ndef start():\n"
    f"    {ACTIONS_MODULE}.start_endless('robot')\n"
)


def test_service_actions_stopped_when_procedure_ends(sandbox, actions):
    """A background action still running when the procedure ends is stopped, with a message, and the run completes"""
    sandbox.storage.add("user_module", "acts", ["user_module:python"], ACTS_MODULE_SRC)
    sandbox.storage.add("procedure", "bgend", ["procedure:pyri"], "def bgend():\n    acts.start()\n")
    t, out = _start(sandbox, "bgend")
    t.join(10)
    assert "result" in out, out
    assert actions.endless[0].aborted.is_set()
    assert any('Stopped the action on device "robot"' in p for p in out["result"].printed), out["result"].printed
    assert sandbox._execution_state().run_state == RUN_STATE_COMPLETED


def test_service_actions_stopped_on_procedure_error(sandbox, actions):
    """The procedure fails while a background action runs: the action is stopped"""
    sandbox.storage.add("user_module", "acts", ["user_module:python"], ACTS_MODULE_SRC)
    sandbox.storage.add("procedure", "bgerr", ["procedure:pyri"], "def bgerr():\n    acts.start()\n    x = 1 / 0\n")
    t, out = _start(sandbox, "bgerr")
    t.join(10)
    assert "exc" in out
    assert actions.endless[0].aborted.is_set()
    s = sandbox._execution_state()
    assert s.run_state == RUN_STATE_ERROR and s.error_message.startswith("ZeroDivisionError")


def test_service_action_failure_stops_others(sandbox, actions):
    """A failed background action stops the others; the run fails with the failure"""
    sandbox.storage.add(
        "user_module",
        "acts2",
        ["user_module:python"],
        f"import {ACTIONS_MODULE}\nfrom pyri.user_module import procedure\n\n@procedure\ndef start():\n"
        f"    {ACTIONS_MODULE}.start_endless('conveyor')\n    {ACTIONS_MODULE}.start_failing('robot')\n",
    )
    sandbox.storage.add(
        "procedure", "bgfail", ["procedure:pyri"], "def bgfail():\n    acts2.start()\n    time_wait(0.5)\n"
    )
    t, out = _start(sandbox, "bgfail")
    t.join(10)
    assert isinstance(out.get("exc"), RR.OperationFailedException), out
    assert actions.endless[0].aborted.is_set()
    s = sandbox._execution_state()
    assert s.run_state == RUN_STATE_ERROR
    assert 'device "robot" failed' in s.error_message and "robot fault" in s.error_message


def test_service_stop_cancels_blocking_call(sandbox, actions):
    """Stop calls the cancel callback of a sandbox function's blocking call; the run ends stopped at once"""
    sandbox.storage.add(
        "user_module",
        "blk",
        ["user_module:python"],
        f"import {ACTIONS_MODULE}\nfrom pyri.user_module import procedure\n\n@procedure\ndef call():\n"
        f"    {ACTIONS_MODULE}.blocking_call()\n",
    )
    sandbox.storage.add("procedure", "bcall", ["procedure:pyri"], "def bcall():\n    blk.call()\n    print('after')\n")
    t, out = _start(sandbox, "bcall")
    assert _wait_for(lambda: hasattr(actions, "blocking_cancelled"))
    time.sleep(0.2)
    t0 = time.monotonic()
    sandbox.stop_all()
    t.join(5)
    assert not t.is_alive()
    assert time.monotonic() - t0 < 1
    assert actions.blocking_cancelled.is_set()
    assert isinstance(out.get("exc"), RR.OperationAbortedException), out
    s = sandbox._execution_state()
    assert s.run_state == RUN_STATE_STOPPED, s.error_message


def test_service_stop_cancels_run_call(sandbox, actions):
    """Stop during a sandbox function's run_call: the call's cancel() runs, and the run ends stopped at once"""
    sandbox.storage.add(
        "user_module",
        "cam",
        ["user_module:python"],
        f"import {ACTIONS_MODULE}\nfrom pyri.user_module import procedure\n\n@procedure\ndef grab():\n"
        f"    print({ACTIONS_MODULE}.capture_call())\n",
    )
    sandbox.storage.add("procedure", "rcall", ["procedure:pyri"], "def rcall():\n    cam.grab()\n")
    t, out = _start(sandbox, "rcall")
    assert _wait_for(lambda: hasattr(actions, "capture"))
    time.sleep(0.2)
    t0 = time.monotonic()
    sandbox.stop_all()
    t.join(5)
    assert not t.is_alive()
    assert time.monotonic() - t0 < 1
    assert actions.capture.cancelled.is_set()
    assert isinstance(out.get("exc"), RR.OperationAbortedException), out
    s = sandbox._execution_state()
    assert s.run_state == RUN_STATE_STOPPED, s.error_message
