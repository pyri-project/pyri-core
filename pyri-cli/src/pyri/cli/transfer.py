"""pyri-cli procedure export and import (or pyri-cli proc ...): procedures and user modules as files.

An export folder has one file per item, so it can be kept in git, edited and reviewed:

    procedures/<name>.py            a PyRI procedure
    procedures/<name>.blockly.json  a Blockly procedure
    user_modules/<name>.py          a user module
    pyri_export.json                the manifest: each item's tags and doc

Import reads the manifest when there is one. Without it (a folder made by hand), the items come from the file names,
with no extra tags.
"""

import ast
import json
import sys
from pathlib import Path
from typing import List, Optional

from pyri.util.procedures import check_procedure_name

MANIFEST = "pyri_export.json"
FORMAT = "pyri-export"
FORMAT_VERSION = 1

PROCEDURE_DEVICE = "procedure"
USER_MODULE_DEVICE = "user_module"
PROCEDURE_TAGS = {"pyri": "procedure:pyri", "blockly": "procedure:blockly"}
USER_MODULE_TAG = "user_module:python"
# The tags that say what an item is: export and import set them from the kind and language, not from the manifest
_TYPE_TAGS = set(PROCEDURE_TAGS.values()) | {USER_MODULE_TAG}

DEFAULT_DEVICE_MANAGER_URL = "rr+tcp://localhost:59902?service=device_manager"


class TransferError(Exception):
    pass


def _item_file(kind, name, language):
    if kind == "user_module":
        return f"user_modules/{name}.py"
    if language == "blockly":
        return f"procedures/{name}.blockly.json"
    return f"procedures/{name}.py"


def _query(var_storage, device, tags):
    return list(var_storage.query_variables_info(json.dumps({"device": device, "tags": {"$in": list(tags)}})))


def _selected(name, names):
    return not names or name in names


def export_items(
    var_storage,
    folder: Path,
    names: Optional[List[str]] = None,
    procedures: bool = True,
    user_modules: bool = True,
    force: bool = False,
    out=print,
):
    """Write procedures and user modules to folder. Returns the manifest items."""
    folder = Path(folder)
    if folder.exists() and any(folder.iterdir()) and not force:
        raise TransferError(f"{folder} is not empty: use --force to write into it")

    items = []
    if procedures:
        for info in _query(var_storage, PROCEDURE_DEVICE, PROCEDURE_TAGS.values()):
            if not _selected(info.name, names):
                continue
            tags = list(info.tags)
            language = "blockly" if PROCEDURE_TAGS["blockly"] in tags else "pyri"
            items.append(("procedure", info, language))
    if user_modules:
        for info in _query(var_storage, USER_MODULE_DEVICE, [USER_MODULE_TAG]):
            if _selected(info.name, names):
                items.append(("user_module", info, "python"))

    if names:
        missing = sorted(set(names) - {info.name for _, info, _ in items})
        if missing:
            raise TransferError(f"Not found: {', '.join(missing)}")

    manifest_items = []
    for kind, info, language in sorted(items, key=lambda i: (i[0], i[1].name)):
        device = PROCEDURE_DEVICE if kind == "procedure" else USER_MODULE_DEVICE
        value = var_storage.getf_variable_value(device, info.name).data
        rel = _item_file(kind, info.name, language)
        path = folder / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        if language == "blockly":
            # Pretty printed, so the file diffs well
            try:
                value = json.dumps(json.loads(value), indent=2) + "\n"
            except ValueError:
                pass
        path.write_text(value, encoding="utf-8", newline="\n")
        manifest_items.append(
            {
                "kind": kind,
                "name": info.name,
                "language": language,
                "file": rel,
                "tags": sorted(t for t in info.tags if t not in _TYPE_TAGS),
                "doc": info.doc or "",
            }
        )
        out(f"Exported {kind.replace('_', ' ')} {info.name} -> {rel}")

    folder.mkdir(parents=True, exist_ok=True)
    manifest = {"format": FORMAT, "version": FORMAT_VERSION, "items": manifest_items}
    (folder / MANIFEST).write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8", newline="\n")
    return manifest_items


