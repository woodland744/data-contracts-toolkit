"""The differential oracle (KTD8): an independent check of the evaluator's decisions, with the standard
library and jsonschema only. It never imports the toolkit; it runs in the isolated `oracle` service.

Inputs: the hand-written matrix (matrix.json) and what the evaluator decided for each row
(evaluated.json, written by scripts/evaluate_matrix.py). For each row it generates payloads that the
old schema accepts, from a pool of values drawn from both schemas (enum members, values at and around
every bound and length, a few of each kind):
  - one-key variations: a valid base payload with one key set to each pool value, or left out;
  - random payloads, seeded (seeds 1-20 by default).
Then, with its own strict validator (enum and const never equate an int with a Decimal, as the
toolkit's payload validation does):
  - a row the evaluator called compatible must have no counterexample: no generated payload that the
    old schema accepts and the new one rejects;
  - a row the matrix calls compatible likewise (the hand-written expectation is checked too);
  - a row the matrix calls incompatible must have at least one counterexample in the oracle's own pool,
    unless the matrix declares witness_unavailable for it (the expectation is confirmed independently);
  - every witness the evaluator reported must be valid under old and invalid under new;
  - the codes the evaluator recorded must be of the class the matrix expects (review codes for a review
    row, a break for an incompatible one).
Each problem names the row and the key of the counterexample.
Usage: python -I differential.py [--matrix PATH] [--evaluated PATH] [--seeds 1-20]
Prints one JSON report; exits 0 only if no problem was found.
"""

import argparse
import json
import random
import sys
from decimal import Decimal

from jsonschema import Draft202012Validator, validators
from jsonschema.exceptions import ValidationError

MATRIX = "/oracle/matrix/matrix.json"
EVALUATED = "/oracle/matrix/evaluated.json"
RANDOM_PAYLOADS = 25
EXTRA_KEYS = ("note", "zz_extra")
# The evaluator's review codes, written out again here (tests/compatibility/test_matrix.py compares the two
# texts, so the oracle stays independent of the toolkit's code).
REVIEW_CODES = frozenset({"unsupported", "type_changed", "pattern_changed", "format_changed", "extension_changed",
                          "deprecated_changed", "pattern_undecidable", "contradictory_old"})
ERROR_CODES = frozenset({"witness_inconsistent", "internal_error"})
# The metadata codes that need review (policies.SEVERITY; compared the same way).
METADATA_REVIEW_CODES = frozenset({"semantics_changed", "name_changed"})
ORDER = ("compatible", "review_required", "incompatible", "error")


def same(a, b):
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(same(x, y) for x, y in zip(a, b))
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(same(a[k], b[k]) for k in a)
    return type(a) is type(b) and a == b


def _enum(validator, members, instance, schema):
    if not any(same(instance, m) for m in members):
        yield ValidationError("not an enum member")


def _const(validator, const, instance, schema):
    if not same(instance, const):
        yield ValidationError("not the const")


Strict = validators.extend(Draft202012Validator, {"enum": _enum, "const": _const})


def load(path):
    with open(path, "rb") as handle:
        return json.loads(handle.read(), parse_float=Decimal)


def subschemas(schema):
    """Every property-level schema: the declared properties, the $defs and the additionalProperties schema."""
    found = []
    for name in ("properties", "$defs"):
        found += [s for s in (schema.get(name) or {}).values() if isinstance(s, dict)]
    if isinstance(schema.get("additionalProperties"), dict):
        found.append(schema["additionalProperties"])
    return found


def pool(*schemas, samples=()):
    """Values to try: from every enum, const, bound and length in the schemas (strings of each bound length
    in ASCII and beyond, decimals between every two adjacent numeric points), plus a few of each kind."""
    values = [0, 1, -1, 2, Decimal("0.5"), Decimal("-0.5"), Decimal("1.0"), "", "a", "abc", "A", "0", " ",
              chr(0xE9), chr(0x1F600), True, False, None, {}, []]
    for schema in schemas:
        for sub in subschemas(schema):
            values += list(sub.get("enum") or [])
            if "const" in sub:
                values.append(sub["const"])
            for key in ("minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum"):
                if key in sub:
                    bound = sub[key]
                    values += [bound, bound + 1, bound - 1, Decimal(bound) + Decimal("0.5"),
                               Decimal(bound) - Decimal("0.5"), Decimal(bound) + Decimal("0.001"),
                               Decimal(bound) - Decimal("0.001"), Decimal(f"{int(bound)}.0")]
            for key in ("minLength", "maxLength"):
                if key in sub:
                    values += [char * max(0, sub[key] + delta) for delta in (-1, 0, 1) for char in ("a", chr(0x100))]
    for sample in samples:
        values += [v for v in sample.values()] if isinstance(sample, dict) else []
    numbers = sorted({Decimal(v) for v in values if isinstance(v, (int, Decimal)) and not isinstance(v, bool)})
    values += [(a + b) / 2 for a, b in zip(numbers, numbers[1:])]
    unique = []
    for value in values:
        if not any(same(value, seen) for seen in unique):
            unique.append(value)
    return unique


def keys_of(old, new):
    names = set()
    for schema in (old, new):
        names |= set(schema.get("properties") or {}) | set(schema.get("required") or [])
    return sorted(names) + [k for k in EXTRA_KEYS if k not in names]


def failing_key(validator, payload):
    """The payload key the new schema rejects first, as "/name" (or "" for the whole object)."""
    for error in sorted(validator.iter_errors(payload), key=lambda e: list(map(str, e.absolute_path))):
        if error.absolute_path:
            return "/" + str(error.absolute_path[0])
        if error.validator == "required":
            return "/" + next(n for n in error.validator_value if n not in payload)
        if error.validator == "additionalProperties":
            declared = error.schema.get("properties") or {}
            return "/" + next(k for k in payload if k not in declared)
        return ""
    return ""


