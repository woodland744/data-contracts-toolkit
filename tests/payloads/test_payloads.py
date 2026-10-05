"""U5: sample payload validation (R5, R6, R7).

Samples are read by the M2 parser and validated with the pinned 2020-12 validator against the
contract's schema (streaming's real contract here), `format` not asserted. Each finding is
(sample ID, JSON Pointer, code, rule): the sample ID is the path relative to the samples directory,
the rule the validator keyword (or the parser's code). Values are redacted unless verbose mode is on.
"""

import copy
import hashlib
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
from data_contracts import envelope, parser, payloads  # noqa: E402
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


@pytest.mark.parametrize(("members", "value", "matches"), [
    ([1, 2], 1, True), ([1, 2], Decimal("1.0"), False), ([1, 2], Decimal("1"), False), ([1, 2], True, False),
    ([Decimal("1.5")], Decimal("1.50"), True), ([Decimal("1.5")], Decimal("1.5"), True), ([Decimal("1.0")], 1, False),
    ([[1, "a"]], [1, "a"], True), ([[1, "a"]], [Decimal("1.0"), "a"], False),
    ([{"n": 1}], {"n": 1}, True), ([{"n": 1}], {"n": Decimal("1")}, False), ([None, False], 0, False),
], ids=["int", "decimal-point", "decimal-plain", "bool", "decimal-equal-scale", "decimal-same", "int-vs-decimal-member",
        "list", "list-decimal", "object", "object-decimal", "null-false-vs-zero"])
def test_enum_and_const_are_typed_by_written_form(members, value, matches):
    """KTD34: a Decimal never equals an int member (1.0 is not 1), as `type: integer` already refuses it."""
    for schema in ({"enum": members}, {"const": members[0]}) if len(members) == 1 else ({"enum": members},):
        found = payloads.check_payload(payloads.validator_for(schema), value, "s.json")
        assert (found == []) == matches, schema


def test_the_streaming_const_refuses_an_integral_decimal(schema):
    payload = parser.load(SAMPLES / "created.json")[0]
    payload["schema_version"] = Decimal("1.0")
    assert [(f.path, f.rule) for f in payloads.check_payload(payloads.validator_for(schema), payload, "s.json")] == [
        ("/schema_version", "const")]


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


# --- bounded validation (KTD33): a deadline per sample and a total one, in a worker process ---

DEADLINE_CHILD = (
    "import json, sys, time; sys.path.insert(0, sys.argv[1])\n"
    "from data_contracts import envelope, payloads\n"
    "schema = json.loads(open(sys.argv[2], 'rb').read())\n"
    "bounds = envelope.Validation(sample_deadline_ms=int(sys.argv[4]), total_deadline_ms=int(sys.argv[5]))\n"
    "policy = envelope.Policy(1, ('public',), 1, 10, payloads.parser.DEFAULT_LIMITS, bounds)\n"
    "started = time.monotonic()\n"
    "result = payloads.check_samples(schema, sys.argv[3], policy)\n"
    "print(json.dumps({'rows': [[f.sample, f.path, f.code, f.rule] for f in result.findings],\n"
    "                  'decision': result.decision, 'exit': result.exit_code, 'seconds': time.monotonic() - started,\n"
    "                  'deadlines': [result.sample_deadline_ms, result.total_deadline_ms]}))")

REDOS = {"type": "object", "properties": {"s": {"type": "string", "pattern": "^(a+)+$"}}}


