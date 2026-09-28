"""U5: sample payload validation (R5, R6, R7).

Samples are read by the M2 parser and validated with the pinned 2020-12 validator against the
contract's schema (streaming's real contract here), `format` not asserted. Each finding is
(sample ID, JSON Pointer, code, rule): the sample ID is the path relative to the samples directory,
the rule the validator keyword (or the parser's code). Values are redacted unless verbose mode is on.
"""

import copy
import json
import os
import random
import shutil
import subprocess
import sys
from decimal import Decimal
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))
from data_contracts import parser, payloads  # noqa: E402
from data_contracts.envelope import ConfigError  # noqa: E402

HERE = Path(__file__).resolve().parent
SAMPLES = HERE / "samples"
EXPECTED = json.loads((HERE / "samples.expected.json").read_bytes())
CANARY = "canary-3c9d41"
LS = chr(0x2028)


@pytest.fixture(scope="module")
def schema():
    return parser.load(REPO / "examples" / "booking-v1.yaml")[0]["schema"]


def rows(result):
    return [[f.sample, f.path, f.code, f.rule] for f in result.findings]


def config_error(func, *args, **kwargs):
    """The ConfigError func raises, or None, so the assertion under test names the expected code."""
    try:
        func(*args, **kwargs)
    except ConfigError as exc:
        return exc
    return None


# --- the sample matrix ---

def test_the_sample_matrix_gives_exactly_its_findings(schema):
    result = payloads.check_samples(schema, SAMPLES)
    assert rows(result) == EXPECTED["findings"]
    assert list(result.samples) == EXPECTED["samples"]
    assert (result.decision, result.exit_code) == ("invalid", 1)


def test_findings_are_redacted_by_default(schema):
    result = payloads.check_samples(schema, SAMPLES)
    assert all(f.value is None for f in result.findings)
    shown = " ".join(str(f) for f in result.findings)
    for value in ("evt 0001", "18950", "GBP", "late check-in", "9007199254740992", "-0.5"):
        assert value not in shown


def test_verbose_mode_shows_the_value_only_when_enabled(schema):
    quiet = {(f.sample, f.path, f.rule): f for f in payloads.check_samples(schema, SAMPLES).findings}
    loud = {(f.sample, f.path, f.rule): f for f in payloads.check_samples(schema, SAMPLES, verbose=True).findings}
    assert set(quiet) == set(loud)
    assert loud[("pattern-mismatch.json", "/event_id", "pattern")].value == '"evt 0001"'
    assert loud[("big-integer.json", "/booking_version", "maximum")].value == "9007199254740992"
    assert loud[("decimal-bound.json", "/amount_minor", "type")].value == "-0.5"
    assert loud[("integral-decimal.json", "/booking_version", "type")].value == "1.0"
    assert loud[("unknown-field.json", "/note", "additionalProperties")].value == '"late check-in"'
    assert loud[("missing-currency.json", "/currency", "required")].value is None  # nothing to show
    assert "evt 0001" in str(loud[("pattern-mismatch.json", "/event_id", "pattern")])
    assert "evt 0001" not in str(quiet[("pattern-mismatch.json", "/event_id", "pattern")])


def test_a_directory_of_valid_samples_is_valid(schema, tmp_path):
    for name in ("created.json", "cancelled.yaml"):
        shutil.copy(SAMPLES / name, tmp_path / name)
    result = payloads.check_samples(schema, tmp_path)
    assert (result.findings, result.samples, result.decision, result.exit_code) == (
        (), ("cancelled.yaml", "created.json"), "valid", 0)


def test_the_example_payloads_give_field_level_findings(schema):
    result = payloads.check_samples(schema, REPO / "examples" / "payloads")
    assert rows(result) == [
        ["missing-currency.json", "/currency", "sample_invalid", "required"],
        ["negative-amount-and-version.json", "/amount_minor", "sample_invalid", "minimum"],
        ["negative-amount-and-version.json", "/booking_version", "sample_invalid", "minimum"],
        ["unknown-field-bad-timestamp.json", "/event_time", "sample_invalid", "pattern"],
        ["unknown-field-bad-timestamp.json", "/note", "sample_invalid", "additionalProperties"],
    ]  # status-mismatch-not-checked.json is valid: x-status-by-event-type is an extension


# --- ordering: by sample ID, independent of creation order ---

