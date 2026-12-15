"""pyri-run: run PyRI procedures, Blockly procedures and user module procedures from folders, as plain Python.

The folders have the layout of ``pyri-cli procedure export``::

    procedures/<name>.py            a PyRI procedure
    procedures/<name>.blockly.json  a Blockly procedure
    user_modules/<name>.py          a user module

Procedures see the same names as in the sandbox (sandbox functions, user modules, other procedures) and the same
context (proc_result_set, context_vars, device actions), and use the devices and global variables of a running PyRI
through its device manager. By default they run unrestricted, so pdb, debugpy or VS Code can debug them; restricted=True
(--restricted) runs them with the sandbox's RestrictedPython rules. User modules are unrestricted in both, as in the
sandbox.

Command line::

    pyri-run [-p ROOT]... [options] TARGET [ARG...]
    python -m pyri.sandbox.local_run ...      (the same, for debuggers)

In a script or a test::

    from pyri.sandbox.local_run import PyriLocalRun

    with PyriLocalRun(path=["my_cell"]) as r:
        r.call("pick", "1")
        r.call("cell.go_home", 50)
        assert r.last_result == "SUCCESS"

At the end of a user module, to run one of its procedures with ``python user_modules/cell.py [ARG...]``::

    if __name__ == "__main__":
        from pyri.sandbox.local_run import run_main

        run_main(go_home)
"""

import argparse
import inspect
import os
import sys
import traceback
from pathlib import Path
from typing import Callable, List, Optional, Sequence

from pyri.client.connection import DEFAULT_DEVICE_MANAGER_URL, IDENTIFIER_ENV, URL_ENV, resolve_device_manager
from pyri.sandbox_context import (
    PyriSandboxActionRunner,
    PyriSandboxContext,
    PyriSandboxContextScope,
    call_procedure,
)

from .execution_state import RUN_STATE_PAUSED, RUN_STATE_RUNNING
from .procedure_namespace import ProcedureNamespace
from .sources import (
    BLOCKLY_SUFFIX,
    PROCEDURES_DIR,
    USER_MODULES_DIR,
    ChainedSource,
    FolderSource,
    VariableStorageSource,
)
from .user_modules import UserModuleRegistry, get_wheel_user_modules

PATH_ENV = "PYRI_PATH"

# Exit codes of pyri-run (the same as pyri-cli's live commands)
EXIT_OK = 0
EXIT_ERROR = 1
EXIT_USAGE = 2
EXIT_UNREACHABLE = 3
EXIT_RESULT = 5
EXIT_INTERRUPTED = 130


class PyriRunError(Exception):
    """A problem with the command or the folders, such as a procedure that isn't found"""


class DeviceManagerUnreachable(PyriRunError):
    """The device manager, or a service the session needs, could not be reached"""


class PyriRunWarning(UserWarning):
    """A pyri-run warning, such as a procedure the sandbox would refuse (the pytest fixture issues them as Python
    warnings)"""


def search_path(path: Optional[Sequence] = None, first: Optional[Sequence] = None) -> List[Path]:
    """The folder roots, in the order names are looked up: first (such as the root of a file given on the command
    line), then path, then the PYRI_PATH environment variable (os.pathsep separated). If neither path nor PYRI_PATH
    gives a folder, the current directory is used. Duplicates are removed."""
    roots = [Path(p) for p in (first or [])]
    given = [Path(p) for p in (path or [])]
    given += [Path(p) for p in os.environ.get(PATH_ENV, "").split(os.pathsep) if p]
    if not given:
        given = [Path.cwd()]
    ret = []
    for r in roots + given:
        r = r.resolve()
        if r not in ret:
            ret.append(r)
    return ret


def _stderr(text):
    print(text, file=sys.stderr, flush=True)


def _stdout(text):
    print(text, flush=True)


