# Release checklist - data-contracts-toolkit 0.1.0

This maps every requirement (R1 to R19) and the release items (X1 to X4) to evidence. A status is `passed` or `pending: <reason>`, and every row that is not pending links its evidence. `tests/test_release_checklist.py` fails when a row is missing or extra, uses another status, or links a file that does not exist.

Release: the wheel `data_contracts_toolkit-0.1.0-py3-none-any.whl`, identified by its version field and its SHA-256 (no git tag), recorded in [m6.md](m6.md).

## Requirements

| ID | Item | Status | Evidence |
|---|---|---|---|
| R1 | Envelope format_version 1 with the doc's elements; unknown keys rejected | passed | [m1.md](m1.md), [m2.md](m2.md) |
| R2 | Parsing rejects duplicate keys, tags, anchors, non-JSON scalars, NaN, surrogates, deep nesting, oversized files | passed | [m2.md](m2.md) |
| R3 | Envelope findings with exact JSON Pointer and stable code | passed | [m2.md](m2.md) |
| R4 | Classification, retention and indicator checks validate declared metadata only | passed | [m2.md](m2.md), [m4.md](m4.md) |
| R5 | check-samples validates every sample with the pinned 2020-12 validator | passed | [m3.md](m3.md) |
| R6 | Sample values redacted by default; verbose mode shows them | passed | [m3.md](m3.md), [m5.md](m5.md) |
| R7 | The result says which constructs validation checks but compatibility does not | passed | [m3.md](m3.md), [m5.md](m5.md) |
| R8 | One direction, old producer to new consumer | passed | [m4.md](m4.md) |
| R9 | The supported subset | passed | [m1.md](m1.md), [m4.md](m4.md) |
| R10 | Decisions follow the change table; contradictory domains reported; witnesses | passed | [m4.md](m4.md) |
| R11 | Unsupported constructs, pattern, extension and semantic changes are review | passed | [m4.md](m4.md) |
| R12 | Type changes are review, even when wider | passed | [m4.md](m4.md) |
| R13 | JSON result v1: deterministic order, hashes, versions, no times or paths | passed | [m5.md](m5.md) |
| R14 | Exit codes 0-3; human and JSON output agree | passed | [m5.md](m5.md) |
| R15 | --output is atomic; no partial result | passed | [m5.md](m5.md) |
| R16 | The consumer gate fails closed | passed | [m5.md](m5.md), [m6.md](m6.md) |
| R17 | The change matrix and its report | passed | [m4.md](m4.md) |
| R18 | Reproducible wheel; streaming installs it hash-pinned; one change passes, one blocks | passed | [m6.md](m6.md) |
| R19 | Timing distributions over seeded small and large sets, no throughput target | passed | [m6.md](m6.md) |

## Release items

| ID | Item | Status | Evidence |
|---|---|---|---|
| X1 | Two offline builds, from a git archive export and a fresh clone's export, give one SHA-256 | passed | [m6.md](m6.md) |
| X2 | The wheel installs by its hash into a clean venv in a fresh container and runs every example | passed | [m6.md](m6.md) |
| X3 | streaming-reference-platform v0.1.1 on branch feat/v0.1.1-contracts (never master) | passed | [m6.md](m6.md) |
| X4 | A hosted CI run | pending: no git remote (DC BLOCKERS #7) | |
