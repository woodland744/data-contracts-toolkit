"""U4: envelope checks (R1, R3, R4). Each case gives exactly its (code, path) findings.

The base is streaming's real contract (examples/booking-v1.yaml) read by the toolkit's parser; each
test changes one thing. Invalid envelopes give findings and exit 1; a missing or broken indicator
manifest or policy is a configuration error, exit 3, never an invalid envelope. Every result says
that the metadata checks enforce nothing at runtime.
"""

import copy
import sys
from decimal import Decimal
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))
from data_contracts import envelope, parser  # noqa: E402
from data_contracts.envelope import ConfigError, Policy, Validation  # noqa: E402
from data_contracts.parser import InputError, Limits  # noqa: E402

EXAMPLES = REPO / "examples"
FIXTURES = Path(__file__).resolve().parent / "fixtures"
CANARY = "canary-5b1d77"


@pytest.fixture(scope="module")
def manifest():
    return envelope.load_manifest(EXAMPLES / "indicators.yaml")


@pytest.fixture(scope="module")
def base():
    return parser.load(EXAMPLES / "booking-v1.yaml")[0]


def findings(value, manifest_ids, policy=envelope.DEFAULT_POLICY):
    return [(f.code, f.path) for f in envelope.check(value, policy, manifest_ids).findings]


def changed(base, change):
    value = copy.deepcopy(base)
    change(value)
    return value


def test_streamings_contract_is_a_valid_envelope(base, manifest):
    result = envelope.check(base, envelope.DEFAULT_POLICY, manifest)
    assert result.findings == () and result.decision == "valid" and result.exit_code == 0
    assert result.notice == envelope.NOTICE
    assert result.policy == envelope.DEFAULT_POLICY and result.policy_version == 1


def test_the_v2_example_is_valid(manifest):
    assert findings(parser.load(EXAMPLES / "booking-v2.yaml")[0], manifest) == []


def test_the_default_policy_is_the_shipped_policy_file():
    assert envelope.load_policy(REPO / "policy" / "default.policy.yaml") == envelope.DEFAULT_POLICY == Policy(
        version=1, classifications=("public", "internal", "personal"), retention_min=1, retention_max=3650,
        limits=Limits(max_bytes=1048576, max_depth=32),
        validation=Validation(sample_deadline_ms=2000, total_deadline_ms=600000, worker_memory_mib=512))


def drop(*path):
    def change(value):
        for key in path[:-1]:
            value = value[key]
        del value[path[-1]]
    return change


def put(*path_and_value):
    *path, new = path_and_value

    def change(value):
        for key in path[:-1]:
            value = value[key]
        value[path[-1]] = new
    return change


def schema_put(*path_and_value):
    return put("schema", *path_and_value)


