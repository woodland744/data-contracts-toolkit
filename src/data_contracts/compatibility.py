"""The compatibility evaluator, old producer to new consumer (R8, R10-R12; KTD5-KTD7, KTD35).

compare_schemas(old, new, samples) decides whether every payload valid under the old schema is valid
under the new one. It works per key K: every property either side declares or requires, plus "*"
for every undeclared name. Old(K) is the set of values an old-valid payload may hold at K (absence
included when K is not required; an undeclared K takes the `additionalProperties` domain), New(K)
likewise, and the change is compatible when Old(K) is a subset of New(K) for every K. The subset has
no cross-field keywords, so this is exactly L(old) within L(new).

Each domain is a set per value kind (KTD34: int and decimal differ): enum members, an integer
interval (exclusive and decimal bounds normalised), a decimal interval with inclusivity, a string
length interval (with an unchanged pattern), or an opaque object or array. Containment is decided
exactly. A failing key gets a witness: a whole payload, valid under old and invalid under new, built
from the samples or from minimal values and always checked with the strict validator before it is
reported (KTD7). When no payload can be built, the finding says witness_unavailable; a constructed
witness that fails the check is an error (witness_inconsistent).

Review instead of a decision: a marker on either side (an unsupported construct), any change of a
declared type (R12), pattern, format, extension or `deprecated`, a pattern whose length bounds
tighten, and a contradictory old schema (a required key that no value can satisfy).
"""

import itertools
import re
from dataclasses import dataclass, field
from decimal import Decimal

from . import model, payloads, policies
from .model import ANY, FieldSpec
from .parser import pointer

UNKNOWN = object()  # the key standing for every undeclared name
UNKNOWN_PATH = "/*"
ABSENT = object()  # the witness "value" of a key left out
UNAVAILABLE = object()
NOTHING = FieldSpec(kinds=frozenset())
WITNESS_KINDS = ("int", "decimal", "string", "boolean", "null", "object", "array")
PICK_KINDS = ("string", "int", "decimal", "boolean", "null", "object", "array")
MAX_WITNESS_LENGTH = 100_000
EXIT_CODES = {"compatible": 0, "incompatible": 1, "review_required": 2, "error": 3}
ORDER = ("compatible", "review_required", "incompatible", "error")

INCOMPATIBLE = ("required_added", "field_removed", "open_value_excluded", "unknown_field_excluded", "kind_removed",
                "enum_contracted", "bound_tightened")
REVIEW = ("unsupported", "type_changed", "pattern_changed", "format_changed", "extension_changed",
          "deprecated_changed", "pattern_bounds_changed", "contradictory_old")
COMPAT_RULES = {
    "required_added": "the new schema requires a field an old payload may omit",
    "field_removed": "an old payload may hold this field; the new schema no longer accepts it",
    "open_value_excluded": "the old schema accepted any value here (undeclared); the new declaration excludes some",
    "unknown_field_excluded": "the old schema accepted undeclared fields the new one excludes",
    "kind_removed": "a kind of value (null, integer, decimal, string, ...) the old schema accepted is gone",
    "enum_contracted": "an allowed value was removed",
    "bound_tightened": "a numeric or length bound excludes an old valid value",
    "unsupported": "a construct outside the supported subset (the rule names its schema pointer)",
    "type_changed": "the declared type changed; a type change needs review, even when wider (R12)",
    "pattern_changed": "the pattern changed; patterns are compared as text, not reasoned about",
    "format_changed": "the format changed",
    "extension_changed": "an x-* extension changed (the rule names it)",
    "deprecated_changed": "the deprecated flag changed",
    "pattern_bounds_changed": "length bounds tightened under a pattern; the effect cannot be decided",
    "contradictory_old": "no value satisfies this required field in the old schema, so no old payload exists",
    "witness_unavailable": "no full old-valid payload could be built (for example a required patterned field "
                           "without a sample); the decision stands",
    "witness_inconsistent": "a constructed witness failed its own check; nothing is reported as a witness",
}
SEVERITY = {**{code: "incompatible" for code in INCOMPATIBLE}, **{code: "review_required" for code in REVIEW},
            "witness_unavailable": "info", "witness_inconsistent": "error"}


@dataclass(frozen=True, order=True)
class CompatFinding:
    path: str  # the payload key ("/name", "/*" for undeclared fields, "" for the whole object)
    code: str
    rule: str = ""
    witness: object = field(default=None, compare=False)

    @property
    def severity(self):
        return SEVERITY[self.code]

    def __str__(self):
        rule = f" ({self.rule})" if self.rule else ""
        return f"{self.code} at {self.path or '/'}{rule}: {COMPAT_RULES[self.code]}"