class PyriLocalRun:
    """A session that runs procedures from folders. Use it as a context manager, and call procedures from the thread
    that entered it: the procedure context is per thread.

    * path: the folder roots (see search_path); None for PYRI_PATH or the current directory
    * device_manager_url, device_manager_identifier: the device manager of a running PyRI (its URL, or its identifier
      to find it by discovery); with neither, the environment variables PYRI_DEVICE_MANAGER_URL and
      PYRI_DEVICE_MANAGER_IDENTIFIER, then rr+tcp://localhost:59902?service=device_manager
    * no_devices: run without a PyRI (sandbox functions that use a device or a global variable then fail)
    * with_stored: also use the procedures and user modules stored in the variable storage, for names the folders
      don't have (needs the device manager)
    * restricted: run procedures with the sandbox's RestrictedPython rules, as the sandbox does
    * strict: unrestricted procedures that the sandbox would refuse raise instead of printing a warning
    * print_func: where the procedures' print() goes (default: stdout); warning_func: where warnings go (stderr)
    * timeout: seconds to wait for the device manager

    The session's context_vars are shared by all its calls. Each call is a run of its own: its device actions end
    with it, and its result code is last_result. printed has the output of all the calls' print(), one entry per call
    of print(); clear it between calls if needed.
    """

    def __init__(
        self,
        path: Optional[Sequence] = None,
        *,
        device_manager_url: Optional[str] = None,
        device_manager_identifier: Optional[str] = None,
        no_devices: bool = False,
        with_stored: bool = False,
        restricted: bool = False,
        strict: bool = False,
        print_func: Optional[Callable[[str], None]] = None,
        warning_func: Optional[Callable[[str], None]] = None,
        timeout: float = 10,
        _first: Optional[Sequence] = None,
    ):
        if with_stored and no_devices:
            raise PyriRunError("with_stored needs the device manager")
        self.roots = search_path(path, _first)
        self.no_devices = no_devices
        if no_devices:
            self.device_manager_url = self.device_manager_identifier = None
        else:
            self.device_manager_url, self.device_manager_identifier = resolve_device_manager(
                device_manager_url, device_manager_identifier
            )
        self.with_stored = with_stored
        self.restricted = restricted
        self.strict = strict
        self._print_func = print_func or _stdout
        self.printed: List[str] = []
        self._warn = warning_func or _stderr
        self._timeout = timeout
        self._node = None
        self._node_setup = None
        self.device_manager = None
        self.source = None
        self.registry = None
        self.namespace = None
        self._scope = None
        self._compiler = None
        self._warned = set()
        self.last_result = None

    def _print(self, text):
        self.printed.append(text)
        self._print_func(text)

    # Setup

    def __enter__(self):
        try:
            self._connect()
            sources = [FolderSource(r) for r in self.roots]
            if self.with_stored:
                try:
                    var_storage = self.device_manager.get_device_client("variable_storage", self._timeout)
                except Exception as e:
                    raise DeviceManagerUnreachable(f"Could not connect to the variable storage: {e}") from e
                sources.append(VariableStorageSource(var_storage))
            self.source = ChainedSource(sources)

            # A folder module replaces an installed package's module with the same name: it can be exported to a
            # folder and debugged
            folder_modules = self.source.user_modules()
            wheel_modules = get_wheel_user_modules()
            for n in sorted(set(folder_modules) & set(wheel_modules)):
                self._warning(f'User module "{n}" from the folder replaces the installed one ({wheel_modules[n]})')
                del wheel_modules[n]

            self.registry = UserModuleRegistry.from_source(self.source, wheel_modules=wheel_modules)
            self.registry.__enter__()
            self.namespace = ProcedureNamespace(
                self.source,
                self.registry,
                blockly_blocks=self._blockly_blocks,
                blockly_compiler=_LazyBlocklyCompiler(self),
                restricted=self.restricted,
                strict=self.strict,
                on_warning=self._warning,
            )
            for d in self.namespace.diagnostics:
                self._warning(str(d))
            self._flush_source_warnings()

            self._scope = PyriSandboxContextScope(
                self._node, self.device_manager, self._print, PyriSandboxActionRunner(), procedure_name=None
            )
            self._scope.__enter__()
        except BaseException:
            self.__exit__(None, None, None)
            raise
        return self

    def _connect(self):
        import RobotRaconteur as RR
        import RobotRaconteurCompanion as RRC
        from pyri.plugins import robdef as robdef_plugins

        if self.no_devices:
            # No network: a node of its own, for the types the sandbox functions use (such as geometry)
            self._node = RR.RobotRaconteurNode()
            self._node.Init(1)
        else:
            self._node_setup = RR.ClientNodeSetup(argv=[])
            self._node = RR.RobotRaconteurNode.s
        RRC.RegisterStdRobDefServiceTypes(self._node)
        robdef_plugins.register_all_plugin_robdefs(self._node)

        if not self.no_devices:
            from pyri.device_manager_client import DeviceManagerClient

            where = self.device_manager_url or f"found by discovery ({self.device_manager_identifier})"
            try:
                self.device_manager = DeviceManagerClient(
                    self.device_manager_url,
                    self.device_manager_identifier,
                    node=self._node,
                    autoconnect=True,
                )
                # refresh_devices only prints when it can't connect: check first
                connected, _ = self.device_manager.device_manager.TryGetDefaultClientWait(self._timeout)
            except Exception as e:
                raise DeviceManagerUnreachable(f"Could not connect to the device manager {where}: {e}") from e
            if not connected:
                raise DeviceManagerUnreachable(
                    f"Could not connect to the device manager {where}. Is PyRI running? (--no-devices runs without it)"
                )
            self.device_manager.refresh_devices(self._timeout)
            self._warn_if_sandbox_running()

    def _warn_if_sandbox_running(self):
        """The sandbox's one-run-at-a-time rule doesn't cover this process: say so if a procedure runs there now"""
        try:
            sandbox = self.device_manager.get_device_client("sandbox", 1)
            gen = sandbox.getf_execution_state()
            try:
                state = gen.Next()
            finally:
                gen.Close()
            if state.procedure_name and state.run_state in (RUN_STATE_RUNNING, RUN_STATE_PAUSED):
                self._warning(
                    f'The sandbox is running procedure "{state.procedure_name}": it and this run can both command '
                    "the same devices"
                )
        except Exception:
            pass

    def __exit__(self, *args):
        if self._scope is not None:
            self._scope.__exit__(None, None, None)
            self._scope = None
        if self.registry is not None:
            self.registry.__exit__(None, None, None)
            self.registry = None
        if self._compiler is not None:
            self._compiler.close()
            self._compiler = None
        if self.device_manager is not None:
            try:
                self.device_manager.close()
            except Exception:
                pass
            self.device_manager = None
        if self._node_setup is not None:
            self._node_setup.ReleaseNode()
            self._node_setup = None
        elif self._node is not None:
            self._node.Shutdown()
        self._node = None
        return False

    def _warning(self, text):
        if text not in self._warned:
            self._warned.add(text)
            self._warn(f"Warning: {text}")

    def _flush_source_warnings(self):
        for w in self.source.warnings:
            self._warning(w)

    def _blockly_blocks(self):
        from .pyri_sandbox import _SandboxLists

        lists = _SandboxLists(self.source, self.registry)
        return lists.blocks

    def _blockly_compiler(self):
        if self._compiler is None:
            from .blockly_compiler import BlocklyCompiler

            self._compiler = BlocklyCompiler()
        return self._compiler

    # Running

    @property
    def context_vars(self) -> dict:
        """The context variables, shared by the session's calls"""
        return PyriSandboxContext.context_vars

    def procedure_names(self) -> List[str]:
        """The procedures on the path, then the user module procedures ("module.name")"""
        names = list(self.source.procedure_names())
        for m in sorted(self.registry.procedures):
            names += [f"{m}.{p}" for p in sorted(self.registry.procedures[m])]
        self._flush_source_warnings()
        return names

    def call(self, procedure_name: str, *args) -> str:
        """Run a procedure ("name" or "module.name") and return its result code ("SUCCESS" unless it set another one
        with proc_result_set). Arguments are passed as given; a module procedure's string arguments are converted to
        its parameter types, as execute_procedure does."""
        if self._scope is None:
            raise PyriRunError("Use PyriLocalRun as a context manager: with PyriLocalRun(...) as r: r.call(...)")
        try:
            fn, call_args = self.namespace.resolve(procedure_name, list(args))
        except KeyError as e:
            raise PyriRunError(str(e.args[0])) from None
        finally:
            self._flush_source_warnings()

        runner = PyriSandboxActionRunner()
        PyriSandboxContext.action_runner = runner
        PyriSandboxContext.error_call_path = None
        try:
            try:
                call_procedure(procedure_name, fn, call_args)
            except KeyboardInterrupt:
                # Stop the devices first, and wait until they answered: the process exits next
                runner.abort()
                runner.wait_aborted()
                raise
            except BaseException:
                runner.stop_running_actions()
                raise
            # A background action failed and the procedure never waited for it: the run fails
            runner.raise_unreported_errors()
        finally:
            runner.stop_running_actions()
            self._flush_source_warnings()
        self.last_result = PyriSandboxContext.proc_last_result
        return self.last_result


