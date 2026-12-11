"""Procedures: their names, and their source when a procedure is copied or renamed. The sandbox runs the function named
after the procedure, so a copy or a renamed procedure needs its function renamed too"""

import json
import re

_PROCEDURE_NAME_RE = re.compile(r"[a-zA-Z][a-zA-Z0-9_]*")

# ProcedureExecutionStatus.action_status (com.robotraconteur.action.ActionStatusCode). The sandbox's execute_procedure
# generator first returns running, with the run's procedure_run_number, before the procedure starts; the next Next()
# runs it and returns complete, with the result.
ACTION_STATUS_RUNNING = 2
ACTION_STATUS_COMPLETE = 3


def check_procedure_name(name):
    # The sandbox's rule for procedure names
    if not isinstance(name, str) or not _PROCEDURE_NAME_RE.fullmatch(name):
        raise ValueError(f"Invalid procedure name {name!r}: use a letter, then letters, digits and _")


def rename_procedure_function(src, tags, old, new):
    """A procedure's source with its function renamed from old to new: the sandbox runs the function named after the
    procedure. A PyRI procedure's top-level def, or a Blockly procedure's definition block (its NAME field). Calls to
    the old name inside it are left as they are. Anything else is returned unchanged"""
    if "procedure:blockly" in tags:
        try:
            doc = json.loads(src)
            blocks = doc["blocks"]["blocks"]
        except (ValueError, KeyError, TypeError):
            return src
        changed = False
        for b in blocks:
            fields = b.get("fields") if isinstance(b, dict) else None
            if (
                b.get("type") in ("procedures_defnoreturn", "procedures_defreturn")
                and fields
                and fields.get("NAME") == old
            ):
                fields["NAME"] = new
                changed = True
        return json.dumps(doc) if changed else src
    if "procedure:pyri" in tags:
        return re.sub(
            rf"^((?:async[ \t]+)?def[ \t]+){re.escape(old)}(?=[ \t]*\()",
            lambda m: m.group(1) + new,
            src,
            count=1,
            flags=re.M,
        )
    return src