_NONE = object()


def minimal_base(schema, values):
    """A payload with each required key set to the first pool value its own property schema accepts (with the
    root's $defs, so references resolve), or None when some key has no such value."""
    defs, props = schema.get("$defs") or {}, schema.get("properties") or {}
    base = {}
    for key in schema.get("required") or []:
        sub = props.get(key, schema.get("additionalProperties", True))
        validator = Strict(sub if isinstance(sub, bool) else dict(sub, **{"$defs": defs}))
        chosen = next((value for value in values if validator.is_valid(value)), _NONE)
        if chosen is _NONE:
            return None
        base[key] = chosen
    return base


def counterexamples(old, new, samples, seeds):
    """(number of old-valid payloads tried, [(key, payload)] the new schema rejects)."""
    old_v, new_v = Strict(old), Strict(new)
    values, keys = pool(old, new, samples=samples), keys_of(old, new)
    tried, found = 0, []
    bases = [s for s in samples if isinstance(s, dict) and old_v.is_valid(s)]
    built = minimal_base(old, values)
    if not bases and built is not None and old_v.is_valid(built):
        bases.append(built)

    def test(payload):
        nonlocal tried
        if old_v.is_valid(payload):
            tried += 1
            if not new_v.is_valid(payload):
                found.append((failing_key(new_v, payload), payload))

    for seed in seeds:
        rng = random.Random(seed)
        required = set(old.get("required") or [])
        for _ in range(RANDOM_PAYLOADS):
            payload = {k: rng.choice(values) for k in keys if k in required or rng.random() < 0.5}
            if old_v.is_valid(payload) and not bases:
                bases.append(payload)
            test(payload)
    for base in bases[:1]:  # one-key variations of a valid base: per key, every pool value and absence
        for key in keys:
            test({k: v for k, v in base.items() if k != key})
            for value in values:
                test(dict(base, **{key: value}))
    return tried, found


def check(matrix, evaluated, seeds):
    problems = []
    summary = {"rows": 0, "compatible_checked": 0, "incompatible_confirmed": 0, "review_classes_checked": 0,
               "witnesses_checked": 0, "skipped": 0, "payloads": 0}
    for row in matrix["rows"]:
        summary["rows"] += 1
        decided = evaluated["rows"].get(row["id"])
        if decided is None:
            problems.append(f"{row['id']}: no evaluated decision")
            continue
        envelope = row["level"] == "envelope"
        old, new = (row["old"]["schema"], row["new"]["schema"]) if envelope else (row["old"], row["new"])
        structural = decided["findings"]
        old_v, new_v = Strict(old), Strict(new)
        for path, _code, witness in structural:
            if witness is not None:
                summary["witnesses_checked"] += 1
                if not (old_v.is_valid(witness) and not new_v.is_valid(witness)):
                    problems.append(f"{row['id']}: witness_rejected at {path}")
        structural_decision = _structural_decision(structural)
        expected = row["expected"]["decision"]
        recorded = max([structural_decision] + [
            "review_required" for _, code in decided["metadata"] if code in METADATA_REVIEW_CODES], key=ORDER.index)
        if expected in ("review_required", "incompatible") and recorded != expected:
            problems.append(f"{row['id']}: recorded codes are of class {recorded}, the matrix expects {expected}")
        if expected == "review_required":
            summary["review_classes_checked"] += 1
        unavailable = any(code == "witness_unavailable" for _, code in row["expected"]["findings"])
        confirm = expected == "incompatible" and not unavailable
        if structural_decision != "compatible" and expected != "compatible" and not confirm:
            summary["skipped"] += 1
            continue
        tried, found = counterexamples(old, new, row.get("samples", []), seeds)
        summary["payloads"] += tried
        if tried == 0:
            problems.append(f"{row['id']}: no old-valid payload generated; the row is not checked (add samples)")
        if confirm:
            summary["incompatible_confirmed"] += bool(found)
            if tried and not found:
                problems.append(f"{row['id']}: no counterexample in the oracle's pool (the matrix says incompatible)")
            if structural_decision != "compatible":
                continue
        summary["compatible_checked"] += 1
        for key in sorted({key for key, _ in found}):
            who = "evaluator" if structural_decision == "compatible" else "matrix"
            problems.append(f"{row['id']}: counterexample at {key or '/'} ({who} said compatible)")
    return problems, summary


def _structural_decision(findings):
    codes = {code for _, code, _ in findings}
    if codes & ERROR_CODES:
        return "error"
    if codes - REVIEW_CODES - {"witness_unavailable"}:
        return "incompatible"
    return "review_required" if codes & REVIEW_CODES else "compatible"


def parse_seeds(text):
    low, _, high = text.partition("-")
    return list(range(int(low), int(high or low) + 1))


def main(argv=None):
    args = argparse.ArgumentParser()
    args.add_argument("--matrix", default=MATRIX)
    args.add_argument("--evaluated", default=EVALUATED)
    args.add_argument("--seeds", default="1-20", type=parse_seeds)
    options = args.parse_args(argv)
    problems, summary = check(load(options.matrix), load(options.evaluated), options.seeds)
    print(json.dumps({"differential": summary, "problems": problems, "seeds": [options.seeds[0], options.seeds[-1]],
                      "result": "passed" if not problems else "failed"}, indent=2))
    return 0 if not problems else 1


if __name__ == "__main__":
    sys.exit(main())
