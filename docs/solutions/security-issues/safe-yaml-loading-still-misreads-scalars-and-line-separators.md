---
title: A "safe" YAML loader still misreads contract values - YAML 1.1 scalars, raw line separators and constructor recursion
date: 2026-10-18
category: security-issues
module: src/data_contracts/parser.py
problem_type: security_issue
component: data_model
severity: high
symptoms:
  - "ruamel.yaml folds a raw U+0085 (NEL) inside a plain scalar into a space, so the value the toolkit checks differs from the bytes in the file"
  - "Unquoted values such as yes, no, on, 0o17, 1_000 or 2026-10-14 are read differently by YAML 1.1 and 1.2 tools"
  - "The non-specific tag `!` is reported by ruamel as the tag '!', so a check for 'no tag' must test for None, not falsiness of a resolved tag"
  - Recursive constructors reach Python's recursion limit on very deep input, which must still exit 3 with a stable code
root_cause: missing_validation
resolution_type: code_fix
tags: [yaml, ruamel-yaml, yaml-1-1, nel, line-separator, ambiguous-scalar, parser, untrusted-input]
---

# A "safe" YAML loader still misreads contract values - YAML 1.1 scalars, raw line separators and constructor recursion

## Problem

Contracts, samples, policies and indicator manifests are untrusted YAML or JSON. `ruamel.yaml`'s safe
loader prevents object construction, but it does not make the value the toolkit validates equal to
what a human or another tool reads from the same file. Three gaps showed up in M2 (KTD3, KTD24): YAML
1.1 vs 1.2 scalar resolution, raw line separators, and recursion depth.

## Symptoms

- A raw NEL in a plain scalar became a space (observed in the dev image), so a pattern that rejects
  line terminators passed the value.
- `country: NO` is a string in YAML 1.2 and `false` in YAML 1.1; `mode: 0o17`, `1_000`, `1:30`, dates
  and `=` likewise differ between tools. A misread enum member or bound changes a contract silently.
- Recursive construction of 100,000 nesting levels hits Python's recursion limit; the KTD3 plan
  pre-scanned the depth and mapped `RecursionError` to a stable code, but kept recursive constructors.

## What Didn't Work

- `YAML(typ="safe")` with a custom constructor that refuses tags (the KTD3 plan, replaced in M2 by
  KTD24): constructors still recurse, and the loader has already resolved and folded the scalar text by
  the time a constructor sees it.
- Treating "safe" as "faithful": safe mode is about code execution, not about the value matching the
  source text.

## Solution

`src/data_contracts/parser.py` reads YAML from ruamel's event stream and builds values itself:

- `YAML(typ="safe", pure=True).parse(...)` yields events; no constructor runs. Depth is counted on the
  start events with an explicit stack, so 100,000 levels fail at level 33 (`max_depth`) without
  recursion; JSON depth is checked by a bracket scan before `json.loads`.
- Any tag is refused, including the non-specific `!` (`if event.tag is not None`), and any anchor,
  alias, merge key `<<`, directive or second document.
- Plain scalars resolve by the YAML 1.2 core schema limited to JSON values. Anything YAML 1.1 reads
  differently (`yes/no/on/off/y/n`, `0x/0o/0b`, underscores, sexagesimal, leading zeros, `+1`, `.5`,
  dates, `=`) is refused as `ambiguous_scalar`; quote it to make it a string.
- Raw U+0085, U+2028 and U+2029 are refused anywhere in YAML source (`line_separator`), as are a bare
  CR, any YAML non-printable character and a BOM.
- Numbers: at most 64 characters, an adjusted exponent within +/-1000 (`number_out_of_range`), `int`
  or `Decimal`, never `float`.

## Why This Works

Refusing every construct whose meaning depends on the reader (tags, aliases, 1.1-vs-1.2 scalars,
characters a reader folds) leaves only text whose JSON value is the same for every conforming reader,
so what the toolkit validates is what the author wrote. Building from events removes recursion and lets
depth be enforced before any value is built.

## Prevention

- For untrusted YAML, parse events, not documents, and build JSON values yourself.
- Keep a case per refused form, and run the shared adversarial corpus (NEL, U+2028, U+2029, C1, DEL,
  NUL, TAB, LF, CR at start, middle and end) against every pattern in both Python and the published
  JSON Schema (KTD29).
- Every refusal names the path and the rule, never the value.

## Related Issues

- `docs/solutions/performance-issues/backtracking-regex-hung-the-suite-and-contract-patterns-need-a-deadline.md`
  (the scalar-resolution regex itself backtracked).
- Workspace rules "Regex anchors differ by engine" and "Untrusted JSON" (`CLAUDE.md`).
