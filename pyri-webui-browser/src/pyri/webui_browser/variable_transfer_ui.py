"""The WebUI's dialogs for exporting variables to a file and importing them from one.

The variable storage service converts (export_variables and import_variables, with the formats of its
pyri.plugins.variable_format plugins); the file travels in parts through the generators. The file is saved and
opened through the core (save_file, open_file), so a host such as the VS Code extension can use its own dialogs.
"""

import traceback

import RobotRaconteur as RR
from RobotRaconteur.Client import RRN

from pyri.util.variable_files import (
    FILE_HAS_METADATA,
    FILE_IS_MAP,
    FILE_NEEDS_DATATYPE,
    PartAssembler,
    accept_attribute,
    default_export_filename,
    file_extension,
    format_for_filename,
    import_options,
    import_summary,
    make_part,
    name_from_filename,
    new_file_info,
    parse_tags,
    result_flags,
    split_parts,
)

from . import dialogs

TOO_OLD = "The variable storage service is too old to import and export files: update PyRI"


def _storage(core):
    return core.device_manager.get_device_subscription("variable_storage").GetDefaultClient()


def _last_line(e):
    lines = [x for x in str(e).splitlines() if x.strip()]
    return lines[-1] if lines else type(e).__name__


async def _close(gen):
    try:
        await gen.AsyncClose(None)
    except Exception:
        pass


async def export_file(db, device, names, fmt, options=None):
    """(data, VariableFileInfo) of export_variables"""
    gen = await db.async_export_variables(device, list(names), fmt, options or {}, None)
    asm = PartAssembler()
    try:
        while True:
            asm.add(await gen.AsyncNext(None, None))
    except RR.StopIterationException:
        pass
    finally:
        await _close(gen)
    return asm.bytes(), asm.info


async def import_file(
    db, device, data, filename, fmt, name="", datatype="", select=(), overwrite=False, dry_run=False, options=None
):
    """The VariableImportResult of import_variables. options: import_options(...)"""
    gen = await db.async_import_variables(device, name, datatype, list(select), overwrite, dry_run, options or {}, None)
    res = None
    try:
        for off, chunk in split_parts(data):
            info = new_file_info(RRN, db, filename, fmt, "", len(data)) if off == 0 else None
            res = await gen.AsyncNext(make_part(RRN, db, off, chunk, info), None)
    finally:
        await _close(gen)
    return res


async def export_variables_dialog(core, device, names, datatypes):
    """Ask for the format and file name, and save the variables (names; empty for every variable of device).
    datatypes: the datatypes of the variables, to offer only the formats that can hold them"""
    try:
        db = _storage(core)
        if not hasattr(db, "async_export_variables"):
            await dialogs.alert(TOO_OLD)
            return
        formats = list(await db.async_getf_variable_formats(sorted(set(datatypes)), None))
        if not formats:
            await dialogs.alert("No file format can hold these variables together: export them one at a time")
            return
        by_id = {f.format: f for f in formats}
        fmt = "rr-json" if "rr-json" in by_id else formats[0].format
        what = ", ".join(names) if 0 < len(names) <= 5 else (f"{len(names)} variables" if names else f"all {device}")
        values = {"format": fmt, "filename": default_export_filename(device, list(names), by_id[fmt].extensions[0])}
        error = None
        while True:
            values = await dialogs.form(
                f"Export {what} to a file",
                [
                    {
                        "name": "format",
                        "label": "Format",
                        "type": "select",
                        "value": values["format"],
                        "options": [(f.format, f.display_name) for f in formats],
                        "help": "Robot Raconteur JSON (base64 numbers) keeps every bit of the numbers",
                    },
                    {"name": "filename", "label": "File name", "value": values["filename"]},
                ],
                error=error,
            )
            if values is None:
                return
            info = by_id[values["format"]]
            filename = values["filename"].strip() or default_export_filename(device, list(names), "")
            exts = [e.lower() for e in info.extensions]
            if exts and file_extension(filename) not in exts:
                stem = filename[: -len(file_extension(filename))] if file_extension(filename) else filename
                filename = stem + info.extensions[0]
            try:
                data, file_info = await export_file(db, device, names, info.format)
                break
            except Exception as e:
                traceback.print_exc()
                error = _last_line(e)
        await core.save_file(filename, data, file_info.mime_type or info.mime_type)
    except Exception as e:
        traceback.print_exc()
        await dialogs.alert(f"Export failed: {_last_line(e)}")


# A datatype typed by the user (checked by the service)
_DATATYPE_RE = r"^[A-Za-z][\w.]*(\[[0-9,*]*\])?(\{(string|int32|list)\})?$"


def details_fields(is_map, has_metadata, values):
    """The fields of the import details form: how to import a map of values, and the variables' details when the
    file doesn't have them"""
    fields = []
    if is_map:
        fields.append(
            {
                "name": "split",
                "label": "Import the map as",
                "type": "select",
                "value": values.get("split", "split"),
                "options": [("split", "One variable per entry"), ("one", "One variable (varvalue{string})")],
            }
        )
    if not has_metadata:
        fields += [
            {"name": "doc", "label": "Documentation", "value": values.get("doc", "")},
            {
                "name": "tags",
                "label": "Tags",
                "value": values.get("tags", ""),
                "help": "Separated by commas. Tags that aren't defined are left out",
            },
            {
                "name": "persistence",
                "label": "Persistence",
                "type": "select",
                "value": values.get("persistence", "normal"),
                "options": [("normal", "Normal"), ("temporary", "Temporary"), ("persistent", "Persistent")],
            },
            {
                "name": "default_protection",
                "label": "Protection",
                "type": "select",
                "value": values.get("default_protection", "read_write"),
                "options": [("read_write", "Read and write"), ("read_only", "Read only"), ("private", "Private")],
            },
        ]
    return fields


