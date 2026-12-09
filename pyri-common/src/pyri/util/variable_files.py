"""Files of variables, as the variable storage service exports and imports them (tech.pyri.variable_storage
export_variables and import_variables).

A file is sent in parts (VariableFilePart) through a generator, so no message is large. The first part has the
file's info (VariableFileInfo: filename, format, mime_type, total_size); data_offset is the number of bytes sent
before the part. A file of 0 bytes is one part with no data.

Export, in a client:

    data, info = receive_file(var_storage.export_variables("globals", ["x", "y"], "rr-json", {}))

Import:

    result = send_file(node, var_storage, var_storage.import_variables("globals", "", "", [], False, True, {}),
                       data, "values.json")

The WebUI uses the async versions of the generator calls with split_parts, make_part and PartAssembler directly.
Also helpers that the clients share for their import and export dialogs. Works in CPython and in Pyodide.
"""

import re
from typing import Iterator, List, Optional, Tuple

import numpy as np

CHUNK_SIZE = 256 * 1024
# The largest part the service accepts
MAX_PART_SIZE = 1024 * 1024

VARIABLE_NAME_RE = re.compile(r"^[a-zA-Z](?:\w*[a-zA-Z0-9])?$")

FILE_PART_TYPE = "tech.pyri.variable_storage.VariableFilePart"
FILE_INFO_TYPE = "tech.pyri.variable_storage.VariableFileInfo"


def split_parts(data: bytes, chunk_size: int = CHUNK_SIZE) -> Iterator[Tuple[int, bytes]]:
    """(data_offset, chunk) for each part of data. Empty data is one empty part"""
    if len(data) == 0:
        yield 0, b""
        return
    for off in range(0, len(data), chunk_size):
        yield off, data[off : off + chunk_size]


def new_file_info(node, client, filename: str, format: str, mime_type: str, total_size: int):
    info = node.NewStructure(FILE_INFO_TYPE, client) if client is not None else node.NewStructure(FILE_INFO_TYPE)
    info.filename = filename or ""
    info.format = format or ""
    info.mime_type = mime_type or ""
    info.total_size = int(total_size)
    info.extended = {}
    return info


def make_part(node, client, offset: int, chunk: bytes, info=None):
    """A VariableFilePart. info (a VariableFileInfo) is given for the first part only"""
    p = node.NewStructure(FILE_PART_TYPE, client) if client is not None else node.NewStructure(FILE_PART_TYPE)
    p.info = info
    p.data_offset = int(offset)
    p.data = np.frombuffer(bytes(chunk), dtype=np.uint8)
    return p


def _part_bytes(data) -> bytes:
    if data is None:
        return b""
    if isinstance(data, (bytes, bytearray, memoryview)):
        return bytes(data)
    return np.asarray(data, dtype=np.uint8).tobytes()


class PartAssembler:
    """Collects the parts of a file, checking that they arrive in order. Raises ValueError for a bad part"""

    def __init__(self, max_size: Optional[int] = None, max_part_size: Optional[int] = None):
        self.info = None
        self.max_size = max_size
        self.max_part_size = max_part_size
        self._data = bytearray()

    @property
    def received(self) -> int:
        return len(self._data)

    @property
    def total_size(self) -> int:
        return int(self.info.total_size) if self.info is not None else 0

    @property
    def complete(self) -> bool:
        return self.info is not None and len(self._data) >= self.total_size

    def add(self, part) -> None:
        if self.info is None:
            if part.info is None:
                raise ValueError("the first part of a file must have its info")
            self.info = part.info
            if self.max_size is not None and self.total_size > self.max_size:
                raise ValueError(f"the file is {self.total_size} bytes, more than the {self.max_size} allowed")
        elif self.complete:
            raise ValueError("a part after the end of the file")
        if int(part.data_offset) != len(self._data):
            raise ValueError(f"a part at offset {int(part.data_offset)}, expected {len(self._data)}")
        b = _part_bytes(part.data)
        if self.max_part_size is not None and len(b) > self.max_part_size:
            raise ValueError(f"a part of {len(b)} bytes, more than the {self.max_part_size} allowed")
        if len(self._data) + len(b) > self.total_size:
            raise ValueError(f"more than the {self.total_size} bytes of the file")
        self._data += b

    def bytes(self) -> bytes:
        if not self.complete:
            raise ValueError(f"the file is incomplete: {len(self._data)} of {self.total_size} bytes")
        return bytes(self._data)


def receive_file(gen) -> Tuple[bytes, object]:
    """(data, VariableFileInfo) from an export_variables generator (synchronous client)"""
    import RobotRaconteur as RR

    asm = PartAssembler()
    try:
        while True:
            asm.add(gen.Next())
    except RR.StopIterationException:
        pass
    finally:
        try:
            gen.Close()
        except Exception:
            pass
    return asm.bytes(), asm.info


def send_file(
    node,
    client,
    gen,
    data: bytes,
    filename: str,
    format: str = "",
    mime_type: str = "",
    chunk_size: int = CHUNK_SIZE,
    progress=None,
):
    """Send a file to an import_variables generator (synchronous client), and return the VariableImportResult"""
    result = None
    try:
        for off, chunk in split_parts(data, chunk_size):
            info = new_file_info(node, client, filename, format, mime_type, len(data)) if off == 0 else None
            result = gen.Next(make_part(node, client, off, chunk, info))
            if progress is not None:
                progress(off + len(chunk), len(data))
    finally:
        try:
            gen.Close()
        except Exception:
            pass
    return result


# --- Helpers for import and export dialogs. formats are VariableFormatInfo structures (or anything with the same
# attributes)


