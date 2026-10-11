"""Envelope checks for format_version 1 (R1, R3, R4; docs/format.md).

check(value, policy, indicator_ids) returns an EnvelopeResult: findings, each a stable code and the
JSON Pointer of its place, sorted by (path, code); exit code 1 when there are any, 0 otherwise. Every
result records the policy it was checked against and carries NOTICE: the classification, retention
and indicator checks validate declared metadata and enforce nothing at runtime.

A missing indicator manifest (when the contract references indicators), or a broken manifest or
policy, is a ConfigError (exit 3), never an invalid envelope. Unreadable input is the parser's
InputError (exit 3). No message contains a value from the input: findings name the path and the rule.

The schema is checked against the 2020-12 meta-schema, the supported dialect, the keyword table
(data_contracts.subset: unknown and rejected keywords are errors anywhere in the schema; unsupported
ones are not, and neither is a keyword outside the places its rule names, because payload validation
supports it and compatibility marks it for review) and the reference rule (only #/$defs/<name>,
resolving, never to another reference).
"""

import re
from dataclasses import dataclass
from importlib import resources

from jsonschema import Draft202012Validator

from . import parser, subset
from .parser import CONTROL_OR_SEPARATOR, Limits, pointer

NOTICE = ("Classifications, retention and quality indicators are declared metadata: these checks validate the "
          "declarations only and enforce nothing at runtime.")
FINDING_EXIT_CODE = 1  # invalid or incompatible (R14)
REVIEW_EXIT_CODE = 2  # review required

REQUIRED_KEYS = ("format_version", "name", "version", "owner", "schema", "classifications", "retention", "quality")
ENVELOPE_KEYS = REQUIRED_KEYS + ("semantics",)
POLICY_KEYS = ("policy_version", "classifications", "retention_days", "limits", "validation")
# validation key -> (lowest, highest) allowed (KTD33)
VALIDATION_BOUNDS = {"sample_deadline_ms": (10, 60_000), "total_deadline_ms": (1_000, 3_600_000),
                     "worker_memory_mib": (128, 4096)}
KEY_ROLES = ("event_identity", "entity_identity", "entity_revision")
MONEY_UNITS = ("minor", "major")
MAX_VERSION = 2**31 - 1
MAX_MEANING = 200

NAME = re.compile(r"[a-z][a-z0-9_]{0,63}(?![\s\S])")
TEAM = re.compile(r"[a-z0-9][a-z0-9-]{0,63}(?![\s\S])")
IDENTIFIER = NAME  # indicator ids and classification labels
TIMEZONE = re.compile(r"[A-Za-z0-9_+:/-]{1,64}(?![\s\S])")
FREE_TEXT_FORBIDDEN = re.compile("[" + CONTROL_OR_SEPARATOR + "]")  # in meanings and indicator descriptions
POINTER = re.compile("/(?:[^~" + CONTROL_OR_SEPARATOR + r"]|~[01])*(?![\s\S])")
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
    "reference_chain": "a definition must be a leaf: no $ref inside $defs, and no $ref to a definition that is one",
    "invalid_pattern": "the regular expression does not compile (payload validation runs it with Python's re)",
}

CONFIG_RULES = {
    "indicator_manifest_missing": "the contract references quality indicators but no indicator manifest was given",
    "invalid_indicator_manifest": "the indicator manifest is not valid",
    "invalid_policy": "the policy is not valid",
    "samples_not_a_directory": "the samples path is not a directory (symlinks are not followed)",
    "samples_unreadable": "a directory below the samples path cannot be listed",
    "no_samples": "the samples directory holds no files",
    "too_many_samples": "the samples directory holds more entries than the limit (docs/format.md)",
    "validation_worker_failed": "the sample validation worker could not start",
}

@dataclass(frozen=True, order=True)
class Finding:
    path: str
    code: str

    def __str__(self):
        return f"{self.code} at {self.path or '/'}: {FINDING_RULES[self.code]}"


