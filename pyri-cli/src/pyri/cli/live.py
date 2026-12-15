"""What the live commands (the ones that talk to a running PyRI through pyri.client) share: the connection options,
--json, the output, and the exit codes.

A command is a function (client, args, out) -> exit code. run() connects, runs it, and turns pyri.client's errors into
exit codes:

    0    done; a procedure or program run succeeded
    1    the operation failed (a procedure raised, a name doesn't exist, a change was refused)
    2    usage error, or a command that can move hardware without --allow-motion
    3    PyRI not reachable (the device manager or a service the command needs)
    4    timeout (the run was stopped)
    130  interrupted with Ctrl-C (the run was stopped)
"""

import argparse
import io
import json
import os
import sys
from typing import Callable, Iterable, List, Optional, Sequence

from pyri.client.connection import DEFAULT_DEVICE_MANAGER_URL, IDENTIFIER_ENV, URL_ENV

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_USAGE = 2
EXIT_UNREACHABLE = 3
EXIT_TIMEOUT = 4
EXIT_INTERRUPTED = 130


def connection_parent() -> argparse.ArgumentParser:
    """The parent parser of the options every command that connects to PyRI takes"""
    p = argparse.ArgumentParser(add_help=False)
    add_connection_arguments(p)
    return p


def add_connection_arguments(p) -> None:
    """Add the connection options to a parser"""
    # (No argument group: argparse's parent parsers move a mutually exclusive group out of it)
    where = p.add_mutually_exclusive_group()
    where.add_argument(
        "--device-manager-url",
        default=None,
        metavar="URL",
        help=f"Robot Raconteur URL of the device manager (default: ${URL_ENV}, else {DEFAULT_DEVICE_MANAGER_URL})",
    )
    where.add_argument(
        "--device-manager-identifier",
        default=None,
        metavar="ID",
        help=f"Find the device manager by discovery, with this identifier (default: ${IDENTIFIER_ENV})",
    )
    p.add_argument(
        "--connect-timeout",
        dest="timeout",
        type=float,
        default=10,
        metavar="S",
        help="Seconds to wait for a connection (default 10)",
    )


def json_parent() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(add_help=False)
    p.add_argument("--json", action="store_true", help="Print one JSON document on stdout (for scripts)")
    return p


def motion_parent() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(add_help=False)
    p.add_argument(
        "--allow-motion",
        action="store_true",
        help="Allow this command to move hardware (required: it can't be known that it won't)",
    )
    return p


def live_parents(json_output: bool = True) -> List[argparse.ArgumentParser]:
    return [connection_parent()] + ([json_parent()] if json_output else [])


def connection_args(args) -> dict:
    """The connection options as DeviceManagerConnection's arguments"""
    return {
        "device_manager_url": getattr(args, "device_manager_url", None),
        "device_manager_identifier": getattr(args, "device_manager_identifier", None),
        "timeout": getattr(args, "timeout", 10),
    }


# --- Output


def _plain(v):
    """JSON data for --json: images become a note"""
    from pyri.plugins.tools import ToolImage

    if isinstance(v, ToolImage):
        return {"image": True, "mime_type": v.mime_type, "bytes": len(v.data)}
    if isinstance(v, dict):
        return {str(k): _plain(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_plain(x) for x in v]
    return v


def format_value(v) -> str:
    """A value in a table or a key: value line"""
    if v is None:
        return ""
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, (list, tuple)):
        if all(isinstance(x, (str, int, float)) and not isinstance(x, bool) for x in v):
            return ", ".join(str(x) for x in v)
        return json.dumps(_plain(v))
    if isinstance(v, dict):
        return json.dumps(_plain(v))
    return str(v)