def copy_matrix(target, order, rename=None):
    files = sorted(p.relative_to(SAMPLES) for p in SAMPLES.rglob("*") if p.is_file())
    order(files)
    for rel in files:
        dest = target / (rename.get(str(rel), str(rel)) if rename else str(rel))
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(SAMPLES / rel, dest)


@pytest.mark.parametrize("order", ["reverse", "shuffle-1", "shuffle-2"])
def test_ordering_is_stable_under_shuffled_creation(schema, tmp_path, order):
    def arrange(files):
        if order == "reverse":
            files.reverse()
        else:
            random.Random(int(order[-1])).shuffle(files)
    copy_matrix(tmp_path, arrange)
    assert rows(payloads.check_samples(schema, tmp_path)) == EXPECTED["findings"]


def test_a_rename_moves_only_that_samples_findings(schema, tmp_path):
    copy_matrix(tmp_path, lambda files: None, rename={"wrong-type.json": "aaa-renamed.json"})
    renamed = [["aaa-renamed.json", "/amount_minor", "sample_invalid", "type"]]
    others = [row for row in EXPECTED["findings"] if row[0] != "wrong-type.json"]
    assert rows(payloads.check_samples(schema, tmp_path)) == renamed + others


# --- numbers: exact, never floats ---

@pytest.mark.parametrize(("value", "rules"), [
    (9007199254740991, []), (9007199254740992, ["maximum"]), (int("9" * 60), ["maximum"]),
    (Decimal("0.5"), ["type"]), (Decimal("-0.5"), ["minimum", "type"]), (Decimal("1.0"), ["type"]),
    (Decimal("1E+3"), ["type"]), (True, ["type"]), (0, []),
], ids=["max", "max+1", "60-digits", "half", "negative-half", "one-point-zero", "exponent", "bool", "zero"])
def test_integer_bounds_are_exact(schema, value, rules):
    payload = parser.load(SAMPLES / "created.json")[0]
    payload["amount_minor"] = value
    found = payloads.check_payload(payloads.validator_for(schema), payload, "s.json")
    assert sorted(f.rule for f in found) == rules
    assert all(f.path == "/amount_minor" for f in found)


# --- configuration errors (exit 3) ---

def test_an_empty_samples_directory_is_a_configuration_error(schema, tmp_path):
    (tmp_path / "only-a-dir").mkdir()
    err = config_error(payloads.check_samples, schema, tmp_path)
    assert err is not None and (err.code, err.exit_code) == ("no_samples", 3)


@pytest.mark.parametrize("kind", ["missing", "file", "symlink"])
def test_the_samples_path_must_be_a_directory(schema, tmp_path, kind):
    target = tmp_path / "samples"
    if kind == "file":
        target.write_bytes(b"{}")
    elif kind == "symlink":
        (tmp_path / "real").mkdir()
        (tmp_path / "real" / "a.json").write_bytes(b"{}")
        os.symlink(tmp_path / "real", target)
    err = config_error(payloads.check_samples, schema, target)
    assert err is not None and (err.code, err.exit_code) == ("samples_not_a_directory", 3)


def test_too_many_directory_entries_is_a_configuration_error(schema, tmp_path, monkeypatch):
    """Directories count too (at most 2 x MAX_SAMPLES entries), so an empty tree cannot be walked forever."""
    monkeypatch.setattr(payloads, "MAX_SAMPLES", 3)
    (tmp_path / "s.json").write_bytes(b"{}")
    for index in range(6):
        (tmp_path / f"d{index}").mkdir()
    err = config_error(payloads.check_samples, schema, tmp_path)
    assert err is not None and (err.code, err.exit_code) == ("too_many_samples", 3)


def test_too_many_samples_is_a_configuration_error(schema, tmp_path, monkeypatch):
    monkeypatch.setattr(payloads, "MAX_SAMPLES", 3)
    for index in range(4):
        (tmp_path / f"s{index}.json").write_bytes(b"{}")
    err = config_error(payloads.check_samples, schema, tmp_path)
    assert err is not None and (err.code, err.exit_code) == ("too_many_samples", 3)


def test_a_symlink_or_fifo_inside_is_an_unreadable_sample_whatever_its_name(schema, tmp_path):
    shutil.copy(SAMPLES / "created.json", tmp_path / "created.json")
    os.symlink(tmp_path / "created.json", tmp_path / "link.json")
    os.symlink(tmp_path / "created.json", tmp_path / "link")
    os.mkfifo(tmp_path / "pipe.json")
    os.mkfifo(tmp_path / "pipe.txt")
    assert rows(payloads.check_samples(schema, tmp_path)) == [
        ["link", "", "sample_unreadable", "symlink"],
        ["link.json", "", "sample_unreadable", "symlink"],
        ["pipe.json", "", "sample_unreadable", "not_regular_file"],
        ["pipe.txt", "", "sample_unreadable", "not_regular_file"],
    ]