class ConfigError(Exception):
    """A configuration the checks cannot run with (exit 3). The message names the rule and path only."""

    exit_code = parser.EXIT_CODE

    def __init__(self, code, location=""):
        self.code, self.pointer = code, location
        super().__init__(f"{code}: {CONFIG_RULES[code]} at {location or '/'}")


@dataclass(frozen=True)
class Validation:
    """How sample validation is bounded (KTD33): per-sample and total deadlines, the worker's memory."""
    sample_deadline_ms: int = 2000
    total_deadline_ms: int = 600_000
    worker_memory_mib: int = 512


@dataclass(frozen=True)
class Policy:
    version: int
    classifications: tuple
    retention_min: int
    retention_max: int
    limits: Limits
    validation: Validation = Validation()


DEFAULT_POLICY = Policy(version=1, classifications=("public", "internal", "personal"), retention_min=1,
                        retention_max=3650, limits=Limits())


@dataclass(frozen=True)
class EnvelopeResult:
    findings: tuple
    policy: Policy
    notice: str = NOTICE

    @property
    def decision(self):
        return "invalid" if self.findings else "valid"

    @property
    def exit_code(self):
        return FINDING_EXIT_CODE if self.findings else 0

    @property
    def policy_version(self):
        return self.policy.version


def is_int(value):
    return type(value) is int


# --- policy and manifest ---

def _reject(code):
    def bad(*parts):
        raise ConfigError(code, pointer(parts))
    return bad


def _exact_keys(obj, names, path, bad):
    """bad() at the first key outside names, then at the first of names that is missing."""
    for key in obj:
        if key not in names:
            bad(*path, key)
    for key in names:
        if key not in obj:
            bad(*path, key)


def policy_from_value(value):
    bad = _reject("invalid_policy")
    if not isinstance(value, dict):
        bad()
    _exact_keys(value, POLICY_KEYS, (), bad)
    if not is_int(value["policy_version"]) or value["policy_version"] != 1:
        bad("policy_version")
    vocabulary = value["classifications"]
    if not isinstance(vocabulary, list) or not vocabulary:
        bad("classifications")
    seen = set()
    for index, item in enumerate(vocabulary):
        if not isinstance(item, str) or not IDENTIFIER.match(item) or item in seen:
            bad("classifications", index)
        seen.add(item)
    low, high = _int_pair(value["retention_days"], ("min", "max"), "retention_days", 36500, bad)
    if low > high:
        bad("retention_days")
    max_bytes, max_depth = _int_pair(value["limits"], ("max_bytes", "max_depth"), "limits", 64 * 1024 * 1024, bad)
    if max_depth > 256:
        bad("limits", "max_depth")
    bounds = value["validation"]
    if not isinstance(bounds, dict):
        bad("validation")
    _exact_keys(bounds, tuple(VALIDATION_BOUNDS), ("validation",), bad)
    for name, (lowest, highest) in VALIDATION_BOUNDS.items():
        if not is_int(bounds[name]) or not lowest <= bounds[name] <= highest:
            bad("validation", name)
    if bounds["sample_deadline_ms"] > bounds["total_deadline_ms"]:
        bad("validation")
    return Policy(version=1, classifications=tuple(vocabulary), retention_min=low, retention_max=high,
                  limits=Limits(max_bytes=max_bytes, max_depth=max_depth),
                  validation=Validation(**{name: bounds[name] for name in VALIDATION_BOUNDS}))


def _int_pair(value, names, key, high, bad):
    """Two integers from 1 to high under value[name]."""
    if not isinstance(value, dict):
        bad(key)
    _exact_keys(value, names, (key,), bad)
    for name in names:
        if not is_int(value[name]) or not 1 <= value[name] <= high:
            bad(key, name)
    return [value[name] for name in names]


def load_policy(path):
    return policy_from_value(parser.load(path)[0])