ENVELOPE_CASES = [
    # identity and owner
    ("missing-owner", drop("owner"), [("missing_element", "/owner")]),
    ("missing-team", put("owner", {}), [("missing_element", "/owner/team")]),
    ("empty-team", put("owner", "team", ""), [("invalid_owner_team", "/owner/team")]),
    ("team-with-newline", put("owner", "team", "booking-data\n"), [("invalid_owner_team", "/owner/team")]),
    ("team-not-a-string", put("owner", "team", 7), [("wrong_type", "/owner/team")]),
    ("owner-not-an-object", put("owner", "booking-data"), [("wrong_type", "/owner")]),
    ("unknown-top-key", put("ownr", {"team": "x"}), [("unknown_key", "/ownr")]),
    ("unknown-owner-key", put("owner", "name", "x"), [("unknown_key", "/owner/name")]),
    ("unknown-retention-key", put("retention", "months", 1), [("unknown_key", "/retention/months")]),
    ("unknown-quality-key", put("quality", "checks", []), [("unknown_key", "/quality/checks")]),
    ("unknown-semantics-key", put("semantics", "units", {}), [("unknown_key", "/semantics/units")]),
    ("unknown-key-shown-as-placeholder", put("bad key!", 1), [("unknown_key", "/<?10>")]),
    ("two-bad-keys-stay-two", lambda v: v.update({"bad key!": 1, "other bad!": 2}),
     [("unknown_key", "/<?10>"), ("unknown_key", "/<?11>")]),
    ("format-version-2", put("format_version", 2), [("unsupported_format_version", "/format_version")]),
    ("format-version-string", put("format_version", "1"), [("unsupported_format_version", "/format_version")]),
    ("format-version-true", put("format_version", True), [("unsupported_format_version", "/format_version")]),
    ("format-version-decimal", put("format_version", Decimal("1")), [("unsupported_format_version", "/format_version")]),
    ("format-version-decimal-point", put("format_version", Decimal("1.0")),
     [("unsupported_format_version", "/format_version")]),
    ("retention-integral-decimal", put("retention", "days", Decimal("7")), [("wrong_type", "/retention/days")]),
    ("missing-format-version", drop("format_version"), [("missing_element", "/format_version")]),
    ("version-0", put("version", 0), [("invalid_version", "/version")]),
    ("version-negative", put("version", -1), [("invalid_version", "/version")]),
    ("version-too-large", put("version", 2**31), [("invalid_version", "/version")]),
    ("version-max", put("version", 2**31 - 1), []),
    ("version-decimal", put("version", Decimal("1.0")), [("invalid_version", "/version")]),
    ("version-true", put("version", True), [("invalid_version", "/version")]),
    ("name-uppercase", put("name", "Booking"), [("invalid_name", "/name")]),
    ("name-trailing-newline", put("name", "booking_event\n"), [("invalid_name", "/name")]),
    ("name-line-separator", put("name", "booking_event" + chr(0x2028)), [("invalid_name", "/name")]),
    ("name-too-long", put("name", "a" * 65), [("invalid_name", "/name")]),
    ("name-not-a-string", put("name", 5), [("wrong_type", "/name")]),
    # classifications
    ("classification-missing-path", put("classifications", "/nope", "internal"),
     [("unknown_classification_path", "/classifications/~1nope")]),
    ("classification-nested-path", put("classifications", "/booking_id/x", "internal"),
     [("unknown_classification_path", "/classifications/~1booking_id~1x")]),
    ("classification-no-slash", put("classifications", "booking_id", "internal"),
     [("invalid_pointer", "/classifications/booking_id")]),
    ("classification-bad-escape", put("classifications", "/a~2", "internal"),
     [("invalid_pointer", "/classifications/~1a~02")]),
    ("classification-empty-pointer", put("classifications", "", "internal"),
     [("invalid_pointer", "/classifications/<?14>")]),
    ("classification-bad-pointer-and-label", put("classifications", "nope", 1), [("wrong_type", "/classifications/nope")]),
    ("unknown-classification", put("classifications", "/customer_id", "secret"),
     [("unknown_classification", "/classifications/~1customer_id")]),
    ("classification-not-a-string", put("classifications", "/customer_id", 1),
     [("wrong_type", "/classifications/~1customer_id")]),
    ("classifications-not-an-object", put("classifications", ["/customer_id"]), [("wrong_type", "/classifications")]),
    ("classifications-empty", put("classifications", {}), []),
    # retention
    ("retention-0", put("retention", "days", 0), [("retention_out_of_domain", "/retention/days")]),
    ("retention-3651", put("retention", "days", 3651), [("retention_out_of_domain", "/retention/days")]),
    ("retention-1", put("retention", "days", 1), []),
    ("retention-3650", put("retention", "days", 3650), []),
    ("retention-string", put("retention", "days", "30"), [("wrong_type", "/retention/days")]),
    ("retention-decimal", put("retention", "days", Decimal("30")), [("wrong_type", "/retention/days")]),
    ("retention-bool", put("retention", "days", True), [("wrong_type", "/retention/days")]),
    ("missing-retention-days", put("retention", {}), [("missing_element", "/retention/days")]),
    # indicators
    ("duplicate-indicator", put("quality", "indicators", ["completeness", "uniqueness", "completeness"]),
     [("duplicate_indicator", "/quality/indicators/2")]),
    ("unresolved-indicator", put("quality", "indicators", ["completeness", "timeliness"]),
     [("unresolved_indicator", "/quality/indicators/1")]),
    ("invalid-indicator-id", put("quality", "indicators", ["Completeness"]),
     [("invalid_indicator_id", "/quality/indicators/0")]),
    ("indicators-not-a-list", put("quality", "indicators", "completeness"), [("wrong_type", "/quality/indicators")]),
    ("no-indicators", put("quality", "indicators", []), []),
    # semantics
    ("semantics-unknown-role", put("semantics", "keys", "/event_id", "primary"),
     [("invalid_semantics", "/semantics/keys/~1event_id")]),
    ("semantics-unknown-path", put("semantics", "keys", "/nope", "event_identity"),
     [("unknown_semantics_path", "/semantics/keys/~1nope")]),
    ("semantics-bad-unit", put("semantics", "money", "/amount_minor", "unit", "cents"),
     [("invalid_semantics", "/semantics/money/~1amount_minor/unit")]),
    ("semantics-unknown-currency-field", put("semantics", "money", "/amount_minor", "currency_field", "/ccy"),
     [("unknown_semantics_path", "/semantics/money/~1amount_minor/currency_field")]),
    ("semantics-money-extra-key", put("semantics", "money", "/amount_minor", "scale", 2),
     [("unknown_key", "/semantics/money/~1amount_minor/scale")]),
    ("semantics-empty-meaning", put("semantics", "timestamps", "/event_time", "meaning", ""),
     [("invalid_semantics", "/semantics/timestamps/~1event_time/meaning")]),
    ("semantics-bad-timezone", put("semantics", "timestamps", "/event_time", "timezone", "UTC\n"),
     [("invalid_semantics", "/semantics/timestamps/~1event_time/timezone")]),
    ("no-semantics", drop("semantics"), []),
    # the schema
    ("schema-not-an-object", put("schema", ["x"]), [("wrong_type", "/schema")]),
    ("schema-missing", drop("schema"), [("missing_element", "/schema")]),
    ("schema-root-not-object", schema_put("type", "array"), [("schema_not_object", "/schema/type")]),
    ("schema-other-dialect", schema_put("$schema", "http://json-schema.org/draft-07/schema#"),
     [("unsupported_dialect", "/schema/$schema")]),
    ("schema-ref-missing-def", schema_put("properties", "event_id", {"$ref": "#/$defs/nope"}),
     [("invalid_reference", "/schema/properties/event_id/$ref")]),
    ("schema-ref-external", schema_put("properties", "event_id", {"$ref": "https://example.com/id.json"}),
     [("invalid_reference", "/schema/properties/event_id/$ref")]),
    ("schema-ref-not-defs", schema_put("properties", "event_id", {"$ref": "#/properties/booking_id"}),
     [("invalid_reference", "/schema/properties/event_id/$ref")]),
    ("schema-ref-chain", schema_put("$defs", "alias", {"$ref": "#/$defs/id"}),
     [("reference_chain", "/schema/$defs/alias/$ref")]),
    ("schema-defs-cycle-through-not", schema_put("$defs", "loop", {"not": {"$ref": "#/$defs/loop"}}),
     [("reference_chain", "/schema/$defs/loop/not/$ref")]),
    ("schema-defs-cycle-through-anyof", lambda v: v["schema"]["$defs"].update(
        a={"anyOf": [{"$ref": "#/$defs/b"}]}, b={"anyOf": [{"type": "string"}, {"$ref": "#/$defs/a"}]}),
     [("reference_chain", "/schema/$defs/a/anyOf/0/$ref"), ("reference_chain", "/schema/$defs/b/anyOf/1/$ref")]),
    ("schema-property-uses-defs-cycle", lambda v: (
        v["schema"]["$defs"].update(loop={"not": {"$ref": "#/$defs/loop"}}),
        v["schema"]["properties"].update(event_id={"$ref": "#/$defs/loop"})),
     [("reference_chain", "/schema/$defs/loop/not/$ref")]),
    ("schema-dynamic-ref", schema_put("properties", "status", {"$dynamicRef": "#meta"}),
     [("rejected_keyword", "/schema/properties/status/$dynamicRef")]),
    ("schema-dynamic-anchor", schema_put("$defs", "id", {"type": "string", "$dynamicAnchor": "meta"}),
     [("rejected_keyword", "/schema/$defs/id/$dynamicAnchor")]),
    ("schema-properties-not-an-object", schema_put("properties", []), [("invalid_schema", "/schema/properties")]),
    ("schema-pattern-does-not-compile", schema_put("properties", "customer_id", {"type": "string", "pattern": "a("}),
     [("invalid_pattern", "/schema/properties/customer_id/pattern")]),
    ("schema-pattern-property-does-not-compile", schema_put("patternProperties", {"(": {"type": "string"}}),
     [("invalid_pattern", "/schema/patternProperties/<?1>")]),
    ("schema-pattern-property-compiles", schema_put("patternProperties", {"^x-": {"type": "string"}}), []),
    ("schema-defs-not-an-object", schema_put("$defs", "x"), [("invalid_schema", "/schema/$defs")]),
    ("schema-nested-id-not-a-string", schema_put("properties", "status", {"$id": 5, "enum": ["x"]}),
     [("rejected_keyword", "/schema/properties/status/$id")]),
    ("schema-ref-not-a-string", schema_put("properties", "event_id", {"$ref": 5}),
     [("invalid_reference", "/schema/properties/event_id/$ref")]),
    ("schema-bad-property-name-shown-by-position", schema_put("properties", "bad name", {"type": "integer", "minimun": 1}),
     [("unknown_keyword", "/schema/properties/<?14>/minimun")]),
    ("schema-nullable", schema_put("properties", "currency", {"enum": ["EUR"], "nullable": True}),
     [("rejected_keyword", "/schema/properties/currency/nullable")]),
    ("schema-unknown-keyword", schema_put("properties", "booking_version", {"type": "integer", "minimun": 1}),
     [("unknown_keyword", "/schema/properties/booking_version/minimun")]),
    ("schema-nested-id", schema_put("properties", "status", {"$id": "x", "enum": ["confirmed"]}),
     [("rejected_keyword", "/schema/properties/status/$id")]),
    ("schema-invalid-keyword-value", schema_put("properties", "booking_version", {"type": "integer", "minimum": "1"}),
     [("invalid_schema", "/schema/properties/booking_version/minimum")]),
    ("schema-unsupported-is-not-an-error", schema_put("properties", "status", {"anyOf": [{"const": "x"}]}), []),
    ("schema-deep-unknown-keyword", schema_put("properties", "status", {"anyOf": [{"const": "x", "nope": 1}]}),
     [("unknown_keyword", "/schema/properties/status/anyOf/0/nope")]),
    ("schema-property-named-like-a-keyword", schema_put("properties", "$ref", {"type": "string"}), []),
    ("schema-property-named-defs", schema_put("properties", "$defs", {"type": "array", "items": {"$ref": "#/$defs/id"}}),
     []),
    ("schema-boolean-definition", lambda v: (v["schema"]["$defs"].update(flag=True),
                                             v["schema"]["properties"].update(flag={"$ref": "#/$defs/flag"})), []),
    # several at once, sorted by path then code
    ("several", lambda v: (v.pop("owner"), v.update(version=0), v["retention"].update(days=0)),
     [("missing_element", "/owner"), ("retention_out_of_domain", "/retention/days"), ("invalid_version", "/version")]),
]


