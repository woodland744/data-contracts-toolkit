"""M1 (U2): every feature of streaming's real booking contract maps to a rule of the supported subset.

The contract is a vendored copy (tests/vendor/streaming/, recorded by SHA-256). The inventory walks
the schema the way the subset is defined: the root object, then each property schema (under
`properties`, `$defs` and an `additionalProperties` schema). Any keyword the mapping table
(`data_contracts.subset.KEYWORDS`) lacks, or any keyword used where its rule does not allow it,
is a problem, and the inventory must be free of problems.
"""

import hashlib
import json
import sys
from collections import Counter
from decimal import Decimal
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))
from data_contracts import subset  # noqa: E402
from data_contracts.subset import ANNOTATION, COMPARED, PROPERTY, REVIEW, ROOT  # noqa: E402

VENDORED = REPO / "tests" / "vendor" / "streaming" / "booking-envelope.v1.schema.json"
VENDORED_SHA256 = "29d4cf3e040c9131973ccc2169a29676370a001c67facb41a2c0a808dde79005"
SUBSET_DOC = REPO / "docs" / "supported-subset.md"

# The streaming contract's features, each with the category it maps to. Two-sided: a keyword the
# contract stops using, or starts using, changes this table (and docs/evidence/m1.md).
EXPECTED = {
    (ROOT, "$schema"): ANNOTATION,
    (ROOT, "$id"): ANNOTATION,
    (ROOT, "title"): ANNOTATION,
    (ROOT, "description"): ANNOTATION,
    (ROOT, "type"): COMPARED,
    (ROOT, "additionalProperties"): COMPARED,
    (ROOT, "required"): COMPARED,
    (ROOT, "properties"): COMPARED,
    (ROOT, "$defs"): COMPARED,
    (ROOT, "x-status-by-event-type"): REVIEW,
    (PROPERTY, "$ref"): COMPARED,
    (PROPERTY, "enum"): COMPARED,
    (PROPERTY, "const"): COMPARED,
    (PROPERTY, "type"): COMPARED,
    (PROPERTY, "minimum"): COMPARED,
    (PROPERTY, "maximum"): COMPARED,
    (PROPERTY, "pattern"): REVIEW,
}


def load_vendored():
    return json.loads(VENDORED.read_bytes())


def property_schemas(schema):
    """(pointer, schema) for every property schema the subset defines below the root."""
    for container in ("properties", "$defs"):
        for name, sub in sorted((schema.get(container) or {}).items()):
            yield f"/{container}/{name}", sub
    if isinstance(schema.get("additionalProperties"), dict):
        yield "/additionalProperties", schema["additionalProperties"]


def inventory(schema):
    """[(pointer, location, keyword)] for every keyword at the root and in each property schema."""
    found = [("", ROOT, keyword) for keyword in schema]
    for pointer, sub in property_schemas(schema):
        found += [(pointer, PROPERTY, keyword) for keyword in (sub if isinstance(sub, dict) else {})]
    return found


def problems(schema):
    """[(pointer, keyword, problem)]: unmapped keywords, keywords out of place, or outside the subset."""
    out = []
    for pointer, location, keyword in inventory(schema):
        rule = subset.rule_for(keyword)
        if rule is None:
            out.append((pointer, keyword, "unmapped"))
        elif location not in rule.where:
            out.append((pointer, keyword, f"not allowed at {location}"))
        elif rule.category not in (COMPARED, REVIEW, ANNOTATION):
            out.append((pointer, keyword, rule.category))
    return out


def test_the_vendored_contract_is_the_recorded_copy():
    assert hashlib.sha256(VENDORED.read_bytes()).hexdigest() == VENDORED_SHA256


def test_the_vendored_contract_is_a_valid_2020_12_schema_in_the_supported_dialect():
    schema = load_vendored()
    Draft202012Validator.check_schema(schema)
    assert schema["$schema"] == subset.DIALECT


def test_every_streaming_feature_is_mapped_inside_the_subset():
    assert problems(load_vendored()) == []


