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
          code), sample_not_json_or_yaml; and, for review, sample_validation_timeout (rule: the
          deadline in ms), sample_not_checked (rule: the total deadline in ms) and
          sample_validation_aborted (rule: what stopped the worker)
  value   the offending value, escaped and at most MAX_VALUE_CHARS characters, only in verbose
          mode (R6); None otherwise, and never part of str() unless set
A number written with a fraction or an exponent is a Decimal and never matches `type: integer`
(KTD30), as in the envelope checks (KTD28). enum and const are typed the same way (KTD34): a Decimal
never equals an int member, so `1.0` does not match `1`.

Validation is bounded (KTD33). One worker process, started with forkserver, receives the schema once
and validates each sample (reading and parsing it too) under an address-space limit; only the
sample ID and its outcome come back. The parent waits at most the policy's per-sample deadline, and
all samples share a total deadline counted from the first worker's start. A sample past its deadline
is sample_validation_timeout: the worker is killed and a fresh one takes the remaining samples (a
worker that dies or fails on a sample is replaced the same way, after sample_validation_aborted). Once
the total deadline is spent, every remaining sample is sample_not_checked; a replacement worker's
start-up counts against it. These outcomes depend on
the deadline and the host, so they are never valid: they make the decision review_required.

Decision: invalid (exit 1) if any sample is invalid, unreadable or not a sample; else review_required
(exit 2) if any was not fully validated; else valid (exit 0). A missing path, a file or symlink in its
place, an unlistable directory, an empty directory, more than MAX_SAMPLES files (2 x MAX_SAMPLES
entries, directories included), or a worker that cannot start is a ConfigError (exit 3).
"""

import functools
import hashlib
import itertools
import multiprocessing
import os
import re
import resource
import stat
import time
from dataclasses import dataclass, field
from decimal import Decimal

from jsonschema import Draft202012Validator, validators
from jsonschema.exceptions import ValidationError

from . import parser, subset
from .envelope import DEFAULT_POLICY, FINDING_EXIT_CODE, REVIEW_EXIT_CODE, ConfigError, subschemas
from .parser import pointer, with_ordinals

WORKER_START_SECONDS = 60  # a worker that is not ready by then cannot start: a configuration error

MAX_SAMPLES = 10_000
MAX_VALUE_CHARS = 120
MAX_RENDERED_ITEMS = 20

SAMPLE_RULES = {
    "sample_invalid": "the sample does not satisfy the schema at this path; the rule is the failing keyword",
    "sample_unreadable": "the sample cannot be read or parsed; the rule is the parser's code",
    "sample_not_json_or_yaml": "a file in the samples directory does not end in .json, .yaml or .yml",
    "sample_validation_timeout": "validation did not finish within the per-sample deadline (the rule, in ms); "
                                 "the worker was replaced",
    "sample_not_checked": "the total deadline (the rule, in ms) ran out before this sample was validated",
    "sample_validation_aborted": "the validation worker stopped on this sample (the rule names why)",
}
INVALID_CODES = ("sample_invalid", "sample_unreadable", "sample_not_json_or_yaml")
TIMING_NOTICE = ("Sample validation is bounded by the recorded deadlines. Whether a sample times out depends on "
                 "the deadline and the host, so such a sample is reported for review, never as valid.")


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
    sample_deadline_ms: int = DEFAULT_POLICY.validation.sample_deadline_ms
    total_deadline_ms: int = DEFAULT_POLICY.validation.total_deadline_ms
    notice: str = TIMING_NOTICE
    digests: tuple = ()  # (sample ID, SHA-256 hex of the bytes the worker read, or None when it read none)

    @property
    def decision(self):
        codes = {f.code for f in self.findings}
        if codes & set(INVALID_CODES):
            return "invalid"
        return "review_required" if codes else "valid"

    @property
    def exit_code(self):
        return {"invalid": FINDING_EXIT_CODE, "review_required": REVIEW_EXIT_CODE, "valid": 0}[self.decision]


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

def same_value(a, b):
    """JSON equality by written type (KTD34): an int and a Decimal are never equal, nor a bool and a
    number; containers compare member by member."""
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(same_value(x, y) for x, y in zip(a, b))
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(same_value(a[key], b[key]) for key in a)
    return type(a) is type(b) and a == b


_SCALARS = (str, int, Decimal, bool, type(None))
_ENUM_INDEX = {}  # id(member list) -> (the list, kept alive so its id is not reused; scalar index; containers)


def _enum_index(members):
    """(type, value) pairs of the scalar members, which hash and compare exactly as same_value does
    (Decimal("1.0") and Decimal("1.00") are one entry; 1, True and Decimal("1") are three), and the
    container members, compared one by one."""
    entry = _ENUM_INDEX.get(id(members))
    if entry is None or entry[0] is not members:
        scalars = {(type(m), m) for m in members if isinstance(m, _SCALARS)}
        entry = _ENUM_INDEX[id(members)] = (members, scalars, [m for m in members if not isinstance(m, _SCALARS)])
    return entry[1], entry[2]


def _strict_enum(validator, members, instance, schema):
    scalars, containers = _enum_index(members)
    if isinstance(instance, _SCALARS):
        found = (type(instance), instance) in scalars
    else:
        found = any(same_value(instance, member) for member in containers)
    if not found:
        yield ValidationError("the value is not one of the enum members")


def _strict_const(validator, const, instance, schema):
    if not same_value(instance, const):
        yield ValidationError("the value is not the const")


# Draft 2020-12 with enum and const typed by their written form (KTD34); no format checker, so
# `format` is not asserted.
StrictValidator = validators.extend(Draft202012Validator, {"enum": _strict_enum, "const": _strict_const})


def validator_for(schema):
    return StrictValidator(schema)


def check_samples(schema, directory, policy=DEFAULT_POLICY, verbose=False):
    files = sample_files(directory)
    bounds = policy.validation
    sample_s, total_s = bounds.sample_deadline_ms / 1000, bounds.total_deadline_ms / 1000
    findings, samples, digests = [], [], []
    worker = _Worker(schema, policy, verbose)
    started = time.monotonic()  # the total deadline counts from the first worker being ready
    try:
        for sample, path, regular in files:  # sorted by ID, so findings stay sorted
            samples.append(sample)
            digest = None
            not_checked = SampleFinding(sample, "", "sample_not_checked", str(bounds.total_deadline_ms))
            if total_s - (time.monotonic() - started) <= 0:
                findings.append(not_checked)
                digests.append((sample, digest))
                continue
            if worker is None:  # a replacement's start-up counts against the total deadline
                worker = _Worker(schema, policy, verbose)
            wait = min(sample_s, total_s - (time.monotonic() - started))
            outcome = worker.check(sample, path, regular, wait) if wait > 0 else None
            if outcome is None:  # no answer in time: kill, and start a fresh worker for the next sample
                worker.kill()
                worker = None
                findings.append(not_checked if wait < sample_s else SampleFinding(
                    sample, "", "sample_validation_timeout", str(bounds.sample_deadline_ms)))
                digests.append((sample, digest))
                continue
            digest, rows = outcome
            digests.append((sample, digest))
            findings += [SampleFinding(sample, *row) for row in rows]
            if worker.dead:  # it stopped on this sample: a fresh one takes the rest
                worker.kill()
                worker = None
    finally:
        if worker is not None:
            worker.close()
    return SamplesResult(tuple(findings), tuple(samples), compatibility_gaps(schema), verbose,
                         bounds.sample_deadline_ms, bounds.total_deadline_ms, digests=tuple(digests))


# --- the validation worker (KTD33) ---

_CONTEXT = multiprocessing.get_context("forkserver")
_CONTEXT.set_forkserver_preload(["data_contracts.payloads"])


class _Worker:
    """One validation process. check() returns (digest, finding rows) for the sample (the digest is the SHA-256
    of the bytes read, or None), or None when it did not answer within the wait (the caller then kills it).
    A worker that dies answers sample_validation_aborted."""

    def __init__(self, schema, policy, verbose):
        self.dead = False
        self.conn, child = _CONTEXT.Pipe()
        self.process = _CONTEXT.Process(target=_serve, args=(child, schema, policy.limits, verbose,
                                                             policy.validation.worker_memory_mib), daemon=True)
        self.process.start()
        child.close()
        try:
            ready = self.conn.poll(WORKER_START_SECONDS) and self.conn.recv() == "ready"
        except (EOFError, OSError):
            ready = False
        if not ready:
            self.kill()
            raise ConfigError("validation_worker_failed")

    def check(self, sample, path, regular, wait):
        try:
            self.conn.send((sample, path, regular))
            if not self.conn.poll(wait):
                return None
            answer = self.conn.recv()
        except (EOFError, OSError):
            self.dead = True
            return None, [("", "sample_validation_aborted", "worker_exit", None)]
        if not (isinstance(answer, tuple) and len(answer) == 3 and answer[0] == sample):
            self.dead = True
            return None, [("", "sample_validation_aborted", "protocol", None)]
        return answer[1], answer[2]

    def kill(self):
        self.process.kill()
        self.process.join(5)
        self.conn.close()

    def close(self):
        try:
            self.conn.send(None)
        except (EOFError, OSError):
            pass
        self.process.join(5)
        if self.process.is_alive():
            self.process.kill()
            self.process.join(5)
        self.conn.close()


def _serve(conn, schema, limits, verbose, memory_mib):
    """The worker: cap the address space, build the validator once, then answer one sample at a time with
    (sample ID, SHA-256 of the bytes read or None, [(path, code, rule, value)]). Nothing else crosses back."""
    cap = memory_mib * 1024 * 1024
    resource.setrlimit(resource.RLIMIT_AS, (cap, cap))
    validator = validator_for(schema)
    conn.send("ready")
    while (request := conn.recv()) is not None:
        sample, path, regular = request
        digest = None
        try:
            digest, found = _check_file(validator, sample, path, regular, limits, verbose)
            rows = [(f.path, f.code, f.rule, f.value) for f in found]
        except Exception as exc:  # noqa: BLE001 - any failure is this sample's outcome; its message never crosses
            rows = [("", "sample_validation_aborted", type(exc).__name__, None)]
        conn.send((sample, digest, rows))


def _check_file(validator, sample, path, regular, limits, verbose):
    """(SHA-256 hex of the bytes read or None, findings) of one sample file."""
    try:
        if not regular:
            parser.read_file(path, limits)  # refuses a symlink, FIFO or device with its own code
        kind = parser.kind_of(path)
        data = parser.read_file(path, limits)
    except parser.InputError as exc:
        if exc.code == "unsupported_extension":
            return None, [SampleFinding(sample, "", "sample_not_json_or_yaml", "")]
        return None, [SampleFinding(sample, "", "sample_unreadable", exc.code)]
    digest = hashlib.sha256(data).hexdigest()
    try:
        payload = parser.parse(data, kind, limits)
    except parser.InputError as exc:
        return digest, [SampleFinding(sample, exc.pointer or "", "sample_unreadable", exc.code)]
    return digest, check_payload(validator, payload, sample, verbose)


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
