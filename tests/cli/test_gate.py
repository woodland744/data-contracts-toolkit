"""U10: the consumer gate (R16; KTD10, KTD39) fails closed, uses the standard library only, and runs alone."""

import ast
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))
from data_contracts import cli, gate, jsonout, parser  # noqa: E402

EXAMPLES = REPO / "examples"
V1, V2, INDICATORS = EXAMPLES / "booking-v1.yaml", EXAMPLES / "booking-v2.yaml", EXAMPLES / "indicators.yaml"
CANARY = "canary-5e1f-secret"


@pytest.fixture(scope="module")
def produced(tmp_path_factory):
    """Real results from the CLI: name -> (path, the command's exit code)."""
    out = tmp_path_factory.mktemp("results")
    changed = parser.load(V1)[0]
    changed["semantics"]["money"]["/amount_minor"]["unit"] = "major"
    (out / "money.json").write_bytes(jsonout.dumps(changed).encode("ascii"))
    runs = {"review_required": ["compatibility", V1, out / "money.json", "--indicators", INDICATORS],
            "valid": ["validate", V1, "--indicators", INDICATORS],
            "compatible": ["compatibility", V1, V2, "--indicators", INDICATORS],
            "incompatible": ["compatibility", V2, V1, "--indicators", INDICATORS],
            "invalid": ["check-samples", V1, EXAMPLES / "payloads", "--indicators", INDICATORS],
            "error": ["validate", out / "missing.yaml"]}
    found = {}
    for name, argv in runs.items():
        path = out / f"{name}.json"
        code = cli.main([str(a) for a in argv] + ["--output", str(path)])
        found[name] = (path, code)
    return found


def gate_run(path, *extra):
    return gate.main([str(path), *extra])


def mutated(tmp_path, source, change):
    value = parser.parse(source.read_bytes(), "json")
    change(value)
    path = tmp_path / "mutated.json"
    path.write_bytes(jsonout.dumps(value).encode("ascii"))
    return path


@pytest.mark.parametrize("name", ["valid", "compatible"])
def test_the_gate_passes_valid_and_compatible(produced, name, capsys):
    path, code = produced[name]
    assert code == 0
    assert gate_run(path) == 0 and gate_run(path, "--exit-code", "0") == 0
    assert capsys.readouterr().out.startswith("gate: pass: ")


@pytest.mark.parametrize("name", ["incompatible", "invalid", "error", "review_required"])
def test_the_gate_fails_every_other_decision(produced, name, capsys):
    path, code = produced[name]
    assert gate_run(path) == 1 and gate_run(path, "--exit-code", str(code)) == 1
    assert "not a pass" in capsys.readouterr().err


def test_the_gate_fails_review_required(produced, capsys):
    """AE3's decision: a review is not a pass."""
    path, code = produced["review_required"]
    assert code == 2 and gate_run(path, "--exit-code", "2") == 1
    assert capsys.readouterr().err == "gate: fail: the decision is review_required, not a pass\n"


def test_ae6_the_gate_fails_result_version_2_with_an_explanation(produced, tmp_path, capsys):
    path = mutated(tmp_path, produced["compatible"][0], lambda value: value.update(result_version=2))
    assert gate_run(path, "--exit-code", "0") == 1
    assert capsys.readouterr().err == (
        "gate: fail: unsupported result_version: this gate reads result_version 1 only\n")


@pytest.mark.parametrize("change", [
    lambda v: v.update(result_version=True), lambda v: v.update(result_version="1"), lambda v: v.pop("result_version"),
    lambda v: v.update(extra=1), lambda v: v.pop("findings"), lambda v: v.update(decision="passed"),
    lambda v: v.update(decision="valid"), lambda v: v.update(exit_code=1), lambda v: v.update(exit_code=False),
    lambda v: v.update(direction=None), lambda v: v.update(operation=["compatibility"]),
    lambda v: v.update(findings={}), lambda v: v.update(findings=[{"code": "x"}]),
    lambda v: v.update(findings=[dict.fromkeys(gate.FINDING_KEYS, None) | {"code": "x", "severity": "error"}]),
    lambda v: v.update(findings=[dict.fromkeys(gate.FINDING_KEYS, None) | {"code": "x", "severity": "fatal"}]),
    lambda v: v.update(witnesses=[]), lambda v: v.update(notices="x"),
], ids=["version-bool", "version-string", "no-version", "extra-key", "no-findings", "unknown-decision",
        "decision-for-other-operation", "exit-code-mismatch", "exit-code-bool", "no-direction", "operation-list",
        "findings-object", "finding-keys", "blocking-finding-on-pass", "unknown-severity", "witnesses-list",
        "notices-string"])
def test_the_gate_fails_a_malformed_or_inconsistent_result(produced, tmp_path, change):
    assert gate_run(mutated(tmp_path, produced["compatible"][0], change)) == 1