def run_deadline_child(tmp_path, samples, schema, sample_ms, total_ms, timeout):
    """The check in a child with an outer timeout: the parsed report, or None if the child did not finish."""
    schema_path = write_schema(tmp_path / "deadline-schema.json", schema)
    try:
        proc = subprocess.run([sys.executable, "-c", DEADLINE_CHILD, str(REPO / "src"), str(schema_path), str(samples),
                               str(sample_ms), str(total_ms)], capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return None
    return json.loads(proc.stdout) if proc.returncode == 0 else {"stderr": proc.stderr.decode()[-2000:]}


def slow_samples(directory, names):
    directory.mkdir()
    for name in names:
        (directory / name).write_bytes(json.dumps({"s": "a" * 40 + "!"}).encode())
    return directory


def test_a_catastrophic_pattern_times_out_within_the_deadline(tmp_path):
    """`^(a+)+$` on 40 a's and a `!` backtracks for hours; the worker is killed at the deadline and a fresh
    one validates the remaining samples. Timeouts alone give review_required (exit 2)."""
    samples = slow_samples(tmp_path / "samples", ["a-slow.json"])
    (samples / "b-fast.json").write_bytes(b'{"s": "aaa"}')
    (samples / "c-fast.json").write_bytes(b'{"s": "aaaa"}')
    report = run_deadline_child(tmp_path, samples, REDOS, sample_ms=500, total_ms=60_000, timeout=60)
    assert report is not None and report.get("rows") == [["a-slow.json", "", "sample_validation_timeout", "500"]], report
    assert (report["decision"], report["exit"], report["deadlines"]) == ("review_required", 2, [500, 60000])
    assert report["seconds"] < 10


def test_an_invalid_sample_outranks_a_timeout(tmp_path):
    samples = slow_samples(tmp_path / "samples", ["a-slow.json"])
    (samples / "b-wrong.json").write_bytes(b'{"s": 1}')
    report = run_deadline_child(tmp_path, samples, REDOS, sample_ms=500, total_ms=60_000, timeout=60)
    assert report is not None and report.get("rows") == [
        ["a-slow.json", "", "sample_validation_timeout", "500"], ["b-wrong.json", "/s", "sample_invalid", "type"]], report
    assert (report["decision"], report["exit"]) == ("invalid", 1)


def test_the_total_deadline_stops_the_run(tmp_path):
    """Total 1000 ms, 600 ms per sample: the first slow sample times out, the second is cut by the total
    deadline, the rest are not checked; every one is reported, none as valid."""
    samples = slow_samples(tmp_path / "samples", ["a.json", "b.json", "c.json"])
    (samples / "d-fast.json").write_bytes(b'{"s": "aaa"}')
    report = run_deadline_child(tmp_path, samples, REDOS, sample_ms=600, total_ms=1000, timeout=60)
    assert report is not None and report.get("rows") == [
        ["a.json", "", "sample_validation_timeout", "600"], ["b.json", "", "sample_not_checked", "1000"],
        ["c.json", "", "sample_not_checked", "1000"], ["d-fast.json", "", "sample_not_checked", "1000"]], report
    assert (report["decision"], report["exit"]) == ("review_required", 2)


def test_a_worker_that_fails_on_a_sample_is_reported_and_replaced(schema, tmp_path):
    """A schema that recurses without end (the envelope checks refuse it; this calls the worker directly)."""
    looping = {"$defs": {"loop": {"not": {"$ref": "#/$defs/loop"}}}, "properties": {"s": {"$ref": "#/$defs/loop"}}}
    samples = tmp_path / "samples"
    samples.mkdir()
    (samples / "a.json").write_bytes(b'{"s": 1}')
    (samples / "b.json").write_bytes(b'{"t": 1}')
    result = payloads.check_samples(looping, samples)
    assert rows(result) == [["a.json", "", "sample_validation_aborted", "RecursionError"]]
    assert (result.decision, result.exit_code) == ("review_required", 2)


def test_fast_samples_are_unaffected_and_the_result_records_its_deadlines(schema):
    result = payloads.check_samples(schema, SAMPLES)
    assert rows(result) == EXPECTED["findings"]
    assert (result.sample_deadline_ms, result.total_deadline_ms) == (2000, 600000)
    assert result.notice == payloads.TIMING_NOTICE and "never as valid" in result.notice


def test_the_worker_sends_back_only_the_sample_and_its_outcome(tmp_path, schema):
    """The protocol through a real worker: a request in, (digest, rows of strings and None) out; the digest is
    the SHA-256 of the bytes the worker read."""
    shutil.copy(SAMPLES / "wrong-type.json", tmp_path / "w.json")
    worker = payloads._Worker(schema, envelope.DEFAULT_POLICY, False)
    try:
        answer = worker.check("w.json", str(tmp_path / "w.json"), True, 10)
    finally:
        worker.close()
    digest, rows = answer
    assert digest == hashlib.sha256((tmp_path / "w.json").read_bytes()).hexdigest()
    assert rows == [("/amount_minor", "sample_invalid", "type", None)]
    assert all(isinstance(item, (str, type(None))) for row in rows for item in row)


class _FakeWorker:
    """Stands in for the validation process: the first instance dies on its first sample."""
    made = []

    def __init__(self, schema, policy, verbose):
        self.dead, self.index = False, len(_FakeWorker.made)
        _FakeWorker.made.append(self)

    def check(self, sample, path, regular, wait):
        if self.index == 0:
            self.dead = True
            return None, [("", "sample_validation_aborted", "worker_exit", None)]
        return "0" * 64, []

    def kill(self):
        pass

    def close(self):
        pass


def test_a_worker_that_dies_is_replaced_for_the_remaining_samples(tmp_path, monkeypatch, schema):
    _FakeWorker.made = []
    monkeypatch.setattr(payloads, "_Worker", _FakeWorker)
    for name in ("a.json", "b.json", "c.json"):
        shutil.copy(SAMPLES / "created.json", tmp_path / name)
    result = payloads.check_samples(schema, tmp_path)
    assert rows(result) == [["a.json", "", "sample_validation_aborted", "worker_exit"]]
    assert len(_FakeWorker.made) == 2


def test_any_worker_exception_is_an_aborted_sample_without_a_message(tmp_path):
    """A pattern Python's re cannot compile (the envelope checks refuse it; this calls the worker directly)."""
    samples = tmp_path / "samples"
    samples.mkdir()
    (samples / "a.json").write_bytes(b'{"s": "x"}')
    (samples / "b.json").write_bytes(b'{"t": 1}')
    broken = {"type": "object", "properties": {"s": {"type": "string", "pattern": "("}}}
    result = payloads.check_samples(broken, samples)
    assert [(f.sample, f.code) for f in result.findings] == [("a.json", "sample_validation_aborted")]
    assert result.findings[0].rule in ("error", "PatternError")


def test_a_worker_starts_at_the_lowest_memory_cap(tmp_path, schema):
    shutil.copy(SAMPLES / "wrong-type.json", tmp_path / "w.json")
    lowest = envelope.VALIDATION_BOUNDS["worker_memory_mib"][0]
    policy = envelope.Policy(1, ("public",), 1, 10, parser.DEFAULT_LIMITS,
                             envelope.Validation(worker_memory_mib=lowest))
    assert rows(payloads.check_samples(schema, tmp_path, policy)) == [["w.json", "/amount_minor", "sample_invalid", "type"]]


def test_a_50000_member_enum_against_2000_samples(tmp_path):
    """Strict enum membership is an index lookup, not a scan of every member per value: about 1 s here
    with the index, about 1 minute with a scan (four absent values per sample, 400 million comparisons)."""
    members = [f"m{index:05d}" for index in range(50_000)]
    samples = tmp_path / "samples"
    samples.mkdir()
    for index in range(2_000):
        payload = {"a": "absent", "b": "absent", "c": "absent", "d": "absent", "f": members[index]}
        (samples / f"s{index:04d}.json").write_bytes(json.dumps(payload).encode())
    wide = {"type": "object", "$defs": {"m": {"enum": members}},
            "properties": {key: {"$ref": "#/$defs/m"} for key in "abcdf"}}
    assert run_child(samples, timeout=10, schema=write_schema(tmp_path / "schema.json", wide)) == ("2000 8000", 0)
