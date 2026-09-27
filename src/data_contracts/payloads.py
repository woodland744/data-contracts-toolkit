"""Sample payload validation (R5, R6, R7; docs/format.md, "Checking samples").

check_samples(schema, directory) reads every file below the directory with the M2 parser and
validates it with the pinned 2020-12 validator, `format` not asserted. The schema must already have
passed the envelope checks (data_contracts.envelope), which the CLI runs first.

Each finding is (sample, path, code, rule), sorted in that order:
  sample  the file's path relative to the directory, "/"-separated, every character outside
          printable ASCII escaped (\\uXXXX), so a file name can never inject control characters
  path    the JSON Pointer in the payload. A `required` finding names the missing field and an
          `additionalProperties` finding the unexpected one, not their parent object.
  code    sample_invalid (rule: the validator keyword), sample_unreadable (rule: the parser's
          code), sample_not_json_or_yaml
  value   the offending value, escaped and at most MAX_VALUE_CHARS characters, only in verbose
          mode (R6); None otherwise, and never part of str() unless set
A number written with a fraction or an exponent is a Decimal and never matches `type: integer`
(KTD30), as in the envelope checks (KTD28).

A missing path, a file or symlink in its place, an empty directory or more than MAX_SAMPLES files is
a ConfigError (exit 3). Findings exit 1.
"""

import os
import re
import stat
from dataclasses import dataclass
from decimal import Decimal

from jsonschema import Draft202012Validator

from . import parser, subset
from .envelope import ConfigError, subschemas
from .parser import pointer, with_ordinals

FINDING_EXIT_CODE = 1
MAX_SAMPLES = 10_000
MAX_VALUE_CHARS = 120
SAMPLE_EXTENSIONS = tuple(parser.EXTENSIONS)

SAMPLE_RULES = {
    "sample_invalid": "the sample does not satisfy the schema at this path; the rule is the failing keyword",
    "sample_unreadable": "the sample cannot be read or parsed; the rule is the parser's code",
    "sample_not_json_or_yaml": "a file in the samples directory does not end in .json, .yaml or .yml",
}


@dataclass(frozen=True, order=True)
class SampleFinding:
    sample: str
    path: str
    code: str
    rule: str
    value: str = None

    def __str__(self):
        rule = f" ({self.rule})" if self.rule else ""
        shown = f"; value {self.value}" if self.value is not None else ""
        return f"{self.sample}: {self.code} at {self.path or '/'}{rule}: {SAMPLE_RULES[self.code]}{shown}"


@dataclass(frozen=True)
class SamplesResult:
    findings: tuple
    samples: tuple
    unsupported: tuple  # schema pointers payload validation checks but compatibility does not (R7)
    verbose: bool = False

    @property
    def decision(self):
        return "invalid" if self.findings else "valid"

    @property
    def exit_code(self):
        return FINDING_EXIT_CODE if self.findings else 0


# --- text that reaches the output ---

def escape(text):
    """Printable ASCII stays (backslash and quote escaped); anything else becomes \\uXXXX or \\UXXXXXXXX."""
    out = []
    for char in text:
        code = ord(char)
        if char in '\\"':
            out.append("\\" + char)
        elif 0x20 <= code <= 0x7E:
            out.append(char)
        else:
            out.append(f"\\u{code:04x}" if code <= 0xFFFF else f"\\U{code:08x}")
    return "".join(out)


def render_value(value):
    """A JSON-like rendering of a payload value, escaped, at most MAX_VALUE_CHARS characters."""
    text = _render(value)
    return text if len(text) <= MAX_VALUE_CHARS else text[:MAX_VALUE_CHARS - 3] + "..."


def _render(value):
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, Decimal)):
        return str(value)
    if isinstance(value, str):
        return '"' + escape(value) + '"'
    if isinstance(value, list):
        return "[" + ", ".join(_render(item) for item in value[:20]) + (", ..." if len(value) > 20 else "") + "]"
    items = list(value.items())
    return "{" + ", ".join(f'"{escape(key)}": {_render(item)}' for key, item in items[:20]) + (
        ", ..." if len(items) > 20 else "") + "}"


