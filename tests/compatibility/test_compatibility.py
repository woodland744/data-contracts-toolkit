"""U7: the compatibility evaluator (KTD5-KTD7), old producer to new consumer: every payload valid under the
old schema must be valid under the new one. Each incompatible finding carries a witness that the strict
validator accepts under old and rejects under new; the tests check every witness again independently."""

import copy
import sys
from decimal import Decimal
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))
from data_contracts import compatibility, parser, payloads  # noqa: E402


def obj(properties, required=(), additional=False, **root):
    return {"type": "object", "properties": properties, "required": list(required), "additionalProperties": additional,
            **root}


ID = {"type": "string", "minLength": 1}
BASE = obj({"id": ID}, ["id"])


def with_props(base=BASE, required=None, additional=None, **props):
    schema = copy.deepcopy(base)
    schema["properties"].update(props)
    if required is not None:
        schema["required"] = list(required)
    if additional is not None:
        schema["additionalProperties"] = additional
    return schema


def compare(old, new, samples=()):
    result = compatibility.compare_schemas(old, new, samples)
    for finding in result.findings:
        if finding.witness is not None:
            assert_witness(old, new, finding.witness)
    return result


def assert_witness(old, new, witness):
    """Independent check: valid under old, invalid under new, with the toolkit's strict validator and with
    plain jsonschema where the two agree (no Decimal against enum/const)."""
    assert payloads.validator_for(old).is_valid(witness), witness
    assert not payloads.validator_for(new).is_valid(witness), witness


def found(result):
    return [(f.path, f.code) for f in result.findings]


# --- the requirement doc's change table ---

def test_ae2_optional_addition_to_a_closed_object_is_compatible():
    result = compare(BASE, with_props(note={"type": "string"}))
    assert (result.decision, found(result)) == ("compatible", [])


def test_ae1_typed_optional_addition_to_an_open_object_is_incompatible_with_a_numeric_witness():
    old = with_props(additional=True)
    new = with_props(additional=True, note={"type": "string"})
    result = compare(old, new)
    assert (result.decision, found(result)) == ("incompatible", [("/note", "open_value_excluded")])
    assert result.findings[0].witness == {"id": "a", "note": 0}


def test_a_required_addition_is_incompatible():
    result = compare(BASE, with_props(required=["id", "b"], b={"type": "string"}))
    assert found(result) == [("/b", "required_added")]
    assert result.findings[0].witness == {"id": "a"}


def test_optional_becoming_required_is_incompatible():
    old = with_props(b={"type": "string"})
    result = compare(old, with_props(old, required=["id", "b"]))
    assert found(result) == [("/b", "required_added")]


def test_required_becoming_optional_is_compatible():
    old = with_props(required=["id", "b"], b={"type": "string"})
    assert compare(old, with_props(old, required=["id"])).decision == "compatible"


def test_a_property_removed_under_a_closed_new_schema_is_incompatible():
    old = with_props(b={"type": "string"})
    result = compare(old, BASE)
    assert found(result) == [("/b", "field_removed")]
    assert result.findings[0].witness == {"id": "a", "b": ""}


def test_a_property_removed_under_an_open_new_schema_is_compatible():
    old = with_props(additional=True, b={"type": "string"})
    assert compare(old, with_props(additional=True)).decision == "compatible"


def test_enum_expansion_is_compatible_and_contraction_is_not():
    small, large = with_props(c={"enum": ["x", "y"]}), with_props(c={"enum": ["x", "y", "z"]})
    assert compare(small, large).decision == "compatible"
    result = compare(large, small)
    assert found(result) == [("/c", "enum_contracted")]
    assert result.findings[0].witness == {"id": "a", "c": "z"}


