"""pyri.client: drive a running PyRI from Python, with the operations pyri-cli has.

    import pyri.client

    with pyri.client.connect() as client:
        client.wait_ready(timeout=60)
        print(client.globals.value("count"))
        result = client.procedures.run("pick", "part1", timeout=120, allow_motion=True)
        print(result["result_code"], result["printed"])

connect() returns a PyriClient. Its attributes group the operations: devices, procedures, program, globals,
configurations, tools and database_git (snapshots in git); status(), wait_ready(), stop_all() and output() are on the client itself. The calls
are blocking and return plain dicts and lists (the same ones ``pyri-cli --json`` prints). Every error is a PyriError
(see pyri.client.errors). Operations that can move hardware (running procedures, the main program, run tools) need
allow_motion=True.

The documented surface is what this module exports; its submodules' other names may change in a 0.5.x release.
"""

from .client import CORE_SERVICES, Configurations, Devices, Globals, PyriClient, Tools, connect
from .connection import DEFAULT_DEVICE_MANAGER_URL
from .database_git import DatabaseGit
from .errors import (
    Conflict,
    InvalidArgument,
    MotionNotAllowed,
    NotFound,
    ProcedureFailed,
    PyriError,
    ServiceUnavailable,
    Timeout,
    VariableNotFound,
)
from .procedures import ProcedureRun, Procedures
from .program import MainProgram, ProgramError

__all__ = [
    "connect",
    "PyriClient",
    "Devices",
    "Procedures",
    "ProcedureRun",
    "MainProgram",
    "Globals",
    "Configurations",
    "Tools",
    "DatabaseGit",
    "CORE_SERVICES",
    "DEFAULT_DEVICE_MANAGER_URL",
    "PyriError",
    "ServiceUnavailable",
    "NotFound",
    "VariableNotFound",
    "Conflict",
    "InvalidArgument",
    "MotionNotAllowed",
    "Timeout",
    "ProcedureFailed",
    "ProgramError",
]
