"""The PyRI variable storage: variable infos, string variables (procedures, user modules) and filters.

`VariableStore` is the interface the rest of pyri.client uses. `RRVariableStore` implements it as a Robot Raconteur
client of the variable storage service, found through the device manager. The methods are blocking. Tests use a fake
with the same methods (pyri.client.testing).
"""

import json
from dataclasses import dataclass, field
from typing import List, Optional, Protocol, Tuple

from .connection import DeviceManagerConnection, call_rr, datetime_utc_to_iso, identifier_to_dict
from .errors import InvalidArgument

__all__ = ["VariableInfo", "VariableStore", "RRVariableStore", "and_filter"]


@dataclass
class VariableInfo:
    """A variable's info, as the variable storage keeps it"""

    device: str
    name: str
    datatype: str
    tags: List[str] = field(default_factory=list)
    doc: str = ""
    updated_on: str = ""
    per_configuration: bool = False
    configuration: str = ""
    # The variable's uid: it stays the same when the variable is renamed or overwritten
    uid: str = ""
    # Where the value came from (such as the camera of an image), and the node that last changed the variable: each
    # {"name", "uuid"}, or None when unknown
    source: Optional[dict] = None
    updated_by: Optional[dict] = None

    def to_dict(self) -> dict:
        """{name, uid, datatype, doc, tags, per_configuration, configuration, updated_on, and source and updated_by
        when known}"""
        d = {
            "name": self.name,
            "uid": self.uid,
            "datatype": self.datatype,
            "doc": self.doc,
            "tags": list(self.tags),
            "per_configuration": self.per_configuration,
            "configuration": self.configuration,
            "updated_on": self.updated_on,
        }
        if self.source:
            d["source"] = dict(self.source)
        if self.updated_by:
            d["updated_by"] = dict(self.updated_by)
        return d


class VariableStore(Protocol):
    def query_variables_info(self, filter: dict) -> List[VariableInfo]: ...

    def get_variable(self, device: str, name: str) -> Tuple[object, VariableInfo]:
        """The value and info, read together. Raises VariableNotFound."""
        ...

    def get_variable_info_by_uid(self, uid: str) -> VariableInfo:
        """The info of the variable with a uid, whatever its name now. Raises VariableNotFound."""
        ...

    def add_string_variable(self, device: str, name: str, src: str, tags: List[str], doc: str) -> None:
        """Add a constant string variable, such as a procedure or a user module. Fails if it exists."""
        ...

    def set_string_variable(self, device: str, name: str, src: str) -> None: ...

    def rename_variable(self, device: str, name: str, new_name: str) -> None: ...

    def delete_variable(self, device: str, name: str) -> None: ...


def and_filter(base: dict, user) -> dict:
    """base AND a user's filter (a MongoDB-style query, as a dict or JSON text; None or {} for none)"""
    if user is None or user == {} or user == "":
        return base
    if isinstance(user, str):
        try:
            user = json.loads(user)
        except json.JSONDecodeError as e:
            raise InvalidArgument(f"filter is not valid JSON: {e}") from e
    if not isinstance(user, dict):
        raise InvalidArgument("filter must be a JSON object (a MongoDB-style query)")
    return {"$and": [base, user]}


class RRVariableStore:
    """The variable storage service, through the PyRI device manager"""

    def __init__(self, connection: DeviceManagerConnection):
        self.connection = connection

    def _client(self):
        return self.connection.client("variable_storage", "the PyRI variable storage")

    @staticmethod
    def info_from_rr(info) -> VariableInfo:
        """A tech.pyri.variable_storage.VariableInfo as a VariableInfo"""
        return VariableInfo(
            device=info.device,
            name=info.name,
            datatype=info.datatype,
            tags=list(info.tags or []),
            doc=info.doc or "",
            updated_on=datetime_utc_to_iso(info.updated_on),
            per_configuration=bool(info.per_configuration),
            configuration=info.configuration or "",
            uid=getattr(info, "uid", "") or "",
            source=identifier_to_dict(getattr(getattr(info, "source_info", None), "source", None)),
            updated_by=identifier_to_dict(getattr(info, "updated_by", None)),
        )

    def query_variables_info(self, filter: dict) -> List[VariableInfo]:
        c = self._client()
        infos = call_rr(lambda: c.query_variables_info(json.dumps(filter)))
        return [self.info_from_rr(i) for i in (infos or [])]

    def get_variable(self, device: str, name: str):
        c = self._client()
        v = call_rr(lambda: c.getf_variable(device, name))
        return v.value.data, self.info_from_rr(v.info)

    def get_variable_info_by_uid(self, uid: str) -> VariableInfo:
        c = self._client()
        return self.info_from_rr(call_rr(lambda: c.getf_variable_info_by_uid(uid)))

    def add_string_variable(self, device: str, name: str, src: str, tags: List[str], doc: str) -> None:
        import RobotRaconteur as RR
        from RobotRaconteur.Client import RRN
        from pyri.util.variable_storage import new_variable_definition

        c = self._client()
        d = new_variable_definition(
            RRN, c, device, name, "string", RR.VarValue(src, "string"), tags, persistence="const", doc=doc
        )
        call_rr(lambda: c.add_variable3(d, False))

    def set_string_variable(self, device: str, name: str, src: str) -> None:
        import RobotRaconteur as RR

        c = self._client()
        call_rr(lambda: c.setf_variable_value(device, name, RR.VarValue(src, "string")))

    def rename_variable(self, device: str, name: str, new_name: str) -> None:
        c = self._client()
        call_rr(lambda: c.rename_variable(device, name, new_name))

    def delete_variable(self, device: str, name: str) -> None:
        c = self._client()
        call_rr(lambda: c.delete_variable(device, name))