def read_folder(folder: Path):
    """The items of an export folder: from its manifest, or from the file names"""
    folder = Path(folder)
    if not folder.is_dir():
        raise TransferError(f"{folder} is not a folder")
    manifest_path = folder / MANIFEST
    if manifest_path.is_file():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if manifest.get("format") != FORMAT:
            raise TransferError(f"{manifest_path} is not a PyRI export manifest")
        if manifest.get("version", 0) > FORMAT_VERSION:
            raise TransferError(f"{manifest_path} is from a newer PyRI (format version {manifest['version']})")
        return list(manifest["items"])

    items = []
    for p in sorted((folder / "procedures").glob("*")):
        if p.name.endswith(".blockly.json"):
            items.append({"kind": "procedure", "name": p.name[: -len(".blockly.json")], "language": "blockly"})
        elif p.suffix == ".py":
            items.append({"kind": "procedure", "name": p.stem, "language": "pyri"})
        else:
            continue
        items[-1]["file"] = f"procedures/{p.name}"
    for p in sorted((folder / "user_modules").glob("*.py")):
        items.append({"kind": "user_module", "name": p.stem, "language": "python", "file": f"user_modules/{p.name}"})
    if not items:
        raise TransferError(f"{folder} has no {MANIFEST}, procedures/ or user_modules/ files")
    return items


def check_item(item, src):
    """Check an item's name and source before importing it. Returns the source to store."""
    kind, name, language = item["kind"], item["name"], item.get("language")
    if kind == "procedure":
        check_procedure_name(name)
        if language == "pyri":
            try:
                tree = ast.parse(src)
            except SyntaxError as e:
                raise TransferError(f"Procedure {name}: syntax error on line {e.lineno}: {e.msg}") from None
            if not any(isinstance(n, ast.FunctionDef) and n.name == name for n in tree.body):
                raise TransferError(f"Procedure {name}: the source must define a function named {name}")
            return src
        if language == "blockly":
            try:
                doc = json.loads(src)
                blocks = doc["blocks"]["blocks"]
            except (ValueError, KeyError, TypeError):
                raise TransferError(f"Procedure {name}: not a Blockly workspace (JSON)") from None
            if not any(
                isinstance(b, dict)
                and b.get("type") in ("procedures_defnoreturn", "procedures_defreturn")
                and (b.get("fields") or {}).get("NAME") == name
                for b in blocks
            ):
                raise TransferError(f"Procedure {name}: the workspace must have a procedure block named {name}")
            # Stored compact, as the editors store it
            return json.dumps(doc)
        raise TransferError(f"Procedure {name}: unknown language {language!r}")
    if kind == "user_module":
        from pyri.user_module import is_valid_module_name

        if not is_valid_module_name(name):
            raise TransferError(
                f"User module {name!r}: invalid name, use lowercase letters, digits and _, starting with a letter"
            )
        try:
            ast.parse(src)
        except SyntaxError as e:
            raise TransferError(f"User module {name}: syntax error on line {e.lineno}: {e.msg}") from None
        return src
    raise TransferError(f"Unknown kind {kind!r} for {name}")


def _type_tag(item):
    if item["kind"] == "user_module":
        return USER_MODULE_TAG
    return PROCEDURE_TAGS[item["language"]]


def import_items(
    var_storage,
    folder: Path,
    names: Optional[List[str]] = None,
    procedures: bool = True,
    user_modules: bool = True,
    overwrite: bool = False,
    dry_run: bool = False,
    node=None,
    out=print,
):
    """Import the items of an export folder. Existing items are skipped, or with overwrite, their value and tags are
    replaced (they keep their uid). Returns (imported, skipped, failed) name lists; nothing is stored with dry_run."""
    from pyri.util.variable_storage import new_variable_definition

    if node is None:
        import RobotRaconteur as RR

        node = RR.RobotRaconteurNode.s

    folder = Path(folder)
    items = [
        i
        for i in read_folder(folder)
        if _selected(i["name"], names)
        and ((i["kind"] == "procedure" and procedures) or (i["kind"] == "user_module" and user_modules))
    ]
    if names:
        missing = sorted(set(names) - {i["name"] for i in items})
        if missing:
            raise TransferError(f"Not in {folder}: {', '.join(missing)}")

    imported, skipped, failed = [], [], []
    for item in items:
        kind, name = item["kind"], item["name"]
        label = f"{kind.replace('_', ' ')} {name}"
        device = PROCEDURE_DEVICE if kind == "procedure" else USER_MODULE_DEVICE
        try:
            src = (folder / item["file"]).read_text(encoding="utf-8")
            src = check_item(item, src)
            tags = [_type_tag(item)] + [t for t in item.get("tags", []) if t not in _TYPE_TAGS]
            exists = name in var_storage.getf_variable_names(device)
            if exists and not overwrite:
                out(f"Skipped {label}: it exists (use --overwrite to replace it)")
                skipped.append(name)
                continue
            if dry_run:
                out(f"Would {'replace' if exists else 'import'} {label}")
                imported.append(name)
                continue
            if exists:
                old_tags = list(var_storage.getf_variable_tags(device, name))
                if any(t in _TYPE_TAGS and t != tags[0] for t in old_tags):
                    raise TransferError(f"{label} exists as another kind ({', '.join(old_tags)})")
                var_storage.setf_variable_value(device, name, _string_value(src))
                var_storage.update_variable_tags(device, name, [t for t in old_tags if t not in tags], [])
                _add_tags(var_storage, device, name, [t for t in tags if t not in old_tags], label, out)
                out(f"Replaced {label}")
            else:
                var_storage.add_variable3(
                    new_variable_definition(
                        node,
                        var_storage,
                        device,
                        name,
                        "string",
                        src,
                        tags[:1],
                        persistence="const",
                        doc=item.get("doc") or ("User defined procedure" if kind == "procedure" else "User module"),
                    ),
                    False,
                )
                _add_tags(var_storage, device, name, tags[1:], label, out)
                out(f"Imported {label}")
            imported.append(name)
        except Exception as e:
            out(f"Failed {label}: {e}")
            failed.append(name)
    return imported, skipped, failed