@dataclass(frozen=True)
class CompatResult:
    findings: tuple
    direction: str = "old-producer-to-new-consumer"

    @property
    def decision(self):
        return worst(SEVERITY[f.code] for f in self.findings if SEVERITY[f.code] != "info")

    @property
    def exit_code(self):
        return EXIT_CODES[self.decision]


@dataclass(frozen=True)
class ContractComparison:
    """The structural result and the metadata findings of two envelopes, kept apart (U8)."""
    structural: CompatResult
    metadata: tuple

    @property
    def decision(self):
        reviews = ["review_required" for f in self.metadata if f.severity == "review_required"]
        return worst([self.structural.decision, *reviews])

    @property
    def exit_code(self):
        return EXIT_CODES[self.decision]


def worst(decisions):
    return max(decisions, key=ORDER.index, default="compatible")


def compare(old_envelope, new_envelope, samples=()):
    """Compare two envelopes that passed the envelope checks: their schemas, then their metadata."""
    return ContractComparison(compare_schemas(old_envelope["schema"], new_envelope["schema"], samples),
                              policies.compare_metadata(old_envelope, new_envelope))


# --- value sets per kind ---

@dataclass(frozen=True)
class Members:
    values: frozenset

    def contains(self, value):
        return value in self.values


@dataclass(frozen=True)
class IntRange:
    low: int = None
    high: int = None

    def contains(self, value):
        return (self.low is None or value >= self.low) and (self.high is None or value <= self.high)

    def empty(self):
        return self.low is not None and self.high is not None and self.low > self.high


@dataclass(frozen=True)
class DecRange:
    low: Decimal = None
    low_in: bool = True
    high: Decimal = None
    high_in: bool = True

    def contains(self, value):
        above = self.low is None or value > self.low or (value == self.low and self.low_in)
        below = self.high is None or value < self.high or (value == self.high and self.high_in)
        return above and below

    def empty(self):
        if self.low is None or self.high is None:
            return False
        return self.low > self.high or (self.low == self.high and not (self.low_in and self.high_in))


@dataclass(frozen=True)
class StrRange:
    min_len: int = 0
    max_len: int = None
    pattern: str = None

    def contains(self, value):
        return (len(value) >= self.min_len and (self.max_len is None or len(value) <= self.max_len)
                and (self.pattern is None or re.search(self.pattern, value) is not None))

    def empty(self):
        return self.max_len is not None and self.min_len > self.max_len


@dataclass(frozen=True)
class Opaque:
    kind: str

    def contains(self, value):
        return True


@dataclass(frozen=True)
class Domain:
    absent: bool
    parts: dict  # kind -> Members | IntRange | DecRange | StrRange | Opaque

    def contains(self, value):
        part = self.parts.get(model.kind_of(value))
        return part is not None and part.contains(value)


def domain(spec, absent):
    """The values (and absence) a key admits under one schema."""
    spec = ANY if spec is True else NOTHING if spec is False else spec
    parts = {}
    for kind in spec.kinds:
        part = _part(spec, kind)
        if part is not None:
            parts[kind] = part
    return Domain(absent, parts)


def _part(spec, kind):
    if spec.enum is not None:
        values = frozenset(v for k, v in spec.enum if k == kind and _member_passes(spec, kind, v))
        return Members(values) if values else None
    if kind == "null":
        return Members(frozenset({None}))
    if kind == "boolean":
        return Members(frozenset({True, False}))
    if kind == "int":
        part = IntRange(*model.integer_bounds(spec))
    elif kind == "decimal":
        part = DecRange(*model.decimal_bounds(spec))
    elif kind == "string":
        part = StrRange(spec.min_length or 0, spec.max_length, spec.pattern)
    else:
        return Opaque(kind)
    return None if part.empty() else part


def _member_passes(spec, kind, value):
    if kind == "int":
        return IntRange(*model.integer_bounds(spec)).contains(value)
    if kind == "decimal":
        return DecRange(*model.decimal_bounds(spec)).contains(value)
    if kind == "string":
        return StrRange(spec.min_length or 0, spec.max_length, spec.pattern).contains(value)
    return True


# --- containment and witnesses ---

def first_failure(old, new):
    """None when old is within new; else (reason, witness value, or UNAVAILABLE), or ("review", code)."""
    if old.absent and not new.absent:
        return "required_added", ABSENT
    for kind in WITNESS_KINDS:
        if kind not in old.parts:
            continue
        failure = _part_failure(old.parts[kind], new.parts.get(kind), kind)
        if failure is not None:
            return failure
    return None


