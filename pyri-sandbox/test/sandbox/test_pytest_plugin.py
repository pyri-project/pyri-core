"""The pytest fixtures of pyri-run (pyri.sandbox.pytest_plugin), run in test files of their own with pytester"""

import textwrap
from importlib.metadata import entry_points

import pytest

pytest_plugins = ["pytester"]

PLACE = """
def place():
    print("place")
"""

PICK = """
def pick(slot):
    print("pick " + slot)
    place()
    proc_result_set("PICKED")
"""

SNEAKY = """
def sneaky():
    _hidden = 1
    print(_hidden)
"""


def _plugin_args():
    """-p for the plugin, unless the installed pyri-sandbox registers it already (entry point pytest11)"""
    if any(ep.value == "pyri.sandbox.pytest_plugin" for ep in entry_points(group="pytest11")):
        return []
    return ["-p", "pyri.sandbox.pytest_plugin"]


@pytest.fixture
def cell(pytester):
    for name, text in {"place": PLACE, "pick": PICK, "sneaky": SNEAKY}.items():
        p = pytester.path / "cell" / "procedures" / f"{name}.py"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(textwrap.dedent(text))
    return pytester.path / "cell"


def _run(pytester, *args):
    return pytester.runpytest_subprocess(*_plugin_args(), "-p", "no:cacheprovider", *args)


def test_fixture_with_ini(pytester, cell):
    pytester.makeini("[pytest]\npyri_path = cell\npyri_no_devices = true\n")
    pytester.makepyfile(
        """
        def test_pick(pyri_run):
            assert pyri_run.call("pick", "3") == "PICKED"
            assert pyri_run.printed == ["pick 3", "place"]
            assert pyri_run.device_manager is None

        def test_fresh_session(pyri_run):
            assert pyri_run.printed == []
            assert pyri_run.context_vars == {}
            pyri_run.context_vars["x"] = 1
        """
    )
    _run(pytester).assert_outcomes(passed=2)


def test_command_line_options(pytester, cell):
    pytester.makepyfile(
        """
        def test_pick(pyri_run):
            assert pyri_run.restricted
            assert pyri_run.call("pick", "1") == "PICKED"
        """
    )
    _run(pytester, "--pyri-path", str(cell), "--pyri-no-devices", "--pyri-restricted").assert_outcomes(passed=1)


def test_marker_and_factory(pytester, cell):
    pytester.makeini("[pytest]\npyri_path = cell\npyri_no_devices = true\n")
    pytester.makepyfile(
        """
        import pytest

        @pytest.mark.pyri_run(restricted=True)
        def test_marker(pyri_run):
            assert pyri_run.restricted
            with pytest.raises(SyntaxError):
                pyri_run.call("sneaky")

        @pytest.mark.parametrize("restricted", [False, True])
        def test_factory(pyri_run_factory, restricted):
            r = pyri_run_factory(restricted=restricted)
            assert r.call("pick", "2") == "PICKED"
            # Another session closes the first one
            r2 = pyri_run_factory()
            assert r.registry is None
            assert r2.call("place") == "SUCCESS"

        @pytest.mark.pyri_run(nope=1)
        def test_bad_marker(pyri_run):
            pass
        """
    )
    res = _run(pytester)
    res.assert_outcomes(passed=3, errors=1)
    res.stdout.fnmatch_lines(["*unknown settings*nope*"])


def test_warnings(pytester, cell):
    pytester.makeini("[pytest]\npyri_path = cell\npyri_no_devices = true\n")
    pytester.makepyfile(
        """
        def test_sneaky(pyri_run):
            pyri_run.call("sneaky")
        """
    )
    res = _run(pytester)
    res.assert_outcomes(passed=1, warnings=1)
    res.stdout.fnmatch_lines(["*PyriRunWarning*will not run in the sandbox*"])

    res = _run(pytester, "-W", "error::pyri.sandbox.local_run.PyriRunWarning")
    res.assert_outcomes(failed=1)

    res = _run(pytester, "--pyri-strict")
    res.assert_outcomes(failed=1)
    res.stdout.fnmatch_lines(["*SandboxRestrictionError*"])
