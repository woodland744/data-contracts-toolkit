"""The compatibility evaluator, old producer to new consumer (R8, R10-R12; KTD5-KTD7, KTD35, KTD37).

compare_schemas(old, new, samples) decides whether every payload valid under the old schema is valid
under the new one. It works per key K: every property either side declares or requires, plus "*"
for every undeclared name. Old(K) is the set of values an old-valid payload may hold at K (absence
included when K is not required; an undeclared K takes the `additionalProperties` domain), New(K)
likewise, and the change is compatible when Old(K) is a subset of New(K) for every K. The subset has
no cross-field keywords, so this is exactly L(old) within L(new).

Each domain is a set per value kind (KTD34: int and decimal differ): enum members, an integer
interval (exclusive and decimal bounds normalised), a decimal interval with inclusivity, a string
length interval with its pattern, or an opaque object or array. Containment is decided exactly: a
key is compatible only on a proof, never because no counterexample came to mind. Where a pattern makes
containment undecidable the key is review (pattern_undecidable). A failing key gets a witness: a whole
payload, valid under old and invalid under new, built from the samples or from minimal values and
always checked with the strict validator before it is reported (KTD7). When no payload can be built,
the finding says witness_unavailable; a constructed witness that fails the check is an error.

Review besides or instead of a decision: a marker on either side (an unsupported construct: the key, or
with a root marker the whole comparison, is review only), a change of a declared type (R12), pattern,
format, extension or `deprecated` (reported beside any break the same key shows), and a contradictory
old schema (a required key that no value can satisfy).
"""

import itertools
import re
from dataclasses import dataclass, field
from decimal import Decimal

from . import jsonout, model, parser, payloads, policies
from .envelope import FINDING_EXIT_CODE, REVIEW_EXIT_CODE
from .model import ANY, FieldSpec
from .parser import EXIT_CODE, pointer

UNKNOWN = object()  # the key standing for every undeclared name
UNKNOWN_PATH = "/*"
ABSENT = object()  # the witness "value" of a key left out
UNAVAILABLE = object()
NOTHING = FieldSpec(kinds=frozenset())
WITNESS_KINDS = ("int", "decimal", "string", "boolean", "null", "object", "array")
PICK_KINDS = ("string", "int", "decimal", "boolean", "null", "object", "array")
MAX_WITNESS_LENGTH = 100_000
EXIT_CODES = {"compatible": 0, "incompatible": FINDING_EXIT_CODE, "review_required": REVIEW_EXIT_CODE,
              "error": EXIT_CODE}
ORDER = ("compatible", "review_required", "incompatible", "error")

INCOMPATIBLE = ("required_added", "field_removed", "open_value_excluded", "unknown_field_excluded", "kind_removed",
                "enum_contracted", "bound_tightened")
REVIEW = ("unsupported", "type_changed", "pattern_changed", "format_changed", "extension_changed",
          "deprecated_changed", "pattern_undecidable", "contradictory_old")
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
    "pattern_undecidable": "a pattern takes part in a containment the evaluator cannot decide (a new or different "
                           "pattern, tighter length bounds under a pattern, or patterned strings against an enum)",
    "contradictory_old": "no value satisfies this required field in the old schema, so no old payload exists",
    "witness_unavailable": "no full old-valid payload could be built (for example a required patterned field "
                           "without a sample); the decision stands",
    "witness_inconsistent": "a constructed witness failed its own check; nothing is reported as a witness",
    "internal_error": "the evaluator failed unexpectedly (the rule names the exception type, never its message); "
                      "nothing is decided",
}
SEVERITY = {**{code: "incompatible" for code in INCOMPATIBLE}, **{code: "review_required" for code in REVIEW},
            "witness_unavailable": "info", "witness_inconsistent": "error", "internal_error": "error"}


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
        return worst([self.structural.decision, *(f.severity for f in self.metadata if f.severity in ORDER)])

    @property
    def exit_code(self):
        return EXIT_CODES[self.decision]


def worst(decisions):
    return max(decisions, key=ORDER.index, default="compatible")


def compare(old_envelope, new_envelope, samples=()):
    """Compare two envelopes that passed the envelope checks: their schemas, then their metadata."""
    structural = compare_schemas(old_envelope["schema"], new_envelope["schema"], samples)
    try:
        metadata = policies.compare_metadata(old_envelope, new_envelope)
    except Exception as exc:  # noqa: BLE001 - never an uncaught exception (exit 1); an error, exit 3 (KTD38)
        return ContractComparison(CompatResult((internal_error(exc),)), ())
    return ContractComparison(structural, metadata)


