"""The one safe reader of every input: contracts, samples, indicator manifests, policies, results (KTD3, R2).

load(path) opens the file without following symlinks or blocking on FIFOs, accepts only a regular
file within the size limit, decodes strict UTF-8, and parses JSON or YAML 1.2 into plain values:
dict, list, str, int, Decimal, bool and None. Floats never appear: every number with a fraction or
an exponent is an exact Decimal.

YAML is read from ruamel.yaml's event stream (pure Python, no constructor runs), so every tag,
anchor, alias and directive is refused, scalars are resolved here by the YAML 1.2 core schema
restricted to JSON values, and nesting depth is counted on the events as they arrive. JSON depth is
counted by a scan of the text before json.loads recurses. Either way, deep input fails with
`too_deep`, never with a RecursionError.

Every failure is an InputError: a stable code, the JSON Pointer of the place (key segments shown
only when they look like field names, otherwise `<?N>`, N the key's 1-based position in its
object, so two such keys never share a path), a line and column where known, and
exit code 3. Its message is fixed per code and never contains the offending value.
"""

import errno
import io
import json
import os
import re
import stat
from dataclasses import dataclass
from decimal import Decimal

from ruamel.yaml import YAML
from ruamel.yaml import events as ev
from ruamel.yaml.error import MarkedYAMLError, YAMLError

EXIT_CODE = 3
EXTENSIONS = {".json": "json", ".yaml": "yaml", ".yml": "yaml"}
MAX_NUMBER_CHARS = 64
MAX_EXPONENT = 1000  # bound on a Decimal's adjusted exponent (the place of its most significant digit)

RULES = {
    "not_found": "the file does not exist",
    "symlink": "the path is a symbolic link; pass the file itself",
    "not_regular_file": "the path is not a regular file",
    "unreadable": "the file cannot be read",
    "too_large": "the file is larger than the size limit",
    "unsupported_extension": "the file name must end in .json, .yaml or .yml",
    "invalid_utf8": "the file is not valid UTF-8",
    "bom": "a byte order mark is not allowed",
    "line_separator": "a raw U+0085, U+2028 or U+2029 is not allowed in YAML; write it as an escape",
    "bare_carriage_return": "a carriage return must be followed by a line feed",
    "invalid_character": "a control or non-printable character is not allowed in YAML",
    "invalid_yaml": "the YAML is malformed",
    "invalid_json": "the JSON is malformed",
    "multiple_documents": "only one YAML document is allowed",
    "empty_document": "the document is empty",
    "directive_not_allowed": "YAML directives (%YAML, %TAG) are not allowed",
    "tag_not_allowed": "YAML tags are not allowed",
    "anchor_not_allowed": "YAML anchors are not allowed",
    "alias_not_allowed": "YAML aliases are not allowed",
    "merge_key": "the YAML merge key << is not allowed",
    "too_deep": "nesting is deeper than the depth limit",
    "duplicate_key": "a key appears twice in one object",
    "non_string_key": "object keys must be strings",
    "key_character": "a key contains a control or line separator character",
    "lone_surrogate": "a string contains a lone surrogate",
    "nan_or_infinity": "NaN and infinities are not allowed",
    "number_too_long": "a number is longer than 64 characters",
    "number_out_of_range": "a number's magnitude is beyond 10^1000 or below 10^-1000",
    "ambiguous_scalar": "an unquoted value that YAML 1.1 and 1.2 read differently (dates, yes/no, octal, "
                        "underscores, sexagesimal); quote it",
}


@dataclass(frozen=True)
class Limits:
    max_bytes: int = 1024 * 1024
    max_depth: int = 32


DEFAULT_LIMITS = Limits()


class InputError(Exception):
    """An input that cannot be read or parsed. The message is fixed per code (no value)."""

    exit_code = EXIT_CODE

    def __init__(self, code, location="", line=None, column=None):
        """location: the JSON Pointer ("" is the document root), or None for a file-level error."""
        self.code, self.pointer, self.line, self.column = code, location, line, column
        where = f" at {location or '/'}" if location is not None else ""
        position = f" (line {line}, column {column})" if line is not None else ""
        super().__init__(f"{code}: {RULES[code]}{where}{position}")


# --- pointers ---

_SHOWN_SEGMENT = re.compile(r"[A-Za-z0-9_.$@:+/~-]{1,64}(?![\s\S])")


