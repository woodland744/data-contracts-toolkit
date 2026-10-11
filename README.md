# data-contracts-toolkit

Validate data contracts and sample payloads, and check a contract change for compatibility, old producer to
new consumer, with a stable JSON result and exit codes a CI job can gate on.

- A **contract** is a versioned envelope (`format_version` 1): name, version, owner, a JSON Schema 2020-12
  payload schema, classifications, retention, quality indicators and optional semantics (`docs/format.md`).
- **Compatibility** passes only when every payload valid under the old schema is valid under the new one,
  within a deliberately small subset (`docs/supported-subset.md`, `docs/compatibility-direction.md`).
  Anything outside the subset, any pattern, extension or semantic change, and any type change is
  `review_required`, never a pass. An incompatible change comes with a witness payload when one can be built.

## Install

The release is the wheel `data_contracts_toolkit-0.1.0-py3-none-any.whl`, identified by its version field and
its SHA-256 (no git tag; `docs/evidence/m6.md`). Install it by hash, for example from a vendored copy:

```text
data-contracts-toolkit @ ./vendor/data_contracts_toolkit-0.1.0-py3-none-any.whl --hash=sha256:<the recorded SHA-256>
```

It needs Python 3.12 and two packages, `jsonschema` 4.26.0 and `ruamel.yaml` 0.19.1 (`requirements-runtime.lock`).
`docs/integration.md` shows a consuming repository's setup.

## Use

```text
data-contract validate examples/booking-v1.yaml --indicators examples/indicators.yaml
data-contract check-samples examples/booking-v1.yaml examples/payloads/ --indicators examples/indicators.yaml
data-contract compatibility examples/booking-v1.yaml examples/booking-v2.yaml --indicators examples/indicators.yaml --format json
data-contract-gate result.json --exit-code 0 --operation compatibility
```

Exit codes: 0 pass, 1 invalid or incompatible, 2 review required, 3 error. A review is not a pass.
`--output FILE` writes the JSON result atomically. Sample values are redacted unless `--verbose` is given.
The result format and every code are in `docs/format.md`; `examples/ci-consumer/` is a fail-closed CI step.

## Develop

Everything runs in Docker; the host needs Docker, Compose and git.

| Command | What it does |
|---|---|
| `make ci` | compose checks, the Python tests, the host tests and the isolated oracle check, in a run project of its own |
| `make m0-controls` ... `make m6-controls` | mutation controls in a scratch clone |
| `make matrix`, `make matrix-report` | the evaluator's record of the hand-written change matrix, and its report |
| `make wheel` | two offline builds of HEAD (no network), compared byte for byte, into `dist/` |
| `make wheel-smoke` | the wheel in a clean venv in a fresh container, by hash, running every example |
| `make bench` | timing distributions over seeded small and large fixture sets |

Decisions are recorded in `docs/plans/` (KTD1 onward); evidence per milestone is in `docs/evidence/`.