def manifest_from_value(value):
    """The set of indicator ids a manifest declares."""
    bad = _reject("invalid_indicator_manifest")
    if not isinstance(value, dict):
        bad()
    for key in value:
        if key not in ("manifest_version", "indicators"):
            bad(key)
    if not is_int(value.get("manifest_version")) or value["manifest_version"] != 1:
        bad("manifest_version")
    if not isinstance(value.get("indicators"), list):
        bad("indicators")
    ids = set()
    for index, entry in enumerate(value["indicators"]):
        if not isinstance(entry, dict):
            bad("indicators", index)
        for key in entry:
            if key not in ("id", "description"):
                bad("indicators", index, key)
        if not isinstance(entry.get("id"), str) or not IDENTIFIER.match(entry["id"]) or entry["id"] in ids:
            bad("indicators", index, "id")
        description = entry.get("description")
        if not isinstance(description, str) or not description or FREE_TEXT_FORBIDDEN.search(description):
            bad("indicators", index, "description")
        ids.add(entry["id"])
    return frozenset(ids)


def load_manifest(path, limits=parser.DEFAULT_LIMITS):
    return manifest_from_value(parser.load(path, limits)[0])


def packaged_schema(name):
    """A JSON Schema shipped in the package (schemas/NAME), a fresh copy."""
    return parser.parse(resources.files("data_contracts").joinpath("schemas", name).read_bytes(), "json")


def envelope_schema():
    """The published structural schema of format_version 1 (schemas/envelope.v1.json), a fresh copy."""
    return packaged_schema("envelope.v1.json")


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
        return EnvelopeResult((Finding("", "envelope_not_object"),), policy)
    _keys(value, ENVELOPE_KEYS, [], fail, REQUIRED_KEYS)
    if "format_version" in value and not (is_int(value["format_version"]) and value["format_version"] == 1):
        fail("unsupported_format_version", "/format_version")
    if "name" in value:
        _string(value["name"], NAME, "invalid_name", "/name", fail)
    if "version" in value and not (is_int(value["version"]) and 1 <= value["version"] <= MAX_VERSION):
        fail("invalid_version", "/version")
    _owner(value, fail)
    fields = _schema(value, fail)
    _classifications(value, fields, policy, fail)
    _retention(value, policy, fail)
    _quality(value, indicator_ids, fail)
    _semantics(value, fields, fail)
    return EnvelopeResult(one_per_path(found), policy)


# One finding per pointer: the more specific rule wins. invalid_schema (the meta-schema's generic verdict)
# ranks last, so a rule code at the same place replaces it; otherwise FINDING_RULES order decides.
_RANK = {code: rank for rank, code in enumerate(sorted(FINDING_RULES, key=lambda c: c == "invalid_schema"))}


def one_per_path(found):
    best = {}
    for finding in found:
        if finding.path not in best or _RANK[finding.code] < _RANK[best[finding.path].code]:
            best[finding.path] = finding
    return tuple(sorted(best.values()))


def _keys(obj, allowed, path, fail, required=None):
    """unknown_key for each key outside allowed (by position, so two such keys never share a path);
    missing_element for each of required (default: allowed)."""
    for ordinal, key in enumerate(obj, 1):
        if key not in allowed:
            fail("unknown_key", pointer(path + [(key, ordinal)]))
    for key in allowed if required is None else required:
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


def _owner(value, fail):
    owner = _object(value, "owner", fail)
    if owner is not None:
        _keys(owner, ("team",), ["owner"], fail)
        if "team" in owner:
            _string(owner["team"], TEAM, "invalid_owner_team", "/owner/team", fail)


def _schema(value, fail):
    """Check the payload schema; return its declared top-level fields, or None without a usable schema.
    Pointers are then not cross-checked, so one broken schema gives one finding, not one per pointer."""
    if "schema" not in value:
        return None
    schema = value["schema"]
    if not isinstance(schema, dict):
        fail("wrong_type", "/schema")
        return None
    _check_schema(schema, fail)
    if "properties" not in schema:
        return set()
    properties = schema["properties"]
    return set(properties) if isinstance(properties, dict) else None  # malformed: reported once, never cascaded


def _retention(value, policy, fail):
    retention = _object(value, "retention", fail)
    if retention is None:
        return
    _keys(retention, ("days",), ["retention"], fail)
    if "days" in retention:
        days = retention["days"]
        if not is_int(days):
            fail("wrong_type", "/retention/days")
        elif not policy.retention_min <= days <= policy.retention_max:
            fail("retention_out_of_domain", "/retention/days")