@pytest.mark.parametrize(("name", "change", "expected"), ENVELOPE_CASES, ids=[c[0] for c in ENVELOPE_CASES])
def test_each_case_gives_exactly_its_findings(base, manifest, name, change, expected):
    result = envelope.check(changed(base, change), envelope.DEFAULT_POLICY, manifest)
    assert [(f.code, f.path) for f in result.findings] == expected
    assert result.decision == ("invalid" if expected else "valid")
    assert result.exit_code == (1 if expected else 0)
    assert result.notice == envelope.NOTICE


def test_a_pointer_with_an_escaped_slash_names_its_property(base, manifest):
    value = changed(base, schema_put("properties", "a/b", {"type": "string"}))
    value["classifications"]["/a~1b"] = "internal"
    assert findings(value, manifest) == []
    value["classifications"]["/a~1c"] = "internal"
    assert findings(value, manifest) == [("unknown_classification_path", "/classifications/~1a~01c")]


def test_an_envelope_that_is_not_an_object(manifest):
    for value in ([], "x", None, 1):
        assert findings(value, manifest) == [("envelope_not_object", "")]


def test_the_notice_says_nothing_is_enforced():
    assert "declared metadata" in envelope.NOTICE and "enforce nothing at runtime" in envelope.NOTICE


# --- configuration errors: exit 3, distinct from invalid ---

