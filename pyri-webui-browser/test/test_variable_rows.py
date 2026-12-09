"""The rows of the Procedures and Globals lists with bundles and quiet variables (variable_rows, no browser
needed)"""

import importlib.util
from collections import namedtuple
from pathlib import Path

# pyri.webui_browser needs Pyodide (js), so the module is loaded on its own
_spec = importlib.util.spec_from_file_location(
    "variable_rows", Path(__file__).parent.parent / "src" / "pyri" / "webui_browser" / "variable_rows.py"
)
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)
BundleEntry, VariableEntry, build_entries = _mod.BundleEntry, _mod.VariableEntry, _mod.build_entries

Info = namedtuple("Info", ["name", "tags"])


def _capture_infos():
    infos = []
    for i in (1, 2):
        pair = f"seq1_capture_{i:02d}"
        for j, part in enumerate(("image", "state")):
            infos.append(
                Info(
                    f"{pair}_{part}",
                    [
                        f"bundle:seq1={2 * i - 1 + j}",
                        "image_sequence:seq1",
                        f"bundle:{pair}",
                        "display:quiet",
                        f"display:quiet_bundle={pair}",
                    ],
                )
            )
    infos.append(Info("plain", []))
    infos.append(Info("grid_b", ["bundle:grid=2,10"]))
    infos.append(Info("grid_a", ["bundle:grid=2,9"]))
    return infos


def _names(entries):
    return [
        ("B:" + e.name) if isinstance(e, BundleEntry) else (e.info.name + (f"<{e.member_of}" if e.member_of else ""))
        for e in entries
    ]


def test_quiet_members_show_under_their_bundle():
    entries = build_entries(_capture_infos(), is_bundle_attribute=lambda c: c == "image_sequence")
    # The pair bundles are quiet, the captured variables are quiet: one row for seq1
    assert _names(entries) == ["B:grid", "grid_a", "grid_b", "plain", "B:seq1"]
    seq1 = entries[-1]
    assert seq1.attribute_tags == ["image_sequence:seq1"] and not seq1.quiet and not seq1.expanded


def test_expanded_bundle_members_sorted_by_key():
    entries = build_entries(_capture_infos(), expanded={"seq1", "grid"})
    assert _names(entries) == [
        "B:grid",
        "grid_a<grid",
        "grid_b<grid",
        "grid_a",
        "grid_b",
        "plain",
        "B:seq1",
        "seq1_capture_01_image<seq1",
        "seq1_capture_01_state<seq1",
        "seq1_capture_02_image<seq1",
        "seq1_capture_02_state<seq1",
    ]
    assert [e.key for e in entries if isinstance(e, VariableEntry) and e.member_of == "seq1"] == ["1", "2", "3", "4"]


def test_show_quiet_shows_everything():
    names = _names(build_entries(_capture_infos(), show_quiet=True))
    for n in ["seq1_capture_01_image", "seq1_capture_02_state", "B:seq1_capture_01", "B:seq1_capture_02", "B:seq1"]:
        assert n in names
    quiet = [e for e in build_entries(_capture_infos(), show_quiet=True) if isinstance(e, BundleEntry) and e.quiet]
    assert [e.name for e in quiet] == ["seq1_capture_01", "seq1_capture_02"]


def test_quiet_bundle_needs_every_member():
    infos = [Info("a", ["bundle:b", "display:quiet_bundle"]), Info("c", ["bundle:b"])]
    assert "B:b" in _names(build_entries(infos))
    infos = [Info("a", ["bundle:b", "display:quiet_bundle"]), Info("c", ["bundle:b", "display:quiet_bundle=b"])]
    assert "B:b" not in _names(build_entries(infos))


def test_selected_variable_names():
    from types import SimpleNamespace

    infos = [Info("a", ["bundle:seq1=0"]), Info("b", ["bundle:seq1=1"]), Info("c", []), Info("d", ["bundle:seq10"])]
    rows = [
        SimpleNamespace(row_kind="variable", variable_name="c"),
        SimpleNamespace(row_kind="bundle", variable_name="seq1"),
        SimpleNamespace(row_kind="variable", variable_name="a"),
    ]
    assert _mod.selected_variable_names(rows, infos) == ["c", "a", "b"]
    assert _mod.selected_variable_names([], infos) == []
