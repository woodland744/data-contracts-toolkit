"""The consumer gate (R16; KTD10, KTD39): passes a data-contract result only when it proves a pass.

  python -m data_contracts.gate RESULT.json [--exit-code N] [--operation NAME] [--input ROLE=FILE]...
                                                                   (or data-contract-gate, or a copy of this file)

It uses the standard library only and imports nothing from the package, so a consumer can vendor this one
file. It fails closed: exit 0 only for a well-formed result with result_version 1 whose decision is valid or
compatible, with no blocking finding, and whose exit_code (and the command's own exit code, when given with
--exit-code) is 0. With --operation, the result must be of that operation; with --input ROLE=FILE, the result's
input hash for ROLE (contract, old, new, policy, indicators) must be the SHA-256 of FILE, so a result of another
step or of other files cannot pass for this one. Anything else exits 1 with one line saying why, naming the rule and never echoing a value
from the file: an unreadable or malformed file, another result_version, any other decision, or a disagreement.
"""

import hashlib
import json
import sys

RESULT_VERSION = 1
MAX_BYTES = 64 * 1024 * 1024
TOP_KEYS = {"result_version", "operation", "direction", "decision", "exit_code", "findings", "witnesses",
            "input_hashes", "tool_version", "policy_version", "notices", "details"}
FINDING_KEYS = {"code", "severity", "path", "explanation", "rule", "input", "sample", "value", "witness_id"}
OPERATIONS = {"validate": {"valid", "invalid", "review_required", "error"},
              "check-samples": {"valid", "invalid", "review_required", "error"},
              "compatibility": {"compatible", "invalid", "incompatible", "review_required", "error"}}
EXIT_CODES = {"valid": 0, "compatible": 0, "invalid": 1, "incompatible": 1, "review_required": 2, "error": 3}
SEVERITIES = {"invalid", "incompatible", "review_required", "error", "info", "metadata"}
PASSING = {"valid", "compatible"}
BLOCKING = {"invalid", "incompatible", "review_required", "error"}
DIRECTION = "old-producer-to-new-consumer"
INPUT_ROLES = {"contract", "old", "new", "policy", "indicators"}
USAGE = "usage: gate RESULT.json [--exit-code N] [--operation NAME] [--input ROLE=FILE]..."


class Refused(Exception):
    """Why the gate fails: a fixed text, never a value from the file."""


def _pairs(pairs):
    keys = [key for key, _ in pairs]
    if len(keys) != len(set(keys)):
        raise Refused("malformed result: a key appears twice in one object")
    return dict(pairs)


def _constant(_name):
    raise Refused("malformed result: NaN and infinities are not JSON")


def read(path):
    try:
        with open(path, "rb") as handle:
            data = handle.read(MAX_BYTES + 1)
    except OSError:
        raise Refused("the result file cannot be read") from None
    if len(data) > MAX_BYTES:
        raise Refused("the result file is larger than the gate's limit")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise Refused("malformed result: not UTF-8") from None
    try:
        return json.loads(text, object_pairs_hook=_pairs, parse_constant=_constant, parse_float=str)
    except RecursionError:
        raise Refused("malformed result: nested too deeply") from None
    except ValueError:
        raise Refused("malformed result: not JSON (truncated or damaged)") from None


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def arguments(argv):
    """(result path, exit code or None, operation or None, {role: file}) from the command line."""
    if not argv:
        raise Refused(USAGE)
    path, rest = argv[0], argv[1:]
    exit_code, operation, inputs = None, None, {}
    while rest:
        if len(rest) < 2:
            raise Refused(USAGE)
        flag, given, rest = rest[0], rest[1], rest[2:]
        if flag == "--exit-code" and exit_code is None and given.isascii() and given.isdigit() and len(given) <= 3:
            exit_code = int(given)
        elif flag == "--operation" and operation is None and given in OPERATIONS:
            operation = given
        elif flag == "--input" and given.partition("=")[0] in INPUT_ROLES - set(inputs) and given.partition("=")[2]:
            role, _, file = given.partition("=")
            inputs[role] = file
        else:
            raise Refused(USAGE)
    return path, exit_code, operation, inputs