def config_error(func, *args):
    """The ConfigError func raises, or None, so the assertion under test names the expected code."""
    try:
        func(*args)
    except ConfigError as exc:
        return exc
    return None


def test_indicators_without_a_manifest_are_a_configuration_error(base):
    err = config_error(envelope.check, base, envelope.DEFAULT_POLICY, None)
    assert err is not None and (err.code, err.pointer, err.exit_code) == (
        "indicator_manifest_missing", "/quality/indicators", 3)


def test_no_indicators_need_no_manifest(base):
    assert findings(changed(base, put("quality", "indicators", [])), None) == []


def test_a_manifest_file_that_does_not_exist_is_an_input_error():
    with pytest.raises(InputError) as info:
        envelope.load_manifest(EXAMPLES / "no-such-manifest.yaml")
    assert (info.value.code, info.value.exit_code) == ("not_found", 3)


@pytest.mark.parametrize(("value", "pointer"), [
    ({"manifest_version": 2, "indicators": []}, "/manifest_version"),
    ({"manifest_version": 1}, "/indicators"),
    ({"manifest_version": 1, "indicators": [{"id": "a", "description": "x"}, {"id": "a", "description": "y"}]},
     "/indicators/1/id"),
    ({"manifest_version": 1, "indicators": [{"id": "A", "description": "x"}]}, "/indicators/0/id"),
    ({"manifest_version": 1, "indicators": [{"id": "a"}]}, "/indicators/0/description"),
    ({"manifest_version": 1, "indicators": [{"id": "a", "description": "x", "owner": "y"}]}, "/indicators/0/owner"),
    ({"manifest_version": 1, "indicators": [], "extra": 1}, "/extra"),
    ([], ""),
])
def test_a_broken_manifest_is_a_configuration_error(value, pointer):
    with pytest.raises(ConfigError) as info:
        envelope.manifest_from_value(value)
    assert (info.value.code, info.value.pointer, info.value.exit_code) == ("invalid_indicator_manifest", pointer, 3)