class _LazyBlocklyCompiler:
    """Starts the Blockly compiler (QuickJS) only when a Blockly procedure is compiled"""

    def __init__(self, session):
        self._session = session

    def compile(self, *args, **kwargs):
        return self._session._blockly_compiler().compile(*args, **kwargs)


# Command line


def _target(target: str):
    """(name, root or None) of a command line target: a procedure name, "module.name", a procedure file, or
    "user_modules/<module>.py:<procedure>" """
    file_part, sep, proc = target.rpartition(":")
    if not sep or not file_part or os.sep in proc or "/" in proc:
        file_part, proc = target, ""
    looks_like_file = (
        file_part.endswith(".py") or file_part.endswith(BLOCKLY_SUFFIX) or "/" in file_part or os.sep in file_part
    )
    if not looks_like_file:
        return target, None
    p = Path(file_part).resolve()
    if not p.is_file():
        raise PyriRunError(f"{file_part}: no such file")
    folder = p.parent.name
    if folder == PROCEDURES_DIR:
        if proc:
            raise PyriRunError(f"{target}: a procedure file runs its own procedure, leave out :{proc}")
        name = p.name[: -len(BLOCKLY_SUFFIX)] if p.name.endswith(BLOCKLY_SUFFIX) else p.stem
        return name, p.parent.parent
    if folder == USER_MODULES_DIR and p.suffix == ".py":
        if not proc:
            raise PyriRunError(f"{target}: name the procedure, {file_part}:<procedure>")
        return f"{p.stem}.{proc}", p.parent.parent
    raise PyriRunError(
        f"{file_part}: pyri-run runs files in a {PROCEDURES_DIR}/ or {USER_MODULES_DIR}/ folder (the layout of "
        "pyri-cli procedure export)"
    )