def _add_tags(var_storage, device, name, tags, label, out):
    """Add the exported tags one at a time: a tag the target system doesn't define is left out with a warning,
    rather than failing the item"""
    for tag in tags:
        try:
            var_storage.update_variable_tags(device, name, [], [tag])
        except Exception as e:
            out(f"Warning: {label}: tag {tag} not added: {e}")


def _string_value(src):
    import RobotRaconteur as RR

    return RR.VarValue(src, "string")


def connect_variable_storage(device_manager_url, timeout=10):
    """The variable storage client, found through the device manager"""
    from pyri.device_manager_client import DeviceManagerClient

    d = DeviceManagerClient(device_manager_url, autoconnect=False)
    d.refresh_devices(timeout)
    d.connect_device("variable_storage")
    try:
        return d.get_device_client("variable_storage", timeout)
    except Exception as e:
        raise TransferError(f"Could not connect to the variable storage through {device_manager_url}: {e}") from None


def add_arguments(subparsers):
    proc = subparsers.add_parser(
        "procedure", aliases=["proc"], help="Export and import procedures and user modules as a folder of files"
    )
    sub = proc.add_subparsers(dest="procedure_command", required=True)

    def common(p):
        p.add_argument("folder", help="The export folder")
        p.add_argument(
            "--device-manager-url",
            default=DEFAULT_DEVICE_MANAGER_URL,
            help=f"Robot Raconteur URL of the device manager (default {DEFAULT_DEVICE_MANAGER_URL})",
        )
        p.add_argument("--name", action="append", default=None, help="Only this procedure or module (repeatable)")
        only = p.add_mutually_exclusive_group()
        only.add_argument("--procedures", action="store_true", help="Only procedures")
        only.add_argument("--user-modules", action="store_true", help="Only user modules")
        p.add_argument("--timeout", type=float, default=10, help="Connection timeout in seconds (default 10)")

    e = sub.add_parser("export", help="Export procedures and user modules to a folder of files")
    common(e)
    e.add_argument("--force", action="store_true", help="Write into a folder that isn't empty")

    i = sub.add_parser("import", help="Import procedures and user modules from a folder of files")
    common(i)
    i.add_argument("--overwrite", action="store_true", help="Replace procedures and modules that exist")
    i.add_argument("--dry-run", action="store_true", help="Check the files and show what would be imported")


def main(args, var_storage=None):
    """Run export or import. var_storage: a client to use instead of connecting (for tests). Returns the exit code."""
    procedures = not args.user_modules
    user_modules = not args.procedures
    try:
        if var_storage is None:
            import RobotRaconteur as RR

            with RR.ClientNodeSetup(argv=[]):
                return _run(
                    args, connect_variable_storage(args.device_manager_url, args.timeout), procedures, user_modules
                )
        return _run(args, var_storage, procedures, user_modules)
    except TransferError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1


def _run(args, var_storage, procedures, user_modules):
    if args.procedure_command == "export":
        items = export_items(var_storage, Path(args.folder), args.name, procedures, user_modules, args.force)
        print(f"Exported {len(items)} item(s) to {args.folder}")
        return 0
    imported, skipped, failed = import_items(
        var_storage, Path(args.folder), args.name, procedures, user_modules, args.overwrite, args.dry_run
    )
    verb = "Would import" if args.dry_run else "Imported"
    print(f"{verb} {len(imported)}, skipped {len(skipped)}, failed {len(failed)}")
    return 1 if failed else 0