NESTED = object()  # field_of() for a pointer below a top-level property


def field_of(text):
    """The top-level property a JSON Pointer names, NESTED for a deeper pointer, or None if it is no pointer."""
    if not isinstance(text, str) or not POINTER.match(text):
        return None
    parts = text[1:].split("/")
    if len(parts) != 1:
        return NESTED
    return parts[0].replace("~1", "/").replace("~0", "~")


def _names_no_field(name, fields):
    """True when a pointer's target is not a declared top-level field (only checked with a usable schema)."""
    return fields is not None and (name is NESTED or name not in fields)


def _classifications(value, fields, policy, fail):
    entries = _object(value, "classifications", fail)
    vocabulary = frozenset(policy.classifications)
    for ordinal, (key, label) in enumerate((entries or {}).items(), 1):
        path = pointer(["classifications", (key, ordinal)])
        name = field_of(key)
        if name is None:
            fail("invalid_pointer", path)
        elif _names_no_field(name, fields):
            fail("unknown_classification_path", path)
        if not isinstance(label, str):
            fail("wrong_type", path)
        elif label not in vocabulary:
            fail("unknown_classification", path)


def _quality(value, indicator_ids, fail):
    quality = _object(value, "quality", fail)
    if quality is None:
        return
    _keys(quality, ("indicators",), ["quality"], fail)
    if "indicators" not in quality:
        return
    indicators = quality["indicators"]
    if not isinstance(indicators, list):
        fail("wrong_type", "/quality/indicators")
        return
    if indicators and indicator_ids is None:
        raise ConfigError("indicator_manifest_missing", "/quality/indicators")
    seen = set()
    for index, item in enumerate(indicators):
        path = pointer(["quality", "indicators", index])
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
    _keys(semantics, ("keys", "money", "timestamps"), ["semantics"], fail, required=())
    for part, check_entry in (("keys", _semantic_key), ("money", _semantic_money),
                              ("timestamps", _semantic_timestamp)):
        if part not in semantics:
            continue
        if not isinstance(semantics[part], dict):
            fail("wrong_type", pointer(["semantics", part]))
            continue
        for ordinal, (key, declared) in enumerate(semantics[part].items(), 1):
            path = ["semantics", part, (key, ordinal)]
            _semantic_pointer(key, path, fields, fail)
            check_entry(declared, path, fields, fail)


def _semantic_key(role, path, _fields, fail):
    if role not in KEY_ROLES:
        fail("invalid_semantics", pointer(path))


def _semantic_money(declared, path, fields, fail):
    if not isinstance(declared, dict):
        fail("invalid_semantics", pointer(path))
        return
    _keys(declared, ("unit", "currency_field"), path, fail)
    if "unit" in declared and declared["unit"] not in MONEY_UNITS:
        fail("invalid_semantics", pointer(path + ["unit"]))
    if "currency_field" in declared:
        _semantic_pointer(declared["currency_field"], path + ["currency_field"], fields, fail)


def _semantic_timestamp(declared, path, _fields, fail):
    if not isinstance(declared, dict):
        fail("invalid_semantics", pointer(path))
        return
    _keys(declared, ("meaning", "timezone"), path, fail)
    meaning, zone = declared.get("meaning"), declared.get("timezone")
    if "meaning" in declared and (not isinstance(meaning, str) or not 1 <= len(meaning) <= MAX_MEANING
                                  or FREE_TEXT_FORBIDDEN.search(meaning)):
        fail("invalid_semantics", pointer(path + ["meaning"]))
    if "timezone" in declared and (not isinstance(zone, str) or not TIMEZONE.match(zone)):
        fail("invalid_semantics", pointer(path + ["timezone"]))


def _semantic_pointer(text, path, fields, fail):
    name = field_of(text)
    if name is None:
        fail("invalid_semantics", pointer(path))
    elif _names_no_field(name, fields):
        fail("unknown_semantics_path", pointer(path))


# --- the payload schema ---