def test_the_extension_rule_is_the_parsers(schema, tmp_path):
    """A file named only `.json` has no extension (os.path.splitext), as the parser decides."""
    shutil.copy(SAMPLES / "created.json", tmp_path / ".json")
    shutil.copy(SAMPLES / "created.json", tmp_path / "upper.JSON")
    assert rows(payloads.check_samples(schema, tmp_path)) == [[".json", "", "sample_not_json_or_yaml", ""]]


# --- sample IDs and values never carry raw control characters ---

def test_sample_ids_are_escaped(schema, tmp_path):
    shutil.copy(SAMPLES / "wrong-type.json", tmp_path / ("bad" + chr(0x1B) + "name" + LS + ".json"))
    result = payloads.check_samples(schema, tmp_path)
    assert [f.sample for f in result.findings] == ["bad\\u001bname\\u2028.json"]
    assert list(result.samples) == ["bad\\u001bname\\u2028.json"]


def test_verbose_values_are_escaped_and_truncated(schema):
    payload = parser.load(SAMPLES / "created.json")[0]
    payload["event_id"] = "a" + LS + "b" + chr(0x1B) + "c"
    payload["customer_id"] = "x" * 500 + " "
    found = {f.path: f for f in payloads.check_payload(payloads.validator_for(schema), payload, "s.json", verbose=True)}
    assert found["/event_id"].value == '"a\\u2028b\\u001bc"'
    assert len(found["/customer_id"].value) == payloads.MAX_VALUE_CHARS and found["/customer_id"].value.endswith("...")


def test_missing_fields_that_are_not_field_names_stay_distinct(schema):
    """A missing field is shown by its position in `required` when its name is not field-like."""
    strict = copy.deepcopy(schema)
    strict["required"] = strict["required"] + ["bad name", "worse name"]
    payload = parser.load(SAMPLES / "created.json")[0]
    found = payloads.check_payload(payloads.validator_for(strict), payload, "s.json")
    assert [(f.path, f.rule) for f in found] == [("/<?14>", "required"), ("/<?15>", "required")]


def test_integral_decimals_match_enum_and_const_members(schema):
    """jsonschema compares Decimal("1.0") == 1 for enum and const; only `type: integer` refuses it (KTD30)."""
    payload = parser.load(SAMPLES / "created.json")[0]
    payload["schema_version"] = Decimal("1.0")
    assert payloads.check_payload(payloads.validator_for(schema), payload, "s.json") == []


def test_unknown_keys_that_are_not_field_names_are_shown_by_position(schema):
    payload = parser.load(SAMPLES / "created.json")[0]
    payload["bad key " + CANARY] = 1
    payload["another bad"] = 2
    found = payloads.check_payload(payloads.validator_for(schema), payload, "s.json")
    assert [(f.path, f.rule) for f in found] == [("/<?14>", "additionalProperties"), ("/<?15>", "additionalProperties")]


# --- the canary: every field invalid, nothing echoed unless verbose ---

def planted():
    payload = parser.load(SAMPLES / "created.json")[0]
    for key, value in list(payload.items()):
        payload[key] = f"{CANARY} {key}" if not isinstance(value, int) else f"{CANARY}"
    payload["extra"] = CANARY
    return payload


def test_no_finding_echoes_a_value_by_default(schema):
    found = payloads.check_payload(payloads.validator_for(schema), planted(), "s.json")
    assert sorted(f.path for f in found) == sorted([f"/{key}" for key in schema["properties"]] + ["/extra"])
    shown = " ".join(str(f) + repr(f) for f in found)
    assert CANARY not in shown


def test_verbose_findings_carry_the_values(schema):
    found = payloads.check_payload(payloads.validator_for(schema), planted(), "s.json", verbose=True)
    assert len(found) == 14 and all(CANARY in f.value for f in found)
    assert all(CANARY in str(f) for f in found)


# --- R7: what payload validation checks that compatibility does not ---

