"""Envelope checks for format_version 1 (R1, R3, R4; docs/format.md).

check(value, policy, indicator_ids) returns an EnvelopeResult: findings, each a stable code and the
JSON Pointer of its place, sorted by (path, code); exit code 1 when there are any, 0 otherwise. Every
result carries NOTICE: the classification, retention and indicator checks validate declared metadata
and enforce nothing at runtime.

A missing indicator manifest (when the contract references indicators), or a broken manifest or
policy, is a ConfigError (exit 3), never an invalid envelope. Unreadable input is the parser's
InputError (exit 3). No message contains a value from the input: findings name the path and the rule.

The schema is checked against the 2020-12 meta-schema, the supported dialect, the keyword table
(data_contracts.subset: unknown and rejected keywords are errors, unsupported ones are not) and the
reference rule (only #/$defs/<name>, resolving, never to another reference).
"""

import re
from dataclasses import dataclass
from importlib import resources

from jsonschema import Draft202012Validator

from . import parser, subset
from .parser import Limits, pointer

NOTICE = ("Classifications, retention and quality indicators are declared metadata: these checks validate the "
          "declarations only and enforce nothing at runtime.")

ENVELOPE_KEYS = ("format_version", "name", "version", "owner", "schema", "classifications", "retention", "quality",
                 "semantics")
REQUIRED_KEYS = ENVELOPE_KEYS[:-1]
KEY_ROLES = ("event_identity", "entity_identity", "entity_revision")
MONEY_UNITS = ("minor", "major")
MAX_VERSION = 2**31 - 1

NAME = re.compile(r"[a-z][a-z0-9_]{0,63}(?![\s\S])")
TEAM = re.compile(r"[a-z0-9][a-z0-9-]{0,63}(?![\s\S])")
IDENTIFIER = NAME  # indicator and classification ids
TIMEZONE = re.compile(r"[A-Za-z0-9_+:/-]{1,64}(?![\s\S])")
MEANING_FORBIDDEN = re.compile("[" + chr(0) + "-" + chr(0x1F) + chr(0x7F) + "-" + chr(0x9F) + chr(0x2028)
                               + chr(0x2029) + "]")
POINTER = re.compile(r"/(?:[^~" + chr(0) + "-" + chr(0x1F) + chr(0x7F) + "-" + chr(0x9F) + chr(0x2028) + chr(0x2029)
                     + r"]|~[01])*(?![\s\S])")
REF = re.compile(r"#/\$defs/([A-Za-z0-9_.-]{1,64})(?![\s\S])")

FINDING_RULES = {
    "envelope_not_object": "the envelope must be an object",
    "unknown_key": "this key is not part of the envelope format",
    "missing_element": "a required element is missing",
    "wrong_type": "the element has the wrong type",
    "unsupported_format_version": "format_version must be the integer 1",
    "invalid_name": "name must match [a-z][a-z0-9_]{0,63}",
    "invalid_version": "version must be an integer from 1 to 2147483647",
    "invalid_owner_team": "owner.team must match [a-z0-9][a-z0-9-]{0,63}",
    "invalid_pointer": "not a JSON Pointer (RFC 6901) to a field",
    "unknown_classification_path": "the pointer does not name a declared top-level property",
    "unknown_classification": "the classification is not in the policy's vocabulary",
    "retention_out_of_domain": "retention.days is outside the policy's allowed domain",
    "invalid_indicator_id": "an indicator id must match [a-z][a-z0-9_]{0,63}",
    "duplicate_indicator": "the indicator is listed twice",
    "unresolved_indicator": "the indicator is not in the indicator manifest",
    "invalid_semantics": "the semantic declaration is not valid",
    "unknown_semantics_path": "the pointer does not name a declared top-level property",
    "schema_not_object": "the schema's root must be type object",
    "unsupported_dialect": f"$schema must be {subset.DIALECT}",
    "invalid_schema": "the schema is not valid under the 2020-12 meta-schema at this keyword",
    "unknown_keyword": "the keyword is not a JSON Schema 2020-12 keyword (extensions start with x-)",
    "rejected_keyword": "the keyword is rejected by the supported subset (docs/supported-subset.md)",
    "invalid_reference": "$ref must be #/$defs/<name> naming an existing definition",
    "reference_chain": "a definition must not itself be a reference",
}