def segment(part):
    """One JSON Pointer segment. part is an index, a fixed name, or (key, ordinal) for a key taken from an
    input object: shown RFC 6901 escaped when it looks like a field name, otherwise <?ordinal> (<?> for
    a name with no ordinal)."""
    if isinstance(part, int):
        return str(part)
    key, ordinal = part if isinstance(part, tuple) else (part, None)
    if _SHOWN_SEGMENT.match(key):
        return key.replace("~", "~0").replace("/", "~1")
    return "<?>" if ordinal is None else f"<?{ordinal}>"


def pointer(parts):
    return "".join("/" + segment(part) for part in parts)


def with_ordinals(root, path, cache=None):
    """A path of plain keys and indexes into root (as jsonschema reports one) with each object key as
    (key, ordinal), so pointer() can show a key that is not a field name by its position. cache maps
    id(object) to its {key: ordinal}; pass one dict per root, so many errors in one wide object cost
    O(width) once, not each."""
    cache = {} if cache is None else cache
    out, node = [], root
    for part in path:
        if isinstance(node, dict) and isinstance(part, str):
            ordinals = cache.get(id(node))
            if ordinals is None:
                ordinals = cache[id(node)] = {key: ordinal for ordinal, key in enumerate(node, 1)}
            out.append((part, ordinals[part]))
        else:
            out.append(part)
        node = node[part] if isinstance(node, (dict, list)) else None
    return out


# --- files ---

def read_file(path, limits=DEFAULT_LIMITS):
    """The file's bytes: a regular file, not a symlink, never blocking, at most limits.max_bytes."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except FileNotFoundError:
        raise InputError("not_found", None) from None
    except OSError as exc:
        raise InputError("symlink" if exc.errno == errno.ELOOP else "unreadable", None) from None
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise InputError("not_regular_file", None)
        if info.st_size > limits.max_bytes:
            raise InputError("too_large", None)
        chunks, size = [], 0
        while True:
            chunk = os.read(fd, 1 << 16)
            if not chunk:
                break
            size += len(chunk)
            if size > limits.max_bytes:  # the file grew after fstat
                raise InputError("too_large", None)
            chunks.append(chunk)
    except OSError:
        raise InputError("unreadable", None) from None
    finally:
        os.close(fd)
    return b"".join(chunks)


def kind_of(path):
    kind = EXTENSIONS.get(os.path.splitext(os.fspath(path))[1].lower())
    if kind is None:
        raise InputError("unsupported_extension", None)
    return kind


def load(path, limits=DEFAULT_LIMITS):
    """(value, raw bytes) of a .json, .yaml or .yml file."""
    kind = kind_of(path)
    data = read_file(path, limits)
    return parse(data, kind, limits), data


def parse(data, kind, limits=DEFAULT_LIMITS):
    if len(data) > limits.max_bytes:
        raise InputError("too_large", None)
    if data.startswith(b"\xef\xbb\xbf"):
        raise InputError("bom", None)
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise InputError("invalid_utf8", None) from None
    if kind == "json":
        return _parse_json(text, limits)
    return _parse_yaml(text, limits)


# --- shared value checks ---

# The body of a regex character class: C0, DEL, C1 (with NEL), U+2028 and U+2029. Keys, pointers and
# free-text metadata must not contain them. Built from chr() so no editor can turn it into raw characters.
CONTROL_OR_SEPARATOR = "".join((chr(0), "-", chr(0x1F), chr(0x7F), "-", chr(0x9F), chr(0x2028), chr(0x2029)))
_KEY_FORBIDDEN = re.compile("[" + CONTROL_OR_SEPARATOR + "]")
_SURROGATE = re.compile("[" + chr(0xD800) + "-" + chr(0xDFFF) + "]")


def _check_key(key, path):
    """path ends with the key's own (key, ordinal) segment, so a bad key is reported as <?ordinal>."""
    if _SURROGATE.search(key):
        raise InputError("lone_surrogate", pointer(path))
    if _KEY_FORBIDDEN.search(key):
        raise InputError("key_character", pointer(path))


def _decimal(literal, location, mark=()):
    value = Decimal(literal)
    if abs(value.adjusted()) > MAX_EXPONENT:
        raise InputError("number_out_of_range", location, *mark)
    return value


def _check_string(value, path):
    if _SURROGATE.search(value):
        raise InputError("lone_surrogate", pointer(path))


def _line_column(text, offset):
    """1-based line and column of a character offset, counting only LF as a line break."""
    line = text.count("\n", 0, offset) + 1
    return line, offset - (text.rfind("\n", 0, offset) + 1) + 1


