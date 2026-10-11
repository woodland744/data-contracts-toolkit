"""U10: the consumer CI script (examples/ci-consumer/contract-gate.sh) fails closed (R16; KTD39).

data-contract and data-contract-gate are put on PATH as small wrappers around the package. A shim counts
every call; for each call in turn it injects a fault (exit 7, killed, or exit 0 without doing the work), and
the script must exit nonzero every time (workspace CLAUDE.md: mutation-test errexit handling with a shim that
fails one chosen call)."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))
from data_contracts import jsonout, parser  # noqa: E402

EXAMPLES = REPO / "examples"
SCRIPT = EXAMPLES / "ci-consumer" / "contract-gate.sh"
V1, V2, INDICATORS = EXAMPLES / "booking-v1.yaml", EXAMPLES / "booking-v2.yaml", EXAMPLES / "indicators.yaml"

# Every call goes through the shim: it numbers the call, and injects $FAULT on call number $FAULT_CALL.
SHIM = """#!/bin/sh
count=$(($(cat "$SHIM_DIR/calls") + 1))
echo "$count" > "$SHIM_DIR/calls"
echo "$count {name}" >> "$SHIM_DIR/log"
if [ "$count" = "${{FAULT_CALL:-0}}" ]; then
  case "$FAULT" in
    exit) exit 7 ;;
    kill) kill -9 $$ ;;
    noop) exit 0 ;;
    other)
      out=""; prev=""
      for arg in "$@"; do [ "$prev" = "--output" ] && out=$arg; prev=$arg; done
      exec "$PYTHON" -m data_contracts validate "$OTHER_CONTRACT" --format json --output "$out" ;;
    version2)
      out=""; prev=""
      for arg in "$@"; do [ "$prev" = "--output" ] && out=$arg; prev=$arg; done
      printf '%s' '{{"result_version": 2}}' > "$out"; exit 0 ;;
  esac
