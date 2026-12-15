"""Database trees: the variable database as a folder of files, for git (see doc/database_tree.md).

    pyri_database.json                      the database's metadata, the export options, the plugins it needs
    .gitattributes
    variables/<device>/<name>.meta.json     a variable: its metadata, tags, configuration values' metadata
    variables/<device>/<name>.<ext>         its value ("main" part), and <name>.<part>.<ext> for other parts
    variables/<device>/<name>.reset.<ext>   its reset value, when it differs from the value
    variables/<device>/<name>.config.<configuration>[.reset][.<part>].<ext>   a per-configuration variable's values
    configurations/<name>.meta.json
    tag_categories/<category>.meta.json     a tag category, with its tag definitions

This module has what the clients and the service share: the file names, JSON writing, reading a tree from a folder
or a zip, and writing it to a folder. A tree is a dict {path: bytes}, with "/" in paths. Works without the database.
"""

import io
import json
import os
import posixpath
import re
import zipfile
from pathlib import Path
from typing import Dict, Iterable, List, NamedTuple, Optional

TREE_FORMAT = "pyri-database-tree"
TREE_FORMAT_VERSION = 1

ROOT_FILE = "pyri_database.json"
GITATTRIBUTES = ".gitattributes"
VARIABLES_DIR = "variables"
CONFIGURATIONS_DIR = "configurations"
TAG_CATEGORIES_DIR = "tag_categories"
TABLE_DIRS = (VARIABLES_DIR, CONFIGURATIONS_DIR, TAG_CATEGORIES_DIR)
ROOT_FILES = (ROOT_FILE, GITATTRIBUTES)
META_SUFFIX = ".meta.json"

# The default array length above which Robot Raconteur JSON writes numbers as base64: joint vectors and poses stay
# readable (and diff well), images and point clouds are one line
DEFAULT_B64_THRESHOLD = 128

# The largest tree a service sends or accepts by default
DEFAULT_MAX_TREE_SIZE = 1024 * 1024 * 1024

_SAFE_CHARS = re.compile(r"[A-Za-z0-9_.\-]")


class DatabaseTreeError(ValueError):
    """A tree (or a file in it) isn't valid. The message is shown to the user"""


def dumps(obj) -> bytes:
    """obj as JSON for a tree: one value per line with no indentation (so git diffs show the values that changed),
    and a newline at the end. Keys keep their order"""
    return (json.dumps(obj, indent=0, ensure_ascii=False, allow_nan=False, separators=(",", ": ")) + "\n").encode(
        "utf-8"
    )