_META_VALIDATOR = Draft202012Validator(Draft202012Validator.META_SCHEMA)
_SCHEMA_MAPS = ("properties", "patternProperties", "$defs", "dependentSchemas")
_SCHEMA_VALUES = ("additionalProperties", "items", "contains", "not", "if", "then", "else", "propertyNames",
                  "unevaluatedProperties", "unevaluatedItems", "contentSchema")
_SCHEMA_LISTS = ("allOf", "anyOf", "oneOf", "prefixItems")


def subschemas(schema, path):
    """(path, location, subschema) for the root and every object schema below it. The location is
    subset.ROOT, subset.PROPERTY (directly under the root's properties, $defs or additionalProperties)
    or subset.NESTED."""
    stack = [(path, subset.ROOT, schema)]
    while stack:
        here, location, node = stack.pop()
        yield here, location, node
        child = subset.PROPERTY if location == subset.ROOT else subset.NESTED
        for key in _SCHEMA_MAPS:
            if isinstance(node.get(key), dict):
                where = child if key in ("properties", "$defs") else subset.NESTED
                stack += [(here + [key, (name, ordinal)], where, sub)
                          for ordinal, (name, sub) in enumerate(node[key].items(), 1) if isinstance(sub, dict)]
        for key in _SCHEMA_VALUES:
            if isinstance(node.get(key), dict):
                stack.append((here + [key], child if key == "additionalProperties" else subset.NESTED, node[key]))
        for key in _SCHEMA_LISTS:
            if isinstance(node.get(key), list):
                stack += [(here + [key, index], subset.NESTED, sub) for index, sub in enumerate(node[key])
                          if isinstance(sub, dict)]


def _check_schema(schema, fail):
    for error in _META_VALIDATOR.iter_errors(schema):
        fail("invalid_schema", pointer(["schema", *parser.with_ordinals(schema, error.absolute_path)]))
    if schema.get("type") != "object":
        fail("schema_not_object", "/schema/type")
    if "$schema" in schema and schema["$schema"] != subset.DIALECT:
        fail("unsupported_dialect", "/schema/$schema")
    # A malformed $defs is reported once (invalid_schema); references into it are then not checked.
    definitions = schema.get("$defs", {}) if isinstance(schema.get("$defs", {}), dict) else None
    for path, location, node in subschemas(schema, ["schema"]):
        for keyword in node:
            rule = subset.rule_for(keyword)
            if rule is None:
                fail("unknown_keyword", pointer(path + [keyword]))
            elif rule.category == subset.REJECTED or (keyword in ("$id", "$schema") and location != subset.ROOT):
                fail("rejected_keyword", pointer(path + [keyword]))
        if "$ref" in node and definitions is not None:
            _check_reference(node["$ref"], path, definitions, fail)
        _check_patterns(node, path, fail)


def _check_patterns(node, path, fail):
    """Every pattern and patternProperties key must compile, or payload validation would crash on it."""
    if isinstance(node.get("pattern"), str) and not _compiles(node["pattern"]):
        fail("invalid_pattern", pointer(path + ["pattern"]))
    if isinstance(node.get("patternProperties"), dict):
        for ordinal, key in enumerate(node["patternProperties"], 1):
            if not _compiles(key):
                fail("invalid_pattern", pointer(path + ["patternProperties", (key, ordinal)]))


def _compiles(pattern):
    try:
        re.compile(pattern)
    except (re.error, RecursionError, OverflowError):
        return False
    return True


def _check_reference(ref, path, definitions, fail):
    """path is the referring schema's: ["schema", ...]. Definitions are leaf schemas (KTD28): any $ref at or
    below a root $defs entry (["schema", "$defs", name, ...]) is a reference_chain, so no cycle, through
    `not`, `anyOf` or any other applicator, can reach payload validation."""
    match = REF.match(ref) if isinstance(ref, str) else None
    if match is None or match.group(1) not in definitions:
        fail("invalid_reference", pointer(path + ["$ref"]))
        return
    target = definitions[match.group(1)]
    in_root_defs = len(path) >= 3 and path[1] == "$defs"
    if in_root_defs or (isinstance(target, dict) and "$ref" in target):
        fail("reference_chain", pointer(path + ["$ref"]))