@pytest.mark.parametrize(("change", "pointer"), [
    (lambda p: p.update(policy_version=2), "/policy_version"),
    (lambda p: p.update(classifications=[]), "/classifications"),
    (lambda p: p.update(classifications=["public", "public"]), "/classifications/1"),
    (lambda p: p.update(classifications=["Public"]), "/classifications/0"),
    (lambda p: p["retention_days"].update(min=0), "/retention_days/min"),
    (lambda p: p["retention_days"].update(min=10, max=5), "/retention_days"),
    (lambda p: p["limits"].update(max_depth=0), "/limits/max_depth"),
    (lambda p: p["limits"].update(max_bytes=True), "/limits/max_bytes"),
    (lambda p: p.update(extra=1), "/extra"),
    (lambda p: p.pop("limits"), "/limits"),
    (lambda p: p.pop("validation"), "/validation"),
    (lambda p: p["validation"].update(sample_deadline_ms=9), "/validation/sample_deadline_ms"),
    (lambda p: p["validation"].update(sample_deadline_ms=60001), "/validation/sample_deadline_ms"),
    (lambda p: p["validation"].update(total_deadline_ms=999), "/validation/total_deadline_ms"),
    (lambda p: p["validation"].update(sample_deadline_ms=5000, total_deadline_ms=4000), "/validation"),
    (lambda p: p["validation"].update(worker_memory_mib=64), "/validation/worker_memory_mib"),
    (lambda p: p["validation"].update(threads=2), "/validation/threads"),
])
def test_a_broken_policy_is_a_configuration_error(change, pointer):
    value = parser.load(REPO / "policy" / "default.policy.yaml")[0]
    change(value)
    with pytest.raises(ConfigError) as info:
        envelope.policy_from_value(value)
    assert (info.value.code, info.value.pointer, info.value.exit_code) == ("invalid_policy", pointer, 3)


