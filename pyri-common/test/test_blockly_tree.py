import copy
import json

import pytest

from pyri.util.blockly_tree import (
    BlocklyTreeError,
    dump_tree,
    from_tree,
    from_tree_with_paths,
    load_tree,
    same_blocks,
    to_tree,
    tree_block_types,
)


def _num(id, v):
    return {"type": "math_number", "id": id, "fields": {"NUM": v}}


# As the WebUI saves them: positions, variables, shadows, comments, mutators
DOC = {
    "blocks": {
        "languageVersion": 0,
        "blocks": [
            {
                "type": "procedures_defnoreturn",
                "id": "proc",
                "x": 37,
                "y": 51,
                "extraState": {"params": [{"name": "n", "id": "var_n"}]},
                "icons": {"comment": {"text": "Moves the robot", "pinned": False, "height": 80, "width": 160}},
                "fields": {"NAME": "pick"},
                "inputs": {
                    "STACK": {
                        "block": {
                            "type": "variables_set",
                            "id": "set",
                            "fields": {"VAR": {"id": "var_x"}},
                            "inputs": {"VALUE": {"shadow": _num("sh", 1), "block": _num("one", 2)}},
                            "next": {
                                "block": {
                                    "type": "controls_if",
                                    "id": "if",
                                    "extraState": {"elseIfCount": 1, "hasElse": True},
                                    "inputs": {
                                        "IF0": {
                                            "block": {
                                                "type": "logic_compare",
                                                "id": "cmp",
                                                "fields": {"OP": "EQ"},
                                                "inputs": {
                                                    "A": {
                                                        "block": {
                                                            "type": "variables_get",
                                                            "id": "get",
                                                            "fields": {"VAR": {"id": "var_n"}},
                                                        }
                                                    },
                                                    "B": {"shadow": _num("two", 2)},
                                                },
                                            }
                                        },
                                        "DO0": {
                                            "block": {
                                                "type": "text_print",
                                                "id": "p1",
                                                "inputs": {
                                                    "TEXT": {
                                                        "block": {"type": "text", "id": "t1", "fields": {"TEXT": "a"}}
                                                    }
                                                },
                                                "next": {
                                                    "block": {
                                                        "type": "robot_movej",
                                                        "id": "mv",
                                                        "fields": {"SPEED": 100, "WAIT": True},
                                                        "inputs": {
                                                            "JOINT_VECTOR": {
                                                                "block": {
                                                                    "type": "lists_create_with",
                                                                    "id": "list",
                                                                    "extraState": {"itemCount": 3},
                                                                    "inputs": {
                                                                        "ADD0": {"block": _num("j0", 0)},
                                                                        "ADD2": {"block": _num("j2", 0.5)},
                                                                    },
                                                                }
                                                            }
                                                        },
                                                    }
                                                },
                                            }
                                        },
                                        "ELSE": {
                                            "block": {
                                                "type": "controls_repeat_ext",
                                                "id": "rep",
                                                "inlined": True,
                                                "inputs": {
                                                    "TIMES": {"shadow": _num("three", 3)},
                                                    "DO": {
                                                        "block": {
                                                            "type": "lists_getIndex",
                                                            "id": "gi",
                                                            "extraState": {"isStatement": True},
                                                            "fields": {"MODE": "REMOVE", "WHERE": "FIRST"},
                                                        }
                                                    },
                                                },
                                            }
                                        },
                                    },
                                }
                            },
                        }
                    }
                },
            },
            {"type": "text_print", "id": "stray", "x": 300, "y": 400},
        ],
    },
    "variables": [{"name": "n", "id": "var_n"}, {"name": "x", "id": "var_x"}, {"name": "unused", "id": "var_u"}],
}


def test_to_tree():
    t = to_tree(DOC)
    assert t["procedure"] == "pick" and t["params"] == ["n"] and t["comment"] == "Moves the robot"
    assert t["variables"] == ["unused"]
    assert t["detached"] == [[{"text_print": {}}]]
    s, i = t["body"]
    # The block covers the shadow: only the block is kept
    assert s == {"variables_set": {"VAR": "x", "VALUE": {"math_number": {"NUM": 2}}}}
    c = i["controls_if"]
    assert c["branches"][0]["if"]["logic_compare"]["A"] == {"variables_get": {"VAR": "n"}}
    assert c["branches"][0]["if"]["logic_compare"]["B"] == {"math_number": {"NUM": 2, "shadow": True}}
    assert c["branches"][1] == {"if": None, "do": []}
    movej = c["branches"][0]["do"][1]["robot_movej"]
    assert movej["JOINT_VECTOR"]["lists_create_with"]["items"] == [
        {"math_number": {"NUM": 0}},
        None,
        {"math_number": {"NUM": 0.5}},
    ]
    rep = c["else"][0]["controls_repeat_ext"]
    assert rep["extra"] == {"inlined": True}
    # Blockly derives its extraState from MODE
    assert rep["DO"] == [{"lists_getIndex": {"MODE": "REMOVE", "WHERE": "FIRST"}}]


