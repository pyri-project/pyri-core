"""pyri.util.procedures"""

import json

import pytest

from pyri.util.procedures import check_procedure_name, rename_procedure_function

PYRI = ["procedure:pyri"]
BLOCKLY = ["procedure:blockly"]


def test_pyri_procedure_def_renamed():
    src = "def helper():\n    pass\n\n\ndef old():\n    helper()\n    old_value = 1\n"
    assert rename_procedure_function(src, PYRI, "old", "new") == (
        "def helper():\n    pass\n\n\ndef new():\n    helper()\n    old_value = 1\n"
    )
    assert rename_procedure_function("async def old (x):\n    pass\n", PYRI, "old", "new") == (
        "async def new (x):\n    pass\n"
    )


def test_pyri_procedure_only_top_level_and_whole_name():
    src = "def older():\n    def old():\n        pass\n"
    assert rename_procedure_function(src, PYRI, "old", "new") == src


def test_blockly_definition_block_renamed():
    doc = {
        "blocks": {
            "languageVersion": 0,
            "blocks": [
                {"type": "procedures_defnoreturn", "id": "a", "fields": {"NAME": "old"}},
                {"type": "procedures_defnoreturn", "id": "b", "fields": {"NAME": "other"}},
            ],
        }
    }
    out = json.loads(rename_procedure_function(json.dumps(doc), BLOCKLY, "old", "new"))
    assert [b["fields"]["NAME"] for b in out["blocks"]["blocks"]] == ["new", "other"]


@pytest.mark.parametrize("src", ["not json", "{}", json.dumps({"blocks": {"blocks": []}})])
def test_blockly_unexpected_source_unchanged(src):
    assert rename_procedure_function(src, BLOCKLY, "old", "new") == src


def test_other_tags_unchanged():
    assert rename_procedure_function("def old():\n    pass\n", [], "old", "new") == "def old():\n    pass\n"


@pytest.mark.parametrize("name", ["", "1a", "a-b", "a b", None])
def test_invalid_names(name):
    with pytest.raises(ValueError, match="Invalid procedure name"):
        check_procedure_name(name)
    check_procedure_name("a_1")