def internal_error(exc):
    """The finding for an unexpected exception: its type name only, never its message (it may hold a value)."""
    return CompatFinding("", "internal_error", type(exc).__name__)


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

    def single_point(self):
        return self.low is not None and self.low == self.high and self.low_in and self.high_in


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


def _range(spec, kind):
    """The interval a spec's bounds give one kind, or None for a kind without bounds."""
    if kind == "int":
        return IntRange(*model.integer_bounds(spec))
    if kind == "decimal":
        return DecRange(*model.decimal_bounds(spec))
    if kind == "string":
        return StrRange(spec.min_length or 0, spec.max_length, spec.pattern)
    return None


def domain(spec, absent):
    """The values (and absence) a key admits under one schema."""
    spec = ANY if spec is True else NOTHING if spec is False else spec
    members = {}
    for kind, value in spec.enum or ():
        members.setdefault(kind, []).append(value)
    parts = {}
    for kind in spec.kinds:
        bounds = _range(spec, kind)
        if spec.enum is not None:
            values = frozenset(v for v in members.get(kind, ()) if bounds is None or bounds.contains(v))
            part = Members(values) if values else None
        elif kind == "null":
            part = Members(frozenset({None}))
        elif kind == "boolean":
            part = Members(frozenset({True, False}))
        elif bounds is not None:
            part = None if bounds.empty() else bounds
        else:
            part = Opaque(kind)
        if part is not None:
            parts[kind] = part
    return Domain(absent, parts)


# --- containment and witnesses ---

REVIEW_MARK = "review"


def first_failure(old, new):
    """None when old is within new; else (reason, witness value or UNAVAILABLE) for the first kind that
    breaks, or (REVIEW_MARK, code) when no kind breaks but one is undecidable."""
    if old.absent and not new.absent:
        return "required_added", ABSENT
    review = unwritable = None
    for kind in WITNESS_KINDS:
        if kind not in old.parts:
            continue
        failure = _part_failure(old.parts[kind], new.parts.get(kind))
        if failure is None:
            continue
        if failure[0] == REVIEW_MARK:
            review = review or failure
        elif _writable(failure[1]):
            return failure
        else:  # a number too long to be read back as input: another kind may give a usable witness (KTD38)
            unwritable = unwritable or failure
    return unwritable or review


def _writable(value):
    if isinstance(value, bool) or not isinstance(value, (int, Decimal)):
        return True
    text = str(value) if isinstance(value, int) else jsonout.decimal_text(value)
    return len(text) <= parser.MAX_NUMBER_CHARS


def _part_failure(old, new):
    if new is None:
        return "kind_removed", pick(old)
    if isinstance(old, Opaque):
        return None
    reason = "enum_contracted" if isinstance(new, Members) else "bound_tightened"
    if isinstance(old, Members):
        missing = [v for v in old.values if not new.contains(v)]
        return (reason, min(missing, key=_order)) if missing else None
    if isinstance(old, StrRange):
        return _string_failure(old, new, reason)
    if isinstance(new, Members):
        return _range_vs_members(old, new, reason)
    if _range_within(old, new):
        return None
    for value in _boundary_candidates(old, new):
        if old.contains(value) and not new.contains(value):
            return reason, value
    return reason, UNAVAILABLE


def _range_within(old, new):
    if isinstance(old, IntRange):
        return ((new.low is None or (old.low is not None and old.low >= new.low))
                and (new.high is None or (old.high is not None and old.high <= new.high)))
    low_ok = new.low is None or (old.low is not None and (
        old.low > new.low or (old.low == new.low and (new.low_in or not old.low_in))))
    high_ok = new.high is None or (old.high is not None and (
        old.high < new.high or (old.high == new.high and (new.high_in or not old.high_in))))
    return low_ok and high_ok


def _boundary_candidates(old, new):
    """The old boundaries, then one past each new bound: each region old admits and new does not touches
    one of these (for decimals, also the midpoints between the bounds)."""
    if isinstance(old, IntRange):
        points = [old.low, old.high, None if new.low is None else new.low - 1, None if new.high is None else new.high + 1]
        return [p for p in points if p is not None]
    bounds = [b for b in (old.low, old.high, new.low, new.high) if b is not None]
    points = [old.low, old.high, *(b + d for b in bounds for d in (Decimal("-0.5"), Decimal("0.5")))]
    points += [(a + b) / 2 for a, b in itertools.combinations(bounds, 2)]
    return [_decimal_literal(p) for p in points if p is not None]


