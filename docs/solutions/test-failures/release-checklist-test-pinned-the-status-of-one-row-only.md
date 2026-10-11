---
title: The release checklist test pinned the status of one row only, so any other row could be downgraded silently
date: 2026-10-18
category: test-failures
module: tests/test_release_checklist.py
problem_type: test_failure
component: testing_framework
severity: medium
symptoms:
  - Changing any R1-R19 or X1-X3 row of the release checklist from `passed` to `pending - ...` left the test green
  - The test asserted only that X4 (hosted CI) stays pending
root_cause: missing_validation
resolution_type: test_fix
tags: [release-checklist, two-sided, pinned-status, negative-control, evidence]
---

# The release checklist test pinned the status of one row only, so any other row could be downgraded silently

## Problem

`docs/evidence/release-checklist.md` maps every requirement (R1-R19) and release item (X1-X4) to a
status and its evidence. The first version of `tests/test_release_checklist.py` checked that the IDs
were complete, unique and backed by existing evidence links, and that X4 stayed `pending: ...`. It did
not check the status of any other row. Since `pending: <reason>` is a valid status, a passed
requirement could be downgraded and the release would still claim all of R1-R19 passed. The release
review raised it (P3); streaming's own checklist test already pinned every row.

## Symptoms

- A mutation turning `| R5 | ... | passed |` into `| R5 | ... | pending: later |` passed the test.
- Only the X4 direction (a pending row turned `passed`) was guarded.

## What Didn't Work

- Treating "every status is `passed` or `pending: <reason>`" as the check: it validates the format of
  a status, not the claim. The release's claim is a specific status per ID.
- Guarding only the row expected to stay pending: that is one side of a two-sided assertion. The
  worse failure for a release (a requirement quietly not met) is the other side.

## Solution

The test pins the expected status of every ID (`3f62540`), and a control proves it:

```python
statuses = {item: status.strip() for item, _, status, _ in parsed}
if not statuses.get("X4", "").startswith("pending: "):
    found.append("X4 (hosted CI) must stay pending: there is no remote")
found += [f"{i} must be passed" for i in EXPECTED if i != "X4" and statuses.get(i) != "passed"]
```

The parametrised negative cases in the same file include `r5-downgraded` (R5 set to `pending: later`,
expected problem `R5 must be passed`) next to `x4-passed`. `scripts/m6_controls.sh` also has the
mutation `checklist-lets-a-downgrade-pass`, which removes the per-ID pin in a scratch clone and must fail
at the `r5-downgraded` assertion.

## Why This Works

A checklist is a list of claims of the form "ID has status S". A test of it is two-sided only when, for
every ID, both a better and a worse status than the claimed one fail. Format checks and a pin on the
one exceptional row cover neither direction for the other rows.

## Prevention

- A status table test pins the exact expected status per ID, held in one place (here: every ID passed
  except X4).
- Add one negative case per direction: an expected-pending row set to passed, and an expected-passed
  row set to pending.
- When the expected status changes (for example X4 once a remote exists), the pin changes in the same
  commit as the evidence.

## Related Issues

- `docs/solutions/workflow-issues/evidence-copied-from-the-console-tail-lost-most-control-results.md`
  (same release review).
- Workspace rule "Assertions must be two-sided and controls must reach them" (`CLAUDE.md`).
