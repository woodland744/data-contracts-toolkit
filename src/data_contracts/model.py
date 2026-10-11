"""The normalised schema model (KTD4, KTD35): what the compatibility evaluator compares.

normalise(schema) turns a root object schema into an ObjectModel: each property becomes a FieldSpec
with local `#/$defs` references inlined. Anything the subset cannot reason about becomes a Marker
(schema pointer, rule) instead of being dropped (R11). A reference that does not resolve, a chain or
cycle of references, and a rejected or unknown keyword are ModelErrors: the envelope checks report
them first, and the model refuses them again so it is never built on such a schema.

Values are typed by their written form (KTD34): `int` and `decimal` are different kinds, and
`number` admits both. `object` and `array` are opaque kinds: the subset only knows whether a
property admits them at all (an untyped, unconstrained property admits everything).
"""

import math
from dataclasses import dataclass, field, replace
from decimal import Decimal

from . import jsonout, subset
from .parser import pointer

SCALAR_KINDS = ("null", "boolean", "int", "decimal", "string")
ALL_KINDS = SCALAR_KINDS + ("object", "array")
TYPE_KINDS = {"null": {"null"}, "boolean": {"boolean"}, "integer": {"int"}, "number": {"int", "decimal"},
              "string": {"string"}, "object": {"object"}, "array": {"array"}}
NUMERIC = ("minimum", "exclusiveMinimum", "maximum", "exclusiveMaximum")


class ModelError(Exception):
    """A schema the model refuses; the message names the rule and the schema pointer only."""

    def __init__(self, code, location):
        self.code, self.pointer = code, location
        super().__init__(f"{code} at {location or '/'}")


@dataclass(frozen=True, order=True)
class Marker:
    path: str  # schema pointer of the construct
    rule: str


@dataclass(frozen=True)
class FieldSpec:
    kinds: frozenset  # the value kinds the property admits (after any enum)
    typed: frozenset = None  # the kinds its `type` names, or None without `type`
    enum: frozenset = None  # members as (kind, value), or None without enum/const
    bounds: tuple = ()  # (keyword, value) for minimum, exclusiveMinimum, maximum, exclusiveMaximum
    min_length: int = None
    max_length: int = None
    pattern: str = None
    format: str = None
    deprecated: object = None
    extensions: tuple = ()  # (x-name, canonical JSON text), sorted
    markers: tuple = ()

    def bound(self, keyword):
        return dict(self.bounds).get(keyword)


ANY = FieldSpec(kinds=frozenset(ALL_KINDS))


@dataclass(frozen=True)
class ObjectModel:
    properties: dict = field(default_factory=dict)  # name -> FieldSpec
    required: frozenset = frozenset()
    additional: object = True  # True, False or a FieldSpec
    extensions: tuple = ()
    markers: tuple = ()


def canonical(value):
    """Canonical JSON text of a parsed value (sorted keys, each number keeping its kind), for equality."""
    return jsonout.dumps(value)


def kind_of(value):
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int):
        return "int"
    if isinstance(value, Decimal):
        return "decimal"
    if isinstance(value, str):
        return "string"
    return "array" if isinstance(value, list) else "object"


def normalise(schema):
    if not isinstance(schema, dict) or schema.get("type") != "object":
        raise ModelError("schema_not_object", "/type")
    defs = schema.get("$defs") if isinstance(schema.get("$defs"), dict) else {}
    markers, extensions = [], []
    for keyword in schema:
        rule = _rule(keyword, [keyword])
        if keyword.startswith(subset.EXTENSION_PREFIX):
            extensions.append((keyword, canonical(schema[keyword])))
        elif rule.category == subset.UNSUPPORTED or subset.ROOT not in rule.where:
            markers.append(Marker(pointer([keyword]), keyword))
        elif keyword == "deprecated":
            extensions.append((keyword, canonical(schema[keyword])))  # reviewed like an extension (KTD23)
    properties = {name: _field(sub, ["properties", name], defs)
                  for name, sub in (schema.get("properties") or {}).items()}
    additional = schema.get("additionalProperties", True)
    if isinstance(additional, dict):
        additional = _field(additional, ["additionalProperties"], defs)
    return ObjectModel(properties=properties, required=frozenset(schema.get("required") or ()),
                       additional=additional, extensions=tuple(sorted(extensions)), markers=tuple(sorted(markers)))


def _rule(keyword, path):
    rule = subset.rule_for(keyword)
    if rule is None:
        raise ModelError("unknown_keyword", pointer(path))
    if rule.category == subset.REJECTED:
        raise ModelError("rejected_keyword", pointer(path))
    return rule


