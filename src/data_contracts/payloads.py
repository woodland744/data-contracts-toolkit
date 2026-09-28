"""Sample payload validation (R5, R6, R7; docs/format.md, "Checking samples").

check_samples(schema, directory) reads every file below the directory with the M2 parser and
validates it with the pinned 2020-12 validator, `format` not asserted. The schema must already have
passed the envelope checks (data_contracts.envelope), which the CLI runs first.

Each finding is (sample, path, code, rule), sorted in that order:
  sample  the file's path relative to the directory, "/"-separated, every character outside
          printable ASCII escaped (\\uXXXX), so a file name can never inject control characters
  path    the JSON Pointer in the payload. A `required` finding names each missing field and an
          `additionalProperties` finding each unexpected one, not their parent object. Field names
          are part of the path; a name that does not look like one is shown as <?N> (N its position
          in the payload object, or in `required` for a missing field).
  code    sample_invalid (rule: the validator keyword), sample_unreadable (rule: the parser's
          code), sample_not_json_or_yaml
  value   the offending value, escaped and at most MAX_VALUE_CHARS characters, only in verbose
          mode (R6); None otherwise, and never part of str() unless set
A number written with a fraction or an exponent is a Decimal and never matches `type: integer`
(KTD30), as in the envelope checks (KTD28); enum and const still compare it by value.

A missing path, a file or symlink in its place, an unlistable directory, an empty directory, or more
than MAX_SAMPLES files (2 x MAX_SAMPLES entries, directories included) is a ConfigError (exit 3).
Findings exit 1.
"""

import functools
import itertools
import os
import re
import stat
from dataclasses import dataclass, field
from decimal import Decimal

from jsonschema import Draft202012Validator

from . import parser, subset
from .envelope import FINDING_EXIT_CODE, ConfigError, subschemas
from .parser import pointer, with_ordinals

MAX_SAMPLES = 10_000
MAX_VALUE_CHARS = 120
MAX_RENDERED_ITEMS = 20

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
    value: str | None = field(default=None, compare=False)  # verbose only; one finding per (path, rule)

    def __str__(self):
        rule = f" ({self.rule})" if self.rule else ""
        shown = f"; value {self.value}" if self.value is not None else ""
        return f"{self.sample}: {self.code} at {self.path or '/'}{rule}: {SAMPLE_RULES[self.code]}{shown}"


@dataclass(frozen=True)
class SamplesResult:
    findings: tuple
    samples: tuple
    unsupported: tuple  # schema pointers payload validation checks but compatibility does not (R7)
    verbose: bool = False  # whether values were kept; the result format (M5) reports it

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


class _Full(Exception):
    """The rendering has passed MAX_VALUE_CHARS: the rest would be cut anyway."""


def render_value(value):
    """A JSON-like rendering of a payload value, escaped, at most MAX_VALUE_CHARS characters. Rendering
    stops once past the limit, so a huge value costs O(MAX_VALUE_CHARS); the result equals rendering
    everything and then cutting (the rendering is built left to right)."""
    parts, size = [], [0]

    def emit(text):
        parts.append(text)
        size[0] += len(text)
        if size[0] > MAX_VALUE_CHARS:
            raise _Full

    try:
        _render(value, emit)
    except _Full:
        pass
    text = "".join(parts)
    return text if len(text) <= MAX_VALUE_CHARS else text[:MAX_VALUE_CHARS - 3] + "..."


def _render(value, emit):
    if value is None:
        emit("null")
    elif isinstance(value, bool):
        emit("true" if value else "false")
    elif isinstance(value, (int, Decimal)):
        emit(str(value))
    elif isinstance(value, str):
        emit('"' + escape(value[:MAX_VALUE_CHARS + 1]))  # each character renders to at least one
        emit('"')
    elif isinstance(value, list):
        _render_items([(None, item) for item in value[:MAX_RENDERED_ITEMS]], len(value), "[]", emit)
    else:
        _render_items(list(itertools.islice(value.items(), MAX_RENDERED_ITEMS)), len(value), "{}", emit)


def _render_items(items, count, brackets, emit):
    emit(brackets[0])
    for index, (key, item) in enumerate(items[:MAX_RENDERED_ITEMS]):
        if index:
            emit(", ")
        if key is not None:
            _render(key, emit)
            emit(": ")
        _render(item, emit)
    emit((", ..." if count > MAX_RENDERED_ITEMS else "") + brackets[1])


