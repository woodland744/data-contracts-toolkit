---
title: A backtracking regex hung the control run for hours; untrusted-input cost must be bounded by a child-process deadline
date: 2026-10-18
category: performance-issues
module: src/data_contracts/parser.py, src/data_contracts/payloads.py, tests/parser, tests/payloads
problem_type: performance_issue
component: testing_framework
related_components: [data_model]
severity: high
symptoms:
  - "The plain-scalar resolver took about 140 s for a 100,000-character numeric-looking value, and hours within the 1 MiB input cap"
  - The first performance test timed the parse in process, so the mutation control that restored the slow regex hung the run for hours instead of failing
  - A contract author's own pattern (for example ^(a+)+$) can stall Python's re on a crafted sample, and re has no timeout
  - Per-error work made 40,000 extra keys or 20,000 missing required names take tens of seconds
root_cause: missing_validation
resolution_type: code_fix
tags: [regex, catastrophic-backtracking, redos, timeout, child-process, forkserver, deadline, dos-test]
---

# A backtracking regex hung the control run for hours; untrusted-input cost must be bounded by a child-process deadline

## Problem

Two kinds of unbounded cost on untrusted input appeared (KTD24, KTD31-KTD33):

1. The toolkit's own regex for YAML 1.1 number spellings had two adjacent overlapping classes,
   `[0-9_.]*[0-9][0-9_.]*`, and backtracked quadratically.
2. Contracts carry their own `pattern`s, which `jsonschema` runs in Python's `re` with no timeout, so a
   crafted sample can stall validation on a catastrophic pattern written by a contract author.

The first test of (1) measured the parse's duration after it returned. When the mutation control put
the old regex back, the test simply waited: the control run hung for hours (the case the workspace
rule cites as "DC DCT M2 hung for hours").

## Symptoms

- About 140 s to resolve one 100,000-character plain scalar (quadratic, so hours inside the 1 MiB cap).
- A control that should fail in seconds never finished.
- M3's simplify review found the same shape elsewhere: re-expanding a `required` list per missing name
  (about 56 s for 20,000 names) and recomputing key ordinals per error (about 14 s for 40,000 keys).

## What Didn't Work

- Asserting elapsed time in process: a regression turns an assertion failure into a hang.
- Linting contract patterns for nested quantifiers: considered and not added, since a lint cannot be
  complete and the deadline below already bounds the cost.

## Solution

- **The regex** is `(?=[0-9_.]*[0-9])[0-9_.]+`, which matches the same language in linear time
  (`_AMBIGUOUS` in `src/data_contracts/parser.py`).
- **Every DoS-style test runs in a child with a hard timeout.** `parse_in_child` in
  `tests/parser/test_parser.py` runs `subprocess.run(..., timeout=10)` and returns `None` on
  `TimeoutExpired`, so the assertion fails cleanly. The payload DoS cases (80,000 unknown fields, a
  1 MiB string against a pattern, 10,000 samples, depth 100,000) use the same pattern.
- **Sample validation is bounded** (KTD33, `src/data_contracts/payloads.py`): one worker started with
  `forkserver` validates samples under `RLIMIT_AS`; the parent waits at most `sample_deadline_ms`
  (default 2000) per sample and `total_deadline_ms` overall. A miss kills the worker and records
  `sample_validation_timeout`; samples left after the total deadline are `sample_not_checked`; a worker
  that raises or dies gives `sample_validation_aborted`. All three make the decision
  `review_required` (exit 2), never valid. The result records both deadlines and a notice that the
  outcome depends on the host.
- **Per-error work is done once per object**: ordinals memoised per payload, each `required` list
  expanded once, `patternProperties` compiled once (KTD32).
- **Controls**: `ambiguous-regex-backtracks` (m2) restores the old regex and must fail at the
  child's assertion; `quadratic-ordinals` (m3) restores the per-error ordinals.

## Why This Works

A child process with a timeout turns "too slow" into a normal, assertable outcome, so the test and its
control both finish. In the product, a deadline in a separate process is the only bound that holds for
code the toolkit does not control (a contract's regex, a library's recursion), and mapping a timeout to
`review_required` keeps it from ever reading as a pass.

## Prevention

- Any test whose failure mode is "slow" runs the operation in a child with a hard timeout, and its
  mutation control is run once to prove the control finishes.
- Treat every regex applied to untrusted text, including your own, as a DoS candidate: avoid adjacent
  quantified classes that overlap, and test at the input cap.
- When untrusted input carries code-like content (patterns), bound its evaluation by process deadline
  and memory limit, and make a timeout a non-passing decision.

## Related Issues

- `docs/solutions/security-issues/safe-yaml-loading-still-misreads-scalars-and-line-separators.md`
- Workspace rule "Concurrency tests ... Performance/denial-of-service tests run the operation in a
  child with a hard timeout" (`CLAUDE.md`).