class Output:
    """A command's output. Data goes to stdout: a table or key: value lines, or with --json one JSON document.
    Messages go to stderr, so stdout stays parseable."""

    def __init__(self, json_output: bool = False, stdout=None, stderr=None):
        self.json = json_output
        self.stdout = stdout if stdout is not None else sys.stdout
        self.stderr = stderr if stderr is not None else sys.stderr
        self._data_written = False

    def message(self, text: str) -> None:
        print(text, file=self.stderr, flush=True)

    def line(self, text: str = "") -> None:
        """A line of human output (not with --json)"""
        if not self.json:
            print(text, file=self.stdout, flush=True)

    def data(self, value, human: Optional[Callable[[], None]] = None) -> None:
        """The command's result: as JSON with --json, else human() (or key: value lines of a dict)"""
        if self.json:
            json.dump(_plain(value), self.stdout, indent=2)
            self.stdout.write("\n")
            self.stdout.flush()
        elif human is not None:
            human()
        elif isinstance(value, dict):
            self.fields(value)
        elif isinstance(value, list):
            for v in value:
                self.line(format_value(v))
        else:
            self.line(format_value(value))

    def fields(self, d: dict, keys: Optional[Sequence[str]] = None) -> None:
        keys = [k for k in (keys or d.keys()) if k in d]
        width = max((len(k) for k in keys), default=0)
        for k in keys:
            self.line(f"{k + ':':{width + 1}} {format_value(d[k])}")

    def table(self, rows: Iterable[dict], columns: Sequence[str], headers: Optional[Sequence[str]] = None) -> None:
        rows = list(rows)
        headers = list(headers or [c.upper() for c in columns])
        cells = [[format_value(r.get(c)) for c in columns] for r in rows]
        widths = [max([len(h)] + [len(row[i]) for row in cells]) for i, h in enumerate(headers)]
        for row in [headers] + cells:
            self.line("  ".join(c.ljust(w) for c, w in zip(row, widths)).rstrip())


def _protect_stdout():
    """Robot Raconteur and the PyRI libraries print to stdout (from Python and C++), which would mix with the
    command's output. Keep a private copy of stdout for the output, and send everything else that writes to stdout to
    stderr. Returns (the output stream, a function that undoes it), or (sys.stdout, None) if stdout has no file
    descriptor (as under pytest's capture)."""
    try:
        fd = sys.stdout.fileno()
        err_fd = sys.stderr.fileno()
    except (AttributeError, OSError, io.UnsupportedOperation, ValueError):
        return sys.stdout, None
    sys.stdout.flush()
    saved_fd = os.dup(fd)
    out = io.TextIOWrapper(os.fdopen(os.dup(fd), "wb"), encoding="utf-8", newline="\n", line_buffering=True)
    os.dup2(err_fd, fd)
    saved_stdout = sys.stdout
    sys.stdout = sys.stderr

    def restore():
        out.flush()
        sys.stdout = saved_stdout
        os.dup2(saved_fd, fd)
        os.close(saved_fd)

    return out, restore


# Makes the client of a command: replaced by the unit tests
def make_client(args):
    import pyri.client

    return pyri.client.connect(
        args.device_manager_url, args.device_manager_identifier, args.timeout, getattr(args, "max_jog_speed", 25.0)
    )


def run(args, command: Callable) -> int:
    """Connect and run command(client, args, out); return the exit code. A command that can move hardware passes
    allow_motion=args.allow_motion to pyri.client, which refuses (MotionNotAllowed, exit 2) before anything starts."""
    from pyri.client import errors

    json_output = getattr(args, "json", False)
    stdout, restore = _protect_stdout()
    out = Output(json_output, stdout)
    client = None
    try:
        client = make_client(args)
        return command(client, args, out)
    except KeyboardInterrupt:
        out.message("Interrupted")
        return EXIT_INTERRUPTED
    except errors.MotionNotAllowed:
        out.message("Error: this command can move hardware: add --allow-motion to allow it. Nothing was started.")
        return EXIT_USAGE
    except errors.ServiceUnavailable as e:
        out.message(f"Error: {e}")
        return EXIT_UNREACHABLE
    except errors.Timeout as e:
        out.message(f"Error: {e}")
        if getattr(e, "result", None) and json_output:
            out.data(e.result)
        return EXIT_TIMEOUT
    except errors.ProcedureFailed as e:
        out.message(f"Error: {e}")
        return EXIT_FAILED
    except errors.PyriError as e:
        out.message(f"Error: {e}")
        return EXIT_FAILED
    finally:
        if client is not None:
            try:
                client.close()
            except Exception:
                pass
        if restore is not None:
            restore()


def add_command(sub, name: str, help: str, func: Callable, *, json_output: bool = True, motion: bool = False, **kw):
    """Add a live subcommand to a subparsers object. func(client, args, out) runs it."""
    parents = live_parents(json_output) + ([motion_parent()] if motion else [])
    p = sub.add_parser(name, help=help, description=help, parents=parents, **kw)
    p.set_defaults(live_func=func)
    return p
