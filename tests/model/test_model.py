"""U6: the normalised schema model (KTD4), the input of the compatibility evaluator."""

import copy
import sys
from decimal import Decimal
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))
from data_contracts import model, parser  # noqa: E402
from data_contracts.model import FieldSpec, Marker, ModelError  # noqa: E402


@pytest.fixture(scope="module")
def booking():
    return parser.load(REPO / "examples" / "booking-v1.yaml")[0]["schema"]


def obj(properties, required=(), additional=False, **root):
    return {"type": "object", "properties": properties, "required": list(required), "additionalProperties": additional,
            **root}


def spec_of(schema, name="a"):
    return model.normalise(obj({name: schema})).properties[name]


def test_the_streaming_contract_normalises_with_no_markers(booking):
    m = model.normalise(booking)
    assert m.markers == () and set(m.properties) == set(booking["properties"])
    assert m.required == frozenset(booking["required"]) and m.additional is False
    assert m.extensions == (("x-status-by-event-type", parser_text(booking["x-status-by-event-type"])),)


def parser_text(value):
    return model.canonical(value)


def test_a_local_reference_is_inlined(booking):
    m = model.normalise(booking)
    event_id = m.properties["event_id"]
    assert event_id.kinds == frozenset({"string"}) and event_id.pattern == booking["$defs"]["id"]["pattern"]
    assert event_id == m.properties["customer_id"]


@pytest.mark.parametrize(("schema", "code"), [
    (obj({"a": {"$ref": "#/$defs/b"}}, **{"$defs": {"b": {"$ref": "#/$defs/c"}, "c": {"type": "string"}}}),
     "reference_chain"),
    (obj({"a": {"$ref": "#/$defs/b"}}, **{"$defs": {"b": {"$ref": "#/$defs/b"}}}), "reference_chain"),
    (obj({"a": {"$ref": "https://example.com/a.json"}}), "invalid_reference"),
    (obj({"a": {"$ref": "#/$defs/missing"}}), "invalid_reference"),
    (obj({"a": {"type": "string", "nullable": True}}), "rejected_keyword"),
    (obj({"a": {"type": "string", "minimun": 1}}), "unknown_keyword"),
    ({"type": "array"}, "schema_not_object"),
], ids=["chain", "cycle", "external", "missing", "nullable", "unknown", "root-not-object"])
def test_references_and_rejected_keywords_are_model_errors(schema, code):
    with pytest.raises(ModelError) as info:
        model.normalise(schema)
    assert info.value.code == code


def test_const_becomes_a_one_member_enum():
    assert spec_of({"const": 1}) == spec_of({"enum": [1]})
    assert spec_of({"const": "x"}).enum == frozenset({("string", "x")})


def test_a_type_list_with_null_is_nullable():
    spec = spec_of({"type": ["string", "null"]})
    assert spec.kinds == frozenset({"string", "null"}) and spec.typed == frozenset({"string", "null"})


def test_number_admits_integers_and_decimals_and_integer_only_integers():
    assert spec_of({"type": "number"}).kinds == frozenset({"int", "decimal"})
    assert spec_of({"type": "integer"}).kinds == frozenset({"int"})


def test_enum_members_are_typed_by_written_form():
    assert spec_of({"enum": [1, Decimal("1.0"), True, None, "1"]}).enum == frozenset(
        {("int", 1), ("decimal", Decimal("1.0")), ("boolean", True), ("null", None), ("string", "1")})


def test_enum_members_outside_the_type_are_dropped():
    assert spec_of({"type": "integer", "enum": [1, "a", Decimal("2.5")]}).enum == frozenset({("int", 1)})


def test_an_untyped_unconstrained_property_admits_everything():
    assert spec_of({}).kinds == frozenset(model.ALL_KINDS)


@pytest.mark.parametrize(("schema", "lowest"), [
    ({"type": "integer", "exclusiveMinimum": 0}, 1), ({"type": "integer", "minimum": 1}, 1),
    ({"type": "integer", "minimum": Decimal("0.5")}, 1), ({"type": "integer", "exclusiveMinimum": Decimal("0.5")}, 1),
    ({"type": "integer", "minimum": 0, "exclusiveMinimum": 3}, 4),
])
def test_integer_lower_bounds_normalise(schema, lowest):
    assert model.integer_bounds(spec_of(schema))[0] == lowest


@pytest.mark.parametrize(("schema", "highest"), [
    ({"type": "integer", "exclusiveMaximum": 10}, 9), ({"type": "integer", "maximum": Decimal("9.9")}, 9),
    ({"type": "integer", "maximum": 5, "exclusiveMaximum": 5}, 4),
])
def test_integer_upper_bounds_normalise(schema, highest):
    assert model.integer_bounds(spec_of(schema))[1] == highest


