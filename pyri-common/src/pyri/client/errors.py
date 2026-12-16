"""The exceptions of pyri.client: every error it raises is a PyriError. The message is written for the user: it says
what failed and, when it can, what to do instead."""

__all__ = [
    "PyriError",
    "ServiceUnavailable",
    "NotFound",
    "VariableNotFound",
    "Conflict",
    "InvalidArgument",
    "MotionNotAllowed",
    "Timeout",
    "ProcedureFailed",
]


class PyriError(Exception):
    """A PyRI operation failed. The base class of every error pyri.client raises."""

    @property
    def message(self) -> str:
        return str(self)


class ServiceUnavailable(PyriError):
    """The device manager, or a service an operation needs (the variable storage, the sandbox, the program master, a
    device), couldn't be reached. PyRI may not be running."""


class NotFound(PyriError):
    """What was named doesn't exist: a variable, procedure, device, configuration, step or tool."""


class VariableNotFound(NotFound):
    """The variable storage has no such variable."""


class Conflict(PyriError):
    """The operation conflicts with PyRI's state: the name is taken, the main program is running, or the value changed
    since it was read."""


class InvalidArgument(PyriError):
    """An argument is not valid: a name, a value for the datatype, a filter, a tool's arguments."""


class MotionNotAllowed(PyriError):
    """The operation can move hardware, and it wasn't given allow_motion=True. Nothing was started."""


class Timeout(PyriError):
    """A run or a wait didn't finish in time. A run that timed out was stopped; ``stopped`` says whether it ended
    when asked to."""

    def __init__(self, message: str, result: dict = None, stopped: bool = True):
        super().__init__(message)
        self.result = result
        self.stopped = stopped


class ProcedureFailed(PyriError):
    """A procedure, the main program or a tool ended with an error, or was stopped. ``result`` is the run's result
    (the same dict a successful run returns, with ``status`` "failed" or "stopped" and the traceback in ``error``)."""

    def __init__(self, message: str, result: dict = None):
        super().__init__(message)
        self.result = result