# --- the samples directory ---

def sample_files(directory):
    """[(sample ID, path, is a regular file)] for every non-directory entry below directory, sorted by
    ID. Symlinks are not followed; non-regular entries are reported by the parser's rules."""
    try:
        info = os.lstat(directory)
    except OSError:
        raise ConfigError("samples_not_a_directory") from None
    if not stat.S_ISDIR(info.st_mode):
        raise ConfigError("samples_not_a_directory")
    found, entries, stack = [], 0, [(os.fspath(directory), "")]
    while stack:
        here, prefix = stack.pop()
        try:
            with os.scandir(here) as listing:
                for entry in listing:
                    entries += 1
                    if entries > 2 * MAX_SAMPLES:
                        raise ConfigError("too_many_samples")
                    sample = prefix + escape(entry.name)
                    if entry.is_dir(follow_symlinks=False):
                        stack.append((entry.path, sample + "/"))
                        continue
                    found.append((sample, entry.path, entry.is_file(follow_symlinks=False)))
                    if len(found) > MAX_SAMPLES:
                        raise ConfigError("too_many_samples")
        except OSError:
            raise ConfigError("samples_unreadable") from None
    if not found:
        raise ConfigError("no_samples")
    return sorted(found)


# --- validation ---

def validator_for(schema):
    return Draft202012Validator(schema)  # no format checker: `format` is not asserted


def check_samples(schema, directory, limits=parser.DEFAULT_LIMITS, verbose=False):
    validator = validator_for(schema)
    findings, samples = [], []
    for sample, path, regular in sample_files(directory):  # sorted by ID, so findings stay sorted
        samples.append(sample)
        findings += _check_file(validator, sample, path, regular, limits, verbose)
    return SamplesResult(tuple(findings), tuple(samples), compatibility_gaps(schema), verbose)


def _check_file(validator, sample, path, regular, limits, verbose):
    try:
        if not regular:
            parser.read_file(path, limits)  # refuses a symlink, FIFO or device with its own code
        parser.kind_of(path)
    except parser.InputError as exc:
        if exc.code == "unsupported_extension":
            return [SampleFinding(sample, "", "sample_not_json_or_yaml", "")]
        return [SampleFinding(sample, "", "sample_unreadable", exc.code)]
    try:
        payload, _ = parser.load(path, limits)
    except parser.InputError as exc:
        return [SampleFinding(sample, exc.pointer or "", "sample_unreadable", exc.code)]
    return check_payload(validator, payload, sample, verbose)


def check_payload(validator, payload, sample, verbose=False):
    """Sorted findings of one payload: one per (path, rule)."""
    found, expanded, ordinals = {}, set(), {}
    for error in validator.iter_errors(payload):
        if error.validator in ("required", "additionalProperties"):
            # every error of one keyword application expands to the same fields: expand it once
            application = (error.validator, tuple(error.absolute_schema_path), tuple(error.absolute_path))
            if application in expanded:
                continue
            expanded.add(application)
        base = with_ordinals(payload, error.absolute_path, ordinals)
        for parts, value, present in _field_level(error, base):
            place = (pointer(parts), error.validator)
            if place not in found:
                shown = render_value(value) if verbose and present else None
                found[place] = SampleFinding(sample, place[0], "sample_invalid", error.validator, shown)
    return sorted(found.values())


@functools.lru_cache(maxsize=4096)
def _compiled(pattern):
    return re.compile(pattern)


def _field_level(error, base):
    """(path parts, value, whether there is a value) for each finding an error stands for: the missing
    fields of `required`, the unexpected ones of `additionalProperties: false`, else the error's own place."""
    instance = error.instance
    if error.validator == "required" and isinstance(instance, dict):
        return [(base + [(name, position)], None, False)
                for position, name in enumerate(error.validator_value, 1)
                if isinstance(name, str) and name not in instance]
    if error.validator == "additionalProperties" and isinstance(instance, dict):
        declared = error.schema.get("properties") or {}
        patterns = [_compiled(p) for p in (error.schema.get("patternProperties") or {})]
        return [(base + [(key, ordinal)], value, True) for ordinal, (key, value) in enumerate(instance.items(), 1)
                if key not in declared and not any(p.search(key) for p in patterns)]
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
