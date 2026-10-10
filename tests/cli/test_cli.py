"""U10: the data-contract command and result_version 1 (R13-R15; KTD9, KTD38, KTD39)."""

import copy
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))
from data_contracts import __version__, cli, gate, jsonout, parser, results  # noqa: E402

EXAMPLES = REPO / "examples"
V1, V2, INDICATORS = EXAMPLES / "booking-v1.yaml", EXAMPLES / "booking-v2.yaml", EXAMPLES / "indicators.yaml"
MATRIX = parser.load(REPO / "tests" / "compatibility-matrix" / "matrix.json")[0]
CANARY = "canary-5e1f-secret"


def run(capsys, *argv):
    """(exit code, stdout) of an in-process run."""
    code = cli.main([str(a) for a in argv])
    return code, capsys.readouterr().out


def run_json(capsys, *argv):
    code, out = run(capsys, *argv, "--format", "json")
    value = parser.parse(out.encode("ascii"), "json")
    results.check(value)
    assert value["exit_code"] == code
    return value


def human_summary(text):
    """(decision, exit code, sorted finding codes) read back from the human output."""
    decision = re.search(r"^decision: ([a-z_]+) \(exit ([0-3])\)$", text, re.M)
    codes = sorted(line.split(" ")[2] for line in text.split("\n") if line.startswith("finding: "))
    return decision.group(1), int(decision.group(2)), codes


def json_summary(value):
    return value["decision"], value["exit_code"], sorted(f["code"] for f in value["findings"])


def write(path, value):
    path.write_bytes(jsonout.dumps(value).encode("ascii"))
    return path


def envelope_of(schema, **changes):
    value = {"format_version": 1, "name": "matrix_event", "version": 1, "owner": {"team": "data"}, "schema": schema,
             "classifications": {}, "retention": {"days": 30}, "quality": {"indicators": []}}
    value.update(changes)
    return value


def booking(**changes):
    value = parser.load(V1)[0]
    for path, new in changes.items():
        target = value
        *parents, last = path.split(".")
        for part in parents:
            target = target[part]
        target[last] = new
    return value


# --- the three commands on the examples ---

def test_validate_passes_the_example(capsys):
    value = run_json(capsys, "validate", V1, "--indicators", INDICATORS)
    assert json_summary(value) == ("valid", 0, [])
    assert value["operation"] == "validate" and value["direction"] is None
    assert set(value["input_hashes"]) == {"contract", "indicators"}
    assert value["input_hashes"]["contract"] == results.digest(V1.read_bytes())
    assert (value["tool_version"], value["policy_version"], value["result_version"]) == (__version__, 1, 1)


def test_check_samples_reports_the_example_payloads(capsys):
    value = run_json(capsys, "check-samples", V1, EXAMPLES / "payloads", "--indicators", INDICATORS)
    assert value["decision"] == "invalid" and value["exit_code"] == 1
    assert {f["sample"] for f in value["findings"]} == {
        "missing-currency.json", "negative-amount-and-version.json", "unknown-field-bad-timestamp.json"}
    hashes = value["input_hashes"]["samples"]
    assert hashes["created.json"] == results.digest((EXAMPLES / "payloads" / "created.json").read_bytes())
    assert len(hashes) == value["details"]["samples_checked"] == 6
    assert all(f["value"] is None for f in value["findings"])


def test_compatibility_passes_the_example_change(capsys):
    value = run_json(capsys, "compatibility", V1, V2, "--indicators", INDICATORS)
    assert value["direction"] == "old-producer-to-new-consumer"
    assert value["decision"] == "compatible" and value["exit_code"] == 0
    assert [(f["code"], f["severity"]) for f in value["findings"]] == [("classification_changed", "metadata")]


def test_ae1_open_object_witness_is_numeric(capsys, tmp_path):
    base = {"type": "object", "properties": {"id": {"type": "string", "minLength": 1}}, "required": ["id"],
            "additionalProperties": True}
    new = copy.deepcopy(base)
    new["properties"]["note"] = {"type": "string"}
    value = run_json(capsys, "compatibility", write(tmp_path / "old.json", envelope_of(base)),
                     write(tmp_path / "new.json", envelope_of(new)))
    assert json_summary(value) == ("incompatible", 1, ["open_value_excluded"])
    finding = value["findings"][0]
    assert finding["witness_id"] == "w1" and finding["path"] == "/note"
    assert value["witnesses"]["w1"] == {"id": "a", "note": 0}