@pytest.mark.parametrize("data", [
    b"", b"{", b'{"result_version": 1', b"[]", b"null", b"\xff\xfe", b'{"result_version": NaN}',
    b'{"result_version": 1, "result_version": 1}', b"[" * 100_000,
], ids=["empty", "open-brace", "truncated", "array", "null", "not-utf8", "nan", "duplicate-key", "deep"])
def test_the_gate_fails_unreadable_or_damaged_files(tmp_path, data):
    path = tmp_path / "r.json"
    path.write_bytes(data)
    assert gate_run(path) == 1


def test_the_gate_fails_a_truncated_real_result(produced, tmp_path):
    data = produced["compatible"][0].read_bytes()
    for cut in (1, len(data) // 2, len(data) - 2):
        path = tmp_path / "cut.json"
        path.write_bytes(data[:cut])
        assert gate_run(path) == 1


def test_the_gate_fails_a_missing_file_and_bad_arguments(tmp_path):
    assert gate_run(tmp_path / "missing.json") == 1
    assert gate.main([]) == 1 and gate.main(["a", "b"]) == 1 and gate.main(["a", "--exit-code", "x"]) == 1


def test_the_gate_fails_a_disagreeing_exit_code(produced):
    path, _ = produced["compatible"]
    for code in ("1", "2", "3", "127", "130"):
        assert gate_run(path, "--exit-code", code) == 1


def test_the_gate_never_echoes_a_value_from_the_file(produced, tmp_path, capsys):
    path = mutated(tmp_path, produced["compatible"][0], lambda v: v.update(decision=CANARY, operation=CANARY))
    assert gate_run(path) == 1
    path = mutated(tmp_path, produced["compatible"][0], lambda v: v.update(result_version=CANARY))
    assert gate_run(path) == 1
    captured = capsys.readouterr()
    assert CANARY not in captured.out + captured.err


def test_the_gate_imports_the_standard_library_only():
    tree = ast.parse((REPO / "src" / "data_contracts" / "gate.py").read_bytes())
    imported = {alias.name.split(".")[0] for node in ast.walk(tree) if isinstance(node, ast.Import)
                for alias in node.names}
    imported |= {node.module.split(".")[0] for node in ast.walk(tree)
                 if isinstance(node, ast.ImportFrom) and node.module}
    assert not any(isinstance(node, ast.ImportFrom) and node.level for node in ast.walk(tree))
    assert imported <= set(sys.stdlib_module_names)


def test_a_copy_of_the_gate_runs_alone(produced, tmp_path):
    copy = tmp_path / "vendored" / "gate.py"
    copy.parent.mkdir()
    shutil.copy(REPO / "src" / "data_contracts" / "gate.py", copy)
    for name, expected in (("compatible", 0), ("incompatible", 1)):
        done = subprocess.run([sys.executable, "-I", str(copy), str(produced[name][0])], capture_output=True,
                              timeout=60)
        assert done.returncode == expected


def test_the_gate_fails_a_duplicated_key_that_would_hide_the_decision(produced, tmp_path):
    """Python's json keeps the last of two equal keys: an "error" decision followed by "compatible" must not
    read as a pass."""
    text = produced["compatible"][0].read_bytes().decode("ascii")
    assert text.count('"decision": "compatible"') == 1
    path = tmp_path / "dup.json"
    path.write_bytes(text.replace('"decision": "compatible"', '"decision": "error", "decision": "compatible"')
                     .encode("ascii"))
    assert gate_run(path) == 1


def test_the_gate_checks_the_operation_and_the_input_files(produced, capsys):
    path, _ = produced["compatible"]
    assert gate_run(path, "--operation", "compatibility", "--input", f"old={V1}", "--input", f"new={V2}") == 0
    assert gate_run(path, "--operation", "validate") == 1
    assert "the result is not of the operation validate" in capsys.readouterr().err
    assert gate_run(path, "--input", f"old={V2}", "--input", f"new={V2}") == 1
    assert "the result's input hash for old is not the hash of the given file" in capsys.readouterr().err
    valid, _ = produced["valid"]
    assert gate_run(valid, "--operation", "validate", "--input", f"contract={V1}") == 0
    assert gate_run(valid, "--input", f"contract={V1}", "--input", f"indicators={INDICATORS}") == 0
    assert gate_run(valid, "--input", f"contract={V1}", "--input", f"indicators={V2}") == 1
    assert gate_run(valid, "--operation", "validate", "--input", f"contract={V2}") == 1


@pytest.mark.parametrize("extra", [
    ["--operation"], ["--operation", "deploy"], ["--operation", "validate", "--operation", "validate"],
    ["--input", "samples=x"], ["--input", "old"], ["--input", "old="], ["--input", "old=a", "--input", "old=a"],
    ["--input", "old=/nonexistent/file"], ["--exit-code", "0", "--exit-code", "0"], ["--frobnicate", "x"],
], ids=["missing-value", "unknown-operation", "repeated-operation", "unknown-role", "no-file", "empty-file",
        "repeated-role", "unreadable-file", "repeated-exit-code", "unknown-flag"])
def test_the_gate_fails_bad_arguments(produced, extra):
    assert gate_run(produced["compatible"][0], *extra) == 1