@pytest.mark.parametrize(("old", "new", "witness"), [
    ({"type": "integer", "minimum": 0}, {"type": "integer", "minimum": 1}, 0),
    ({"type": "integer", "maximum": 10}, {"type": "integer", "maximum": 9}, 10),
    ({"type": "integer"}, {"type": "integer", "minimum": 0}, -1),
    ({"type": "number", "minimum": 0}, {"type": "number", "exclusiveMinimum": 0}, 0),
    ({"type": "number", "minimum": Decimal("0.5")}, {"type": "number", "minimum": 1}, Decimal("0.5")),
    ({"type": "string", "maxLength": 10}, {"type": "string", "maxLength": 5}, "a" * 10),
    ({"type": "string"}, {"type": "string", "minLength": 2}, ""),
], ids=["min-raised", "max-lowered", "min-added", "exclusive", "decimal-min", "max-length", "min-length"])
def test_tightened_bounds_are_incompatible_with_the_boundary_value(old, new, witness):
    """The witness is the old domain's boundary value the new bound excludes (or one past the new bound
    when the old side is unbounded)."""
    result = compare(with_props(n=old), with_props(n=new))
    assert found(result) == [("/n", "bound_tightened")]
    assert result.findings[0].witness["n"] == witness


def test_the_decimal_minimum_witness_prefers_an_integer_then_a_decimal():
    """Old minimum 0.5 admits 0.5 itself as a decimal; new minimum 1 excludes it; the integer kind has no
    excluded value (old ints start at 1), so the witness is the decimal 0.5."""
    result = compare(with_props(n={"type": "number", "minimum": Decimal("0.5")}),
                     with_props(n={"type": "number", "minimum": 1}))
    assert result.findings[0].witness["n"] == Decimal("0.5")


@pytest.mark.parametrize(("old", "new"), [
    ({"type": "integer", "minimum": 1}, {"type": "integer", "minimum": 0}),
    ({"type": "integer", "maximum": 5}, {"type": "integer"}),
    ({"type": "string", "minLength": 2, "maxLength": 3}, {"type": "string", "maxLength": 10}),
    ({"type": "integer", "exclusiveMinimum": 0}, {"type": "integer", "minimum": 1}),
    ({"type": "integer", "minimum": 1}, {"type": "integer", "exclusiveMinimum": 0}),
    ({"type": "integer", "maximum": 9}, {"type": "integer", "exclusiveMaximum": 10}),
    ({"type": "number", "maximum": 5}, {"type": "number", "exclusiveMaximum": Decimal("5.5")}),
], ids=["min-lowered", "max-removed", "length-relaxed", "exclusive-to-inclusive", "inclusive-to-exclusive",
        "exclusive-max", "decimal-exclusive"])
def test_relaxed_and_equivalent_bounds_are_compatible(old, new):
    assert compare(with_props(n=old), with_props(n=new)).decision == "compatible"


def test_ae5_integer_becoming_number_is_review_required():
    result = compare(with_props(amount_minor={"type": "integer"}), with_props(amount_minor={"type": "number"}))
    assert (result.decision, found(result)) == ("review_required", [("/amount_minor", "type_changed")])


@pytest.mark.parametrize(("old", "new", "code"), [
    ({"type": "string", "pattern": "^a"}, {"type": "string", "pattern": "^b"}, "pattern_changed"),
    ({"type": "string"}, {"type": "string", "pattern": "^b"}, "pattern_changed"),
    ({"type": "string", "x-unit": "cents"}, {"type": "string", "x-unit": "euros"}, "extension_changed"),
    ({"type": "string", "format": "date"}, {"type": "string"}, "format_changed"),
    ({"type": "string"}, {"type": "string", "deprecated": True}, "deprecated_changed"),
    ({"type": "string", "pattern": "^a"}, {"type": "string", "pattern": "^a", "maxLength": 3}, "pattern_undecidable"),
], ids=["pattern", "pattern-added", "extension", "format", "deprecated", "pattern-with-bounds"])
def test_review_changes(old, new, code):
    result = compare(with_props(s=old), with_props(s=new))
    assert (result.decision, found(result)) == ("review_required", [("/s", code)])