# --- JSON ---

class _Pairs(list):
    """The (key, value) pairs of one JSON object, before duplicates and keys are checked."""


def _json_number(literal, convert):
    if len(literal) > MAX_NUMBER_CHARS:
        raise InputError("number_too_long", None)
    return convert(literal)


def _json_decimal(literal):
    return _decimal(_json_number(literal, str), "")


def _json_constant(_name):
    raise InputError("nan_or_infinity", "")


def _json_depth(text, max_depth):
    """Scan brackets outside strings; fail at the first one past max_depth."""
    depth, in_string, escaped = 0, False, False
    for offset, char in enumerate(text):
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
        elif char == '"':
            in_string = True
        elif char in "[{":
            depth += 1
            if depth > max_depth:
                raise InputError("too_deep", "", *_line_column(text, offset))
        elif char in "]}":
            depth -= 1


def _parse_json(text, limits):
    _json_depth(text, limits.max_depth)
    try:
        raw = json.loads(text, object_pairs_hook=_Pairs, parse_float=_json_decimal,
                         parse_int=lambda s: _json_number(s, int), parse_constant=_json_constant)
    except json.JSONDecodeError as exc:
        raise InputError("invalid_json", "", exc.lineno, exc.colno) from None
    except RecursionError:
        raise InputError("too_deep", "") from None
    return _json_value(raw, [])


def _json_value(raw, path):
    if isinstance(raw, _Pairs):
        out = {}
        for ordinal, (key, value) in enumerate(raw, 1):
            here = path + [(key, ordinal)]
            _check_key(key, here)
            if key in out:
                raise InputError("duplicate_key", pointer(here))
            out[key] = _json_value(value, here)
        return out
    if isinstance(raw, list):
        return [_json_value(item, path + [index]) for index, item in enumerate(raw)]
    if isinstance(raw, str):
        _check_string(raw, path)
    return raw


# --- YAML ---

# YAML 1.2 printable, minus NEL: tab, LF, CR, 0x20-0x7E, 0xA0-0xD7FF, 0xE000-0xFFFD, astral.
_YAML_FORBIDDEN = re.compile("[" + "".join((
    chr(0), "-", chr(8), chr(0x0B), chr(0x0C), chr(0x0E), "-", chr(0x1F), chr(0x7F), "-", chr(0x84),
    chr(0x86), "-", chr(0x9F), chr(0xFFFE), chr(0xFFFF))) + "]")
_YAML_LINE_SEPARATOR = re.compile("[" + chr(0x85) + chr(0x2028) + chr(0x2029) + "]")
_BARE_CR = re.compile("\r(?!\n)")

_NULL = re.compile(r"(?:null|Null|NULL|~|)(?![\s\S])")
_TRUE = re.compile(r"(?:true|True|TRUE)(?![\s\S])")
_FALSE = re.compile(r"(?:false|False|FALSE)(?![\s\S])")
_JSON_INT = re.compile(r"-?(?:0|[1-9][0-9]*)(?![\s\S])")
_JSON_DECIMAL = re.compile(r"-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][-+]?[0-9]+)?(?![\s\S])")
_NAN_INF = re.compile(r"(?:[-+]?\.(?:inf|Inf|INF)|\.(?:nan|NaN|NAN))(?![\s\S])")
_AMBIGUOUS = re.compile(
    r"(?:y|Y|yes|Yes|YES|n|N|no|No|NO|on|On|ON|off|Off|OFF|=|<<"            # YAML 1.1 booleans, value, merge
    r"|[-+]?0[xXoObB][0-9a-fA-F_]*"                                          # hex, octal, binary
    r"|[-+]?[0-9][0-9_]*(?::[0-5]?[0-9])+(?:\.[0-9_]*)?"                     # sexagesimal
    r"|[-+]?(?=[0-9_.]*[0-9])[0-9_.]+(?:[eE][-+]?[0-9]+)?"                   # other number spellings (linear)
    r"|[0-9]{4}-[0-9]{1,2}-[0-9]{1,2}(?:[Tt \t][\s\S]*)?"                    # dates and timestamps
    r")(?![\s\S])")