def test_a_custom_policy_changes_the_vocabulary_and_domain(base, manifest):
    policy = Policy(version=1, classifications=("open", "restricted"), retention_min=1, retention_max=5,
                    limits=Limits())
    found = findings(base, manifest, policy)
    assert ("retention_out_of_domain", "/retention/days") in found
    assert ("unknown_classification", "/classifications/~1customer_id") in found


# --- files: the M2 exit fixtures, through the whole pipeline ---

def fixture_cases():
    expected = parser.load(FIXTURES / "expected.json")[0]
    names = sorted(p.name for p in FIXTURES.iterdir() if p.name != "expected.json")
    assert names == sorted(expected), "every fixture has an expectation, and every expectation a fixture"
    return sorted(expected.items())


FIXTURE_CASES = fixture_cases()


@pytest.mark.parametrize(("name", "expected"), FIXTURE_CASES, ids=[n for n, _ in FIXTURE_CASES])
def test_each_fixture_fails_predictably(name, expected, manifest):
    """Malformed, duplicate-key, unsafe-tag and invalid-reference fixtures each give a stable code and path."""
    kind = expected["kind"]
    if kind in ("valid", "invalid"):
        result = envelope.validate_file(FIXTURES / name, envelope.DEFAULT_POLICY, EXAMPLES / "indicators.yaml")
        assert [[f.code, f.path] for f in result.findings] == expected.get("findings", [])
        assert result.exit_code == (1 if kind == "invalid" else 0)
        return
    with pytest.raises((InputError, ConfigError)) as info:
        envelope.validate_file(FIXTURES / name, envelope.DEFAULT_POLICY,
                               EXAMPLES / "indicators.yaml" if kind == "input_error" else None)
    assert [info.value.code, info.value.pointer] == [expected["code"], expected["pointer"]]
    assert info.value.exit_code == 3


# --- the published envelope schema agrees with the checks on structure ---

STRUCTURAL = {"envelope_not_object", "unknown_key", "missing_element", "unsupported_format_version", "invalid_name",
              "invalid_version", "invalid_owner_team", "wrong_type", "invalid_pointer", "invalid_indicator_id",
              "duplicate_indicator", "invalid_semantics"}


@pytest.fixture(scope="module")
def published():
    schema = envelope.envelope_schema()
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


@pytest.mark.parametrize(("name", "change", "expected"), ENVELOPE_CASES, ids=[c[0] for c in ENVELOPE_CASES])
def test_the_envelope_schema_agrees_with_the_structural_checks(base, published, name, change, expected):
    """schemas/envelope.v1.json rejects exactly the cases with a structural finding; cross-checks against
    the policy, the manifest and the payload schema are the checker's alone."""
    structural = any(code in STRUCTURAL for code, _ in expected)
    assert published.is_valid(changed(base, change)) == (not structural)


# --- no value is ever echoed ---

def plant(base):
    """Every string value replaced by an invalid one carrying the canary."""
    value = copy.deepcopy(base)
    value["name"] = CANARY + " Name"
    value["owner"]["team"] = CANARY + " team"
    value["classifications"]["/customer_id"] = CANARY
    value["quality"]["indicators"] = [CANARY, CANARY]
    value["semantics"]["keys"]["/event_id"] = CANARY
    value["semantics"]["money"]["/amount_minor"]["unit"] = CANARY
    value["semantics"]["timestamps"]["/event_time"]["timezone"] = CANARY + "\n"
    value["schema"]["$schema"] = CANARY
    value["schema"]["properties"]["event_id"] = {"$ref": "#/$defs/" + CANARY}
    value["schema"]["properties"]["booking_version"]["minimum"] = CANARY
    value["version"] = CANARY
    value["format_version"] = CANARY
    value["retention"]["days"] = CANARY
    return value