CONFIG_RULES = {
    "indicator_manifest_missing": "the contract references quality indicators but no indicator manifest was given",
    "invalid_indicator_manifest": "the indicator manifest is not valid",
    "invalid_policy": "the policy is not valid",
}


CODES_START = "<!-- error-codes:start (scripts/render_doc_tables.py) -->"
CODES_END = "<!-- error-codes:end -->"


def render_codes():
    """The error-code table of docs/format.md, markers included."""
    lines = [CODES_START, "", "| Code | Kind | Exit | Rule |", "|---|---|---|---|"]
    for kind, exit_code, rules in (("input", parser.EXIT_CODE, parser.RULES), ("configuration", parser.EXIT_CODE,
                                   CONFIG_RULES), ("finding", 1, FINDING_RULES)):
        lines += [f"| `{code}` | {kind} | {exit_code} | {rule} |" for code, rule in rules.items()]
    lines += ["", CODES_END]
    return "\n".join(lines)


@dataclass(frozen=True, order=True)
class Finding:
    path: str
    code: str

    def __str__(self):
        return f"{self.code} at {self.path or '/'}: {FINDING_RULES[self.code]}"


@dataclass(frozen=True)
class EnvelopeResult:
    findings: tuple
    notice: str = NOTICE

    @property
    def decision(self):
        return "invalid" if self.findings else "valid"

    @property
    def exit_code(self):
        return 1 if self.findings else 0


class ConfigError(Exception):
    """A configuration the checks cannot run with (exit 3). The message names the rule and path only."""

    exit_code = parser.EXIT_CODE

    def __init__(self, code, pointer=""):
        self.code, self.pointer = code, pointer
        super().__init__(f"{code}: {CONFIG_RULES[code]} at {pointer or '/'}")


@dataclass(frozen=True)
class Policy:
    version: int
    classifications: tuple
    retention_min: int
    retention_max: int
    limits: Limits


DEFAULT_POLICY = Policy(version=1, classifications=("public", "internal", "personal"), retention_min=1,
                        retention_max=3650, limits=Limits())


def is_int(value):
    return type(value) is int


# --- policy and manifest ---

def policy_from_value(value):
    def bad(path):
        raise ConfigError("invalid_policy", path)

    if not isinstance(value, dict):
        bad("")
    for key in value:
        if key not in ("policy_version", "classifications", "retention_days", "limits"):
            bad(pointer([key]))
    for key in ("policy_version", "classifications", "retention_days", "limits"):
        if key not in value:
            bad(pointer([key]))
    if value["policy_version"] != 1 or not is_int(value["policy_version"]):
        bad("/policy_version")
    vocabulary = value["classifications"]
    if not isinstance(vocabulary, list) or not vocabulary:
        bad("/classifications")
    for index, item in enumerate(vocabulary):
        if not isinstance(item, str) or not IDENTIFIER.match(item) or item in vocabulary[:index]:
            bad(f"/classifications/{index}")
    low, high = _int_pair(value["retention_days"], ("min", "max"), "/retention_days", 1, 36500, bad)
    if low > high:
        bad("/retention_days")
    max_bytes, max_depth = _int_pair(value["limits"], ("max_bytes", "max_depth"), "/limits", 1, 64 * 1024 * 1024, bad)
    if max_depth > 256:
        bad("/limits/max_depth")
    return Policy(version=1, classifications=tuple(vocabulary), retention_min=low, retention_max=high,
                  limits=Limits(max_bytes=max_bytes, max_depth=max_depth))