def _part_failure(old, new, kind):
    if new is None:
        return "kind_removed", pick(old)
    if isinstance(old, Opaque):
        return None
    reason = "enum_contracted" if isinstance(new, Members) else "bound_tightened"
    if isinstance(old, Members):
        missing = sorted((v for v in old.values if not new.contains(v)), key=_order)
        return (reason, missing[0]) if missing else None
    if isinstance(old, StrRange):
        return _string_failure(old, new, reason)
    contained = _range_within(old, new) if not isinstance(new, Members) else False
    if contained:
        return None
    for value in _candidates(old, new, kind):
        if old.contains(value) and not new.contains(value):
            return reason, value
    if isinstance(new, Members) and isinstance(old, IntRange) and old.low is not None and old.high is not None:
        return None  # a finite integer range all of whose values are members
    return (reason, UNAVAILABLE) if not isinstance(new, Members) else None


def _range_within(old, new):
    if isinstance(old, IntRange):
        return ((new.low is None or (old.low is not None and old.low >= new.low))
                and (new.high is None or (old.high is not None and old.high <= new.high)))
    low_ok = new.low is None or (old.low is not None and (
        old.low > new.low or (old.low == new.low and (new.low_in or not old.low_in))))
    high_ok = new.high is None or (old.high is not None and (
        old.high < new.high or (old.high == new.high and (new.high_in or not old.high_in))))
    return low_ok and high_ok


def _candidates(old, new, kind):
    """Values to try as a witness, the old boundaries first: exact for the decisions above, and complete
    for intervals (each excluded region touches a boundary or lies beyond a new bound)."""
    if kind == "int":
        points = [old.low, old.high]
        if isinstance(new, IntRange):
            points += [None if new.low is None else new.low - 1, None if new.high is None else new.high + 1]
        else:
            start = old.low if old.low is not None else (old.high - len(new.values) if old.high is not None else 0)
            points += list(range(start, start + len(new.values) + 1))
        return [p for p in points if p is not None]
    half = Decimal("0.5")
    bounds = [b for b in (old.low, old.high, getattr(new, "low", None), getattr(new, "high", None)) if b is not None]
    points = [old.low, old.high]
    for b in bounds:
        points += [b - half, b + half, b - Decimal("0.001"), b + Decimal("0.001")]
    points += [(a + b) / 2 for a, b in itertools.combinations(bounds, 2)]
    points += [Decimal("0.5"), Decimal("-0.5")]
    if isinstance(new, Members):
        points += [m + Decimal("0.001") for m in new.values]
    return [_decimal_literal(p) for p in points if p is not None]


def _string_failure(old, new, reason):
    if isinstance(new, StrRange):
        if old.min_len >= new.min_len and (new.max_len is None or (old.max_len is not None and old.max_len <= new.max_len)):
            return None
        if old.pattern is not None:
            return "review", "pattern_bounds_changed"
        length = old.min_len if old.min_len < new.min_len else (
            old.max_len if old.max_len is not None else new.max_len + 1)
        return reason, ("a" * length if length <= MAX_WITNESS_LENGTH else UNAVAILABLE)
    if old.pattern is not None:
        return "review", "pattern_bounds_changed"
    if old.max_len == 0:
        return None if "" in new.values else (reason, "")
    for length in itertools.count(old.min_len):
        if length > MAX_WITNESS_LENGTH or (old.max_len is not None and length > old.max_len):
            return None
        for letter in "abcdefghijklmnopqrstuvwxyz":
            if letter * length not in new.values:
                return reason, letter * length
    return None


def pick(part):
    """A value of the part, preferring small ones; UNAVAILABLE when none can be built (a pattern)."""
    if isinstance(part, Members):
        return sorted(part.values, key=_order)[0]
    if isinstance(part, IntRange):
        for value in (0, part.low, part.high):
            if value is not None and part.contains(value):
                return value
    if isinstance(part, DecRange):
        for value in _candidates(part, DecRange(), "decimal") + [Decimal("0.5")]:
            if part.contains(value):
                return value
    if isinstance(part, StrRange):
        return UNAVAILABLE if part.pattern is not None or part.min_len > MAX_WITNESS_LENGTH else "a" * part.min_len
    if isinstance(part, Opaque):
        return {} if part.kind == "object" else []
    return UNAVAILABLE


def _order(value):
    return (value is None, str(type(value)), value if value is not None else 0)


def _decimal_literal(value):
    """A Decimal written with a fraction, so it stays the decimal kind when written out (KTD34)."""
    value = Decimal(value)
    if value.as_tuple().exponent >= 0:
        value = Decimal(f"{int(value)}.0")
    return value


# --- per key ---

def _spec(object_model, key):
    if key is not UNKNOWN and key in object_model.properties:
        return object_model.properties[key]
    return object_model.additional


def _domain(object_model, key):
    absent = key is UNKNOWN or key not in object_model.required
    return domain(_spec(object_model, key), absent)