def test_the_stricter_decimal_bound_wins():
    spec = spec_of({"type": "number", "minimum": 1, "exclusiveMinimum": 1, "maximum": 5, "exclusiveMaximum": 6})
    assert model.decimal_bounds(spec) == (Decimal(1), False, Decimal(5), True)


@pytest.mark.parametrize(("schema", "path", "rule"), [
    ({"oneOf": [{"type": "string"}]}, "/properties/a/oneOf", "oneOf"),
    ({"type": "object", "properties": {"b": {"type": "string"}}}, "/properties/a/type", "type: object"),
    ({"type": "array", "items": {"type": "string"}}, "/properties/a/type", "type: array"),
    ({"if": {"const": 1}, "then": {"const": 1}}, "/properties/a/if", "if"),
    ({"enum": [[1]]}, "/properties/a/enum", "enum: non-scalar member"),
    ({"$ref": "#/$defs/s", "minLength": 1}, "/properties/a/$ref", "$ref with siblings"),
], ids=["oneOf", "nested-object", "array", "if", "non-scalar-enum", "ref-with-siblings"])
def test_unsupported_constructs_become_markers_with_path_and_rule(schema, path, rule):
    m = model.normalise(obj({"a": schema}, **{"$defs": {"s": {"type": "string"}}}))
    assert Marker(path, rule) in m.properties["a"].markers


def test_unsupported_root_keywords_are_root_markers():
    m = model.normalise(obj({}, patternProperties={"^x": {"type": "string"}}, minProperties=1))
    assert m.markers == (Marker("/minProperties", "minProperties"), Marker("/patternProperties", "patternProperties"))


def test_review_keywords_are_kept():
    spec = spec_of({"type": "string", "pattern": "^a", "format": "email", "deprecated": True, "x-unit": "cents"})
    assert (spec.pattern, spec.format, spec.deprecated) == ("^a", "email", True)
    assert spec.extensions == (("x-unit", '"cents"'),)


def test_reordered_properties_and_keywords_give_an_identical_model(booking):
    shuffled = copy.deepcopy(booking)
    shuffled["properties"] = dict(reversed(list(shuffled["properties"].items())))
    shuffled["required"] = list(reversed(shuffled["required"]))
    shuffled = dict(reversed(list(shuffled.items())))
    assert model.normalise(shuffled) == model.normalise(booking)


def test_additional_properties_forms():
    assert model.normalise(obj({}, additional=True)).additional is True
    assert model.normalise({"type": "object"}).additional is True
    assert model.normalise(obj({}, additional=False)).additional is False
    assert model.normalise(obj({}, additional={"type": "integer"})).additional == spec_of({"type": "integer"})


def test_annotations_are_ignored():
    assert spec_of({"type": "string", "title": "t", "description": "d", "examples": ["x"], "default": "x"}) == spec_of(
        {"type": "string"})


def test_enum_and_const_together_are_their_intersection():
    assert spec_of({"enum": [1, 2, 3], "const": 3}).enum == frozenset({("int", 3)})
    assert spec_of({"enum": [1, 2], "const": 3}).enum == frozenset()
    assert spec_of({"enum": [1, 2], "const": 3}).kinds == frozenset()


def test_extension_values_keep_their_kind():
    assert spec_of({"x-a": Decimal("1.0")}).extensions != spec_of({"x-a": "1.0"}).extensions
    assert spec_of({"x-a": Decimal("1.0")}).extensions != spec_of({"x-a": 1}).extensions


@pytest.mark.parametrize(("target", "expected"), [(True, model.ANY), (False, FieldSpec(kinds=frozenset()))],
                         ids=["true", "false"])
def test_a_reference_to_a_boolean_definition_resolves_to_any_or_nothing(target, expected):
    """KTD38: $ref is resolved before true/false, so a boolean definition is ANY or nothing, not a crash."""
    m = model.normalise(obj({"a": {"$ref": "#/$defs/d"}}, **{"$defs": {"d": target}}))
    assert m.properties["a"] == expected


def test_a_reference_to_a_boolean_definition_keeps_its_sibling_marker():
    m = model.normalise(obj({"a": {"$ref": "#/$defs/d", "minLength": 1}}, **{"$defs": {"d": True}}))
    assert m.properties["a"].kinds == frozenset(model.ALL_KINDS)
    assert m.properties["a"].markers == (Marker("/properties/a/$ref", "$ref with siblings"),)
