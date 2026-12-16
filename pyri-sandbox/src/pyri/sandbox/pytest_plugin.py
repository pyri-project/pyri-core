"""pytest fixtures for testing PyRI procedures and user modules with pyri-run (pyri.sandbox.local_run).

Installed with pyri-sandbox (entry point pytest11), so the fixtures are available in any test::

    def test_pick(pyri_run):
        assert pyri_run.call("pick", "3") == "PICKED"
        assert pyri_run.printed == ["picked 3"]

* ``pyri_run``: a PyriLocalRun session, entered for the test and closed after it.
* ``pyri_run_factory``: a function that opens a session with other settings, such as restricted=True; opening one
  closes the session the test had open.
* ``@pytest.mark.pyri_run(...)``: the PyriLocalRun settings of a test (path, device_manager_url,
  device_manager_identifier, no_devices, with_stored, restricted, strict, timeout), over the command line and the ini
  file.

Settings, from the lowest precedence: PyriLocalRun's defaults (PYRI_PATH or the current directory; the device manager
from PYRI_DEVICE_MANAGER_URL or PYRI_DEVICE_MANAGER_IDENTIFIER, else at localhost), the ini file (pyri_path, pyri_device_manager_url, pyri_no_devices, pyri_with_stored, pyri_restricted,
pyri_strict), the command line (--pyri-path, --pyri-device-manager-url, --pyri-no-devices, --pyri-with-stored,
--pyri-restricted, --pyri-strict), then the marker. pyri-run's warnings (such as a procedure the sandbox would refuse)
are PyriRunWarning warnings, in pytest's warnings summary; -W error::pyri.sandbox.local_run.PyriRunWarning makes them
errors.
"""

import warnings

import pytest

_SETTINGS = (
    "path",
    "device_manager_url",
    "device_manager_identifier",
    "no_devices",
    "with_stored",
    "restricted",
    "strict",
    "timeout",
)


def pytest_addoption(parser):
    group = parser.getgroup("pyri", "PyRI procedures (pyri-run)")
    group.addoption(
        "--pyri-path",
        action="append",
        default=None,
        metavar="ROOT",
        help="A folder with procedures/ and user_modules/ for the pyri_run fixture (repeatable)",
    )
    group.addoption(
        "--pyri-device-manager-url", default=None, help="The device manager of the running PyRI for pyri_run"
    )
    group.addoption("--pyri-no-devices", action="store_true", default=None, help="pyri_run runs without devices")
    group.addoption(
        "--pyri-with-stored",
        action="store_true",
        default=None,
        help="pyri_run also uses the stored procedures and user modules",
    )
    group.addoption(
        "--pyri-restricted",
        action="store_true",
        default=None,
        help="pyri_run runs procedures with the sandbox's RestrictedPython rules",
    )
    group.addoption(
        "--pyri-strict",
        action="store_true",
        default=None,
        help="pyri_run fails on procedures the sandbox would refuse",
    )
    parser.addini("pyri_path", "Folders for the pyri_run fixture, relative to the ini file", type="paths")
    parser.addini("pyri_device_manager_url", "The device manager for the pyri_run fixture", default="")
    parser.addini("pyri_no_devices", "pyri_run runs without devices", type="bool", default=False)
    parser.addini("pyri_with_stored", "pyri_run also uses stored procedures and modules", type="bool", default=False)
    parser.addini("pyri_restricted", "pyri_run runs procedures restricted", type="bool", default=False)
    parser.addini("pyri_strict", "pyri_run fails on procedures the sandbox would refuse", type="bool", default=False)


def pytest_configure(config):
    config.addinivalue_line(
        "markers",
        "pyri_run(path=None, device_manager_url=None, device_manager_identifier=None, no_devices=False, "
        "with_stored=False, restricted=False, strict=False, timeout=10): settings of the pyri_run fixture for this test",
    )


def _config_settings(config) -> dict:
    """The settings from the ini file and the command line"""
    s = {}
    path = config.getini("pyri_path")
    if path:
        s["path"] = [str(p) for p in path]
    if config.getini("pyri_device_manager_url"):
        s["device_manager_url"] = config.getini("pyri_device_manager_url")
    for key in ("no_devices", "with_stored", "restricted", "strict"):
        s[key] = bool(config.getini(f"pyri_{key}"))

    opt = config.option
    if opt.pyri_path:
        s["path"] = list(opt.pyri_path)
    if opt.pyri_device_manager_url:
        s["device_manager_url"] = opt.pyri_device_manager_url
    for key in ("no_devices", "with_stored", "restricted", "strict"):
        if getattr(opt, f"pyri_{key}"):
            s[key] = True
    return s


def _marker_settings(node) -> dict:
    marker = node.get_closest_marker("pyri_run")
    if marker is None:
        return {}
    if marker.args:
        raise ValueError("pytest.mark.pyri_run takes keyword arguments only")
    unknown = set(marker.kwargs) - set(_SETTINGS)
    if unknown:
        raise ValueError(f"pytest.mark.pyri_run: unknown settings {sorted(unknown)}; use {list(_SETTINGS)}")
    return dict(marker.kwargs)


class _Sessions:
    """The test's open session: one at a time, since a session holds the user modules' process-wide lock"""

    def __init__(self, settings):
        self._settings = settings
        self.current = None

    def open(self, **overrides):
        from .local_run import PyriLocalRun, PyriRunWarning

        unknown = set(overrides) - set(_SETTINGS)
        if unknown:
            raise TypeError(f"pyri_run_factory: unknown settings {sorted(unknown)}; use {list(_SETTINGS)}")
        self.close()
        settings = dict(self._settings)
        settings.update(overrides)
        session = PyriLocalRun(warning_func=lambda text: warnings.warn(text, PyriRunWarning, stacklevel=2), **settings)
        session.__enter__()
        self.current = session
        return session

    def close(self):
        if self.current is not None:
            session, self.current = self.current, None
            session.__exit__(None, None, None)


@pytest.fixture
def pyri_run_factory(request):
    """A function that opens a PyriLocalRun session with the test's settings and the keyword arguments given, such
    as pyri_run_factory(restricted=True). Opening a session closes the one the test had open; the last one is
    closed after the test."""
    sessions = _Sessions({**_config_settings(request.config), **_marker_settings(request.node)})
    try:
        yield sessions.open
    finally:
        sessions.close()


@pytest.fixture
def pyri_run(pyri_run_factory):
    """A PyriLocalRun session for the test: call procedures with pyri_run.call(name, *args)"""
    return pyri_run_factory()