def test_no_finding_echoes_a_value(base, manifest):
    result = envelope.check(plant(base), envelope.DEFAULT_POLICY, manifest)
    assert len(result.findings) >= 12
    shown = " ".join(str(f) + repr(f) for f in result.findings) + result.notice
    assert CANARY not in shown


def test_no_configuration_error_echoes_a_value():
    for value in ({"manifest_version": 1, "indicators": [{"id": CANARY, "description": CANARY}]},
                  {"manifest_version": CANARY, "indicators": []}):
        with pytest.raises(ConfigError) as info:
            envelope.manifest_from_value(value)
        assert CANARY not in str(info.value) + repr(vars(info.value))
    with pytest.raises(ConfigError) as info:
        envelope.policy_from_value({"policy_version": 1, "classifications": [CANARY + " X"],
                                    "retention_days": {"min": 1, "max": 2}, "limits": {"max_bytes": 1, "max_depth": 1}})
    assert CANARY not in str(info.value) + repr(vars(info.value))


def test_a_cycle_through_an_applicator_would_recurse_in_payload_validation(base):
    """Why every $ref under $defs is a reference_chain (team lead decision, KTD28): jsonschema follows the
    cycle until RecursionError."""
    schema = copy.deepcopy(base["schema"])
    schema["$defs"]["loop"] = {"not": {"$ref": "#/$defs/loop"}}
    schema["properties"]["event_id"] = {"$ref": "#/$defs/loop"}
    with pytest.raises(RecursionError):
        list(Draft202012Validator(schema).iter_errors({"event_id": "x"}))  # every error, as payload checks need


# --- one adversarial corpus over every envelope pattern, in Python and in envelope.v1.json ---

BAD_CHARACTERS = {"NEL": chr(0x85), "LS": chr(0x2028), "PS": chr(0x2029), "C1": chr(0x9F), "C1-low": chr(0x80),
                  "DEL": chr(0x7F), "NUL": chr(0), "TAB": chr(9), "LF": chr(10), "CR": chr(13)}
# (name, Python check that accepts a value, the schema location of the same pattern, a valid value)
PATTERNS = [
    ("name", lambda s: bool(envelope.NAME.match(s)), ["properties", "name"], "booking_event"),
    ("team", lambda s: bool(envelope.TEAM.match(s)), ["properties", "owner", "properties", "team"], "booking-data"),
    ("identifier", lambda s: bool(envelope.IDENTIFIER.match(s)), ["$defs", "identifier"], "completeness"),
    ("pointer", lambda s: envelope.field_of(s) is not None, ["$defs", "pointer"], "/booking_id"),
    ("timezone", lambda s: bool(envelope.TIMEZONE.match(s)),
     ["properties", "semantics", "properties", "timestamps", "additionalProperties", "properties", "timezone"], "UTC"),
    ("meaning", lambda s: not envelope.FREE_TEXT_FORBIDDEN.search(s),
     ["properties", "semantics", "properties", "timestamps", "additionalProperties", "properties", "meaning"],
     "business event time"),
]


def corpus(valid):
    for label, char in BAD_CHARACTERS.items():
        yield f"{label}-end", valid + char
        yield f"{label}-start", char + valid
        yield f"{label}-middle", valid[:2] + char + valid[2:]


@pytest.mark.parametrize(("name", "accepts", "location", "valid"), PATTERNS, ids=[p[0] for p in PATTERNS])
def test_every_envelope_pattern_rejects_the_adversarial_corpus_in_python_and_in_the_schema(
        name, accepts, location, valid):
    schema = envelope.envelope_schema()
    for key in location:
        schema = schema[key]
    published = Draft202012Validator(schema)
    assert accepts(valid) and published.is_valid(valid)
    for label, text in corpus(valid):
        assert (label, accepts(text), published.is_valid(text)) == (label, False, False)