def _range_vs_members(old, new, reason):
    """An interval against a finite member set: decided exactly."""
    if isinstance(old, IntRange):
        if old.low is not None and old.high is not None and old.high - old.low + 1 <= len(new.values):
            missing = next((v for v in range(old.low, old.high + 1) if v not in new.values), None)
            return None if missing is None else (reason, missing)
        start = old.low if old.low is not None else (old.high - len(new.values) if old.high is not None else 0)
        return reason, next(v for v in range(start, start + len(new.values) + 1) if v not in new.values)
    if old.single_point():
        return None if old.low in new.values else (reason, _decimal_literal(old.low))
    # a decimal interval of more than one point is infinite: it is never within a finite set
    inside = sorted({m for m in new.values if old.contains(m)} | {b for b in (old.low, old.high) if b is not None})
    candidates = list(inside) + [(a + b) / 2 for a, b in zip(inside, inside[1:])]
    candidates += [inside[0] - 1] if old.low is None and inside else []
    candidates += [inside[-1] + 1] if old.high is None and inside else []
    candidates += [] if inside else [Decimal("0.5")]
    for value in candidates:
        if old.contains(value) and value not in new.values:
            return reason, _decimal_literal(value)
    return reason, UNAVAILABLE


def _string_failure(old, new, reason):
    if isinstance(new, StrRange):
        if new.pattern is not None and new.pattern != old.pattern:
            return REVIEW_MARK, "pattern_undecidable"
        if old.min_len >= new.min_len and (new.max_len is None or (old.max_len is not None and old.max_len <= new.max_len)):
            return None  # old's pattern (if any) only narrows old further
        if old.pattern is not None:
            return REVIEW_MARK, "pattern_undecidable"
        length = old.min_len if old.min_len < new.min_len else (
            old.max_len if old.max_len is not None else new.max_len + 1)
        return reason, ("a" * length if length <= MAX_WITNESS_LENGTH else UNAVAILABLE)
    if old.pattern is not None:
        return REVIEW_MARK, "pattern_undecidable"
    if old.max_len == 0:
        return None if "" in new.values else (reason, "")
    # strings of any length >= 1 are infinitely many: never within a finite set
    length = max(old.min_len, 1)
    if length > MAX_WITNESS_LENGTH:
        return reason, UNAVAILABLE
    for index in range(len(new.values) + 1):
        candidate = (chr(ord("a") + index) if index < 26 else chr(0x100 + index)) * length
        if candidate not in new.values:
            return reason, candidate
    return reason, UNAVAILABLE


def pick(part):
    """A value of the part, preferring small ones; UNAVAILABLE when none can be built (a pattern)."""
    if isinstance(part, Members):
        return min(part.values, key=_order)
    if isinstance(part, IntRange):
        return next(v for v in (0, part.low, part.high) if v is not None and part.contains(v))
    if isinstance(part, DecRange):
        bounds = [b for b in (part.low, part.high) if b is not None]
        candidates = [Decimal("0.5"), *(b + d for b in bounds for d in (Decimal("0.5"), Decimal("-0.5"))), *bounds]
        candidates += [(bounds[0] + bounds[1]) / 2] if len(bounds) == 2 else []
        return next((_decimal_literal(v) for v in candidates if part.contains(v)), UNAVAILABLE)
    if isinstance(part, StrRange):
        return UNAVAILABLE if part.pattern is not None or part.min_len > MAX_WITNESS_LENGTH else "a" * part.min_len
    return {} if part.kind == "object" else []


def _order(value):
    return (value is None, str(type(value)), value if value is not None else 0)


def _decimal_literal(value):
    """A Decimal written with a fraction or an exponent, so it stays the decimal kind when written out (KTD34);
    an exponent form is kept (1E+400 is never expanded to 401 digits, KTD38)."""
    value = Decimal(value)
    if value.as_tuple().exponent >= 0 and "E" not in str(value):
        value = Decimal(f"{value}.0")
    return value


# --- per key ---

def _spec(object_model, key):
    if key is not UNKNOWN and key in object_model.properties:
        return object_model.properties[key]
    return object_model.additional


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
    try:
        return _compare_schemas(old_schema, new_schema, samples)
    except Exception as exc:  # noqa: BLE001 - never an uncaught exception (exit 1); an error, exit 3 (KTD38)
        return CompatResult((internal_error(exc),))