def test_ae3_a_money_unit_change_is_review_and_fails_the_gate(capsys, tmp_path):
    old = write(tmp_path / "old.json", booking())
    new = write(tmp_path / "new.json", booking(**{"semantics.money": {
        "/amount_minor": {"unit": "major", "currency_field": "/currency"}}}))
    out = tmp_path / "result.json"
    value = run_json(capsys, "compatibility", old, new, "--indicators", INDICATORS, "--output", out)
    assert json_summary(value) == ("review_required", 2, ["semantics_changed"])
    assert gate.main([str(out), "--exit-code", "2"]) == 1


@pytest.mark.parametrize(("text", "code"), [
    (b"format_version: 1\nowner: {team: a}\nowner: {team: b}\n", "duplicate_key"),
    (b"format_version: !!python/object:os.system 1\n", "tag_not_allowed"),
], ids=["duplicate-owner", "python-tag"])
def test_ae4_bad_input_is_an_error_before_validation(capsys, tmp_path, text, code):
    contract = tmp_path / "c.yaml"
    contract.write_bytes(text)
    value = run_json(capsys, "validate", contract)
    assert json_summary(value) == ("error", 3, [code])
    assert value["findings"][0]["input"] == "contract" and "contract" not in value["input_hashes"]


def test_ae5_integer_to_number_is_review(capsys, tmp_path):
    old = write(tmp_path / "old.json", booking())
    new = write(tmp_path / "new.json", booking(**{"schema.properties.amount_minor": {"type": "number", "minimum": 0}}))
    value = run_json(capsys, "compatibility", old, new, "--indicators", INDICATORS)
    assert json_summary(value) == ("review_required", 2, ["type_changed"])


def test_an_invalid_contract_stops_the_comparison(capsys, tmp_path):
    bad = write(tmp_path / "new.json", booking(version=0))
    value = run_json(capsys, "compatibility", V1, bad, "--indicators", INDICATORS)
    assert json_summary(value) == ("invalid", 1, ["invalid_version"])
    assert value["findings"][0]["input"] == "new"
    assert results.ENVELOPE_INVALID in value["notices"]


# --- exit codes, usage and internal errors ---

@pytest.mark.parametrize(("argv", "expected"), [
    (["compatibility", V1, V2, "--indicators", INDICATORS], 0),
    (["compatibility", V2, V1, "--indicators", INDICATORS], 1),
    (["compatibility", V1, "AE5", "--indicators", INDICATORS], 2),
    (["validate", "missing.yaml"], 3),
], ids=["compatible", "incompatible", "review", "error"])
def test_each_decision_gives_its_exit_code_through_a_pipefail_pipeline(tmp_path, argv, expected):
    if "AE5" in argv:
        argv[argv.index("AE5")] = write(tmp_path / "new.json", booking(**{
            "schema.properties.amount_minor": {"type": "number", "minimum": 0}}))
    command = " ".join([sys.executable, "-m", "data_contracts"] + [f"'{a}'" for a in argv] + ["--format", "json"])
    script = f"set -o pipefail; {command} | cat > '{tmp_path / 'out.json'}'"
    done = subprocess.run(["bash", "-c", script], env=dict(os.environ, PYTHONPATH=str(REPO / "src")), timeout=120)
    assert done.returncode == expected
    assert parser.parse((tmp_path / "out.json").read_bytes(), "json")["exit_code"] == expected


@pytest.mark.parametrize("argv", [[], ["frobnicate"], ["validate"], ["compatibility", "a", "b", "--direction", CANARY],
                                  ["validate", "a", "--format", CANARY], ["validate", "a", "--" + CANARY]],
                         ids=["none", "unknown-command", "missing-argument", "bad-direction", "bad-format", "bad-flag"])