def _int_pair(value, names, path, low, high, bad):
    if not isinstance(value, dict):
        bad(path)
    for key in value:
        if key not in names:
            bad(f"{path}/{parser.segment(key)}")
    out = []
    for name in names:
        item = value.get(name)
        if not is_int(item) or not low <= item <= high:
            bad(f"{path}/{name}")
        out.append(item)
    return out


def load_policy(path):
    return policy_from_value(parser.load(path)[0])


def manifest_from_value(value):
    """The set of indicator ids a manifest declares."""
    def bad(path):
        raise ConfigError("invalid_indicator_manifest", path)

    if not isinstance(value, dict):
        bad("")
    for key in value:
        if key not in ("manifest_version", "indicators"):
            bad(pointer([key]))
    if not is_int(value.get("manifest_version")) or value["manifest_version"] != 1:
        bad("/manifest_version")
    if not isinstance(value.get("indicators"), list):
        bad("/indicators")
    ids = []
    for index, entry in enumerate(value["indicators"]):
        if not isinstance(entry, dict):
            bad(f"/indicators/{index}")
        for key in entry:
            if key not in ("id", "description"):
                bad(f"/indicators/{index}/{parser.segment(key)}")
        if not isinstance(entry.get("id"), str) or not IDENTIFIER.match(entry["id"]) or entry["id"] in ids:
            bad(f"/indicators/{index}/id")
        description = entry.get("description")
        if not isinstance(description, str) or not description or MEANING_FORBIDDEN.search(description):
            bad(f"/indicators/{index}/description")
        ids.append(entry["id"])
    return frozenset(ids)


def load_manifest(path, limits=parser.DEFAULT_LIMITS):
    return manifest_from_value(parser.load(path, limits)[0])


def envelope_schema():
    """The published structural schema of format_version 1 (schemas/envelope.v1.json)."""
    data = resources.files("data_contracts").joinpath("schemas", "envelope.v1.json").read_bytes()
    return parser.parse(data, "json")


# --- the envelope ---

def validate_file(path, policy=DEFAULT_POLICY, manifest_path=None):
    """Read a contract and check it. InputError or ConfigError (exit 3) when it cannot be checked."""
    value, _ = parser.load(path, policy.limits)
    indicator_ids = load_manifest(manifest_path, policy.limits) if manifest_path is not None else None
    return check(value, policy, indicator_ids)


def check(value, policy=DEFAULT_POLICY, indicator_ids=None):
    found = []

    def fail(code, path):
        found.append(Finding(path, code))

    if not isinstance(value, dict):
        return EnvelopeResult((Finding("", "envelope_not_object"),))
    _keys(value, ENVELOPE_KEYS, REQUIRED_KEYS, [], fail)

    if "format_version" in value and not (is_int(value["format_version"]) and value["format_version"] == 1):
        fail("unsupported_format_version", "/format_version")
    if "name" in value:
        _string(value["name"], NAME, "invalid_name", "/name", fail)
    if "version" in value and not (is_int(value["version"]) and 1 <= value["version"] <= MAX_VERSION):
        fail("invalid_version", "/version")
    owner = _object(value, "owner", fail)
    if owner is not None:
        _keys(owner, ("team",), ("team",), ["owner"], fail)
        if "team" in owner:
            _string(owner["team"], TEAM, "invalid_owner_team", "/owner/team", fail)

    # The declared top-level fields, or None without a usable schema: pointers are then not cross-checked,
    # so one missing or malformed schema gives one finding, not one per classification.
    schema = value.get("schema")
    fields = None
    if "schema" in value:
        if isinstance(schema, dict):
            _check_schema(schema, fail)
            properties = schema.get("properties")
            fields = set(properties) if isinstance(properties, dict) else set()
        else:
            fail("wrong_type", "/schema")

    _classifications(value, fields, policy, fail)
    retention = _object(value, "retention", fail)
    if retention is not None:
        _keys(retention, ("days",), ("days",), ["retention"], fail)
        if "days" in retention:
            days = retention["days"]
            if not is_int(days):
                fail("wrong_type", "/retention/days")
            elif not policy.retention_min <= days <= policy.retention_max:
                fail("retention_out_of_domain", "/retention/days")
    _quality(value, indicator_ids, fail)
    _semantics(value, fields, fail)
    return EnvelopeResult(tuple(sorted(set(found))))