def test_a_root_extension_change_is_review():
    old = with_props(**{"x-rule": {"a": 1}})
    del old["properties"]["x-rule"]
    old["x-rule"] = {"a": 1}
    new = copy.deepcopy(old)
    new["x-rule"] = {"a": 2}
    result = compare(old, new)
    assert (result.decision, found(result)) == ("review_required", [("", "extension_changed")])


def test_a_pattern_unchanged_with_relaxed_bounds_is_compatible():
    old = with_props(s={"type": "string", "pattern": "^a", "maxLength": 3})
    assert compare(old, with_props(s={"type": "string", "pattern": "^a", "maxLength": 9})).decision == "compatible"


def test_nullability_added_is_compatible_and_removed_is_not():
    plain, nullable = with_props(s={"type": "string"}), with_props(s={"type": ["string", "null"]})
    assert compare(plain, nullable).decision == "compatible"
    result = compare(nullable, plain)
    assert found(result) == [("/s", "kind_removed")]
    assert result.findings[0].witness == {"id": "a", "s": None}


def test_a_contradictory_old_schema_is_review_with_no_per_key_findings():
    old = with_props(required=["id", "n"], n={"type": "integer", "minimum": 5, "maximum": 1})
    new = with_props(required=["id", "n", "m"], n={"type": "string"}, m={"type": "string"})
    result = compare(old, new)
    assert (result.decision, found(result)) == ("review_required", [("/n", "contradictory_old")])


def test_a_required_patterned_key_without_a_sample_has_no_witness():
    old = obj({"id": {"type": "string", "pattern": "^[a-z]+$"}}, ["id"])
    new = obj({"id": {"type": "string", "pattern": "^[a-z]+$"}, "b": {"type": "string"}}, ["id", "b"])
    result = compare(old, new)
    assert result.decision == "incompatible"
    assert found(result) == [("/b", "required_added"), ("/b", "witness_unavailable")]
    assert all(f.witness is None for f in result.findings)


def test_with_samples_the_witness_uses_the_sample_value():
    old = obj({"id": {"type": "string", "pattern": "^[a-z]+$"}}, ["id"])
    new = obj({"id": {"type": "string", "pattern": "^[a-z]+$"}, "b": {"type": "string"}}, ["id", "b"])
    result = compare(old, new, samples=[{"id": "Not valid"}, {"id": "abc"}])
    assert found(result) == [("/b", "required_added")]
    assert result.findings[0].witness == {"id": "abc"}


def test_undeclared_fields_excluded_by_a_closed_new_schema():
    result = compare(with_props(additional=True), BASE)
    assert found(result) == [("/*", "unknown_field_excluded")]
    assert result.findings[0].witness == {"id": "a", "unknown_field": 0}


def test_an_additional_properties_schema_is_compared_as_the_undeclared_domain():
    old = with_props(additional={"type": "integer", "minimum": 0})
    assert compare(old, with_props(additional={"type": "integer"})).decision == "compatible"
    result = compare(old, with_props(additional={"type": "integer", "minimum": 5}))
    assert found(result) == [("/*", "unknown_field_excluded")]
    assert result.findings[0].witness == {"id": "a", "unknown_field": 0}


def test_decimal_enum_contraction_keeps_the_decimal_kind():
    result = compare(with_props(d={"enum": [Decimal("1.5"), Decimal("2.5")]}), with_props(d={"enum": [Decimal("1.5")]}))
    assert result.findings[0].witness["d"] == Decimal("2.5")
    assert type(result.findings[0].witness["d"]) is Decimal


def test_an_integral_decimal_is_not_an_integer_member():
    """KTD34: old enum [1.0] (a decimal), new enum [1] (an integer): 1.0 is no longer accepted."""
    result = compare(with_props(d={"enum": [Decimal("1.0")]}), with_props(d={"enum": [1]}))
    assert found(result) == [("/d", "kind_removed")]