def test_a_bad_command_line_is_exit_3_and_echoes_nothing(capsys, argv):
    assert cli.main(argv) == 3
    captured = capsys.readouterr()
    assert captured.out == "" and captured.err == f"data-contract: usage_error: {results.RUN_RULES['usage_error']}\n"


def test_help_is_exit_0(capsys):
    with pytest.raises(SystemExit) as info:
        cli.main(["--help"])
    assert info.value.code == 0


class _Boom(Exception):
    pass


@pytest.mark.parametrize("operation", ["validate", "check-samples", "compatibility"])
def test_an_unexpected_exception_is_internal_error_exit_3_with_its_type_name_only(capsys, monkeypatch, operation):
    def explode(*args, **kwargs):
        raise _Boom(CANARY)
    monkeypatch.setattr(cli, "_run", explode)
    argv = {"validate": ["validate", V1], "check-samples": ["check-samples", V1, EXAMPLES / "payloads"],
            "compatibility": ["compatibility", V1, V2]}[operation]
    value = run_json(capsys, *argv)
    assert json_summary(value) == ("error", 3, ["internal_error"])
    assert value["findings"][0]["rule"] == "_Boom"
    code, text = run(capsys, *argv)
    assert code == 3 and CANARY not in text and CANARY not in jsonout.dumps(value)


def test_an_exception_while_building_the_result_is_still_exit_3(capsys, monkeypatch):
    real = results.Result.finish
    calls = []

    def first_fails(self):
        calls.append(1)
        if len(calls) == 1:
            raise _Boom(CANARY)
        return real(self)
    monkeypatch.setattr(results.Result, "finish", first_fails)
    assert run(capsys, "validate", V1)[0] == 3


# --- --output ---

def test_output_writes_the_same_json_atomically(capsys, tmp_path):
    out = tmp_path / "result.json"
    code, text = run(capsys, "validate", V1, "--indicators", INDICATORS, "--format", "json", "--output", out)
    assert code == 0 and out.read_bytes() == text.encode("ascii")
    assert sorted(p.name for p in tmp_path.iterdir()) == ["result.json"]


def test_output_into_a_read_only_directory_is_exit_3_and_leaves_nothing(capsys, tmp_path):
    locked = tmp_path / "locked"
    locked.mkdir()
    locked.chmod(0o555)
    try:
        value = run_json(capsys, "validate", V1, "--indicators", INDICATORS, "--output", locked / "result.json")
        assert json_summary(value) == ("error", 3, ["output_unwritable"])
        assert value["input_hashes"]["contract"] == results.digest(V1.read_bytes())
        assert list(locked.iterdir()) == []
    finally:
        locked.chmod(0o755)


def test_an_interrupted_write_leaves_the_old_file_intact(capsys, monkeypatch, tmp_path):
    out = tmp_path / "result.json"
    out.write_bytes(b"old result\n")

    def interrupted(fd):
        raise KeyboardInterrupt
    monkeypatch.setattr(results.os, "fsync", interrupted)
    with pytest.raises(KeyboardInterrupt):
        results.write_atomically(str(out), "new result\n")
    assert out.read_bytes() == b"old result\n" and sorted(p.name for p in tmp_path.iterdir()) == ["result.json"]
    monkeypatch.undo()
    monkeypatch.setattr(results.os, "replace", lambda *a: (_ for _ in ()).throw(OSError("disk")))
    value = run_json(capsys, "validate", V1, "--indicators", INDICATORS, "--output", out)
    assert json_summary(value) == ("error", 3, ["output_unwritable"])
    assert out.read_bytes() == b"old result\n" and sorted(p.name for p in tmp_path.iterdir()) == ["result.json"]


# --- determinism and stable fields ---

CHILD = ("import locale, sys, time; sys.path.insert(0, sys.argv[1]); locale.setlocale(locale.LC_ALL, ''); "
         "time.tzset(); print(locale.setlocale(locale.LC_ALL), time.tzname[0], file=sys.stderr); "
         "from data_contracts.cli import main; sys.exit(main(sys.argv[2:]))")