def _keys(obj, allowed, required, path, fail):
    for key in obj:
        if key not in allowed:
            fail("unknown_key", pointer(path + [key]))
    for key in required:
        if key not in obj:
            fail("missing_element", pointer(path + [key]))


def _object(value, key, fail):
    """value[key] when it is an object; None (with a wrong_type finding if present) otherwise."""
    if key not in value:
        return None
    if not isinstance(value[key], dict):
        fail("wrong_type", pointer([key]))
        return None
    return value[key]


def _string(item, pattern, code, path, fail):
    if not isinstance(item, str):
        fail("wrong_type", path)
    elif not pattern.match(item):
        fail(code, path)


NESTED = object()  # a pointer below a top-level property: it never names a declared field


def field_of(text):
    """The top-level property a JSON Pointer names, NESTED for a deeper pointer, or None if it is no pointer."""
    if not isinstance(text, str) or not POINTER.match(text):
        return None
    parts = text[1:].split("/")
    if len(parts) != 1:
        return NESTED
    return parts[0].replace("~1", "/").replace("~0", "~")


def _classifications(value, fields, policy, fail):
    entries = _object(value, "classifications", fail)
    for key, label in (entries or {}).items():
        path = pointer(["classifications", key])
        name = field_of(key)
        if name is None:
            fail("invalid_pointer", path)
        elif fields is not None and name not in fields:
            fail("unknown_classification_path", path)
        if not isinstance(label, str):
            fail("wrong_type", path)
        elif label not in policy.classifications:
            fail("unknown_classification", path)


def _quality(value, indicator_ids, fail):
    quality = _object(value, "quality", fail)
    if quality is None:
        return
    _keys(quality, ("indicators",), ("indicators",), ["quality"], fail)
    indicators = quality.get("indicators")
    if "indicators" not in quality:
        return
    if not isinstance(indicators, list):
        fail("wrong_type", "/quality/indicators")
        return
    if indicators and indicator_ids is None:
        raise ConfigError("indicator_manifest_missing", "/quality/indicators")
    seen = set()
    for index, item in enumerate(indicators):
        path = f"/quality/indicators/{index}"
        if not isinstance(item, str) or not IDENTIFIER.match(item):
            fail("invalid_indicator_id", path)
        elif item in seen:
            fail("duplicate_indicator", path)
        elif item not in indicator_ids:
            fail("unresolved_indicator", path)
        if isinstance(item, str):
            seen.add(item)


def _semantics(value, fields, fail):
    semantics = _object(value, "semantics", fail)
    if semantics is None:
        return
    _keys(semantics, ("keys", "money", "timestamps"), (), ["semantics"], fail)
    for part in ("keys", "money", "timestamps"):
        entries = semantics.get(part)
        if part not in semantics:
            continue
        if not isinstance(entries, dict):
            fail("wrong_type", pointer(["semantics", part]))
            continue
        for key, declared in entries.items():
            path = ["semantics", part, key]
            _semantic_pointer(key, path, fields, fail)
            if part == "keys":
                if declared not in KEY_ROLES:
                    fail("invalid_semantics", pointer(path))
                continue
            if not isinstance(declared, dict):
                fail("invalid_semantics", pointer(path))
                continue
            names = ("unit", "currency_field") if part == "money" else ("meaning", "timezone")
            _keys(declared, names, names, path, fail)
            if part == "money":
                if "unit" in declared and declared["unit"] not in MONEY_UNITS:
                    fail("invalid_semantics", pointer(path + ["unit"]))
                if "currency_field" in declared:
                    _semantic_pointer(declared["currency_field"], path + ["currency_field"], fields, fail)
            else:
                meaning = declared.get("meaning")
                if "meaning" in declared and (not isinstance(meaning, str) or not meaning or len(meaning) > 200
                                              or MEANING_FORBIDDEN.search(meaning)):
                    fail("invalid_semantics", pointer(path + ["meaning"]))
                zone = declared.get("timezone")
                if "timezone" in declared and (not isinstance(zone, str) or not TIMEZONE.match(zone)):
                    fail("invalid_semantics", pointer(path + ["timezone"]))


