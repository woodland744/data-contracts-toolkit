---
title: Evidence pages cited run headers in a git-ignored directory, so git history cannot confirm the m0-m5 runs
date: 2026-10-18
category: workflow-issues
module: docs/evidence (the raw directory and the m0-m5 pages)
problem_type: workflow_issue
component: development_workflow
severity: medium
symptoms:
  - "The m0-m5 evidence pages cite header JSONs under docs/evidence/raw/m<N>/, which .gitignore excludes"
  - The release review could check those headers only by file mtimes and by comparing two untracked copies, not against git history
  - "Every header records git_dirty false, because git status --porcelain does not list ignored files"
root_cause: missing_workflow_step
resolution_type: workflow_improvement
tags: [evidence, gitignore, run-header, provenance, git-dirty, release-review]
---

# Evidence pages cited run headers in a git-ignored directory, so git history cannot confirm the m0-m5 runs

## Problem

`.gitignore` excludes `docs/evidence/raw/`, so run outputs do not flood the history. The m0-m5 evidence
pages each cite a header JSON there (for example `m3.md` cites
`docs/evidence/raw/m3/ci-96971de/header-20261014T012825Z.json`), and those files were never force-added.
Only M6 force-added its raw files (under `docs/evidence/raw/m6`). At release the reviewer could say only
that the untracked headers' two copies were byte-equal, kept their 2026-10-14 mtimes and named the
commits of their evidence directories; it could not show that they were the files the pages were
written from, because they were never in git.

## Symptoms

- `git ls-files docs/evidence/raw` lists only paths under `docs/evidence/raw/m6`.
- The headers' own `git_dirty: false` does not help: `scripts/docker_facts.sh` sets it from
  `git status --porcelain`, which omits ignored paths, so a run can write into the raw directory and
  still be "clean". `docs/evidence/m6.md` says so in its header row (`git_dirty: false` for every run,
  because the raw directory is git-ignored).
- In a fresh clone every m0-m5 header citation is a dead path.

## What Didn't Work

- Relying on the evidence page's prose: it quotes values from the header, but a later edit to an
  untracked file (or its loss) is invisible.
- Recovering provenance at release time: once a run's output has never been committed, nothing can
  restore that link. The release accepted the m0-m5 headers as untracked and recorded that in the
  review, rather than inventing a confirmation.

## Solution

For M6 and later, every raw file an evidence page cites is committed with the page
(`git add -f -- docs/evidence/raw/m6/<file>`), and the file name carries the milestone and commit
(`docs/evidence/raw/m6/ci-3f62540/header-20261018T221202Z.json`). The m0-m5 pages stay as written;
this learning and the release review record that their headers are unconfirmed by git.

## Why This Works

A committed file is content-addressed and dated by the commit that added it, so a reviewer can show
the header existed, unchanged, when the page was written (`git log --follow`, `git diff`). The
ignore rule still keeps the bulk of the raw directory (every interim `run_exclusive` log) out of history; only
cited files are force-added.

## Prevention

- Rule for evidence pages: a path cited in `docs/evidence/*.md` must be tracked. A cheap test is to
  extract every `docs/evidence/raw/...` path from the pages and assert `git ls-files --error-unmatch`
  succeeds for each (not done in v0.1.0; a candidate for the next project in this track).
- Do not treat `git_dirty: false` as proof that a run left nothing behind when the run writes into an
  ignored directory.
- Decide at M0 whether `raw/` is ignored; if it is, add the "cited means tracked" check in the same
  milestone, before any page cites a raw file.

## Related Issues

- `docs/solutions/workflow-issues/evidence-copied-from-the-console-tail-lost-most-control-results.md`
- Workspace rule: "Raw evidence files carry their milestone in the name so later runs never overwrite
  them" (`CLAUDE.md`).
