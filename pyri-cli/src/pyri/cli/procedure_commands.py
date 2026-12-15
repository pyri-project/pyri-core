"""The live procedure commands (list, run, stop, copy, rename, delete) and output"""

import json
import threading

from . import live


def add_arguments(subparsers, procedure_sub):
    """procedure_sub: the procedure group's subparsers (export and import are in transfer.py)"""
    sub = procedure_sub
    p = live.add_command(sub, "list", "List the stored procedures (and with --modules the user modules' ones)", list_)
    p.add_argument("--filter", default=None, metavar="JSON", help="A MongoDB-style query on the variables")
    p.add_argument("--modules", action="store_true", help="Also the user modules' procedures (module.function)")

    p = live.add_command(
        sub,
        "run",
        "Run a procedure in the PyRI sandbox and wait for it: it prints what the procedure printed, and exits 0 if it "
        "succeeded, 1 if it failed (the traceback on stderr), 4 on --timeout and 130 on Ctrl-C (the run is stopped). "
        "To run procedures from files in this process instead, see run-local",
        run,
        motion=True,
    )
    p.add_argument("name", help="A stored procedure, or module.function for a user module procedure")
    p.add_argument("args", nargs="*", help="Its arguments, as strings (put -- before ones that start with -)")
    p.add_argument(
        "--timeout",
        dest="run_timeout",
        type=float,
        default=None,
        metavar="S",
        help="Stop the run if it takes longer than S seconds (exit 4)",
    )
    p.add_argument("--follow", action="store_true", help="Print the procedure's output as it comes")

    live.add_command(sub, "stop", "Stop the procedures the sandbox runs (the main program's step too)", stop)

    p = live.add_command(sub, "copy", "Copy a stored procedure (its function is renamed)", copy)
    p.add_argument("name")
    p.add_argument("new_name")
    p = live.add_command(
        sub, "rename", "Rename a stored procedure and its function (steps and callers aren't changed)", rename
    )
    p.add_argument("name")
    p.add_argument("new_name")
    p = live.add_command(sub, "delete", "Delete stored procedures", delete)
    p.add_argument("names", nargs="+", metavar="name")

    p = live.add_command(
        subparsers,
        "output",
        "Print the sandbox's output (it keeps the last 10000 entries). With --json, a JSON array; with --follow, "
        "one JSON object per line",
        output,
    )
    p.add_argument("--run", type=int, default=None, metavar="N", help="Only the output of run N")
    p.add_argument("--tail", type=int, default=None, metavar="N", help="Only the last N entries")
    p.add_argument("--follow", "-f", action="store_true", help="Keep printing new output, until Ctrl-C")


def list_(client, args, out):
    procs = client.procedures.list(args.filter, modules=args.modules)
    rows = [dict(p, updated=(p.get("updated_on") or "")[:19].replace("T", " ")) for p in procs]
    out.data(procs, lambda: out.table(rows, ["name", "kind", "updated", "doc"]))
    return live.EXIT_OK


def format_entry(e) -> str:
    """An output entry as a line: the text of output, other types with their type"""
    where = f"[run {e['run_number']} {e['procedure']}]" if e["run_number"] else f"[{e['procedure'] or 'sandbox'}]"
    kind = "" if e["type"] == "output" else f"{e['type']}: "
    return f"{where} {kind}{e['text']}"


class _Follower:
    """Prints a run's output as it comes, in a thread of its own"""

    def __init__(self, client, out, run_number):
        self.printed = 0
        self._out = out
        self._lock = threading.Condition()
        self._output = client.output(follow=True, run=run_number)
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        try:
            for e in self._output:
                text = e["text"]
                if e["type"] == "output":
                    self._out.line(text)
                    if self._out.json:
                        print(text, file=self._out.stderr)
                elif e["type"] == "error":
                    self._out.message(text)
                with self._lock:
                    self.printed += e["type"] == "output"
                    self._lock.notify_all()
        except Exception as e:
            self._out.message(f"Warning: the output stopped: {e}")

    def wait_for(self, count, timeout=2.0):
        """Wait until count output lines were printed"""
        with self._lock:
            self._lock.wait_for(lambda: self.printed >= count, timeout)


def run(client, args, out):
    from pyri.client import ProcedureFailed

    r = client.procedures.start(args.name, *args.args, allow_motion=args.allow_motion)
    follower = _Follower(client, out, r.run_number) if args.follow else None
    try:
        result = r.wait_result(args.run_timeout)
    except KeyboardInterrupt:
        stopped = r.stop()
        out.message(f"Interrupted: the procedure {'was stopped' if stopped else 'did not stop when asked to'}")
        return live.EXIT_INTERRUPTED
    except ProcedureFailed as e:
        result = e.result
        if follower is not None:
            follower.wait_for(len(result.get("printed") or []))
        _print_result(out, result, follower is not None)
        return live.EXIT_FAILED
    if follower is not None:
        follower.wait_for(len(result.get("printed") or []))
    _print_result(out, result, follower is not None)
    return live.EXIT_OK


def _print_result(out, result, followed):
    def human():
        if not followed:
            for line in result.get("printed") or []:
                out.line(line)

    out.data(result, human)
    if result["status"] == "success":
        out.message(f"{result['name']} (run {result['run_number']}): {result['result_code']}")
    else:
        for d in result.get("diagnostics") or []:
            out.message(d)
        out.message(result.get("error") or f"{result['name']} {result['status']}")


def stop(client, args, out):
    client.procedures.stop()
    out.data({"stopped": True}, lambda: out.line("Stopped the sandbox's procedures"))
    return live.EXIT_OK


def copy(client, args, out):
    r = client.procedures.copy(args.name, args.new_name)
    out.data(r, lambda: out.line(f"Copied {args.name} to {args.new_name}"))
    return live.EXIT_OK


def rename(client, args, out):
    r = client.procedures.rename(args.name, args.new_name)
    out.data(r, lambda: out.line(f"Renamed {args.name} to {args.new_name}"))
    return live.EXIT_OK


def delete(client, args, out):
    done = []
    try:
        for n in args.names:
            done.append(client.procedures.delete(n))
            out.line(f"Deleted {n}")
    finally:
        if out.json:
            out.data(done)
    return live.EXIT_OK


def output(client, args, out):
    entries = client.output(follow=args.follow, tail=args.tail, run=args.run)
    if out.json and not args.follow:
        out.data(list(entries))
        return live.EXIT_OK
    try:
        for e in entries:
            if out.json:
                out.stdout.write(json.dumps(e) + "\n")
                out.stdout.flush()
            else:
                out.line(format_entry(e))
    except KeyboardInterrupt:
        return live.EXIT_OK if args.follow else live.EXIT_INTERRUPTED
    return live.EXIT_OK
