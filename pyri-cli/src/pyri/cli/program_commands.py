"""The main program commands: state, the controls, and export and import as main.yaml"""

import sys
from pathlib import Path

from . import live


def add_arguments(subparsers):
    g = subparsers.add_parser("program", help="The main program: state, run, step, pause, stop, export and import")
    sub = g.add_subparsers(dest="program_command", required=True)
    live.add_command(sub, "state", "The program master's state and the program's steps", state)
    p = live.add_command(
        sub,
        "run",
        "Run the main program from its step pointer. With --wait, wait until it stops: exit 1 if it stopped with an "
        "error, 4 on --timeout and 130 on Ctrl-C (the program is stopped)",
        run,
        motion=True,
    )
    p.add_argument("--wait", action="store_true", help="Wait until the program stops")
    p.add_argument("--timeout", dest="run_timeout", type=float, default=None, metavar="S",
                   help="With --wait: stop the program if it runs longer than S seconds (exit 4)")  # fmt: skip
    live.add_command(sub, "step", "Run one step of the main program", step, motion=True)
    live.add_command(sub, "pause", "Pause the main program after its current step", pause)
    live.add_command(sub, "stop", "Stop the main program", stop)
    live.add_command(sub, "clear-errors", "Clear the program master's errors", clear_errors)
    p = live.add_command(sub, "goto", "Move the step pointer to a step", goto)
    p.add_argument("step", help="The step's name")

    p = live.add_command(
        sub,
        "export",
        "Write the main program as main.yaml: step names, procedures, arguments and jumps by step name, no UUIDs",
        export,
        json_output=False,
    )
    p.add_argument("file", help="The file to write ('-' for standard output)")
    p.add_argument("--force", action="store_true", help="Replace the file if it exists")
    p = live.add_command(
        sub,
        "import",
        "Replace the main program from a main.yaml file. Steps keep the identity of the stored steps with the same "
        "names, so the step pointer stays put. Refused while the program runs, unless --while-running",
        import_,
    )
    p.add_argument("file", help="The file to read ('-' for standard input)")
    p.add_argument("--dry-run", action="store_true", help="Check the file and show what would change")
    p.add_argument(
        "--while-running", action="store_true", help="Write it even while it runs: it is taken at the next step"
    )


def _print_state(out, s):
    flags = s.get("flags") or []
    d = {
        "running": s["running"],
        "stepping": s["stepping"],
        "current step": s.get("current_step") or "",
        "flags": flags,
        "error": "error" in flags,
    }
    if s.get("procedure_paused"):
        d["procedure paused"] = s.get("procedure_pause_reason") or True
    if s.get("steps") is not None:
        d["steps"] = s["steps"]
    if s.get("message"):
        d["message"] = s["message"]
    out.fields(d)


def state(client, args, out):
    s = client.program.state()
    out.data(s, lambda: _print_state(out, s))
    return live.EXIT_OK


def _control(out, s, what):
    out.data(s, lambda: out.line(f"{what}: {'running' if s['running'] else ', '.join(s.get('flags') or [])}"))
    return live.EXIT_OK


def run(client, args, out):
    from pyri.client import ProcedureFailed

    s = client.program.run(allow_motion=args.allow_motion)
    if not args.wait:
        return _control(out, s, "The main program runs")
    out.message("Waiting for the main program to stop (Ctrl-C stops it)")
    try:
        s = client.program.wait(args.run_timeout)
    except KeyboardInterrupt:
        out.message("Interrupted: the main program was stopped")
        return live.EXIT_INTERRUPTED
    except ProcedureFailed as e:
        failed = e.result
        out.data(failed, lambda: _print_state(out, failed))
        out.message("Error: the main program stopped with an error")
        return live.EXIT_FAILED
    out.data(s, lambda: _print_state(out, s))
    return live.EXIT_OK


def step(client, args, out):
    return _control(out, client.program.step(allow_motion=args.allow_motion), "Stepped")


def pause(client, args, out):
    return _control(out, client.program.pause(), "Paused")


def stop(client, args, out):
    return _control(out, client.program.stop(), "Stopped")


def clear_errors(client, args, out):
    return _control(out, client.program.clear_errors(), "Cleared the errors")


def goto(client, args, out):
    s = client.program.goto(args.step)
    out.data(s, lambda: out.line(f"The step pointer is on {s.get('current_step') or args.step}"))
    return live.EXIT_OK


def export(client, args, out):
    text = client.program.export_text()
    if args.file == "-":
        out.stdout.write(text)
        out.stdout.flush()
        return live.EXIT_OK
    path = Path(args.file)
    if path.exists() and not args.force:
        out.message(f"Error: {path} exists: add --force to replace it")
        return live.EXIT_FAILED
    path.write_text(text, encoding="utf-8")
    out.message(f"Wrote the main program to {path}")
    return live.EXIT_OK


def import_(client, args, out):
    if args.file == "-":
        text, path = sys.stdin.read(), "<stdin>"
    else:
        try:
            text, path = Path(args.file).read_text(encoding="utf-8"), args.file
        except OSError as e:
            out.message(f"Error: {e}")
            return live.EXIT_FAILED
    r = client.program.import_text(text, args.dry_run, args.while_running, path)
    for w in r.get("warnings") or []:
        out.message(f"Warning: {w}")
    if r.get("reload_error"):
        out.message(f"Warning: {r['reload_error']}")

    def human():
        verb = {"created": "Created", "updated": "Updated", "unchanged": "Unchanged"}[r["result"]]
        if r.get("dry_run") and r["result"] != "unchanged":
            verb = "Would be " + verb.lower()
        out.line(f"{verb}: the main program, {r['steps']} step(s)")

    out.data(r, human)
    return live.EXIT_OK