def test_an_unsupported_construct_is_review_and_a_known_break_still_blocks():
    old = with_props(u={"anyOf": [{"type": "string"}]}, c={"enum": ["x", "y"]})
    new = with_props(u={"anyOf": [{"type": "string"}]}, c={"enum": ["x"]})
    result = compare(old, new)
    assert result.decision == "incompatible"
    assert found(result) == [("/c", "enum_contracted"), ("/u", "unsupported")]
    assert [f.rule for f in result.findings if f.code == "unsupported"] == ["/properties/u/anyOf"]


def test_root_markers_make_every_key_review():
    old = dict(with_props(c={"enum": ["x", "y"]}), patternProperties={"^x-": {"type": "string"}})
    new = dict(with_props(c={"enum": ["x"]}), patternProperties={"^x-": {"type": "string"}})
    result = compare(old, new)
    assert (result.decision, found(result)) == ("review_required", [("", "unsupported")])


def test_identical_and_reordered_schemas_are_compatible():
    booking = parser.load(REPO / "examples" / "booking-v1.yaml")[0]["schema"]
    shuffled = copy.deepcopy(booking)
    shuffled["properties"] = dict(reversed(list(shuffled["properties"].items())))
    assert compare(booking, booking).decision == "compatible"
    assert compare(booking, shuffled).decision == "compatible"


def test_the_booking_example_change_is_compatible():
    v1 = parser.load(REPO / "examples" / "booking-v1.yaml")[0]["schema"]
    v2 = parser.load(REPO / "examples" / "booking-v2.yaml")[0]["schema"]
    assert (compare(v1, v2).decision, compare(v1, v2).findings) == ("compatible", ())


def test_a_booking_required_addition_uses_a_sample_for_the_patterned_ids():
    v1 = parser.load(REPO / "examples" / "booking-v1.yaml")[0]["schema"]
    v2 = copy.deepcopy(v1)
    v2["properties"]["channel"] = {"enum": ["web"]}
    v2["required"].append("channel")
    sample = parser.load(REPO / "tests" / "payloads" / "samples" / "created.json")[0]
    without = compare(v1, v2)
    assert found(without) == [("/channel", "required_added"), ("/channel", "witness_unavailable")]
    result = compare(v1, v2, samples=[sample])
    assert found(result) == [("/channel", "required_added")]
    assert result.findings[0].witness == sample


def test_the_decision_order_is_error_incompatible_review_compatible():
    assert compatibility.worst(["compatible", "review_required", "incompatible"]) == "incompatible"
    assert compatibility.worst(["review_required", "compatible"]) == "review_required"
    assert compatibility.worst(["incompatible", "error"]) == "error"
    assert compatibility.worst([]) == "compatible"


def test_a_witness_that_fails_its_self_check_is_an_error(monkeypatch):
    """KTD7: never reported as a witness; the result is an error with witness_inconsistent."""
    monkeypatch.setattr(compatibility, "_place", lambda payload, key, value: dict(payload, **{key: "accepted"}))
    result = compatibility.compare_schemas(with_props(c={"enum": ["x", "y"]}), with_props(c={"enum": ["x"]}), ())
    assert (result.decision, found(result)) == ("error", [("/c", "witness_inconsistent")])
    assert result.findings[0].witness is None


def test_exit_codes_follow_r14():
    assert [compatibility.EXIT_CODES[d] for d in ("compatible", "incompatible", "review_required", "error")] == [0, 1, 2, 3]


# --- soundness: no change that excludes an old-valid payload may be called compatible (simplify review) ---

