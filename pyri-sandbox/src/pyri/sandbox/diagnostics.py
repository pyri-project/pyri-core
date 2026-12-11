"""Diagnostics of the sandbox lists and runs: user modules that fail to load, name conflicts, procedures that can't be
read. getf_user_module_diagnostics returns them as JSON records, so clients don't parse the text."""

import traceback
from dataclasses import dataclass, field
from typing import List, Optional

from .execution_state import parse_source


@dataclass
class Diagnostic:
    """One problem. source_type is "user_module", "procedure" or None (no source, e.g. a sandbox function or a
    package user module); line and column count from 1, 0 if unknown. related: other places in the traceback, one per
    source (its innermost frame), as {source_type, source_name, line}."""

    message: str
    text: str = ""
    source_type: Optional[str] = None
    source_name: Optional[str] = None
    line: int = 0
    column: int = 0
    related: List[dict] = field(default_factory=list)

    def __post_init__(self):
        if not self.text:
            self.text = self.message

    def __str__(self):
        return self.text

    def to_json(self) -> dict:
        """The JSON record: message (one line), text (the full text, with any traceback), source_type, source_name,
        line, column, related"""
        return {
            "message": self.message,
            "text": self.text,
            "source_type": self.source_type,
            "source_name": self.source_name,
            "line": self.line,
            "column": self.column,
            "related": list(self.related),
        }


def exception_diagnostic(e: BaseException, prefix: str, source_type=None, source_name=None) -> Diagnostic:
    """A diagnostic for an exception raised while loading or reading a source. prefix starts both the message and
    the text, e.g. 'User module "x" failed to load'. The line is the source's innermost traceback frame, or a
    SyntaxError's own line and column."""
    error = "".join(traceback.format_exception_only(type(e), e)).strip().splitlines()[-1]
    text = f"{prefix}:\n{''.join(traceback.format_exception(type(e), e, e.__traceback__))}"
    d = Diagnostic(f"{prefix}: {error}", text, source_type, source_name)

    frames = traceback.extract_tb(e.__traceback__)
    last = {}
    for f in frames:
        src = parse_source(f.filename)
        if src is not None:
            # dicts keep the first insertion order: the outermost source first, its innermost frame kept
            last[src] = f
    own = last.pop((source_type, source_name), None) if source_type else None
    if isinstance(e, SyntaxError) and e.filename and parse_source(e.filename) == (source_type, source_name):
        d.line = e.lineno or 0
        d.column = e.offset or 0
    elif own is not None:
        d.line = own.lineno or 0
        colno = getattr(own, "colno", None)
        d.column = colno + 1 if colno is not None else 0
    d.related = [{"source_type": s[0], "source_name": s[1], "line": f.lineno or 0} for s, f in last.items()]
    return d


def function_line(func) -> int:
    """The first line of a function, or 0"""
    code = getattr(func, "__code__", None)
    return code.co_firstlineno if code is not None else 0
