"""Canonical JSON output: sorted keys, ASCII only, numbers exactly as parsed (KTD34).

dumps(value) writes ints as integers and Decimals as decimal numbers that keep a fraction or an
exponent, so the parser reads each back as the same kind: Decimal("2") becomes 2.0, never 2.
"""

import json
from decimal import Decimal


def dumps(value, indent=None):
    return "".join(_encode(value, indent, 0))


def _encode(value, indent, depth):
    if value is None or isinstance(value, (bool, str)):
        yield json.dumps(value, ensure_ascii=True)
    elif isinstance(value, int):
        yield str(value)
    elif isinstance(value, Decimal):
        yield decimal_text(value)
    elif isinstance(value, (list, tuple)):
        yield from _container("[", "]", [_encode(item, indent, depth + 1) for item in value], indent, depth)
    elif isinstance(value, dict):
        items = [[json.dumps(key, ensure_ascii=True), ": " if indent is not None else ":",
                  *_encode(item, indent, depth + 1)] for key, item in sorted(value.items())]
        yield from _container("{", "}", items, indent, depth)
    else:
        raise TypeError(f"not JSON: {type(value).__name__}")


def _container(open_, close, parts, indent, depth):
    if not parts:
        yield open_ + close
        return
    if indent is None:
        yield open_ + ",".join("".join(part) for part in parts) + close
        return
    inner, outer = "\n" + " " * (indent * (depth + 1)), "\n" + " " * (indent * depth)
    yield open_ + inner + ("," + inner).join("".join(part) for part in parts) + outer + close


def decimal_text(value):
    """A finite Decimal as a JSON number with a fraction or an exponent."""
    if not value.is_finite():
        raise ValueError("NaN and infinities are not JSON")
    text = str(value)
    return text if ("." in text or "E" in text or "e" in text) else text + ".0"