def make_parser(prog="pyri-run", target=True) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=prog,
        description="Run PyRI procedures and user module procedures from folders, as plain Python",
        epilog=f"Folders have the layout of pyri-cli procedure export ({PROCEDURES_DIR}/, {USER_MODULES_DIR}/). "
        f"Without -p, the folders come from {PATH_ENV}, else the current directory. The procedures run in this "
        "process, not in the PyRI sandbox: pyri-cli stop and the WebUI's stop don't stop them, Ctrl-C does. The "
        f"device manager: the options, else {URL_ENV} or {IDENTIFIER_ENV}, else {DEFAULT_DEVICE_MANAGER_URL}. "
        f"Exit codes: {EXIT_OK} the procedure completed, {EXIT_ERROR} it failed, {EXIT_USAGE} usage error or "
        f"--allow-motion missing, {EXIT_UNREACHABLE} the device manager could not be reached, {EXIT_RESULT} "
        f"--fail-on-result and the result is not SUCCESS, {EXIT_INTERRUPTED} interrupted.",
    )
    parser.add_argument(
        "-p",
        "--path",
        action="append",
        default=[],
        metavar="ROOT",
        help="A folder with procedures/ and user_modules/ (repeatable, the first one with a name wins)",
    )
    devices = parser.add_mutually_exclusive_group()
    devices.add_argument("--device-manager-url", help="Robot Raconteur URL of the device manager")
    devices.add_argument("--device-manager-identifier", help="Find the device manager by discovery, by its identifier")
    devices.add_argument(
        "--no-devices", action="store_true", help="Run without a PyRI: sandbox functions that use devices fail"
    )
    parser.add_argument(
        "--with-stored",
        action="store_true",
        help="Also use the stored procedures and user modules, for names the folders don't have",
    )
    parser.add_argument(
        "--restricted", action="store_true", help="Run procedures with the sandbox's RestrictedPython rules"
    )
    parser.add_argument(
        "--strict", action="store_true", help="Fail, instead of warning, on a procedure the sandbox would refuse"
    )
    parser.add_argument(
        "--fail-on-result", action="store_true", help=f"Exit with {EXIT_RESULT} if the result is not SUCCESS"
    )
    parser.add_argument(
        "--allow-motion",
        action="store_true",
        help="Needed to run with devices: the procedure commands them through the device manager and can move hardware",
    )
    parser.add_argument(
        "--connect-timeout",
        dest="timeout",
        type=float,
        default=10,
        help="Device manager timeout in seconds (default 10)",
    )
    if target:
        parser.add_argument("--list", action="store_true", help="List the procedures on the path and exit")
        parser.add_argument(
            "target",
            nargs="?",
            help="A procedure name, module.procedure, procedures/<name>.py, procedures/<name>.blockly.json or "
            "user_modules/<module>.py:<procedure>",
        )
    parser.add_argument("args", nargs=argparse.REMAINDER, help="The procedure's arguments (strings)")
    return parser