def file_hash(path):
    try:
        with open(path, "rb") as handle:
            data = handle.read(MAX_BYTES + 1)
    except OSError:
        raise Refused("an --input file cannot be read") from None
    if len(data) > MAX_BYTES:
        raise Refused("an --input file is larger than the gate's limit")
    return "sha256:" + hashlib.sha256(data).hexdigest()


def judge(value, exit_code=None, step_operation=None, inputs=None):
    """The decision when the result passes; raise Refused otherwise. inputs: {role: expected input hash}."""
    if not isinstance(value, dict):
        raise Refused("malformed result: not a JSON object")
    if "result_version" not in value:
        raise Refused("malformed result: no result_version")
    if not (_is_int(value["result_version"]) and value["result_version"] == RESULT_VERSION):
        raise Refused(f"unsupported result_version: this gate reads result_version {RESULT_VERSION} only")
    if set(value) != TOP_KEYS:
        raise Refused("malformed result: the top-level keys are not those of result_version 1")
    operation, decision = value["operation"], value["decision"]
    if not isinstance(operation, str) or operation not in OPERATIONS:
        raise Refused("malformed result: unknown operation")
    if not isinstance(decision, str) or decision not in OPERATIONS[operation]:
        raise Refused("malformed result: unknown decision for the operation")
    if value["direction"] != (DIRECTION if operation == "compatibility" else None):
        raise Refused("malformed result: wrong direction for the operation")
    if not (_is_int(value["exit_code"]) and value["exit_code"] == EXIT_CODES[decision]):
        raise Refused("malformed result: exit_code does not match the decision")
    findings = value["findings"]
    if not isinstance(findings, list):
        raise Refused("malformed result: findings is not a list")
    for item in findings:
        if not isinstance(item, dict) or set(item) != FINDING_KEYS:
            raise Refused("malformed result: a finding does not have the result_version 1 keys")
        if not isinstance(item["code"], str) or not isinstance(item["severity"], str) or (
                item["severity"] not in SEVERITIES):
            raise Refused("malformed result: a finding has no code or an unknown severity")
    for name in ("witnesses", "input_hashes", "details"):
        if not isinstance(value[name], dict):
            raise Refused(f"malformed result: {name} is not an object")
    if not isinstance(value["notices"], list) or not isinstance(value["tool_version"], str):
        raise Refused("malformed result: notices or tool_version has the wrong type")
    if exit_code is not None and exit_code != value["exit_code"]:
        raise Refused("the command's exit code does not match the result's exit_code")
    if step_operation is not None and step_operation != operation:
        raise Refused(f"the result is not of the operation {step_operation}")
    for role, expected in sorted((inputs or {}).items()):
        if value["input_hashes"].get(role) != expected:
            raise Refused(f"the result's input hash for {role} is not the hash of the given file")
    if decision not in PASSING:
        raise Refused(f"the decision is {decision}, not a pass")
    if any(item["severity"] in BLOCKING for item in findings):
        raise Refused("malformed result: a passing decision with a blocking finding")
    return decision


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    try:
        path, exit_code, operation, inputs = arguments(argv)
        expected = {role: file_hash(file) for role, file in inputs.items()}
        value = read(path)
        decision = judge(value, exit_code, operation, expected)
        print(f"gate: pass: {value['operation']} {decision}")
        return 0
    except Refused as refused:
        print(f"gate: fail: {refused}", file=sys.stderr)
        return 1
    except BaseException as exc:  # noqa: BLE001 - fail closed on anything, interrupts included
        try:
            print(f"gate: fail: the gate stopped ({type(exc).__name__})", file=sys.stderr)
        except BaseException:  # noqa: BLE001
            pass
        return 1


if __name__ == "__main__":
    sys.exit(main())
