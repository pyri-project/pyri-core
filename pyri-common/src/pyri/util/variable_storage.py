"""Helpers for clients of the variable storage service (tech.pyri.variable_storage).

They work in services (CPython) and in the WebUI (Pyodide): node is the Robot Raconteur node (RRN in the browser) and
client the variable storage client object, used to look up the service's types.
"""

from typing import Any, Iterable, Optional

import RobotRaconteur as RR

_PERSISTENCE = {"temporary": 0, "normal": 1, "persistent": 2, "const": 3}
_PROTECTION = {"private": 0, "read_only": 1, "read_write": 2}


def new_variable_definition(
    node,
    client,
    device: str,
    name: str,
    datatype: str,
    value: Any,
    tags: Iterable[str] = (),
    persistence="normal",
    reset_value: Any = None,
    default_protection="read_write",
    doc: str = "",
    per_configuration: bool = False,
    extended: Optional[dict] = None,
    uid: str = "",
    source_info=None,
):
    """A tech.pyri.variable_storage.VariableDefinition, for add_variable3 and add_variables.

    value and reset_value are RR.VarValue, or plain data that is wrapped with datatype. reset_value defaults to
    value. persistence and default_protection are names ("normal", "read_write", ...) or numbers. uid is "" for a new
    random uid, or the uid to give the variable (see VariableDefinition in tech.pyri.variable_storage). source_info is
    where the value came from (com.robotraconteur.sensordata.SensorDataSourceInfo), or None, for a value without a
    sensor data header: the service takes a header's source from the value itself."""
    d = node.NewStructure("tech.pyri.variable_storage.VariableDefinition", client)
    d.device = device
    d.name = name
    d.datatype = datatype
    d.value = _varvalue(value, datatype)
    d.reset_value = _varvalue(reset_value, datatype) if reset_value is not None else d.value
    d.tags = list(tags) if tags is not None else []
    d.persistence = _PERSISTENCE[persistence] if isinstance(persistence, str) else int(persistence)
    d.default_protection = (
        _PROTECTION[default_protection] if isinstance(default_protection, str) else int(default_protection)
    )
    d.doc = doc or ""
    d.per_configuration = bool(per_configuration)
    d.extended = dict(extended) if extended else {}
    d.uid = uid or ""
    d.source_info = source_info
    return d


def _varvalue(value, datatype):
    if isinstance(value, RR.VarValue):
        return value
    return RR.VarValue(value, datatype)