def test_the_result_lists_constructs_compatibility_does_not_support(schema, tmp_path):
    shutil.copy(SAMPLES / "created.json", tmp_path / "created.json")
    assert payloads.check_samples(schema, tmp_path).unsupported == ()
    widened = copy.deepcopy(schema)
    widened["properties"]["status"] = {"anyOf": [{"const": "confirmed"}, {"const": "cancelled"}]}
    widened["properties"]["note"] = {"type": "object", "required": ["text"], "properties": {"text": {"type": "string"}}}
    assert payloads.check_samples(widened, tmp_path).unsupported == (
        "/properties/note/properties", "/properties/note/required", "/properties/note/type", "/properties/status/anyOf")


# --- the codes ---

def test_every_finding_code_has_a_fixed_rule_text(schema):
    for finding in payloads.check_samples(schema, SAMPLES).findings:
        assert str(finding).startswith(f"{finding.sample}: {finding.code} at ")
        assert payloads.SAMPLE_RULES[finding.code] in str(finding)


# --- DoS-style inputs: each in a child with a timeout, so a regression fails instead of hanging ---

CHILD = ("import sys; sys.path.insert(0, sys.argv[1]); from data_contracts import parser, payloads\n"
         "value = parser.load(sys.argv[2])[0]\n"
         "schema = value['schema'] if 'format_version' in value else value\n"
         "result = payloads.check_samples(schema, sys.argv[3], verbose=sys.argv[4] == 'verbose')\n"
         "print(len(result.samples), len(result.findings))")