def loads(data: bytes, what: str):
    """A JSON file of a tree. Raises DatabaseTreeError"""
    try:
        return json.loads(bytes(data).decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as e:
        raise DatabaseTreeError(f"{what}: not valid JSON: {e}") from None


def escape_name(name: str, extra: str = "") -> str:
    """name as a file name: characters other than letters, digits, "_", "." and "-" (and any in extra), and a leading
    ".", are percent-encoded (UTF-8), so any device name makes a valid, portable file name"""
    if not name:
        return "%"
    out = []
    for i, c in enumerate(name):
        if _SAFE_CHARS.match(c) and c not in extra and not (i == 0 and c == "."):
            out.append(c)
        else:
            out.extend(f"%{b:02X}" for b in c.encode("utf-8"))
    return "".join(out)


def unescape_name(s: str) -> str:
    if s == "%":
        return ""
    b = bytearray()
    i = 0
    while i < len(s):
        if s[i] == "%" and i + 2 < len(s) and re.match(r"[0-9A-Fa-f]{2}", s[i + 1 : i + 3]):
            b.append(int(s[i + 1 : i + 3], 16))
            i += 3
        else:
            b.extend(s[i].encode("utf-8"))
            i += 1
    return b.decode("utf-8", errors="replace")


def is_managed(path: str) -> bool:
    """True if path (relative, with "/") belongs to the tree: the root files and everything in the table folders.
    Other files of a folder (README.md, .git, ...) are left alone"""
    return path in ROOT_FILES or path.split("/", 1)[0] in TABLE_DIRS


def check_path(path: str) -> str:
    """path, checked: relative, "/" separated, no "." or ".." parts. Raises DatabaseTreeError"""
    if not isinstance(path, str) or not path or "\\" in path or path.startswith("/") or "\0" in path:
        raise DatabaseTreeError(f"invalid path in the tree: {path!r}")
    parts = path.split("/")
    if any(p in ("", ".", "..") for p in parts) or re.match(r"^[A-Za-z]:", parts[0]):
        raise DatabaseTreeError(f"invalid path in the tree: {path!r}")
    return path


def read_folder(folder) -> Dict[str, bytes]:
    """The tree in a folder: the files that belong to it (is_managed)"""
    folder = Path(folder)
    if not folder.is_dir():
        raise DatabaseTreeError(f"{folder} is not a folder")
    tree = {}
    for name in ROOT_FILES:
        p = folder / name
        if p.is_file():
            tree[name] = p.read_bytes()
    for d in TABLE_DIRS:
        base = folder / d
        if not base.is_dir():
            continue
        for root, dirs, files in os.walk(base):
            dirs.sort()
            for f in sorted(files):
                p = Path(root) / f
                rel = p.relative_to(folder).as_posix()
                tree[rel] = p.read_bytes()
    if ROOT_FILE not in tree:
        raise DatabaseTreeError(f"{folder} has no {ROOT_FILE}: it isn't a PyRI database tree")
    return tree


def read_zip(data, max_size: Optional[int] = None) -> Dict[str, bytes]:
    """The tree in a zip file (bytes, a path, or a file object). Files outside the tree are ignored. A tree in a
    single top folder (as git archive --prefix and GitHub downloads make) is read from that folder"""
    if isinstance(data, (bytes, bytearray)):
        data = io.BytesIO(data)
    try:
        zf = zipfile.ZipFile(data)
    except zipfile.BadZipFile as e:
        raise DatabaseTreeError(f"not a zip file: {e}") from None
    with zf:
        names = [i for i in zf.infolist() if not i.is_dir()]
        prefix = ""
        if not any(i.filename == ROOT_FILE for i in names):
            roots = [i.filename for i in names if i.filename.endswith("/" + ROOT_FILE)]
            roots = [r for r in roots if r.count("/") == 1]
            if len(roots) == 1:
                prefix = roots[0][: -len(ROOT_FILE)]
        total = 0
        tree = {}
        for i in names:
            if not i.filename.startswith(prefix):
                continue
            rel = i.filename[len(prefix) :]
            if not is_managed(rel):
                continue
            check_path(rel)
            total += i.file_size
            if max_size is not None and total > max_size:
                raise DatabaseTreeError(f"the tree is more than the {max_size} bytes allowed")
            tree[rel] = zf.read(i)
    if ROOT_FILE not in tree:
        raise DatabaseTreeError(f"the zip file has no {ROOT_FILE}: it isn't a PyRI database tree")
    return tree


def write_zip(tree: Dict[str, bytes], f) -> None:
    """Write the tree to f (a path or a binary file object) as a zip. Files are sorted, with a fixed time, so the same
    tree makes the same zip"""
    with zipfile.ZipFile(f, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(tree):
            info = zipfile.ZipInfo(check_path(path), date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            zf.writestr(info, tree[path])


def zip_bytes(tree: Dict[str, bytes]) -> bytes:
    b = io.BytesIO()
    write_zip(tree, b)
    return b.getvalue()


class SyncResult(NamedTuple):
    added: List[str]
    changed: List[str]
    deleted: List[str]

    @property
    def count(self) -> int:
        return len(self.added) + len(self.changed) + len(self.deleted)


def sync_folder(folder, tree: Dict[str, bytes]) -> SyncResult:
    """Make the tree's files in folder match tree: write the files that are new or changed (and only those), and
    delete the files of the table folders that tree doesn't have, with the folders left empty. Other files are left
    alone"""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    old = {}
    try:
        old = read_folder(folder)
    except DatabaseTreeError:
        # A new folder (no root file yet): read what is there anyway
        for name in ROOT_FILES:
            if (folder / name).is_file():
                old[name] = (folder / name).read_bytes()
        for d in TABLE_DIRS:
            for p in sorted((folder / d).rglob("*")) if (folder / d).is_dir() else []:
                if p.is_file():
                    old[p.relative_to(folder).as_posix()] = p.read_bytes()
    added, changed, deleted = [], [], []
    for path in sorted(tree):
        check_path(path)
        if not is_managed(path):
            raise DatabaseTreeError(f"{path} isn't part of a database tree")
        data = tree[path]
        if path in old:
            if old[path] == data:
                continue
            changed.append(path)
        else:
            added.append(path)
        p = folder / path
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(p.name + ".pyri-tmp")
        tmp.write_bytes(data)
        os.replace(tmp, p)
    for path in sorted(set(old) - set(tree)):
        (folder / path).unlink()
        deleted.append(path)
    # Remove the table folders' empty folders, deepest first
    for d in TABLE_DIRS:
        base = folder / d
        if not base.is_dir():
            continue
        for root, dirs, files in sorted(os.walk(base), key=lambda x: -len(x[0])):
            if not os.listdir(root):
                os.rmdir(root)
    return SyncResult(added, changed, deleted)


LFS_POINTER_PREFIX = b"version https://git-lfs.github.com/spec/v1\n"


def check_lfs_pointers(tree: Dict[str, bytes]) -> None:
    """Raises DatabaseTreeError if files of the tree are git LFS pointers instead of their content: a tree stored
    with git LFS, read without git-lfs (or before git lfs pull)"""
    pointers = sorted(p for p, data in tree.items() if len(data) < 1024 and bytes(data).startswith(LFS_POINTER_PREFIX))
    if pointers:
        raise DatabaseTreeError(
            f"{len(pointers)} file(s) are git LFS pointers, not their content (such as {pointers[0]}): the tree was "
            "stored with git LFS. Install git-lfs (and run git lfs pull in a working copy)"
        )


def gitattributes(binary_extensions: Iterable[str], lfs: bool = False) -> bytes:
    """The .gitattributes of a tree: no line ending conversion (payloads are stored byte for byte), and the binary
    payloads marked binary, or stored with git LFS"""
    lines = [
        "# Written by PyRI: database tree files are stored exactly, without line ending conversion",
        "* -text",
    ]
    for ext in sorted(set(binary_extensions)):
        pattern = f"*{ext}"
        lines.append(f"{pattern} filter=lfs diff=lfs merge=lfs -text" if lfs else f"{pattern} binary")
    return ("\n".join(lines) + "\n").encode("utf-8")


# JSON Schemas (draft 2020-12) of the tree's JSON files, in database_tree_schemas/, for tools that write trees
SCHEMA_KINDS = ("root", "variable", "configuration", "tag_category")


def schema(kind: str) -> dict:
    """The JSON Schema of a kind of file: one of SCHEMA_KINDS"""
    from importlib import resources

    if kind not in SCHEMA_KINDS:
        raise ValueError(f"No schema {kind!r}: one of {', '.join(SCHEMA_KINDS)}")
    return json.loads(resources.files(__package__).joinpath("database_tree_schemas", f"{kind}.schema.json").read_text())


def schema_kind(path: str) -> Optional[str]:
    """The schema kind of a tree path (pyri_database.json or a meta file), or None for a payload file"""
    if path == ROOT_FILE:
        return "root"
    if not path.endswith(META_SUFFIX):
        return None
    return {VARIABLES_DIR: "variable", CONFIGURATIONS_DIR: "configuration", TAG_CATEGORIES_DIR: "tag_category"}.get(
        path.split("/", 1)[0]
    )


def entry_paths(tree: Dict[str, bytes]) -> List[str]:
    """The meta files of a tree's entries"""
    return sorted(p for p in tree if p.endswith(META_SUFFIX) and p.split("/", 1)[0] in TABLE_DIRS)


def entry_files(meta_path: str, meta: dict) -> List[str]:
    """The paths of an entry's files: the meta file, and the payload files its meta lists"""
    folder = posixpath.dirname(meta_path)
    files = [meta_path]

    def add_payload(p):
        if isinstance(p, dict):
            for f in (p.get("files") or {}).values():
                if isinstance(f, str):
                    files.append(posixpath.join(folder, f))
            add_payload(p.get("reset"))

    add_payload(meta.get("payload"))
    for c in (meta.get("configurations") or {}).values():
        if isinstance(c, dict):
            add_payload(c.get("payload"))
    return files


def selected(meta_path: str, device: str, name: str, select: Iterable[str]) -> bool:
    """True if an entry matches the selection: empty selects everything; otherwise any of a path or path prefix
    ("variables/procedure/", "variables/globals/x.meta.json"), a glob on the path ("variables/*/pose*"), or
    "device/name" for a variable ("globals/x", or "globals/" for a whole device)"""
    import fnmatch

    select = [s for s in select or [] if s]
    if not select:
        return True
    for s in select:
        if meta_path == s or (s.endswith("/") and meta_path.startswith(s)):
            return True
        if meta_path.startswith(s.rstrip("/") + "/"):
            return True
        if any(c in s for c in "*?[") and fnmatch.fnmatchcase(meta_path, s):
            return True
        if meta_path.startswith(VARIABLES_DIR + "/") and device is not None:
            dev, _, n = s.rpartition("/")
            if dev and (n == name or n == "") and dev == device:
                return True
            if dev and any(c in s for c in "*?[") and fnmatch.fnmatchcase(f"{device}/{name}", s):
                return True
    return False