def file_extension(filename: str) -> str:
    """The extension of a file name, lowercase with the dot, or "" """
    base = re.split(r"[\\/]", filename or "")[-1]
    i = base.rfind(".")
    return base[i:].lower() if i > 0 else ""


def format_for_filename(filename: str, formats, can_import: Optional[bool] = None) -> Optional[str]:
    """The id of the first format whose extensions include the file's, or None"""
    ext = file_extension(filename)
    if not ext:
        return None
    for f in formats:
        if can_import is not None and bool(f.can_import) != can_import:
            continue
        if ext in [e.lower() for e in f.extensions]:
            return f.format
    return None


def name_from_filename(filename: str) -> str:
    """A variable name from a file name: its stem, with characters that aren't allowed changed to "_", or "" """
    base = re.split(r"[\\/]", filename or "")[-1]
    i = base.rfind(".")
    stem = base[:i] if i > 0 else base
    name = re.sub(r"\W", "_", stem)
    name = re.sub(r"^[^a-zA-Z]+", "", name)
    name = re.sub(r"_+$", "", name)
    return name if VARIABLE_NAME_RE.match(name) else ""


def default_export_filename(device: str, names: List[str], extension: str) -> str:
    """The suggested file name for exporting variables: the variable's name for one, else the device's"""
    stem = names[0] if len(names) == 1 else (device or "variables")
    return stem + (extension or "")


def accept_attribute(formats) -> str:
    """The extensions and MIME types of the formats that can import, for a file input's accept attribute"""
    out = []
    for f in formats:
        if not f.can_import:
            continue
        for e in list(f.extensions) + [f.mime_type]:
            if e and e not in out:
                out.append(e)
    return ",".join(out)


_ACTION_TEXT = {
    True: {"add": "Would add", "overwrite": "Would replace", "skip": "Would skip", "error": "Error"},
    False: {"add": "Added", "overwrite": "Replaced", "skip": "Skipped", "error": "Error"},
}


def import_summary_lines(result) -> List[str]:
    """One line per variable of a VariableImportResult, such as "Added x (double[])", with its message"""
    lines = []
    texts = _ACTION_TEXT[bool(result.dry_run)]
    for item in result.items or []:
        line = f"{texts.get(item.action, item.action)} {item.name or '(no name)'}"
        if item.datatype:
            line += f" ({item.datatype})"
        if item.message:
            line += f": {item.message}"
        lines.append(line)
    return lines


def import_summary(result) -> str:
    """A summary of a VariableImportResult for the user"""
    counts = {}
    for item in result.items or []:
        counts[item.action] = counts.get(item.action, 0) + 1
    texts = _ACTION_TEXT[bool(result.dry_run)]
    head = ", ".join(
        f"{texts[a].lower() if a != 'error' else 'errors'}: {counts[a]}"
        for a in ("add", "overwrite", "skip", "error")
        if counts.get(a)
    )
    return "\n".join(([head[0].upper() + head[1:]] if head else []) + import_summary_lines(result))


# --- Import options and the facts the service reports about a file

PERSISTENCE_NAMES = ["temporary", "normal", "persistent", "const"]
PROTECTION_NAMES = ["private", "read_only", "read_write"]

# Keys of VariableImportResult.extended (string values "true"/"false"), set by the dry run:
# the file is a map of variables (varvalue{string}) without PyRI's export metadata: the "split" option chooses one
# variable per entry (the default) or one varvalue{string} variable
FILE_IS_MAP = "map"
# the file doesn't give the datatype (such as plain JSON without $type): import with a datatype
FILE_NEEDS_DATATYPE = "needs_datatype"
# the file has PyRI's variable metadata (doc, tags, persistence, protection); "false" for a file from elsewhere
FILE_HAS_METADATA = "metadata"


def import_options(
    split: Optional[bool] = None,
    doc: Optional[str] = None,
    tags: Optional[List[str]] = None,
    persistence: Optional[str] = None,
    default_protection: Optional[str] = None,
) -> dict:
    """The options of import_variables (varvalue{string}), leaving out the ones that are None.

    split: for a map of variables without PyRI's export metadata, one variable per entry (True, the default) or one
    varvalue{string} variable. doc, tags, persistence ("temporary", "normal", "persistent") and default_protection
    ("private", "read_only", "read_write"): replace what the file says (or the defaults), for every imported variable
    """
    import RobotRaconteur as RR

    out = {}
    if split is not None:
        out["split"] = RR.VarValue(bool(split), "bool")
    if doc is not None:
        out["doc"] = RR.VarValue(str(doc), "string")
    if tags is not None:
        out["tags"] = RR.VarValue([str(t) for t in tags], "string{list}")
    if persistence:
        out["persistence"] = RR.VarValue(str(persistence), "string")
    if default_protection:
        out["default_protection"] = RR.VarValue(str(default_protection), "string")
    return out


def plain_option(v):
    """An option's value without its VarValue: a 1-element array as its element, an array as a list"""
    if hasattr(v, "datatype") and hasattr(v, "data"):
        v = v.data
    if isinstance(v, np.ndarray):
        return v.reshape(-1)[0].item() if v.size == 1 else v.tolist()
    if isinstance(v, np.generic):
        return v.item()
    return v


def result_flags(result) -> dict:
    """VariableImportResult.extended as {key: bool} (the FILE_* keys)"""
    out = {}
    for k, v in dict(getattr(result, "extended", None) or {}).items():
        v = plain_option(v)
        out[k] = v if isinstance(v, bool) else str(v).lower() == "true"
    return out


def parse_tags(text: str) -> List[str]:
    """Tags typed by the user, separated by commas or spaces"""
    return [t for t in re.split(r"[,\s]+", text or "") if t]