def run_child(argv, lang, tz):
    env = {"PATH": os.environ["PATH"], "LC_ALL": lang, "TZ": tz}
    done = subprocess.run([sys.executable, "-c", CHILD, str(REPO / "src"), *map(str, argv)], capture_output=True,
                          env=env, timeout=120)
    return done.returncode, done.stdout, done.stderr.decode("ascii")


@pytest.mark.parametrize("argv", [
    ["compatibility", V2, V1, "--indicators", INDICATORS],
    ["check-samples", V1, EXAMPLES / "payloads", "--indicators", INDICATORS],
], ids=["compatibility", "check-samples"])
@pytest.mark.parametrize("output_format", ["json", "human"])
def test_output_is_byte_identical_across_locales_time_zones_and_runs(argv, output_format):
    runs = [run_child(argv + ["--format", output_format], lang, tz)
            for lang, tz in (("en_US.UTF-8", "UTC0"), ("tr_TR.UTF-8", "JST-9"), ("tr_TR.UTF-8", "JST-9"))]
    assert runs[0][2] == "en_US.UTF-8 UTC\n" and runs[1][2] == "tr_TR.UTF-8 JST\n"  # asserted in the run
    assert runs[0][0] == runs[1][0] == runs[2][0] and runs[0][1] == runs[1][1] == runs[2][1]


