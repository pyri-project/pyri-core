"""A value stored before its structure gained a field still reads: the new field is null"""

import RobotRaconteur as RR
import RobotRaconteurCompanion as RRC
import pytest

from pyri.variable_storage.storage import _rr_varvalue_from_bytes, _rr_varvalue_to_bytes

_OLD = """service test.structure_field_added

struct Inner
    field string a
end

struct Outer
    field string name
    field Inner{list} inners
    field varvalue{string} extended
end
"""

_NEW = """service test.structure_field_added

struct Inner
    field string a
    field string{list} b
end

struct Outer
    field string name
    field Inner{list} inners
    field varvalue{string} extended
    field string{list} tags
    field Inner inner
end
"""

_NEW_NUMBER = """service test.structure_field_added

struct Inner
    field string a
end

struct Outer
    field string name
    field Inner{list} inners
    field varvalue{string} extended
    field double count
end
"""


def _node(robdef):
    node = RR.RobotRaconteurNode()
    node.Init(1)
    RRC.RegisterStdRobDefServiceTypes(node)
    node.RegisterServiceType(robdef)
    return node


def _old_value_bytes():
    old = _node(_OLD)
    inner = old.NewStructure("test.structure_field_added.Inner")
    inner.a = "x"
    outer = old.NewStructure("test.structure_field_added.Outer")
    outer.name = "n"
    outer.inners = [inner]
    outer.extended = {"i": RR.VarValue(inner, "test.structure_field_added.Inner")}
    return _rr_varvalue_to_bytes(RR.VarValue(outer, "test.structure_field_added.Outer"), old)


def test_new_fields_read_as_null():
    v = _rr_varvalue_from_bytes(_old_value_bytes(), _node(_NEW)).data
    assert v.name == "n"
    assert v.tags is None
    assert v.inner is None
    assert v.inners[0].a == "x"
    assert v.inners[0].b is None
    assert v.extended["i"].data.b is None


def test_new_number_field_still_fails():
    with pytest.raises(RR.DataTypeException):
        _rr_varvalue_from_bytes(_old_value_bytes(), _node(_NEW_NUMBER))
