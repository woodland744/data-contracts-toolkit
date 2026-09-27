"""The supported schema subset: one rule per JSON Schema 2020-12 keyword (KTD4, R9, R11).

A contract schema is a root object whose properties are scalar property schemas. Each keyword
has a category and the places it may appear:

  compared    part of the compatibility model (normalised, then compared per key)
  review      checked by payload validation (except format, deprecated and x-*, which are not); any
              difference between two contracts needs review
  annotation  ignored by validation and compatibility
  unsupported checked by payload validation where the validator supports it; the compatibility
              evaluator marks it Unsupported, so the decision is review_required (R7, R11)
  rejected    not part of the 2020-12 dialect this toolkit accepts; the contract is an error

Any keyword not in KEYWORDS is rejected as unknown, except `x-*` extensions (review).
docs/supported-subset.md renders KEYWORDS with render_table() (scripts/render_doc_tables.py).
"""

from dataclasses import dataclass
from decimal import Decimal

DIALECT = "https://json-schema.org/draft/2020-12/schema"
ROOT, PROPERTY, NESTED = "root", "property", "nested"  # NESTED: below a property schema
COMPARED, REVIEW, ANNOTATION, UNSUPPORTED, REJECTED = "compared", "review", "annotation", "unsupported", "rejected"
PROPERTY_TYPES = ("string", "integer", "number", "boolean", "null")
EXTENSION_PREFIX = "x-"
TABLE_START = "<!-- keyword-table:start (scripts/render_doc_tables.py) -->"
TABLE_END = "<!-- keyword-table:end -->"


@dataclass(frozen=True)
class Rule:
    category: str
    where: frozenset
    note: str


def _rule(category, where, note):
    return Rule(category, frozenset(where), note)


_BOTH = (ROOT, PROPERTY)
_UNSUPPORTED_NOTE = "validated for payloads; compatibility review_required"

KEYWORDS = {
    # The dialect and identity
    "$schema": _rule(ANNOTATION, [ROOT], f"must be {DIALECT}; any other dialect is an error"),
    "$id": _rule(ANNOTATION, [ROOT], "root only: a nested $id changes reference resolution and is rejected"),
    # The root object
    "type": _rule(COMPARED, _BOTH, 'root: "object"; property: a scalar type or a list of them, "null" for nullability'),
    "properties": _rule(COMPARED, [ROOT], "each value is a property schema"),
    "required": _rule(COMPARED, [ROOT], "presence of each key"),
    "additionalProperties": _rule(COMPARED, [ROOT], "true, false or a property schema: the domain of undeclared keys"),
    "$defs": _rule(COMPARED, [ROOT], "property schemas reached by $ref; inlined before comparison"),
    # Property schemas
    "$ref": _rule(COMPARED, [PROPERTY], "`#/$defs/<name>` only, no chains or cycles; anything else is an error"),
    "enum": _rule(COMPARED, [PROPERTY], "finite set of scalar members; without type, the members' types"),
    "const": _rule(COMPARED, [PROPERTY], "a one-member enum"),
    "minimum": _rule(COMPARED, [PROPERTY], "inclusive lower bound, exact decimal"),
    "maximum": _rule(COMPARED, [PROPERTY], "inclusive upper bound, exact decimal"),
    "exclusiveMinimum": _rule(COMPARED, [PROPERTY], "exclusive lower bound, exact decimal"),
    "exclusiveMaximum": _rule(COMPARED, [PROPERTY], "exclusive upper bound, exact decimal"),
    "minLength": _rule(COMPARED, [PROPERTY], "string length lower bound (code points)"),
    "maxLength": _rule(COMPARED, [PROPERTY], "string length upper bound (code points)"),
    "pattern": _rule(REVIEW, [PROPERTY], "byte-identical on both sides is equal; any other change needs review"),
    "format": _rule(REVIEW, [PROPERTY], "not asserted by validation; any change needs review"),
    # Annotations
    "title": _rule(ANNOTATION, _BOTH, "ignored"),
    "description": _rule(ANNOTATION, _BOTH, "ignored"),
    "$comment": _rule(ANNOTATION, _BOTH, "ignored"),
    "examples": _rule(ANNOTATION, _BOTH, "ignored"),
    "default": _rule(ANNOTATION, _BOTH, "ignored; never applied to payloads"),
    "deprecated": _rule(REVIEW, _BOTH, "not validated; a field newly marked or unmarked deprecated needs review"),
    "readOnly": _rule(ANNOTATION, _BOTH, "ignored"),
    "writeOnly": _rule(ANNOTATION, _BOTH, "ignored"),
    # Outside the compatibility subset
    **{keyword: _rule(UNSUPPORTED, _BOTH, _UNSUPPORTED_NOTE) for keyword in (
        "allOf", "anyOf", "oneOf", "not", "if", "then", "else", "dependentRequired", "dependentSchemas",
        "propertyNames", "patternProperties", "minProperties", "maxProperties", "unevaluatedProperties",
        "items", "prefixItems", "contains", "minContains", "maxContains", "minItems", "maxItems", "uniqueItems",
        "unevaluatedItems", "multipleOf", "contentEncoding", "contentMediaType", "contentSchema",
        "$anchor")},
    # Other dialects
    "$vocabulary": _rule(REJECTED, _BOTH, "custom vocabularies are not supported"),
    "$dynamicRef": _rule(REJECTED, _BOTH, "dynamic references are not supported (only #/$defs/<name>)"),
    "$dynamicAnchor": _rule(REJECTED, _BOTH, "dynamic references are not supported (only #/$defs/<name>)"),
    "$recursiveRef": _rule(REJECTED, _BOTH, "draft 2019-09; not part of 2020-12"),
    "$recursiveAnchor": _rule(REJECTED, _BOTH, "draft 2019-09; not part of 2020-12"),
    "definitions": _rule(REJECTED, _BOTH, "draft-07 spelling; use $defs"),
    "dependencies": _rule(REJECTED, _BOTH, "draft-07; use dependentRequired or dependentSchemas"),
    "nullable": _rule(REJECTED, _BOTH, 'OpenAPI; write a type list with "null"'),
}
EXTENSION = _rule(REVIEW, _BOTH, "x-*: extension, ignored by validation; any change needs review")


def rule_for(keyword):
    """The keyword's rule, EXTENSION for x-*, or None for an unknown keyword (rejected)."""
    if keyword in KEYWORDS:
        return KEYWORDS[keyword]
    if keyword.startswith(EXTENSION_PREFIX):
        return EXTENSION
    return None


def effective_types(schema):
    """The JSON types a property schema admits: its declared type(s), or the types of its enum or
    const members when it declares none. A member that is not a scalar is typed "other"."""
    declared = schema.get("type")
    if declared is not None:
        return set(declared) if isinstance(declared, list) else {declared}
    if "enum" in schema:
        members = schema["enum"]
    elif "const" in schema:
        members = [schema["const"]]
    else:
        members = []
    return {_json_type(member) for member in members}


def _json_type(value):
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, str):
        return "string"
    if isinstance(value, (float, Decimal)):
        return "number"
    return "other"


def render_table():
    """The keyword table of docs/supported-subset.md, markers included."""
    lines = [TABLE_START, "", "| Keyword | Category | Where | Rule |", "|---|---|---|---|"]
    rows = [*KEYWORDS.items(), ("x-*", EXTENSION)]
    for keyword, rule in rows:
        where = " and ".join(w for w in (ROOT, PROPERTY) if w in rule.where)
        lines.append(f"| `{keyword}` | {rule.category} | {where} | {rule.note} |")
    lines += ["", TABLE_END]
    return "\n".join(lines)