def _resolve_plain(value, path, mark):
    """A plain (unquoted) scalar by the YAML 1.2 core schema, limited to JSON values."""
    if _NULL.match(value):
        return None
    if _TRUE.match(value):
        return True
    if _FALSE.match(value):
        return False
    if _JSON_DECIMAL.match(value):
        if len(value) > MAX_NUMBER_CHARS:
            raise InputError("number_too_long", pointer(path), *mark)
        return int(value) if _JSON_INT.match(value) else _decimal(value, pointer(path), mark)
    if _NAN_INF.match(value):
        raise InputError("nan_or_infinity", pointer(path), *mark)
    if _AMBIGUOUS.match(value):
        raise InputError("ambiguous_scalar", pointer(path), *mark)
    return value


def _mark(event):
    return event.start_mark.line + 1, event.start_mark.column + 1


class _Container:
    """A mapping or sequence being built from events."""

    def __init__(self, path, is_map):
        self.path, self.is_map = path, is_map
        self.value = {} if is_map else []
        self.key = None  # a mapping's pending (key, ordinal), or None when the next scalar is a key

    def child_path(self):
        if not self.is_map:
            return self.path + [len(self.value)]
        return self.path + [self.key]


def _parse_yaml(text, limits):
    for pattern, code in ((_YAML_LINE_SEPARATOR, "line_separator"), (_BARE_CR, "bare_carriage_return"),
                          (_YAML_FORBIDDEN, "invalid_character")):
        if hit := pattern.search(text):
            raise InputError(code, None, *_line_column(text, hit.start()))
    stack, root, documents = [], None, 0
    try:
        for event in YAML(typ="safe", pure=True).parse(io.StringIO(text)):
            if isinstance(event, ev.DocumentStartEvent):
                documents += 1
                if documents > 1:
                    raise InputError("multiple_documents", None, *_mark(event))
                if event.version or event.tags:
                    raise InputError("directive_not_allowed", None, *_mark(event))
                continue
            if isinstance(event, (ev.StreamStartEvent, ev.StreamEndEvent, ev.DocumentEndEvent)):
                continue
            parent = stack[-1] if stack else None
            if isinstance(event, (ev.MappingEndEvent, ev.SequenceEndEvent)):
                done = stack.pop()
                if stack:
                    _attach(stack[-1], done.value)
                else:
                    root = done.value
                continue
            path = _event_path(parent)
            if isinstance(event, ev.AliasEvent):
                raise InputError("alias_not_allowed", pointer(path), *_mark(event))
            if event.anchor is not None:
                raise InputError("anchor_not_allowed", pointer(path), *_mark(event))
            if event.tag is not None:  # untagged nodes have none; `!`, `!!str` and `!x` all count
                raise InputError("tag_not_allowed", pointer(path), *_mark(event))
            if isinstance(event, (ev.MappingStartEvent, ev.SequenceStartEvent)):
                if parent is not None and parent.is_map and parent.key is None:
                    raise InputError("non_string_key", pointer(parent.path), *_mark(event))
                if len(stack) >= limits.max_depth:
                    raise InputError("too_deep", pointer(path), *_mark(event))
                stack.append(_Container(path, isinstance(event, ev.MappingStartEvent)))
                continue
            value = _scalar(event, parent, path)
            if parent is None:
                root = value
            elif parent.is_map and parent.key is None:
                _set_key(parent, value, event)
            else:
                _attach(parent, value)
    except MarkedYAMLError as exc:
        mark = exc.problem_mark or exc.context_mark
        raise InputError("invalid_yaml", None, *((mark.line + 1, mark.column + 1) if mark else ())) from None
    except YAMLError:
        raise InputError("invalid_yaml", None) from None
    if documents == 0:
        raise InputError("empty_document", None)
    return root


def _event_path(parent):
    if parent is None:
        return []
    if parent.is_map and parent.key is None:
        return list(parent.path)  # the event is a key: errors point at its mapping
    return parent.child_path()


def _scalar(event, parent, path):
    is_key = parent is not None and parent.is_map and parent.key is None
    value = event.value
    if event.style is None and event.implicit[0]:
        if is_key and value == "<<":
            raise InputError("merge_key", pointer(path), *_mark(event))
        value = _resolve_plain(value, path, _mark(event))
    if isinstance(value, str) and not is_key:
        _check_string(value, path)
    return value


def _set_key(container, key, event):
    if not isinstance(key, str):
        raise InputError("non_string_key", pointer(container.path), *_mark(event))
    here = container.path + [(key, len(container.value) + 1)]
    _check_key(key, here)
    if key in container.value:
        raise InputError("duplicate_key", pointer(here), *_mark(event))
    container.key = here[-1]


def _attach(container, value):
    if container.is_map:
        container.value[container.key[0]] = value
        container.key = None
    else:
        container.value.append(value)