def test_findings_are_sorted_and_carry_no_paths_or_times(capsys, tmp_path):
    copied = tmp_path / "contracts"
    copied.mkdir()
    old, new = copied / "old.yaml", copied / "new.yaml"
    old.write_bytes(V2.read_bytes())
    new.write_bytes(V1.read_bytes())
    value = run_json(capsys, "compatibility", old, new, "--indicators", INDICATORS)
    keys = [(f["path"], f["code"], f["sample"] or "", f["input"] or "", f["rule"] or "") for f in value["findings"]]
    assert keys == sorted(keys) and len(keys) >= 2
    text = jsonout.dumps(value)
    assert str(tmp_path) not in text and "/tmp" not in text and "/workspace" not in text
    assert not re.search(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T|[0-9]{2}:[0-9]{2}:[0-9]{2}", text)


def test_the_version_matches_pyproject():
    text = (REPO / "pyproject.toml").read_bytes().decode("utf-8")
    assert re.search(r'^version = "([^"]+)"$', text, re.M).group(1) == __version__


# --- human and JSON agree ---

@pytest.mark.parametrize("row", MATRIX["rows"], ids=[row["id"] for row in MATRIX["rows"]])
def test_human_and_json_output_agree_on_every_matrix_row(capsys, tmp_path, row):
    sides = [row[side] if row["level"] == "envelope" else envelope_of(row[side]) for side in ("old", "new")]
    old, new = write(tmp_path / "old.json", sides[0]), write(tmp_path / "new.json", sides[1])
    value = run_json(capsys, "compatibility", old, new)
    code, text = run(capsys, "compatibility", old, new)
    assert human_summary(text) == json_summary(value)
    assert value["decision"] == row["expected"]["decision"]


def test_human_and_json_output_agree_on_samples_and_errors(capsys, tmp_path):
    for argv in (["check-samples", V1, EXAMPLES / "payloads", "--indicators", INDICATORS], ["validate", V1],
                 ["validate", tmp_path / "missing.json"]):
        value = run_json(capsys, *argv)
        assert human_summary(run(capsys, *argv)[1]) == json_summary(value)


# --- redaction (R6) and untrusted text ---

def test_no_value_from_an_input_reaches_the_output_without_verbose(capsys, tmp_path):
    samples = tmp_path / "samples"
    samples.mkdir()
    write(samples / "a.json", {"amount_minor": CANARY, "note": CANARY})
    contract = write(tmp_path / "c.json", booking(**{"schema.x-note": CANARY}))
    for argv in (["check-samples", contract, samples, "--indicators", INDICATORS],
                 ["validate", write(tmp_path / "bad.json", booking(**{"owner": {"team": CANARY.upper()}})),
                  "--indicators", INDICATORS]):
        for output_format in ("json", "human"):
            code, text = run(capsys, *argv, "--format", output_format)
            assert code == 1 and CANARY not in text and CANARY.upper() not in text
    verbose = run_json(capsys, "check-samples", contract, samples, "--indicators", INDICATORS, "--verbose")
    assert any(CANARY in (f["value"] or "") for f in verbose["findings"])


def test_witnesses_built_from_samples_are_redacted_without_verbose(capsys, tmp_path):
    samples = tmp_path / "samples"
    samples.mkdir()
    sample = parser.load(EXAMPLES / "payloads" / "created.json")[0]
    sample["event_id"] = CANARY
    write(samples / "a.json", sample)
    new = write(tmp_path / "new.json", booking(**{"schema.required": parser.load(V1)[0]["schema"]["required"] + [
        "channel"], "schema.properties.channel": {"enum": ["web"]}}))
    quiet = run_json(capsys, "compatibility", V1, new, "--indicators", INDICATORS, "--samples", samples)
    assert quiet["decision"] == "incompatible" and quiet["witnesses"] == {"w1": None}
    assert CANARY not in jsonout.dumps(quiet) and results.WITNESS_REDACTED in quiet["notices"]
    assert CANARY not in run(capsys, "compatibility", V1, new, "--indicators", INDICATORS, "--samples", samples)[1]
    loud = run_json(capsys, "compatibility", V1, new, "--indicators", INDICATORS, "--samples", samples, "--verbose")
    assert loud["witnesses"]["w1"]["event_id"] == CANARY
    assert loud["input_hashes"]["samples"] == {"a.json": results.digest((samples / "a.json").read_bytes())}


def test_human_output_escapes_untrusted_text(capsys, tmp_path):
    samples = tmp_path / "samples"
    samples.mkdir()
    name = "a" + chr(0x1B) + "[31m" + chr(0x2028) + ".json"
    write(samples / name, {"event_id": 5})
    text = run(capsys, "check-samples", V1, samples, "--indicators", INDICATORS, "--verbose")[1]
    assert chr(0x1B) not in text and chr(0x2028) not in text
    assert "a\\u001b[31m\\u2028.json" in text


def test_the_result_schema_refuses_an_inconsistent_result(capsys):
    value = run_json(capsys, "validate", V1, "--indicators", INDICATORS)
    for change in ({"exit_code": 1}, {"result_version": 2}, {"direction": results.DIRECTION},
                   {"decision": "compatible"}, {"extra": 1}):
        with pytest.raises(ValueError):
            results.check(dict(value, **change))


def test_finish_refuses_a_result_that_does_not_match_the_schema():
    result = results.Result("validate")
    result.decision = "compatible"  # not a decision of validate
    with pytest.raises(ValueError):
        result.finish()


def test_human_rendering_escapes_every_string_it_is_given():
    raw = "x" + chr(0x1B) + "]0;" + chr(0x7) + chr(0x2028) + chr(0x85) + chr(0x1F600)
    item = results.finding("sample_invalid", "invalid", "rule text", "/" + raw, raw, "samples", raw, raw)
    value = {"operation": "check-samples", "direction": None, "decision": "invalid", "exit_code": 1,
             "findings": [item], "witnesses": {}, "notices": [], "tool_version": __version__, "policy_version": 1,
             "result_version": 1}
    text = results.to_human(value)
    assert all(0x20 <= ord(c) <= 0x7E or c == "\n" for c in text)
    assert text.count("x\\u001b]0;\\u0007\\u2028\\u0085\\U0001f600") == 4


@pytest.mark.parametrize("error", [_Boom, KeyboardInterrupt, SystemExit, MemoryError])
def test_exit_3_holds_even_when_no_result_can_be_built(capsys, monkeypatch, error):
    """The last resort: finish() always raises (so no error result can be built either)."""
    def always(self):
        raise error(CANARY) if error is not SystemExit else error(1)
    monkeypatch.setattr(results.Result, "finish", always)
    assert cli.main(["validate", str(V1)]) == 3
    captured = capsys.readouterr()
    assert captured.out == "" and captured.err == cli.LAST_RESORT + "\n"