def test_the_streaming_feature_table_is_exactly_the_expected_one():
    schema = load_vendored()
    found = {(location, keyword): subset.rule_for(keyword).category for _, location, keyword in inventory(schema)}
    assert found == EXPECTED


def test_every_property_has_a_scalar_type_and_every_reference_is_local():
    """Value-level features: each property's effective type set (declared, or the types of its enum or
    const members) is scalar, and each $ref names an existing #/$defs entry."""
    schema = load_vendored()
    defs = schema["$defs"]
    prefix = "#/$defs/"
    targets = Counter()
    for name, sub in schema["properties"].items():
        if "$ref" in sub:
            assert set(sub) == {"$ref"} and sub["$ref"].startswith(prefix), name
            target = sub["$ref"].removeprefix(prefix)
            assert target in defs, name
            targets[target] += 1
            sub = defs[target]
        assert subset.effective_types(sub) <= set(subset.PROPERTY_TYPES), name
        assert subset.effective_types(sub), name
    assert targets == {"id": 4, "timestamp": 3}  # as docs/supported-subset.md states


@pytest.mark.parametrize(("change", "expected"), [
    (lambda s: s["$defs"]["id"].update(minLenght=1), ("/$defs/id", "minLenght", "unmapped")),
    (lambda s: s["properties"]["currency"].update(nullable=True), ("/properties/currency", "nullable", subset.REJECTED)),
    (lambda s: s["properties"]["status"].update(required=["x"]),
     ("/properties/status", "required", f"not allowed at {PROPERTY}")),
    (lambda s: s["properties"]["status"].update(allOf=[{}]), ("/properties/status", "allOf", subset.UNSUPPORTED)),
    (lambda s: s["$defs"]["id"].update(definitions={}), ("/$defs/id", "definitions", subset.REJECTED)),
    (lambda s: s.update(minLength=1), ("", "minLength", f"not allowed at {ROOT}")),
    (lambda s: s.update(additionalProperties={"type": "string", "oneOf": []}),
     ("/additionalProperties", "oneOf", subset.UNSUPPORTED)),
], ids=["unmapped", "openapi-nullable", "out-of-place", "unsupported", "rejected", "root-misuse", "additional-schema"])
def test_the_inventory_reports_a_keyword_outside_the_mapping(change, expected):
    """The inventory test fails when the contract uses a keyword the table does not allow there."""
    schema = load_vendored()
    change(schema)
    assert problems(schema) == [expected]


def test_the_subset_doc_table_is_rendered_from_the_mapping():
    """docs/supported-subset.md holds subset.render_table() between its markers (scripts/render_doc_tables.py)."""
    text = SUBSET_DOC.read_bytes().decode("utf-8")
    start, end = text.index(subset.TABLE_START), text.index(subset.TABLE_END)
    assert text[start:end + len(subset.TABLE_END)] == subset.render_table()


@pytest.mark.parametrize(("schema", "types"), [
    ({"enum": [True, 1, "a", None]}, {"boolean", "integer", "string", "null"}),
    ({"const": False}, {"boolean"}),
    ({"enum": [[1], {"a": 1}]}, {"other"}),
    ({"type": ["integer", "null"], "enum": ["ignored"]}, {"integer", "null"}),
    ({"type": "number"}, {"number"}),
    ({}, set()),
], ids=["enum-members", "const-bool", "non-scalar-members", "declared-wins", "declared-single", "nothing"])
def test_effective_types(schema, types):
    """A bool member is boolean, never integer, although bool is an int in Python."""
    assert subset.effective_types(schema) == types


def test_effective_types_of_a_decimal_member():
    assert subset.effective_types({"enum": [Decimal("1.5"), 2]}) == {"number", "integer"}


@pytest.mark.parametrize(("keyword", "category"), [
    ("deprecated", REVIEW),       # team lead, KTD23: a consumer should see a field newly marked deprecated
    ("readOnly", ANNOTATION),
    ("writeOnly", ANNOTATION),
    ("title", ANNOTATION),
    ("format", REVIEW),
    ("x-anything", REVIEW),
])
def test_categories_decided_by_name(keyword, category):
    assert subset.rule_for(keyword).category == category