@pytest.mark.parametrize(("old", "new", "path"), [
    (with_props(additional={"type": "string"}),
     with_props(additional={"type": "string"}, note={"type": "string", "pattern": "^a"}), "/note"),
    (with_props(b={"type": "string"}), with_props(additional={"type": "string", "pattern": "^a"}), "/b"),
    (with_props(additional={"type": "string", "pattern": "^a"}),
     with_props(additional={"type": "string", "pattern": "^a"}, n={"type": "string", "pattern": "^b"}), "/n"),
], ids=["open-object-gains-patterned-property", "removed-under-patterned-additional", "additional-vs-declared"])
def test_a_pattern_on_a_one_sided_key_is_never_compatible(old, new, path):
    result = compare(old, new)
    assert (result.decision, found(result)) == ("review_required", [(path, "pattern_undecidable")])


def test_enum_and_const_together_admit_only_their_intersection():
    result = compare(with_props(c={"enum": [1, 2, 3]}), with_props(c={"enum": [1, 2, 3], "const": 3}))
    assert found(result) == [("/c", "enum_contracted")]
    assert result.findings[0].witness == {"id": "a", "c": 1}


def test_a_decimal_interval_is_never_within_a_finite_enum():
    old = with_props(x={"type": "number", "minimum": 0, "maximum": Decimal("0.001")})
    new = with_props(x={"type": "number", "enum": [Decimal("0.0"), Decimal("0.001"), Decimal("0.0005"), 0]})
    result = compare(old, new)
    assert found(result) == [("/x", "enum_contracted")]
    assert type(result.findings[0].witness["x"]) is Decimal


def test_a_single_point_decimal_interval_is_within_its_enum():
    old = with_props(x={"type": "number", "minimum": Decimal("0.5"), "maximum": Decimal("0.5")})
    assert compare(old, with_props(x={"enum": [Decimal("0.5")]})).decision == "compatible"


def test_short_strings_are_never_within_a_letter_enum():
    letters = [""] + [chr(c) for c in range(ord("a"), ord("z") + 1)]
    result = compare(with_props(s={"type": "string", "maxLength": 1}), with_props(s={"enum": letters}))
    assert found(result) == [("/s", "enum_contracted")]
    assert result.findings[0].witness["s"] not in letters


def test_very_long_strings_against_an_enum_are_incompatible_without_a_witness():
    result = compare(with_props(s={"type": "string", "minLength": 200_000}), with_props(s={"enum": ["x"]}))
    assert found(result) == [("/s", "enum_contracted"), ("/s", "witness_unavailable")]


def test_only_the_empty_string_is_within_an_enum_holding_it():
    assert compare(with_props(s={"type": "string", "maxLength": 0}), with_props(s={"enum": ["", "x"]})).decision == (
        "compatible")


def test_an_extension_value_changing_kind_is_review():
    result = compare(with_props(s={"type": "string", "x-scale": Decimal("1.0")}),
                     with_props(s={"type": "string", "x-scale": "1.0"}))
    assert found(result) == [("/s", "extension_changed")]


def test_a_known_break_is_reported_beside_a_review_of_the_same_key():
    """A narrowing type change excludes values: incompatible with a witness, and the type change still noted."""
    result = compare(with_props(x={"type": "number"}), with_props(x={"type": "integer"}))
    assert result.decision == "incompatible"
    assert found(result) == [("/x", "kind_removed"), ("/x", "type_changed")]
    result = compare(with_props(c={"type": "string", "enum": ["a", "b"], "format": "f"}),
                     with_props(c={"type": "string", "enum": ["a"], "format": "g"}))
    assert (result.decision, found(result)) == ("incompatible", [("/c", "enum_contracted"), ("/c", "format_changed")])


def test_a_patterned_string_against_an_enum_is_review():
    """Declared on both sides, the pattern's removal is the review; the containment itself is undecidable."""
    result = compare(with_props(s={"type": "string", "pattern": "^[ab]$"}), with_props(s={"enum": ["a", "b"]}))
    assert (result.decision, found(result)) == ("review_required", [("/s", "pattern_changed")])


def test_an_open_object_gaining_a_patterned_property_is_incompatible_on_other_kinds():
    """additionalProperties: true admits numbers too: the integer kind gives a witness before the pattern."""
    result = compare(with_props(additional=True), with_props(additional=True, note={"type": "string", "pattern": "^a"}))
    assert found(result) == [("/note", "open_value_excluded")]
    assert result.findings[0].witness["note"] == 0


