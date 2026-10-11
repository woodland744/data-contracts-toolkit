---
title: A hash-pinned reproducible wheel freezes src/ once a consumer pins it, so late review fixes become a new release
date: 2026-10-18
category: tooling-decisions
module: scripts/build_wheel.sh, scripts/wheel_build.py, streaming's requirements-contracts.lock
problem_type: tooling_decision
component: tooling
severity: medium
applies_when:
  - A library is released as a wheel identified only by its SHA-256 and a consumer pins that hash
  - A review round runs after the consumer has already pinned the wheel
  - A wheel must build byte-identically on the NTFS workspace mount
tags: [wheel, reproducible-build, source-date-epoch, hash-pin, release, v0-1-1-follow-ups]
---

# A hash-pinned reproducible wheel freezes src/ once a consumer pins it, so late review fixes become a new release

## Context

The toolkit has no git tags and no package index (plan KTD11): its release is
`data_contracts_toolkit-0.1.0-py3-none-any.whl` with SHA-256 `9abb3144...c102e8`, and streaming vendors
that file and pins the hash in `requirements-contracts.lock` on its `feat/v0.1.1-contracts` branch.
The streaming integration was finished and pinned before the release review. The review then found two
defects that need `src/` or header changes (KTD41 follow-ups): the gate does not bind the samples set
(`INPUT_ROLES` in `src/data_contracts/gate.py` has no `samples` role), and the evidence header does not
hash `requirements-runtime.lock` (`LOCKS` in `scripts/evidence.py`). Fixing either would change the
wheel bytes or the header format, so it would need a new wheel, a new streaming pin and a rerun of
streaming's integration evidence. The fix round kept `src/` unchanged and deferred both as v0.1.1
follow-ups.

## Guidance

1. **Know what the hash depends on, and make it depend on nothing else.**
   - `SOURCE_DATE_EPOCH` is the commit time of the last commit touching `src/` or `pyproject.toml`
     (`git log -1 --format=%ct HEAD -- src pyproject.toml` in `scripts/build_wheel.sh`), not HEAD's.
     Evidence, docs and test commits then rebuild the same bytes, so a pinned hash survives them.
   - The workspace mount is NTFS and keeps no file modes, so each export is copied into the
     container's own `/tmp`, modes are normalised (dirs 755, files 644) and the umask set to 022
     (`scripts/wheel_build.py`) before `python -m build --wheel --no-isolation`.
   - Two exports (a `git archive` of HEAD and one from a fresh `git clone --no-local`) must give the
     same SHA-256 before one goes to `dist/`. The builder service has `network_mode: none`
     and proves it in-run (only `lo`, an outside connect fails).
   - Zip timestamps have 2-second resolution: the reviewer's rebuild with the epoch shifted by 1 s gave
     the same hash, by 4000 s a different one. Do not use a 1-second epoch shift as a negative control.
2. **The proof that a pin still holds is an empty diff**, not a rebuild alone:
   `git diff <pinned-commit> HEAD -- src pyproject.toml scripts/build_wheel.sh scripts/wheel_build.py Dockerfile requirements*.lock`.
   The release review used exactly this before accepting `58ea01e`.
3. **Order the release so the pin comes last.** Run the release review (and its fix round) on the
   library before the consumer pins the hash, or accept up front that any `src/` finding becomes the
   next version. Record deferred items where reviewers will see them (here plan KTD41, "Follow-ups for
   v0.1.1").
4. **Keep the follow-up list tied to the pin.** A v0.1.1 of the toolkit means: fix in `src/`, rebuild
   twice, new hash, re-vendor and re-pin in streaming, rerun streaming's `test_data_contract.py` and
   `contract-check`.

## Why This Matters

Without knowing what the hash covers, a harmless-looking evidence commit can appear to "change the
release", or a real `src/` change can slip in under an unchanged version field (0.1.0) with a new
hash that the consumer then rejects at install time ("DO NOT MATCH THE HASHES"). Without the
release-order rule, a review finding late in the release forces a choice between an unpinned fix and
a deferral.

## When to Apply

- Every DC project that ships a library or artifact to another repo by hash.
- Any time a review round is scheduled after a consumer pin.

## Examples

- Accepted: `3f62540` changed only `tests/test_release_checklist.py`, `scripts/m6_controls.sh`, the
  README and the plan; the diff over the wheel inputs was empty, so `9abb3144...` held and the
  streaming pin stayed valid.
- Deferred: the gate's samples binding (finding P3-5) would change `gate.py`, so it is a v0.1.1 item;
  the risk is low because `contract-gate.sh` writes a fresh result for each step.

## Related

- Plan KTD11, KTD41 (`docs/plans/2026-10-13-2356-feat-data-contracts-toolkit-plan.md`).
- `docs/evidence/m6.md` (two builds, smoke test, streaming integration).