# --- the samples directory ---

def sample_files(directory):
    """[(sample ID, path)] for every non-directory entry below directory, sorted by ID. Symlinks are
    not followed (the parser then refuses them as samples)."""
    try:
        info = os.lstat(directory)
    except OSError:
        raise ConfigError("samples_not_a_directory") from None
    if not stat.S_ISDIR(info.st_mode):
        raise ConfigError("samples_not_a_directory")
    found, stack = [], [(os.fspath(directory), [])]
    while stack:
        here, parts = stack.pop()
        try:
            entries = list(os.scandir(here))
        except OSError:
            raise ConfigError("samples_unreadable") from None
        for entry in entries:
            if entry.is_dir(follow_symlinks=False):
                stack.append((entry.path, parts + [entry.name]))
            else:
                found.append(("/".join(escape(part) for part in parts + [entry.name]), entry.path))
                if len(found) > MAX_SAMPLES:
                    raise ConfigError("too_many_samples")
    if not found:
        raise ConfigError("no_samples")
    return sorted(found)


# --- validation ---

def validator_for(schema):
    return Draft202012Validator(schema)  # no format checker: `format` is not asserted


def check_samples(schema, directory, limits=parser.DEFAULT_LIMITS, verbose=False):
    validator = validator_for(schema)
    findings, samples = [], []
    for sample, path in sample_files(directory):
        samples.append(sample)
        if not path.lower().endswith(SAMPLE_EXTENSIONS):
            findings.append(SampleFinding(sample, "", "sample_not_json_or_yaml", ""))
            continue
        try:
            payload, _ = parser.load(path, limits)
        except parser.InputError as exc:
            findings.append(SampleFinding(sample, exc.pointer or "", "sample_unreadable", exc.code))
            continue
        findings += check_payload(validator, payload, sample, verbose)
    return SamplesResult(tuple(sorted(findings)), tuple(samples), compatibility_gaps(schema), verbose)


def check_payload(validator, payload, sample, verbose=False):
    """Sorted findings of one payload: one per (path, rule)."""
    found = set()
    for error in validator.iter_errors(payload):
        base = with_ordinals(payload, error.absolute_path)
        for parts, value, present in _field_level(error, base):
            shown = render_value(value) if verbose and present else None
            found.add(SampleFinding(sample, pointer(parts), "sample_invalid", error.validator, shown))
    return sorted(found)


def _field_level(error, base):
    """(path parts, value, whether there is a value) for each finding an error stands for: the missing
    fields of `required`, the unexpected ones of `additionalProperties: false`, else the error's own place."""
    instance = error.instance
    if error.validator == "required" and isinstance(instance, dict):
        return [(base + [name], None, False) for name in error.validator_value
                if isinstance(name, str) and name not in instance]
    if error.validator == "additionalProperties" and isinstance(instance, dict):
        declared = error.schema.get("properties") or {}
        patterns = list((error.schema.get("patternProperties") or {}))
        return [(base + [(key, ordinal)], value, True) for ordinal, (key, value) in enumerate(instance.items(), 1)
                if key not in declared and not any(re.search(p, key) for p in patterns)]
    return [(base, instance, True)]


# --- R7 ---

def compatibility_gaps(schema):
    """Schema pointers of the constructs payload validation checks but the compatibility subset does not:
    unsupported keywords, keywords outside the places their rule allows, and non-scalar property types.
    Only the outermost one is listed: nothing below a property schema is walked."""
    gaps = []
    for path, location, node in subschemas(schema, []):
        if location == subset.NESTED:
            continue
        for keyword in node:
            rule = subset.rule_for(keyword)
            if rule is None or rule.category == subset.REJECTED:
                continue  # an envelope error, reported by the envelope checks
            if rule.category == subset.UNSUPPORTED or location not in rule.where:
                gaps.append(pointer(path + [keyword]))
        if location == subset.PROPERTY and "type" in node and not subset.effective_types(node) <= set(
                subset.PROPERTY_TYPES):
            gaps.append(pointer(path + ["type"]))
    return tuple(sorted(set(gaps)))
