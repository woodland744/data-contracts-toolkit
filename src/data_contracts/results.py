"""The result format, version 1 (R13-R15; KTD9, KTD39): one JSON object per run, checked against the
packaged schema (schemas/result.v1.json) before it is written, and the human rendering of the same object.

Every field is deterministic: findings are sorted by (path, code, sample, input, rule), witnesses are numbered
in that order, input hashes are keyed by role (never by file path), and nothing holds a time. Untrusted text
(sample IDs, field names in paths, verbose values) is already escaped where it is made (payloads.escape,
parser.pointer); the human output passes every such string through _printable as a second layer.
"""

import hashlib
import os
import tempfile
from importlib import resources

from jsonschema import Draft202012Validator

from . import __version__, compatibility, envelope, jsonout, parser, payloads, policies

RESULT_VERSION = 1
DIRECTION = "old-producer-to-new-consumer"
OPERATIONS = ("validate", "check-samples", "compatibility")
EXIT_CODES = {"valid": 0, "compatible": 0, "invalid": envelope.FINDING_EXIT_CODE,
              "incompatible": envelope.FINDING_EXIT_CODE, "review_required": envelope.REVIEW_EXIT_CODE,
              "error": parser.EXIT_CODE}
RUN_RULES = {
    "usage_error": "the command line is not valid (see --help)",
    "output_unwritable": "the result could not be written to the --output path; no partial file was left",
}
WITNESS_REDACTED = ("Witnesses built while samples were given may hold sample values: they are redacted (null) "
                    "unless --verbose is given (R6).")
ENVELOPE_INVALID = "An input contract is not a valid envelope, so nothing else was checked."


def finding(code, severity, explanation, path="", rule=None, input_name=None, sample=None, value=None,
            witness_id=None):
    return {"code": code, "severity": severity, "path": path or "", "explanation": explanation,
            "rule": rule or None, "input": input_name, "sample": sample, "value": value, "witness_id": witness_id}


def digest(data):
    return "sha256:" + hashlib.sha256(data).hexdigest()


class Result:
    """A result being built: the CLI adds hashes, findings and witnesses, then calls `finish`."""

    def __init__(self, operation, direction=None):
        self.operation, self.direction = operation, direction
        self.findings, self.witnesses, self.notices = [], [], []
        self.input_hashes, self.details = {}, {}
        self.decision, self.policy_version = None, None
        self.current_input = None  # the role of the input being read, for an input or configuration error

    def error(self, code, explanation, path="", input_name=None, rule=None):
        self.findings.append(finding(code, "error", explanation, path, rule, input_name))
        self.decision = "error"

    def envelope_findings(self, found, input_name):
        self.findings += [finding(f.code, "invalid", envelope.FINDING_RULES[f.code], f.path, input_name=input_name)
                          for f in found]

    def sample_findings(self, found):
        for f in found:
            severity = "invalid" if f.code in payloads.INVALID_CODES else "review_required"
            self.findings.append(finding(f.code, severity, payloads.SAMPLE_RULES[f.code], f.path, f.rule,
                                         "samples", f.sample, f.value))

    def compatibility_findings(self, comparison, redact):
        for f in comparison.structural.findings:
            item = finding(f.code, compatibility.SEVERITY[f.code], compatibility.COMPAT_RULES[f.code], f.path,
                           f.rule)
            if f.witness is not None:
                item["_witness"] = (f.witness, redact)  # numbered in finish(), after sorting
            self.findings.append(item)
        self.findings += [finding(f.code, policies.SEVERITY[f.code], policies.POLICY_RULES[f.code], f.path)
                          for f in comparison.metadata]

    def finish(self):
        """The result object, validated against result.v1.json."""
        order = sorted(self.findings, key=lambda f: (f["path"], f["code"], f["sample"] or "", f["input"] or "",
                                                     f["rule"] or ""))
        witnesses = {}
        for item in order:
            if "_witness" in item:
                payload, redact = item.pop("_witness")
                item["witness_id"] = f"w{len(witnesses) + 1}"
                witnesses[item["witness_id"]] = None if redact else payload
        value = {
            "result_version": RESULT_VERSION,
            "operation": self.operation,
            "direction": self.direction,
            "decision": self.decision,
            "exit_code": EXIT_CODES[self.decision],
            "findings": order,
            "witnesses": witnesses,
            "input_hashes": self.input_hashes,
            "tool_version": __version__,
            "policy_version": self.policy_version,
            "notices": self.notices,
            "details": self.details,
        }
        check(value)
        return value


def result_schema():
    return parser.parse(resources.files("data_contracts").joinpath("schemas", "result.v1.json").read_bytes(),
                        "json")


_VALIDATOR = None


def check(value):
    """Raise ValueError (no value in the message) unless the result matches result.v1.json."""
    global _VALIDATOR
    if _VALIDATOR is None:
        _VALIDATOR = Draft202012Validator(result_schema())
    if not _VALIDATOR.is_valid(value):
        raise ValueError("the result does not match result.v1.json")


# --- output ---

def to_json(value):
    return jsonout.dumps(value, indent=2) + "\n"


def to_human(value):
    """The same result as lines of text: the decision, each finding with its code, then witnesses and notices.
    Every string that came from an input goes through _printable."""
    title = value["operation"] + (f" ({value['direction']})" if value["direction"] else "")
    lines = [f"data-contract {title}", f"decision: {value['decision']} (exit {value['exit_code']})"]
    for item in value["findings"]:
        where = " ".join(part for part in (
            f"[{item['input']}]" if item["input"] else "",
            f"sample {_printable(item['sample'])}" if item["sample"] is not None else "") if part)
        rule = f" ({_printable(item['rule'])})" if item["rule"] else ""
        text = (f"finding: {item['severity']} {item['code']}{' ' + where if where else ''} at "
                f"{_printable(item['path']) or '/'}{rule}: {item['explanation']}")
        if item["value"] is not None:
            text += f"; value {_printable(item['value'])}"
        if item["witness_id"]:
            text += f"; witness {item['witness_id']}"
        lines.append(text)
    for name, payload in value["witnesses"].items():
        lines.append(f"witness {name}: " + ("redacted" if payload is None else jsonout.dumps(payload)))
    lines += [f"notice: {notice}" for notice in value["notices"]]
    lines.append(f"tool_version {value['tool_version']}, policy_version {value['policy_version']}, "
                 f"result_version {value['result_version']}")
    return "\n".join(lines) + "\n"


def _printable(text):
    """Text with every character outside printable ASCII as \\uXXXX (a second layer: these strings were escaped
    where they were made, so their backslashes are kept as they are)."""
    return "".join(char if 0x20 <= ord(char) <= 0x7E else
                   f"\\u{ord(char):04x}" if ord(char) <= 0xFFFF else f"\\U{ord(char):08x}" for char in text)


def write_atomically(path, text):
    """Write text to path through a new file in the same directory, fsynced and renamed into place. On any
    failure the temporary file (ours: created by mkstemp) is removed and the old file is untouched."""
    directory = os.path.dirname(os.path.abspath(path))
    handle, temporary = tempfile.mkstemp(prefix=".data-contract-", suffix=".tmp", dir=directory)
    try:
        with os.fdopen(handle, "wb") as out:
            out.write(text.encode("ascii"))
            out.flush()
            os.fsync(out.fileno())
        os.replace(temporary, path)
    except BaseException:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass
        raise
    try:
        fd = os.open(directory, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)