def _semantic_pointer(text, path, fields, fail):
    name = field_of(text)
    if name is None:
        fail("invalid_semantics", pointer(path))
    elif fields is not None and name not in fields:
        fail("unknown_semantics_path", pointer(path))


# --- the payload schema ---

_SCHEMA_MAPS = ("properties", "patternProperties", "$defs", "dependentSchemas")
_SCHEMA_VALUES = ("additionalProperties", "items", "contains", "not", "if", "then", "else", "propertyNames",
                  "unevaluatedProperties", "unevaluatedItems", "contentSchema")
_SCHEMA_LISTS = ("allOf", "anyOf", "oneOf", "prefixItems")


def subschemas(schema, path):
    """(path, location, subschema) for the root and every schema below it; location is root, property
    (directly under properties, $defs or additionalProperties of the root) or nested."""
    stack = [(path, subset.ROOT, schema)]
    while stack:
        here, location, node = stack.pop()
        yield here, location, node
        child = subset.PROPERTY if location == subset.ROOT else "nested"
        for key in _SCHEMA_MAPS:
            if isinstance(node.get(key), dict):
                for name, sub in node[key].items():
                    if isinstance(sub, dict):
                        where = child if key in ("properties", "$defs") else "nested"
                        stack.append((here + [key, name], where, sub))
        for key in _SCHEMA_VALUES:
            if isinstance(node.get(key), dict):
                where = child if key == "additionalProperties" else "nested"
                stack.append((here + [key], where, node[key]))
        for key in _SCHEMA_LISTS:
            if isinstance(node.get(key), list):
                for index, sub in enumerate(node[key]):
                    if isinstance(sub, dict):
                        stack.append((here + [key, index], "nested", sub))


def _check_schema(schema, fail):
    for error in Draft202012Validator(Draft202012Validator.META_SCHEMA).iter_errors(schema):
        fail("invalid_schema", pointer(["schema", *error.absolute_path]))
    if schema.get("type") != "object":
        fail("schema_not_object", "/schema/type")
    if "$schema" in schema and schema["$schema"] != subset.DIALECT:
        fail("unsupported_dialect", "/schema/$schema")
    definitions = schema.get("$defs") if isinstance(schema.get("$defs"), dict) else {}
    for path, location, node in subschemas(schema, ["schema"]):
        for keyword in node:
            rule = subset.rule_for(keyword)
            if rule is None:
                fail("unknown_keyword", pointer(path + [keyword]))
            elif rule.category == subset.REJECTED or (keyword in ("$id", "$schema") and location != subset.ROOT):
                fail("rejected_keyword", pointer(path + [keyword]))
        if "$ref" in node:
            _check_reference(node["$ref"], path, definitions, fail)


def _check_reference(ref, path, definitions, fail):
    match = REF.match(ref) if isinstance(ref, str) else None
    if match is None or match.group(1) not in definitions:
        fail("invalid_reference", pointer(path + ["$ref"]))
    elif path[-2:-1] == ["$defs"] or "$ref" in definitions[match.group(1)]:
        fail("reference_chain", pointer(path + ["$ref"]))