def test_round_trip_keeps_ids_and_positions():
    t = to_tree(DOC)
    doc = from_tree(t, DOC)
    assert to_tree(doc) == t
    assert same_blocks(doc, DOC)
    top = doc["blocks"]["blocks"]
    assert (top[0]["id"], top[0]["x"], top[0]["y"]) == ("proc", 37, 51)
    assert (top[1]["id"], top[1]["x"], top[1]["y"]) == ("stray", 300, 400)
    assert {v["name"]: v["id"] for v in doc["variables"]} == {"n": "var_n", "x": "var_x", "unused": "var_u"}
    ids = set()

    def walk(v):
        if isinstance(v, dict):
            if "type" in v and "id" in v:
                ids.add(v["id"])
            for x in v.values():
                walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)

    walk(doc)
    assert {"set", "if", "cmp", "get", "p1", "mv", "list", "j0", "j2", "rep", "gi", "two", "three"} <= ids
    # The covered shadow is dropped
    assert "sh" not in ids

    # An edit: a block inserted at the start moves the others, which get new ids; the def keeps its own
    t2 = copy.deepcopy(t)
    t2["body"].insert(0, {"text_print": {}})
    doc2, paths = from_tree_with_paths(t2, DOC)
    assert doc2["blocks"]["blocks"][0]["id"] == "proc"
    assert paths[doc2["blocks"]["blocks"][0]["inputs"]["STACK"]["block"]["id"]] == "body[0].text_print"
    assert to_tree(doc2) == t2


def test_new_procedure():
    t = {"procedure": "p", "body": [{"text_print": {"TEXT": {"text": {"TEXT": "hi"}}}}]}
    doc = from_tree(t)
    [d] = doc["blocks"]["blocks"]
    assert d["type"] == "procedures_defnoreturn" and d["fields"] == {"NAME": "p"}
    assert d["inputs"]["STACK"]["block"]["inputs"]["TEXT"]["block"]["fields"] == {"TEXT": "hi"}
    assert to_tree(doc) == t
    assert "variables" not in doc

    r = {"procedure": "f", "params": ["a"], "body": [], "returns": {"variables_get": {"VAR": "a"}}}
    doc = from_tree(r)
    assert doc["blocks"]["blocks"][0]["type"] == "procedures_defreturn"
    assert to_tree(doc) == r


def test_yaml():
    t = to_tree(DOC)
    text = dump_tree(t)
    assert "procedure: pick" in text
    assert "{math_number: {NUM: 2}}" in text
    assert load_tree(text) == t
    assert tree_block_types(t)[:3] == ["variables_set", "math_number", "controls_if"]


@pytest.mark.parametrize(
    "tree, message",
    [
        ({"body": []}, "procedure"),
        ({"procedure": "p", "body": [{"a": {}, "b": {}}]}, r"body\[0\]: a block is a mapping with one key"),
        ({"procedure": "p", "body": [{"text_print": {"TEXT": {"text": 3}}}]}, r"body\[0\].text_print.TEXT.text"),
        ({"procedure": "p", "body": [{"controls_if": {}}]}, "needs branches"),
        ({"procedure": "p", "body": [{"variables_set": {"VAR": 3}}]}, "variable's name"),
        ({"procedure": "p", "color": "red"}, "Unknown keys"),
        ({"procedure": "p", "body": [{"text_print": {"shadow": True}}]}, "can't be a shadow"),
    ],
)
def test_invalid_trees(tree, message):
    with pytest.raises(BlocklyTreeError, match=message):
        from_tree(tree)


def test_invalid_docs():
    with pytest.raises(BlocklyTreeError, match="one procedure definition"):
        to_tree({"blocks": {"blocks": []}})
    with pytest.raises(BlocklyTreeError, match="Not Blockly JSON"):
        to_tree("{")
    with pytest.raises(BlocklyTreeError, match="line 3"):
        load_tree("procedure: p\nbody: [\n")


def test_same_blocks_ignores_ids():
    a = json.loads(json.dumps(DOC))
    b = from_tree(to_tree(DOC))
    assert same_blocks(a, b)
    b["blocks"]["blocks"][0]["fields"]["NAME"] = "other"
    assert not same_blocks(a, b)