def _review(old, new):
    """Review codes for a key both sides give a value schema."""
    old = ANY if old is True else old
    new = ANY if new is True else new
    if not isinstance(old, FieldSpec) or not isinstance(new, FieldSpec):
        return []
    codes = []
    if old.typed is not None and new.typed is not None and old.typed - {"null"} != new.typed - {"null"}:
        codes.append("type_changed")
    for attribute, code in (("pattern", "pattern_changed"), ("format", "format_changed"),
                            ("extensions", "extension_changed"), ("deprecated", "deprecated_changed")):
        if getattr(old, attribute) != getattr(new, attribute):
            codes.append(code)
    return codes


def compare_schemas(old_schema, new_schema, samples=()):
    old, new = model.normalise(old_schema), model.normalise(new_schema)
    if old.markers or new.markers:
        return CompatResult(tuple(sorted({CompatFinding("", "unsupported", m.path) for m in old.markers + new.markers})))
    findings = [CompatFinding("", "extension_changed", name)
                for name in sorted({k for k, _ in set(old.extensions) ^ set(new.extensions)})]
    keys = sorted(set(old.properties) | set(new.properties) | old.required | new.required)
    paths = {key: pointer([(key, ordinal)]) for ordinal, key in enumerate(keys, 1)}
    paths[UNKNOWN] = UNKNOWN_PATH
    contradictions = [key for key in sorted(old.required) if not _domain(old, key).parts]
    if contradictions:
        return CompatResult(tuple(sorted(findings + [CompatFinding(paths[k], "contradictory_old") for k in contradictions])))
    context = _Witnesses(old, old_schema, new_schema, new, samples)
    for key in keys + [UNKNOWN]:
        old_spec, new_spec = _spec(old, key), _spec(new, key)
        markers = [m for spec in (old_spec, new_spec) if isinstance(spec, FieldSpec) for m in spec.markers]
        if markers:
            findings += [CompatFinding(paths[key], "unsupported", m.path) for m in sorted(set(markers))]
            continue
        review = _review(old_spec, new_spec) if key is not UNKNOWN and key in old.properties and key in new.properties \
            else _review(old_spec, new_spec) if key is UNKNOWN else []
        if review:
            findings += [CompatFinding(paths[key], code) for code in review]
            continue
        failure = first_failure(_domain(old, key), _domain(new, key))
        if failure is None:
            continue
        reason, value = failure
        if reason == "review":
            findings.append(CompatFinding(paths[key], value))
            continue
        findings += context.finding(paths[key], key, _refine(reason, key, old, new), value)
    return CompatResult(tuple(sorted(findings)))


def _refine(reason, key, old, new):
    if reason == "required_added":
        return reason
    if key is UNKNOWN:
        return "unknown_field_excluded"
    if key in old.properties and key not in new.properties:
        return "field_removed"
    if key not in old.properties and key in new.properties:
        return "open_value_excluded"
    return reason


class _Witnesses:
    """Builds and checks witnesses: a whole payload, valid under old, invalid under new."""

    def __init__(self, old, old_schema, new_schema, new, samples):
        self.old, self.samples = old, [s for s in samples if isinstance(s, dict)]
        self.old_validator, self.new_validator = payloads.validator_for(old_schema), payloads.validator_for(new_schema)
        self.declared = set(old.properties) | set(new.properties)

    def finding(self, path, key, code, value):
        payload = self._payload(key, value)
        if payload is UNAVAILABLE:
            return [CompatFinding(path, code), CompatFinding(path, "witness_unavailable")]
        if not (self.old_validator.is_valid(payload) and not self.new_validator.is_valid(payload)):
            return [CompatFinding(path, "witness_inconsistent")]
        return [CompatFinding(path, code, witness=payload)]

    def _payload(self, key, value):
        if value is UNAVAILABLE:
            return UNAVAILABLE
        base = {}
        for name in sorted(self.old.required):
            if name == key:
                continue
            chosen = self._value(name)
            if chosen is UNAVAILABLE:
                return UNAVAILABLE
            base[name] = chosen
        if value is ABSENT:
            return base
        return _place(base, self._name(key), value)

    def _value(self, name):
        old_domain = _domain(self.old, name)
        for sample in self.samples:
            if name in sample and old_domain.contains(sample[name]):
                return sample[name]
        for kind in PICK_KINDS:
            if kind in old_domain.parts:
                chosen = pick(old_domain.parts[kind])
                if chosen is not UNAVAILABLE:
                    return chosen
        return UNAVAILABLE

    def _name(self, key):
        if key is not UNKNOWN:
            return key
        for suffix in itertools.count(1):
            name = "unknown_field" if suffix == 1 else f"unknown_field_{suffix}"
            if name not in self.declared:
                return name


def _place(payload, key, value):
    return dict(payload, **{key: value})
