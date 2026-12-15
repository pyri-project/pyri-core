"""Values to payload files and back, with the pyri.plugins.database_value_format plugins.

Writing a value: the format with the highest priority (select_format) writes the parts; with verify, they are read
back and compared with the value (both packed as Robot Raconteur message elements). If the format fails, or the
value it reads back differs, rr-json is used instead, and if even that isn't exact, rr-binary (the packed value).
Each fallback is a warning."""

from typing import Dict, List, Optional, Tuple

import RobotRaconteur as RR

from pyri.plugins import database_value_format as dvf
from pyri.plugins.variable_format import VariableFormatContext

from ..database_formats import RR_BINARY, RR_JSON
from ..storage import _rr_varvalue_from_bytes, _rr_varvalue_to_bytes


class EncodedValue:
    __slots__ = ("format", "parts", "warnings")

    def __init__(self, format: dvf.DatabaseValueFormat, parts: Dict[str, dvf.DatabaseValuePart], warnings):
        self.format = format
        self.parts = parts
        self.warnings = warnings


class ValueCodec:
    def __init__(self, node, registry, formats: Dict[str, dvf.DatabaseValueFormat], options=None, check_datatype=None):
        self.node = node
        self.registry = registry
        self.formats = formats
        self.options = dict(options or {})
        self._check_datatype = check_datatype

    def context(self, device: str = ""):
        return VariableFormatContext(
            node=self.node,
            registry=self.registry,
            device=device,
            options=self.options,
            check_datatype=self._check_datatype,
        )

    def pack(self, value, datatype: str) -> bytes:
        return _rr_varvalue_to_bytes(RR.VarValue(value, datatype), self.node)

    def unpack(self, packed: bytes):
        """The value (as the bindings give it) of a packed varvalue"""
        return _rr_varvalue_from_bytes(packed, self.node).data

    def select(self, datatype: str, tags) -> List[str]:
        """The formats to try for a value, best first"""
        scored = []
        for fid, f in self.formats.items():
            try:
                r = f.factory.select_format(datatype, tuple(tags))
            except Exception:
                continue
            if r is None:
                continue
            fmt, priority = r
            if fmt in self.formats:
                scored.append((-int(priority), fmt))
        order = [fmt for _, fmt in sorted(set(scored))]
        for fallback in (RR_JSON, RR_BINARY):
            if fallback in order:
                order.remove(fallback)
            order.append(fallback)
        return order

    def encode(
        self, datatype: str, tags, packed: bytes, what: str, verify: bool = True, device: str = ""
    ) -> EncodedValue:
        """A stored value (packed) as payload parts. Raises ValueError only if not even rr-binary works"""
        value = self.unpack(packed)
        expected = self.pack(value, datatype) if verify else None
        warnings = []
        ctx = self.context(device)
        order = self.select(datatype, tags)
        for i, fid in enumerate(order):
            f = self.formats.get(fid)
            if f is None:
                continue
            try:
                parts = f.factory.export_value(fid, ctx, datatype, tuple(tags), value)
                if parts is None:
                    continue  # not for this value
                dvf.check_parts(parts)
                if verify:
                    back = f.factory.import_value(fid, ctx, {k: bytes(p.data) for k, p in parts.items()}, datatype)
                    if self.pack(back, datatype) != expected:
                        raise dvf.DatabaseValueFormatError("the value read back from the files differs")
            except Exception as e:
                nxt = next((o for o in order[i + 1 :] if o in self.formats), None)
                if nxt is not None:
                    warnings.append(f"{what}: format {fid} can't store the value exactly ({_short(e)}): using {nxt}")
                continue
            return EncodedValue(f, parts, warnings)
        raise ValueError(f"{what}: no format can store the value")

    def decode(self, format_id: str, parts: Dict[str, bytes], datatype: str, device: str = "") -> bytes:
        """The packed value of payload parts. Raises ValueError (missing plugin, invalid files)"""
        f = self.formats.get(format_id)
        if f is None:
            raise ValueError(f"the format {format_id!r} isn't installed")
        try:
            value = f.factory.import_value(format_id, self.context(device), parts, datatype)
        except (dvf.DatabaseValueFormatError, ValueError) as e:
            raise ValueError(f"{format_id}: {_short(e)}") from None
        except Exception as e:
            raise ValueError(f"{format_id}: reading the files failed: {_short(e)}") from None
        try:
            return self.pack(value, datatype)
        except Exception as e:
            raise ValueError(f"{format_id}: the value isn't a valid {datatype}: {_short(e)}") from None

    def repack(self, packed: Optional[bytes], datatype: str) -> Optional[bytes]:
        """A stored value packed again as datatype, to compare it with a decoded one"""
        if packed is None:
            return None
        return self.pack(self.unpack(packed), datatype)


def _short(e) -> str:
    lines = [x for x in str(e).splitlines() if x.strip()]
    return lines[-1] if lines else type(e).__name__


def tags_tuple(tags) -> Tuple[str, ...]:
    return tuple(sorted(tags))