def _compare_schemas(old_schema, new_schema, samples):
    old, new = model.normalise(old_schema), model.normalise(new_schema)
    if old.markers or new.markers:
        return CompatResult(tuple(sorted({CompatFinding("", "unsupported", m.path) for m in old.markers + new.markers})))
    findings = [CompatFinding("", "extension_changed", name)
                for name in sorted({k for k, _ in set(old.extensions) ^ set(new.extensions)})]
    keys = sorted(set(old.properties) | set(new.properties) | old.required | new.required)
    ordinals = {key: ordinal for ordinal, key in enumerate(keys, 1)}

    def path(key):
        return UNKNOWN_PATH if key is UNKNOWN else pointer([(key, ordinals[key])])

    domains = {}

    def domain_of(side, key):
        if (id(side), key) not in domains:
            absent = key is UNKNOWN or key not in side.required
            domains[id(side), key] = domain(_spec(side, key), absent)
        return domains[id(side), key]

    contradictions = [key for key in sorted(old.required) if not domain_of(old, key).parts]
    if contradictions:
        return CompatResult(tuple(sorted(findings + [CompatFinding(path(k), "contradictory_old") for k in contradictions])))
    witnesses = _Witnesses(old, old_schema, new_schema, new, samples, domain_of)
    for key in keys + [UNKNOWN]:
        old_spec, new_spec = _spec(old, key), _spec(new, key)
        markers = [m for spec in (old_spec, new_spec) if isinstance(spec, FieldSpec) for m in spec.markers]
        if markers:
            findings += [CompatFinding(path(key), "unsupported", m.path) for m in sorted(set(markers))]
            continue
        declared_on_both = key is UNKNOWN or (key in old.properties and key in new.properties)
        review = _review(old_spec, new_spec) if declared_on_both else []
        findings += [CompatFinding(path(key), code) for code in review]
        if old_spec == new_spec and (key is UNKNOWN or key in old.required or key not in new.required):
            continue  # the same values on both sides, and absence no less allowed
        failure = first_failure(domain_of(old, key), domain_of(new, key))
        if failure is None:
            continue
        reason, value = failure
        if reason == REVIEW_MARK:
            if not (value == "pattern_undecidable" and "pattern_changed" in review):
                findings.append(CompatFinding(path(key), value))
            continue
        findings += witnesses.finding(path(key), key, _refine(reason, key, old, new), value)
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
    """Builds and checks witnesses: a whole payload, valid under old, invalid under new. The values of the
    old required keys are chosen once (the first sample value in the old domain, else a minimal value)."""

    def __init__(self, old, old_schema, new_schema, new, samples, domain_of):
        self.old, self.old_schema, self.new_schema = old, old_schema, new_schema
        self.samples = [s for s in samples if isinstance(s, dict)]
        self.domain_of = domain_of
        self.declared = set(old.properties) | set(new.properties)
        self._base = self._unavailable = self._validators = None

    def finding(self, path, key, code, value):
        payload = self._payload(key, value)
        if payload is UNAVAILABLE:
            return [CompatFinding(path, code), CompatFinding(path, "witness_unavailable")]
        if self._validators is None:
            self._validators = payloads.validator_for(self.old_schema), payloads.validator_for(self.new_schema)
        old_validator, new_validator = self._validators
        if not (old_validator.is_valid(payload) and not new_validator.is_valid(payload)):
            return [CompatFinding(path, "witness_inconsistent")]
        if not _readable(payload):  # e.g. an integer one past a 64-character bound: not writable as input
            return [CompatFinding(path, code), CompatFinding(path, "witness_unavailable")]
        return [CompatFinding(path, code, witness=payload)]

    def _payload(self, key, value):
        if value is UNAVAILABLE:
            return UNAVAILABLE
        if self._base is None:
            self._choose()
        if self._unavailable - {key}:
            return UNAVAILABLE
        base = {name: chosen for name, chosen in self._base.items() if name != key}
        if value is ABSENT:
            return base
        return _place(base, self._name(key), value)

    def _choose(self):
        names = sorted(self.old.required)
        self._base, open_names = {}, set(names)
        for sample in self.samples:  # one pass: the first sample value inside the old domain, per name
            for name in [n for n in open_names if n in sample]:
                if self.domain_of(self.old, name).contains(sample[name]):
                    self._base[name] = sample[name]
                    open_names.discard(name)
        self._unavailable = set()
        for name in sorted(open_names):
            parts = self.domain_of(self.old, name).parts
            chosen = next((v for v in (pick(parts[k]) for k in PICK_KINDS if k in parts) if v is not UNAVAILABLE),
                          UNAVAILABLE)
            if chosen is UNAVAILABLE:
                self._unavailable.add(name)
            else:
                self._base[name] = chosen
        self._base = {name: self._base[name] for name in names if name in self._base}

    def _name(self, key):
        if key is not UNKNOWN:
            return key
        for suffix in itertools.count(1):
            name = "unknown_field" if suffix == 1 else f"unknown_field_{suffix}"
            if name not in self.declared:
                return name


def _readable(payload):
    """Whether the witness, written canonically, reads back through the toolkit's own JSON reader as the same
    payload (KTD38): a reported witness can always be fed back as a sample."""
    try:
        return payloads.same_value(parser.parse(jsonout.dumps(payload).encode("ascii"), "json"), payload)
    except parser.InputError:
        return False


def _place(payload, key, value):
    return dict(payload, **{key: value})
