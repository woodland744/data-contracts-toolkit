"""Canonical JSON output: sorted keys, ASCII only, numbers exactly as parsed (KTD34).

dumps(value) writes ints as integers and Decimals as decimal numbers that keep a fraction or an
exponent, so the parser reads each back as the same kind: Decimal("2") becomes 2.0, never 2.
"""

import json
from decimal import Decimal


def dumps(value, indent=None):
    parts = []
    _encode(value, indent, 0, parts)
    return "".join(parts)


def _encode(value, indent, depth, parts):
    if value is None or isinstance(value, (bool, str)):
        parts.append(json.dumps(value, ensure_ascii=True))
    elif isinstance(value, int):
        parts.append(str(value))
    elif isinstance(value, Decimal):
        parts.append(decimal_text(value))
    elif isinstance(value, (list, tuple, dict)):
        is_dict = isinstance(value, dict)
        items = sorted(value.items()) if is_dict else value
        if not items:
            parts.append("{}" if is_dict else "[]")
            return
        inner = "" if indent is None else "\n" + " " * (indent * (depth + 1))
        parts.append("{" if is_dict else "[")
        for index, item in enumerate(items):
            parts.append(("," if index else "") + inner)
            if is_dict:
                parts.append(json.dumps(item[0], ensure_ascii=True) + (":" if indent is None else ": "))
                item = item[1]
            _encode(item, indent, depth + 1, parts)
        parts.append(("" if indent is None else "\n" + " " * (indent * depth)) + ("}" if is_dict else "]"))
    else:
        raise TypeError(f"not JSON: {type(value).__name__}")


def decimal_text(value):
    """A finite Decimal as a JSON number with a fraction or an exponent."""
    if not value.is_finite():
        raise ValueError("NaN and infinities are not JSON")
    text = str(value)
    return text if ("." in text or "E" in text or "e" in text) else text + ".0"