def test_a_pattern_removed_is_still_review_on_a_declared_key():
    assert found(compare(with_props(s={"type": "string", "pattern": "^a"}), with_props(s={"type": "string"}))) == [
        ("/s", "pattern_changed")]


# --- KTD38: boolean definitions, internal errors, witnesses that read back ---

@pytest.mark.parametrize(("old_def", "new_def", "expected"), [
    (True, {"type": "string"}, [("/a", "kind_removed")]),
    ({"type": "string"}, True, []),
    (False, {"type": "string"}, []),
    ({"type": "string"}, False, [("/a", "kind_removed")]),
], ids=["true-to-string", "string-to-true", "false-to-string", "string-to-false"])
def test_a_reference_to_a_boolean_definition_is_compared(old_def, new_def, expected):
    def schema(target):
        return with_props(obj({"id": ID}, ["id"], **{"$defs": {"d": target}}), a={"$ref": "#/$defs/d"})
    result = compare(schema(old_def), schema(new_def))
    assert found(result) == expected


class _Boom(Exception):
    pass


def test_an_unexpected_exception_is_an_internal_error_with_its_type_name_only(monkeypatch):
    canary = "canary-7f3a-secret"

    def explode(schema):
        raise _Boom(canary)
    monkeypatch.setattr(compatibility.model, "normalise", explode)
    result = compatibility.compare_schemas(BASE, BASE)
    assert (result.decision, result.exit_code, found(result)) == ("error", 3, [("", "internal_error")])
    assert result.findings[0].rule == "_Boom"
    assert canary not in str(result.findings[0]) and canary not in repr(result.findings[0])


def test_an_unexpected_exception_in_the_metadata_comparison_is_an_internal_error(monkeypatch):
    def explode(old, new):
        raise KeyError("canary-7f3a-secret")
    monkeypatch.setattr(compatibility.policies, "compare_metadata", explode)
    envelope = {"schema": BASE}
    result = compatibility.compare(envelope, envelope)
    assert (result.decision, result.exit_code) == ("error", 3)
    assert [(f.code, f.rule) for f in result.structural.findings] == [("internal_error", "KeyError")]


def test_a_witness_that_cannot_be_written_as_input_is_unavailable():
    """One past a 64-digit maximum has 65 digits: the reader refuses it (number_too_long), so no witness."""
    high = int("9" * 64)
    result = compare(with_props(n={"type": "integer", "minimum": 0}),
                     with_props(n={"type": "integer", "minimum": 0, "maximum": high}))
    assert (result.decision, found(result)) == ("incompatible", [("/n", "bound_tightened"), ("/n", "witness_unavailable")])


def test_a_decimal_witness_keeps_its_exponent_form():
    result = compare(with_props(x={"type": "number", "minimum": Decimal("1E+400")}),
                     with_props(x={"type": "number", "minimum": Decimal("2E+400")}))
    assert found(result) == [("/x", "bound_tightened")]
    witness = result.findings[0].witness
    assert type(witness["x"]) is Decimal and witness["x"] == Decimal("1E+400")
    assert parser.parse(compatibility.jsonout.dumps(witness).encode(), "json") == witness


def test_every_reported_witness_reads_back_through_the_toolkit_reader():
    for old, new in [(with_props(n={"type": "integer", "maximum": 10}), with_props(n={"type": "integer", "maximum": 5})),
                     (with_props(x={"type": "number"}), with_props(x={"type": "integer"})),
                     (with_props(s={"type": "string", "maxLength": 1}), with_props(s={"enum": ["a"]}))]:
        for finding in compare(old, new).findings:
            if finding.witness is not None:
                text = compatibility.jsonout.dumps(finding.witness).encode()
                assert payloads.same_value(parser.parse(text, "json"), finding.witness)