def _field(schema, path, defs):
    markers = []
    if isinstance(schema, dict) and "$ref" in schema:  # resolved first: the target may be true or false
        target = _resolve(schema["$ref"], path, defs)
        if any(_rule(k, path + [k]).category != subset.ANNOTATION for k in schema if k != "$ref"):
            markers.append(Marker(pointer(path + ["$ref"]), "$ref with siblings"))
        schema = target
    if schema is True:
        return replace(ANY, markers=tuple(markers))
    if schema is False:
        return FieldSpec(kinds=frozenset(), markers=tuple(markers))
    values = {}
    for keyword, value in schema.items():
        rule = _rule(keyword, path + [keyword])
        if rule.category == subset.UNSUPPORTED or subset.PROPERTY not in rule.where:
            markers.append(Marker(pointer(path + [keyword]), keyword))
        elif rule.category != subset.ANNOTATION or keyword == "deprecated":
            values[keyword] = value
    typed = None
    if "type" in values:
        names = values["type"] if isinstance(values["type"], list) else [values["type"]]
        typed = frozenset(kind for name in names for kind in TYPE_KINDS[name])
        markers += [Marker(pointer(path + ["type"]), f"type: {name}") for name in names if name in ("object", "array")]
    members = None
    for keyword in ("enum", "const"):  # with both, a value must satisfy both: their intersection
        if keyword not in values:
            continue
        listed = values["enum"] if keyword == "enum" else [values["const"]]
        if any(kind_of(member) in ("object", "array") for member in listed):
            markers.append(Marker(pointer(path + [keyword]), f"{keyword}: non-scalar member"))
        found = frozenset((kind_of(m), m) for m in listed if kind_of(m) in SCALAR_KINDS
                          and (typed is None or kind_of(m) in typed))
        members = found if members is None else members & found
    if members is not None:
        kinds = frozenset(kind for kind, _ in members)
    else:
        kinds = typed if typed is not None else frozenset(ALL_KINDS)
    extensions = tuple(sorted((k, canonical(v)) for k, v in values.items() if k.startswith(subset.EXTENSION_PREFIX)))
    return FieldSpec(kinds=kinds, typed=typed, enum=members,
                     bounds=tuple(sorted((k, values[k]) for k in NUMERIC if k in values)),
                     min_length=values.get("minLength"), max_length=values.get("maxLength"),
                     pattern=values.get("pattern"), format=values.get("format"),
                     deprecated=values.get("deprecated"), extensions=extensions, markers=tuple(sorted(markers)))


def _resolve(ref, path, defs):
    prefix = "#/$defs/"
    name = ref[len(prefix):] if isinstance(ref, str) and ref.startswith(prefix) else None
    if name is None or name not in defs:
        raise ModelError("invalid_reference", pointer(path + ["$ref"]))
    target = defs[name]
    if isinstance(target, dict) and "$ref" in target:
        raise ModelError("reference_chain", pointer(["$defs", name, "$ref"]))
    return target


# --- normalised numeric bounds ---

def integer_bounds(spec):
    """(lowest, highest) integer the bounds allow, None for unbounded (exclusive and decimal bounds
    normalised: exclusiveMinimum 0 on integers is minimum 1)."""
    lows, highs = [], []
    if spec.bound("minimum") is not None:
        lows.append(math.ceil(spec.bound("minimum")))
    if spec.bound("exclusiveMinimum") is not None:
        lows.append(math.floor(spec.bound("exclusiveMinimum")) + 1)
    if spec.bound("maximum") is not None:
        highs.append(math.floor(spec.bound("maximum")))
    if spec.bound("exclusiveMaximum") is not None:
        highs.append(math.ceil(spec.bound("exclusiveMaximum")) - 1)
    return (max(lows) if lows else None), (min(highs) if highs else None)


def decimal_bounds(spec):
    """(low, low inclusive, high, high inclusive): the stricter of each pair of bounds."""
    low, low_in = _stricter(spec.bound("minimum"), spec.bound("exclusiveMinimum"), max)
    high, high_in = _stricter(spec.bound("maximum"), spec.bound("exclusiveMaximum"), min)
    return low, low_in, high, high_in


def _stricter(inclusive, exclusive, pick):
    if inclusive is None and exclusive is None:
        return None, True
    if exclusive is None:
        return Decimal(inclusive), True
    if inclusive is None:
        return Decimal(exclusive), False
    if Decimal(inclusive) == Decimal(exclusive):
        return Decimal(exclusive), False
    chosen = pick(Decimal(inclusive), Decimal(exclusive))
    return chosen, chosen == Decimal(inclusive)