fi
exec "$PYTHON" -m {module} "$@"
"""


@pytest.fixture
def shim(tmp_path):
    directory = tmp_path / "bin"
    directory.mkdir()
    for name, module in (("data-contract", "data_contracts"), ("data-contract-gate", "data_contracts.gate")):
        path = directory / name
        path.write_bytes(SHIM.format(name=name, module=module).encode("ascii"))
        path.chmod(0o755)
    (directory / "calls").write_bytes(b"0\n")
    return directory


def contract_gate(shim, *args, fault=None, call=0, other=None):
    """(exit code, the calls made, stderr) of one run of the script with the indicator manifest built in."""
    (shim / "calls").write_bytes(b"0\n")
    (shim / "log").write_bytes(b"")
    env = dict(os.environ, PATH=f"{shim}:{os.environ['PATH']}", PYTHON=sys.executable,
               PYTHONPATH=str(REPO / "src"), SHIM_DIR=str(shim), FAULT=fault or "", FAULT_CALL=str(call),
               TMPDIR=str(shim), OTHER_CONTRACT=str(other or ""))
    done = subprocess.run(["bash", str(SCRIPT), *map(str, args)], capture_output=True, env=env, timeout=300)
    calls = [line.split(" ", 1)[1] for line in (shim / "log").read_bytes().decode("ascii").split("\n") if line]
    return done.returncode, calls, done.stderr.decode("utf-8", "replace")


@pytest.fixture(scope="module")
def contracts(tmp_path_factory):
    """The examples without quality indicators (the script passes no manifest), and a valid samples directory."""
    out = tmp_path_factory.mktemp("contracts")
    found = {}
    for name, source in (("v1", V1), ("v2", V2)):
        value = parser.load(source)[0]
        value["quality"]["indicators"] = []
        found[name] = out / f"{name}.json"
        found[name].write_bytes(jsonout.dumps(value).encode("ascii"))
    review = parser.load(found["v1"])[0]
    review["semantics"]["money"]["/amount_minor"]["unit"] = "major"
    found["review"] = out / "review.json"
    found["review"].write_bytes(jsonout.dumps(review).encode("ascii"))
    found["samples"] = out / "samples"
    found["samples"].mkdir()
    for name in ("created.json", "cancelled.json"):
        shutil.copy(EXAMPLES / "payloads" / name, found["samples"] / name)
    return found


PASSING_CALLS = ["data-contract", "data-contract-gate"] * 3


def test_a_compatible_change_passes_with_every_step_run(shim, contracts):
    code, calls, _ = contract_gate(shim, contracts["v1"], contracts["v2"], contracts["samples"])
    assert (code, calls) == (0, PASSING_CALLS)
    code, calls, _ = contract_gate(shim, contracts["v1"], contracts["v2"])
    assert (code, calls) == (0, PASSING_CALLS[:4])


@pytest.mark.parametrize(("old", "new"), [("v2", "v1"), ("v1", "review")], ids=["breaking", "review"])
def test_a_breaking_or_review_change_fails(shim, contracts, old, new):
    code, calls, err = contract_gate(shim, contracts[old], contracts[new], contracts["samples"])
    assert code == 1 and calls == PASSING_CALLS
    assert "contract-gate: compatibility: FAIL" in err


@pytest.mark.parametrize("fault", ["exit", "kill"])
@pytest.mark.parametrize("call", range(1, len(PASSING_CALLS) + 1))
def test_any_failing_call_fails_the_script(shim, contracts, fault, call):
    code, calls, _ = contract_gate(shim, contracts["v1"], contracts["v2"], contracts["samples"], fault=fault,
                                   call=call)
    assert code != 0, (fault, call, calls)
    assert len(calls) == len(PASSING_CALLS)  # every step still ran and was reported


@pytest.mark.parametrize("fault", ["noop", "version2"])
@pytest.mark.parametrize("call", range(1, len(PASSING_CALLS) + 1, 2))
def test_a_command_that_exits_0_without_a_passing_result_fails_the_script(shim, contracts, fault, call):
    code, calls, _ = contract_gate(shim, contracts["v1"], contracts["v2"], contracts["samples"], fault=fault,
                                   call=call)
    assert code == 1 and calls == PASSING_CALLS, (fault, call)


@pytest.mark.parametrize(("call", "other"), [(1, "v1"), (3, "v2"), (5, "v2")],
                         ids=["validate-of-old", "check-samples-replaced-by-validate", "compatibility-replaced"])
def test_a_passing_result_of_another_step_or_file_fails_the_script(shim, contracts, call, other):
    """The faulted call writes a valid `validate` result: of the wrong contract (call 1), or of the wrong
    operation (calls 3 and 5). The gate's --operation and --input checks must refuse it."""
    code, calls, err = contract_gate(shim, contracts["v1"], contracts["v2"], contracts["samples"], fault="other",
                                     call=call, other=contracts[other])
    assert code == 1 and calls == PASSING_CALLS, (call, err)


def test_the_indicator_manifest_is_passed_to_every_step(shim):
    code, calls, err = contract_gate(shim, "--indicators", INDICATORS, V1, V2)
    assert (code, calls) == (0, PASSING_CALLS[:4]), err
    assert contract_gate(shim, V1, V2)[0] == 1  # the examples reference indicators: without the manifest, exit 3


def test_wrong_usage_fails_and_the_work_directory_is_removed(shim, contracts):
    assert contract_gate(shim, contracts["v1"])[0] == 2
    contract_gate(shim, contracts["v1"], contracts["v2"])
    assert not list(shim.glob("contract-gate.*"))


def test_the_script_has_no_unchecked_command_substitution():
    text = SCRIPT.read_bytes().decode("ascii")
    lines = [line for line in text.split("\n") if "$(" in line and not line.lstrip().startswith("#")]
    assert all(line.lstrip().startswith(("work=$(", "steps=$((", "failed=$((")) for line in lines), lines
    assert "set -euo pipefail" in text and "shopt -s inherit_errexit" in text