def run_child(samples, timeout, schema=None, verbose=False):
    """(stdout, returncode) of the check in a child, or None when it did not finish in time. schema is a
    JSON schema file; by default the booking contract's."""
    contract = schema or REPO / "examples" / "booking-v1.yaml"
    try:
        proc = subprocess.run([sys.executable, "-c", CHILD, str(REPO / "src"), str(contract), str(samples),
                               "verbose" if verbose else "quiet"], capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return None
    return proc.stdout.strip().decode(), proc.returncode


def write_schema(path, schema):
    path.write_bytes(json.dumps(schema).encode())
    return path


def test_a_1_mib_sample_with_80000_unknown_fields(tmp_path):
    base = json.loads((SAMPLES / "created.json").read_bytes())
    base.update({f"k{index:05d}": 0 for index in range(80_000)})
    data = json.dumps(base, separators=(",", ":")).encode()
    assert 800 * 1024 < len(data) <= 1024 * 1024
    (tmp_path / "wide.json").write_bytes(data)
    assert run_child(tmp_path, timeout=20) == ("1 80000", 0)  # about 1 s; a quadratic regression takes about 60 s


def test_a_1_mib_string_against_the_id_pattern(tmp_path):
    base = json.loads((SAMPLES / "created.json").read_bytes())
    base["event_id"] = "a" * (1024 * 1024 - 1000) + " "
    (tmp_path / "long.json").write_bytes(json.dumps(base).encode())
    assert run_child(tmp_path, timeout=30) == ("1 1", 0)


def test_the_maximum_number_of_samples(tmp_path):
    data = (SAMPLES / "wrong-type.json").read_bytes()
    for index in range(payloads.MAX_SAMPLES):
        (tmp_path / f"s{index:05d}.json").write_bytes(data)
    assert run_child(tmp_path, timeout=60) == (f"{payloads.MAX_SAMPLES} {payloads.MAX_SAMPLES}", 0)  # about 2 s


def test_a_deep_sample_is_unreadable_not_a_crash(tmp_path):
    (tmp_path / "deep.json").write_bytes(b"[" * 100_000 + b"]" * 100_000)
    assert run_child(tmp_path, timeout=30) == ("1 1", 0)


def test_format_is_not_asserted(schema):
    formatted = copy.deepcopy(schema)
    formatted["properties"]["customer_id"] = {"type": "string", "format": "email"}
    payload = parser.load(SAMPLES / "created.json")[0]
    assert payloads.check_payload(payloads.validator_for(formatted), payload, "s.json") == []


def test_a_symlinked_directory_inside_is_not_followed(schema, tmp_path):
    (tmp_path / "real").mkdir()
    shutil.copy(SAMPLES / "created.json", tmp_path / "real" / "created.json")
    samples = tmp_path / "samples"
    samples.mkdir()
    shutil.copy(SAMPLES / "created.json", samples / "created.json")
    os.symlink(tmp_path / "real", samples / "linked.yaml")
    assert rows(payloads.check_samples(schema, samples)) == [["linked.yaml", "", "sample_unreadable", "symlink"]]


def test_40000_wrongly_typed_extra_fields_under_an_additional_properties_schema(tmp_path, schema):
    """One error per key: paths must not cost O(width) each (with_ordinals memoises ordinals per object)."""
    open_schema = copy.deepcopy(schema)
    open_schema["additionalProperties"] = {"type": "integer"}
    samples = tmp_path / "samples"
    samples.mkdir()
    base = json.loads((SAMPLES / "created.json").read_bytes())
    base.update({f"k{index:05d}": "x" for index in range(40_000)})
    (samples / "wide.json").write_bytes(json.dumps(base, separators=(",", ":")).encode())
    assert run_child(samples, timeout=20, schema=write_schema(tmp_path / "schema.json", open_schema)) == (
        "1 40000", 0)  # about 1 s; a per-error O(width) ordinal lookup takes minutes


def test_20000_missing_required_fields(tmp_path):
    """jsonschema yields one `required` error per missing name; each must not re-expand the whole list."""
    names = [f"r{index:05d}" for index in range(20_000)]
    samples = tmp_path / "samples"
    samples.mkdir()
    (samples / "empty.json").write_bytes(b"{}")
    strict = {"type": "object", "required": names, "properties": {}}
    assert run_child(samples, timeout=20, schema=write_schema(tmp_path / "schema.json", strict)) == ("1 20000", 0)


def test_verbose_rendering_of_huge_values_is_bounded(tmp_path):
    """A 1 MiB string and a 20-ary nested list four deep, rendered in verbose mode, cost O(MAX_VALUE_CHARS)."""
    nested = "x"
    for _ in range(4):
        nested = [nested] * 20
    samples = tmp_path / "samples"
    samples.mkdir()
    (samples / "big.json").write_bytes(json.dumps({"s": "a" * (1024 * 1024 - 100)}).encode())
    (samples / "tree.json").write_bytes(json.dumps({"s": nested}).encode())
    bad = {"type": "object", "properties": {"s": {"type": "integer", "minLength": 1, "maxLength": 3,
                                                 "minItems": 50}}}
    assert run_child(samples, timeout=20, schema=write_schema(tmp_path / "schema.json", bad), verbose=True) == (
        "2 4", 0)


@pytest.mark.parametrize("value", [
    "a" * 200, "a" * 117, "a" * 118, "a" * 121, chr(0x2028) * 50, "x" * 115 + chr(0x1F600),
    ["a" * 30] * 10, {"k" * 50: ["v" * 50, {"n": 1}]}, [[[["deep"] * 5] * 5] * 5] * 5,
    {"a": None, "b": True, "c": Decimal("1.5"), "d": 7}, list(range(30)), {f"k{i}": i for i in range(30)},
], ids=lambda v: type(v).__name__ + str(len(str(v))))
def test_budgeted_rendering_equals_full_rendering_then_cut(value):
    """render_value stops early, but its output is exactly the full rendering cut at MAX_VALUE_CHARS."""
    full = reference_render(value)
    expected = full if len(full) <= payloads.MAX_VALUE_CHARS else full[:payloads.MAX_VALUE_CHARS - 3] + "..."
    assert payloads.render_value(value) == expected


def reference_render(value):
    """The rendering rules written out plainly, with no budget (an independent oracle)."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, Decimal)):
        return str(value)
    if isinstance(value, str):
        return '"' + "".join(c if 0x20 <= ord(c) <= 0x7E and c not in '\\"' else
                             ("\\" + c if c in '\\"' else (f"\\u{ord(c):04x}" if ord(c) <= 0xFFFF else f"\\U{ord(c):08x}"))
                             for c in value) + '"'
    if isinstance(value, list):
        return "[" + ", ".join(reference_render(v) for v in value[:20]) + (", ..." if len(value) > 20 else "") + "]"
    items = list(value.items())
    return "{" + ", ".join(reference_render(k) + ": " + reference_render(v) for k, v in items[:20]) + (
        ", ..." if len(items) > 20 else "") + "}"


def test_rendering_escapes_at_most_the_budget(monkeypatch):
    """A huge string is escaped only up to the budget, whatever the value's size."""
    seen = []
    real = payloads.escape
    monkeypatch.setattr(payloads, "escape", lambda text: seen.append(len(text)) or real(text))
    assert payloads.render_value("a" * 1_000_000) == '"' + "a" * (payloads.MAX_VALUE_CHARS - 4) + "..."
    assert sum(seen) <= payloads.MAX_VALUE_CHARS + 1