def _session(args, first=None) -> PyriLocalRun:
    return PyriLocalRun(
        args.path,
        device_manager_url=args.device_manager_url,
        device_manager_identifier=args.device_manager_identifier,
        no_devices=args.no_devices,
        with_stored=args.with_stored,
        restricted=args.restricted,
        strict=args.strict,
        timeout=args.timeout,
        _first=first,
    )


def _run(args, name, first) -> int:
    if name is not None and not args.no_devices and not args.allow_motion:
        _stderr(
            "pyri-run: the procedure runs with the devices of PyRI and can move hardware: add --allow-motion, or run "
            "with --no-devices"
        )
        return EXIT_USAGE
    try:
        with _session(args, first) as r:
            if name is None:
                for n in r.procedure_names():
                    print(n)
                return EXIT_OK
            result = r.call(name, *args.args)
    except KeyboardInterrupt:
        _stderr("Interrupted: device actions stopped")
        return EXIT_INTERRUPTED
    except DeviceManagerUnreachable as e:
        _stderr(f"pyri-run: {e}")
        return EXIT_UNREACHABLE
    except PyriRunError as e:
        _stderr(f"pyri-run: {e}")
        return EXIT_ERROR
    except Exception:
        path = PyriSandboxContext.error_call_path
        where = f" in {' > '.join(path)}" if path and len(path) > 1 else ""
        _stderr(f'Procedure "{name}" failed{where}:\n\n{traceback.format_exc()}')
        return EXIT_ERROR
    _stderr(f'Procedure "{name}" complete: {result}')
    if args.fail_on_result and result != "SUCCESS":
        return EXIT_RESULT
    return EXIT_OK


def main(argv=None) -> int:
    parser = make_parser()
    args = parser.parse_args(argv)
    if args.list:
        if args.target is not None:
            parser.error("--list takes no procedure")
        return _run(args, None, None)
    if args.target is None:
        parser.error("give a procedure to run, or --list")
    try:
        name, root = _target(args.target)
    except PyriRunError as e:
        _stderr(f"pyri-run: {e}")
        return EXIT_ERROR
    return _run(args, name, [root] if root is not None else None)


def run_main(procedure: Callable, argv: Optional[Sequence[str]] = None) -> int:
    """Run a procedure of the user module being run as a script (python user_modules/cell.py [ARG...]), then exit.

    The module is loaded again as the user module pyri_user_modules.<name> (from its folder root), so the procedure
    runs as it would in the sandbox; the copy running as __main__ is not used. The command line takes the options of
    pyri-run (see pyri-run --help), then the procedure's arguments."""
    func = inspect.unwrap(procedure)
    path = Path(inspect.getfile(func)).resolve()
    if path.parent.name != USER_MODULES_DIR:
        raise PyriRunError(f"run_main: {path} is not in a {USER_MODULES_DIR}/ folder")
    args = make_parser(prog=f"python {path.name}", target=False).parse_args(argv)
    sys.exit(_run(args, f"{path.stem}.{func.__name__}", [path.parent.parent]))


if __name__ == "__main__":
    sys.exit(main())