def details_options(is_map, has_metadata, values):
    """import_options from the details form's values"""
    kw = {}
    if is_map:
        kw["split"] = values.get("split", "split") != "one"
    if not has_metadata:
        kw.update(
            doc=values.get("doc", "").strip(),
            tags=parse_tags(values.get("tags", "")),
            persistence=values.get("persistence") or None,
            default_protection=values.get("default_protection") or None,
        )
    return import_options(**kw)


async def import_variables_dialog(core, device):
    """Ask for a file and how to import it, check it (a dry run), confirm, and import it. A file that doesn't give
    the datatype asks for it; a map of values from elsewhere asks whether to split it; a file without PyRI's variable
    details (doc, tags, persistence, protection) asks for them"""
    try:
        db = _storage(core)
        if not hasattr(db, "async_import_variables"):
            await dialogs.alert(TOO_OLD)
            return
        formats = [f for f in await db.async_getf_variable_formats([], None) if f.can_import]
        picked = await core.open_file(accept_attribute(formats))
        if picked is None:
            return
        filename, data = picked
        by_id = {f.format: f for f in formats}
        fmt = format_for_filename(filename, formats, can_import=True) or formats[0].format
        datatypes = []
        for f in formats:
            for dt in f.import_datatypes:
                if dt not in datatypes:
                    datatypes.append(dt)
        values = {"format": fmt, "name": name_from_filename(filename), "datatype": "", "overwrite": False}
        details = None  # the details form's values, once asked
        options = {}
        error = None
        ask = True
        while True:
            if ask:
                values = await dialogs.form(
                    f"Import variables from {filename}",
                    [
                        {
                            "name": "format",
                            "label": "Format",
                            "type": "select",
                            "value": values["format"],
                            "options": [(f.format, f.display_name) for f in formats],
                        },
                        {
                            "name": "name",
                            "label": "Variable name",
                            "value": values["name"],
                            "help": "For a file of one variable. A file of several variables keeps their names",
                        },
                        {
                            "name": "datatype",
                            "label": "Data type",
                            "type": "select",
                            "value": values["datatype"],
                            "options": [("", "(from the file)")]
                            + [(d, d) for d in datatypes]
                            + (
                                [(values["datatype"], values["datatype"])]
                                if values["datatype"] not in datatypes and values["datatype"]
                                else []
                            ),
                            "help": "Needed for text and CSV files",
                        },
                        {
                            "name": "overwrite",
                            "label": "Replace variables that exist",
                            "type": "checkbox",
                            "value": values["overwrite"],
                        },
                    ],
                    error=error,
                )
                if values is None:
                    return
            ask = True
            error = None
            info = by_id[values["format"]]
            if info.needs_datatype and not values["datatype"]:
                error = f"Choose the data type: {info.display_name} files don't say it"
                continue
            if values["datatype"] and values["datatype"] not in info.import_datatypes and info.needs_datatype:
                error = f"{info.display_name} can't hold {values['datatype']}"
                continue
            try:
                res = await import_file(
                    db,
                    device,
                    data,
                    filename,
                    info.format,
                    values["name"].strip(),
                    values["datatype"],
                    (),
                    values["overwrite"],
                    True,
                    options,
                )
            except Exception as e:
                traceback.print_exc()
                error = _last_line(e)
                continue
            flags = result_flags(res)
            if flags.get(FILE_NEEDS_DATATYPE) and not values["datatype"]:
                dt = await dialogs.select_name(
                    f"The data type of {filename}: the file doesn't say it",
                    [{"name": d} for d in datatypes],
                    allow_new=True,
                    new_name_regex=_DATATYPE_RE,
                    new_name_hint="A Robot Raconteur type, such as double[] or com.robotraconteur.geometry.Pose",
                )
                if dt is None:
                    continue
                values["datatype"] = dt
                ask = False
                continue
            if not res.ok:
                error = import_summary(res)
                continue
            is_map = bool(flags.get(FILE_IS_MAP))
            has_metadata = flags.get(FILE_HAS_METADATA, True)
            if details is None and (is_map or not has_metadata):
                fields = details_fields(is_map, has_metadata, {})
                details = await dialogs.form(
                    f"Import from {filename}: details" + ("" if has_metadata else " (the file doesn't have them)"),
                    fields,
                )
                if details is None:
                    continue
                options = details_options(is_map, has_metadata, details)
                ask = False
                continue
            if not any(i.action in ("add", "overwrite") for i in res.items):
                await dialogs.alert(import_summary(res) + "\n\nNothing to import.")
                return
            break
        if not await dialogs.confirm(import_summary(res), ok_text="Import"):
            return
        res = await import_file(
            db,
            device,
            data,
            filename,
            info.format,
            values["name"].strip(),
            values["datatype"],
            (),
            values["overwrite"],
            False,
            options,
        )
        await dialogs.alert(import_summary(res))
    except Exception as e:
        traceback.print_exc()
        await dialogs.alert(f"Import failed: {_last_line(e)}")
