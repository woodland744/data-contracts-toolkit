---
title: Evidence copied from run_exclusive's console output lost most control results and gave wrong counts
date: 2026-10-18
category: workflow-issues
module: docs/evidence (control runs through scripts/run_exclusive.sh)
problem_type: workflow_issue
component: development_workflow
severity: medium
symptoms:
  - M6 evidence said the m2, m3, m4 and m5 control suites had 14 controls each; the scripts define 33, 28, 36 and 25
  - The committed control logs held exactly 14 `ok:` lines each, so 66 control results were absent from the release evidence
  - "One missing result was `argparse-exit-2`, the very control the commit under test had changed"
root_cause: missing_workflow_step
resolution_type: documentation_update
tags: [evidence, run-exclusive, tail, control-counts, truncated-log, release-review]
---

# Evidence copied from run_exclusive's console output lost most control results and gave wrong counts

## Problem

Every container run goes through `scripts/run_exclusive.sh`, which writes the full output to a
log file and echoes only the last 15 lines of it to the console. The M6 evidence was built from the
console copy, so each committed control log was cut to the last 14 `ok:` lines and the evidence page
counted 14 controls per suite. The release review caught it (its P2 finding on `docs/evidence/m6.md`).

## Symptoms

- `docs/evidence/m6.md` stated 14 controls for each of m2-m5.
- `grep -c '^ok:'` on the committed `m{2..5}-controls-5f720c4.log` files gave 14 for every suite,
  which looked consistent with the page and so was never questioned.
- The full logs existed only under the git-ignored `docs/evidence/raw/` root
  (`m{2..5}-controls-<stamp>.log`, 33/28/36/25 `ok:`, 0 `FAIL`).

## What Didn't Work

- Counting `ok:` lines in the copied file: the count agreed with the page because both came from the
  same truncated text. A count taken from the artifact you are checking cannot catch truncation of
  that artifact.
- Looking for `FAIL` lines: a truncated log has none, so it reads as a clean pass.

## Solution

The review round (`3f62540` for the test, controls, README and plan; `58ea01e` for the evidence;
`src/` untouched; plan KTD41 "Release review round") fixed it:

- The committed control evidence is the `log:` file that `run_exclusive.sh` names in its last lines,
  copied as `raw/m6/m<N>-controls-full-<commit>.log`. The console copy is kept beside it as
  `m<N>-controls-<commit>.out` and labelled as a console copy.
- `m6.md` counts controls from the full logs: m0 9, m2 33, m3 28, m4 36, m5 25, m6 7.
- The truncated `5f720c4` logs were removed so nothing cites them.

The echo itself is in `scripts/run_exclusive.sh`:

```bash
"$@" > "$log" 2>&1
status=$?
set -e
tail -n 15 "$log"
echo "budget: ${verdict#ok }"
echo "log: $log"
echo "exit: $status"
```

## Why This Works

The console output of `run_exclusive.sh` is a progress view, not a record: its last lines look like a
complete run (an `ok:` list, the budget, `exit: 0`), and nothing in them says that earlier lines were
dropped. The full log is the only artifact that holds every result. Counting from it, and checking the
count against the number of controls the script defines, catches both truncation and a missing
control.

## Prevention

- Evidence cites the `log:` path that `run_exclusive.sh` prints, never the console text.
- A controls count in evidence is checked two ways: the number of `ok:` lines in the full log equals
  the number of `control`, `clone_control` and `host_control` calls in the controls script (the
  reviewer's check that caught this). Count `^ok:` and `^FAIL` at line start: some `ok:` lines quote
  expected `FAIL:` text.
- Name a console copy so it cannot be mistaken for the log (`.out`, not `.log`).
- When a new runner wraps output, decide up front which file is the record and say so in the runner's
  header comment.

## Related Issues

- The same review found the release checklist test pinned one row only:
  `docs/solutions/test-failures/release-checklist-test-pinned-the-status-of-one-row-only.md`.
- Raw headers cited by m0-m5 were never committed:
  `docs/solutions/workflow-issues/evidence-cited-from-a-git-ignored-directory-cannot-be-confirmed-from-history.md`.
- Workspace rule "Evidence must prove what it claims" (`CLAUDE.md`).
