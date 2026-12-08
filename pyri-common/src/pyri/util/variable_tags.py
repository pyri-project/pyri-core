"""Variable tags: `category:name` or `category:name=param` (PLAN_0.5.md, section 2).

`category` and `name` follow the variable name rules: a letter, then letters, digits and `_`. The param's type
comes from the tag's definition, or for open-name categories (such as `bundle`) from the category:

* `none`: no param allowed.
* `string`: free text.
* `number`: one number, such as `3` or `-0.5`.
* `numbers`: comma-separated numbers, such as `3`, `2,7` or `0.1,0.2,0.3`, with no spaces.
* `bool`: `true` or `false`.

Params are normalized (`normalize_param`), so that the same param is always the same text. Number params are also
parsed (`param_value`), so that queries and sorting use the numbers: lists compare element by element, and a shorter
list sorts first when it is a prefix.

This module is shared by the variable storage service and its clients (also in the browser), so it has no
dependencies.
"""

import math
import re
from typing import NamedTuple, Optional

PARAM_TYPES = ("none", "string", "number", "numbers", "bool")
CARDINALITIES = ("one", "many")

# The fixed palette for tag categories, readable in light and dark themes (as a chip background, with
# text_color_for). Plugins pick theirs; user categories get the next unused one
TAG_COLOR_PALETTE = (
    "#4e79a7",  # blue
    "#f28e2b",  # orange
    "#59a14f",  # green
    "#e15759",  # red
    "#76b7b2",  # teal
    "#edc948",  # yellow
    "#b07aa1",  # purple
    "#ff9da7",  # pink
    "#9c755f",  # brown
    "#79706e",  # gray
    "#86bcb6",  # light teal
    "#d4a6c8",  # light purple
)

_IDENT = r"[A-Za-z][A-Za-z0-9_]*"
_IDENT_RE = re.compile(rf"^{_IDENT}$")
_TAG_RE = re.compile(rf"^({_IDENT}):({_IDENT})(?:=(.*))?$", re.DOTALL)
_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


class TagError(ValueError):
    """A tag, tag param or tag definition is not valid"""


class Tag(NamedTuple):
    category: str
    name: str
    param: Optional[str] = None

    def __str__(self):
        return format_tag(self.category, self.name, self.param)


def is_identifier(s: str) -> bool:
    """True if s follows the variable name rules (a letter, then letters, digits and _)"""
    return isinstance(s, str) and _IDENT_RE.match(s) is not None


def parse_tag(tag: str) -> Tag:
    """Split a tag into category, name and param (None if it has no `=`). The param is not normalized"""
    if not isinstance(tag, str):
        raise TagError(f"A tag must be a string, not {type(tag).__name__}")
    m = _TAG_RE.match(tag.strip())
    if m is None:
        raise TagError(
            f"Invalid tag {tag!r}: a tag is category:name or category:name=param, where category and name start with "
            "a letter, followed by letters, digits and _"
        )
    return Tag(m.group(1), m.group(2), m.group(3))


def format_tag(category: str, name: str, param: Optional[str] = None) -> str:
    if param is None:
        return f"{category}:{name}"
    return f"{category}:{name}={param}"


def _normalize_number(s: str, tag_text: str) -> str:
    s2 = s.strip()
    if s2 != s or len(s2) == 0:
        raise TagError(f"{tag_text}: {s!r} is not a number (no spaces)")
    try:
        if re.fullmatch(r"[+-]?\d+", s2):
            return str(int(s2))
        v = float(s2)
    except ValueError:
        raise TagError(f"{tag_text}: {s!r} is not a number") from None
    if not math.isfinite(v):
        raise TagError(f"{tag_text}: {s!r} is not a finite number")
    if v.is_integer() and abs(v) < 2**53:
        return str(int(v))
    return repr(v)


def normalize_param(param_type: str, param: Optional[str], tag_text: str = "tag") -> Optional[str]:
    """Check a param against its type, and return its normal form (None for no param). Raises TagError"""
    if param_type not in PARAM_TYPES:
        raise TagError(f"Unknown tag param type {param_type!r}")
    if param_type == "none":
        if param is not None:
            raise TagError(f"{tag_text} takes no param")
        return None
    if param is None:
        return None
    if param_type == "string":
        return param
    if param_type == "number":
        return _normalize_number(param, tag_text)
    if param_type == "numbers":
        return ",".join(_normalize_number(p, tag_text) for p in param.split(","))
    # bool
    p = param.strip().lower()
    if p in ("true", "1", "yes"):
        return "true"
    if p in ("false", "0", "no"):
        return "false"
    raise TagError(f"{tag_text}: {param!r} is not true or false")


def _number_value(s: str):
    if re.fullmatch(r"[+-]?\d+", s):
        return int(s)
    return float(s)


def param_value(param_type: str, param: Optional[str]):
    """The value of a normalized param, for queries and sorting: None, a string, a number, a list of numbers, or a
    bool"""
    if param is None:
        return None
    if param_type == "number":
        return _number_value(param)
    if param_type == "numbers":
        return [_number_value(p) for p in param.split(",")]
    if param_type == "bool":
        return param == "true"
    return param


def param_sort_key(value):
    """A key that sorts param values: numbers and lists element by element (a prefix first), then strings"""
    if value is None:
        return (0, ())
    if isinstance(value, bool):
        return (1, (int(value),))
    if isinstance(value, (int, float)):
        return (1, (value,))
    if isinstance(value, list):
        return (1, tuple(value))
    return (2, str(value))


def check_color(color: str) -> str:
    """A color is #rrggbb. Returns it in lower case. Raises TagError"""
    if not isinstance(color, str) or _COLOR_RE.match(color) is None:
        raise TagError(f"Invalid color {color!r}: use #rrggbb")
    return color.lower()


def text_color_for(background: str) -> str:
    """Black or white, whichever reads better on the background color (#rrggbb)"""
    try:
        r, g, b = (int(background[i : i + 2], 16) / 255 for i in (1, 3, 5))
    except (ValueError, TypeError, IndexError):
        return "#000000"

    def lin(c):
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    luminance = 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)
    # The one with the higher contrast ratio (WCAG)
    return "#000000" if (luminance + 0.05) / 0.05 >= 1.05 / (luminance + 0.05) else "#ffffff"
