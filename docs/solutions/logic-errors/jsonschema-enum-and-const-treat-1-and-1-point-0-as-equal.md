---
title: jsonschema's enum and const treat 1 and 1.0 as equal, which contradicts a contract that types numbers by written form
date: 2026-10-18
category: logic-errors
module: src/data_contracts/payloads.py (StrictValidator), compatibility typing
problem_type: logic_error
component: data_model
severity: medium
symptoms:
  - "A payload value 1.0 matched `const: 1` although the same value fails `type: integer` in this toolkit"
  - "A membership index built as a Python set collapses 1, True and Decimal('1') into one member"
  - The compatibility evaluator and payload validation could disagree on whether a value is in an enum
root_cause: wrong_api
resolution_type: code_fix
tags: [jsonschema, enum, const, decimal, integer, type-equality, strict-validator]
---

# jsonschema's enum and const treat 1 and 1.0 as equal, which contradicts a contract that types numbers by written form

## Problem

The toolkit reads every number exactly: an integer literal becomes `int`, a literal with a fraction
or exponent becomes `Decimal`, never `float` (KTD24, KTD30). It then refuses `1.0` for `type: integer`,
matching streaming, which refuses non-integer forms at parse time. JSON Schema's own `enum` and `const`
compare by mathematical value, and Python's `==` makes `1 == Decimal("1.0") == True`. So the stock
validator accepted `1.0` for `const: 1` while rejecting it for `type: integer`, and the compatibility
evaluator, which types values by Python type, could not agree with payload validation on enum
membership (team lead P3 in the M3 review; KTD34).

## Symptoms

- `{"const": 1}` accepted `1.0`; `{"type": "integer"}` rejected it.
- A Python `set` or `in` test over enum members collapses `1`, `True` and `Decimal("1")`, because they
  hash and compare equal.

## What Didn't Work

- Relying on `type` next to `enum`: an untyped enum (common in contracts) has no `type` to fall back on.
- A membership index built from a plain `set(members)`: it inherits the same collapse.

## Solution

Payload validation uses `StrictValidator`, `jsonschema`'s `Draft202012Validator` extended with its own
`enum` and `const` (`src/data_contracts/payloads.py`), built on:

```python
def same_value(a, b):
    """JSON equality by written type (KTD34): an int and a Decimal are never equal, nor a bool and a
    number; containers compare member by member."""
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(same_value(x, y) for x, y in zip(a, b))
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(same_value(a[key], b[key]) for key in a)
    return type(a) is type(b) and a == b
```

Enum membership is an index of `(type(m), m)` pairs (`_enum_index`), so `1`, `True` and `Decimal("1")`
are three entries while `Decimal("1.0")` and `Decimal("1.00")` are one. The index keeps a large enum
check fast (five fields sharing a 50,000-member enum against 2,000 samples run in about 1 s in a timed
child; a linear scan misses the 10 s limit, KTD37). The compatibility model types values the same way
(`int` is integer, `Decimal` is number), and the oracle carries its own strict `enum`/`const`.

## Why This Works

One equality rule, "same written type and same value", is used by the parser, payload validation, the
evaluator and the oracle. A value can no longer be in an enum for one component and outside it for
another.

## Prevention

- When a toolkit parses numbers more strictly than JSON Schema (no floats, integer vs decimal by
  written form), audit every keyword that compares values (`enum`, `const`, `uniqueItems`) for
  Python's `1 == True == 1.0`.
- Never index JSON values in a plain `set` or `dict`; key by `(type, value)`.
- Test `1`, `1.0`, `true` and `"1"` against `const: 1` and against an enum containing `true`.

## Related Issues

- `docs/supported-subset.md` and `docs/format.md` (number typing as documented).
