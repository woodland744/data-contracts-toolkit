---
title: Data Contracts Toolkit First Release - Plan
type: feat
date: 2026-10-13
topic: data-contracts-toolkit
artifact_contract: ce-unified-plan/v1
product_contract_source: ce-brainstorm
execution: code
deepened: 2026-10-14
---

# Data Contracts Toolkit First Release - Plan

## Goal Capsule

- **Objective:** A consuming repository can run one pinned, locally built tool in CI that validates its data contracts and sample payloads, and that blocks a schema change unless every payload the old producer could send is still accepted by the new consumer. Unsupported or semantic changes stop the gate for review instead of passing.
- **Product authority:** `Docs/Requirements/DC/Projects/data-contracts-toolkit.md` and section 2 of `Docs/Requirements/DC/Github.md` (read-only). The user was unreachable; every open product decision below was decided by team lead (autonomous) and is logged in `DC/BLOCKERS.md`.
- **Active scope:** requirement-doc steps 1-6, ending with `streaming-reference-platform` consuming the released package. Step 7 (migration integration) waits for `agentic-data-migration`, which does not exist yet.
- **Open blockers:** none for planning. Hosted CI is pending (no remote).

---

## Product Contract

### Summary

Build a small Python package and `data-contract` CLI with three commands (`validate`, `check-samples`, `compatibility`) over a versioned contract envelope. It has one compatibility direction (old producer to new consumer), set-based reasoning over a deliberately small schema subset, explicit review states, and a stable JSON result. `streaming-reference-platform` then consumes a hash-pinned build of it in its own CI, with one compatible and one blocked change.

### Problem Frame

A schema can be valid JSON Schema and still break a consumer, or leave out ownership and retention metadata. The streaming repository has its own contract checks, but no rule decides whether a proposed change is safe to ship. The later migration repository needs the same decisions, and copying validation code into each repository would let them drift. The requirement doc warns against optimistic answers: field-name diffs, assuming unsupported constructs are fine, and treating review as success.

### Actors

- A1. Contract author in a consuming repository: edits envelopes and examples, and reads findings.
- A2. Consuming CI: runs the CLI, gates on exit codes and the JSON result.
- A3. Toolkit maintainer: changes rules only together with fixture-matrix changes.

### Key Decisions

All decided by team lead (autonomous).

- **JSON Schema 2020-12 is the only dialect, validated by a pinned `jsonschema`, the same version the streaming repository uses (4.26.0).** Governs R5.
- **YAML is parsed as YAML 1.2 by a safe loader that refuses tags, duplicate keys and non-JSON scalars.** Dates, timestamps, sets and binary are rejected rather than coerced, because the streaming repository found that YAML 1.1 parsers silently change timestamps and booleans. JSON goes through the same safe parser rules. Governs R2.
- **Numbers are exact.** Contract bounds and sample numbers are parsed as decimals. NaN and infinities are rejected, and no float rounding enters a compatibility decision. Governs R2, R12.
- **Nullability is written only as a type list containing `"null"`.** OpenAPI's `nullable` keyword is rejected as an unknown keyword. Governs R9.
- **Local `$ref` to `#/$defs/<name>` is supported by inlining before analysis; any other reference is rejected.** The streaming contract uses local definitions. External fetches stay forbidden. Governs R9.
- **`const` is treated as a one-member enum.** Governs R9.
- **`pattern` is supported for payload validation; the evaluator treats a byte-identical pattern on both sides as equal, and any added, removed or changed pattern as review required.** Equality is syntactic, not regex reasoning. Governs R11.
- **Extension (`x-*`) and annotation keywords are ignored for validation; a changed `x-*` value is a review finding.** The streaming contract carries a cross-field rule as `x-status-by-event-type`. Governs R11.
- **Field paths are JSON Pointers (RFC 6901).** This matches the doc's `/booking_id` example. Governs R3, R7.
- **Policy is a versioned local file.** It holds the classification vocabulary (default `public`, `internal`, `personal`), the retention domain (default 1-3650 days) and `policy_version` 1. Governs R4.
- **Integer to number, or any other type change, is review required, never compatible.** Governs R12.
- **Distribution is a locally built wheel pinned by SHA-256 in the consumer's lock.** No index, push or remote. **Correction (team lead, 2026-10-14): no git tags, ever. The wheel is versioned by its version field only.** Governs R18.

### Requirements

**Parsing and envelope**

- R1. The envelope has `format_version` 1 and the doc's elements (name, version, owner.team, schema, classifications, retention.days, quality.indicators, and optional `semantics`); unknown keys are rejected.
- R2. Input parsing rejects duplicate keys, YAML tags and anchors, non-JSON scalar types, NaN and infinities, lone surrogates, excessive nesting and oversized files before any validation runs, and never fetches anything.
- R3. Envelope findings name the exact JSON Pointer path and a stable code for each failure the doc lists: missing owner, bad version, unknown classification, missing classification path, retention outside the domain, duplicate or unresolved indicators.
- R4. Classification, retention and indicator checks validate declared metadata only, and the output says that they enforce nothing at runtime.

**Payload validation**

- R5. `check-samples` validates every sample file against the contract's schema with the pinned 2020-12 validator, and reports sample ID, field path and rule ID per failure.
- R6. Sample values are redacted from standard output and errors by default; a local verbose mode may show them.
- R7. Payload validation may support constructs the compatibility evaluator does not; the result says which.

**Compatibility**

- R8. `compatibility` evaluates only `old-producer-to-new-consumer`: it passes only when every payload valid under the old schema is valid under the new one, within the supported subset.
- R9. The supported subset is a top-level object with string, integer, number and boolean properties. It covers nullability, `required`, `additionalProperties`, finite enums and `const`, numeric bounds (inclusive and exclusive), string-length bounds, and local `$defs` references.
- R10. Decisions follow the doc's change-category table, considering unknown-field policy and property constraints together. Contradictory or empty domains are reported explicitly, and incompatible results include a witness payload whenever the evaluator can build one.
- R11. Any unsupported construct, pattern change, extension-keyword change or semantic-metadata change (keys, money units, timestamp meaning) yields `review_required`, naming the exact path and rule.
- R12. Type changes are review required, even where the new type is wider.

**CLI and results**

- R13. Every command emits the doc's JSON result shape with `result_version` 1, deterministic finding order, input hashes, tool version and policy version, and no timestamps or local paths in compared fields.
- R14. Exit codes are 0 for a pass, 1 for invalid or incompatible, 2 for review required or unsupported, and 3 for execution or configuration errors. Human and JSON output carry the same decision and findings.
- R15. `--output` writes the result atomically; a failed run leaves inputs unchanged and writes no partial result.
- R16. A consumer gate script fails closed on an unknown `result_version`, a malformed result or any decision other than a pass.

**Release and consumers**

- R17. Fixtures cover every supported change category with accepted, rejected and review cases, and a matrix report publishes expected against observed decisions per category.
- R18. The package is built reproducibly in Docker as a versioned wheel. `streaming-reference-platform` installs it hash-pinned and runs it on its own booking contract, with one compatible change passing and one required-field or semantic break blocked.
- R19. Timing over seeded small and large fixture sets is measured and reported as distributions with tool versions and input sizes, with no throughput target.

### Acceptance Examples

- AE1. **Covers R10.** Given an old schema with `additionalProperties: true`, when the new schema adds optional `note: {type: string}`, then the decision is `incompatible`, with a witness containing a numeric `note`.
- AE2. **Covers R10.** Given an old schema that rejects unknown fields, when an optional string property is added, then the decision is `compatible`.
- AE3. **Covers R11, R14.** Given a change only to `semantics.money` units, when compared, then the decision is `review_required`, the exit code is 2, and the consumer gate fails.
- AE4. **Covers R2.** Given an envelope with a duplicated `owner` key or a `!!python/object` tag, when validated, then input is rejected before validation with exit 3.
- AE5. **Covers R12.** Given `amount_minor` changing from `integer` to `number`, when compared, then the decision is `review_required`, not `compatible`.
- AE6. **Covers R16.** Given a result file with `result_version: 2`, when the consumer gate reads it, then the gate fails with an explanation.

### Scope Boundaries

- Reverse or full compatibility, nested objects and arrays, conditionals, `oneOf`/`anyOf`/`allOf`, regex reasoning and external references (doc's deferred list).
- Registry service, web UI, catalog adapters and generated documentation.
- Migration-repository integration (doc step 7), until that repository's baseline exists.
- A hosted CI workflow run. A workflow file may exist, but it stays pending.

### Dependencies / Assumptions

- `streaming-reference-platform` v0.1.0-local is the integration target. Its integration lands as a v0.1.1 change in that repository, which is still DC's own track.
- ~~A local annotated tag is acceptable as "tagged" while there is no remote.~~ Superseded (team lead, 2026-10-14): no git tags are made. The release is identified by the wheel's version field and its SHA-256.

### Sources / Research

- `Docs/Requirements/DC/Projects/data-contracts-toolkit.md`; `Docs/Requirements/DC/Github.md` section 2.
- `DC/streaming-reference-platform/contracts/booking-envelope/v1.schema.json`. It uses 2020-12, local `$defs` references, `const`, patterns, enums, integer bounds and an `x-` extension keyword.
- `DC/streaming-reference-platform/docs/solutions/` and the workspace `CLAUDE.md` cross-track rules: safe parsing, line terminators, regex anchors, evidence that proves its claims, and oracles independent of the implementation.

**Product Contract preservation:** Product Contract unchanged.

---

## Planning Contract

### Key Technical Decisions

All decided by team lead (autonomous) unless marked otherwise.

- KTD1. **Toolchain.** Python 3.12 on `python:3.12-slim-trixie@sha256:a6e34c598f2467ed0e9a8d349809fcd8b5c603269512df273a0bb1784edc11b1`, the digest the streaming repository already runs. The pins are `jsonschema 4.26.0` and `pytest 9.1.1`, the same as streaming, plus the current `ruamel.yaml`, `build` and `hatchling` at M0, all hash-locked in `requirements.lock`. Each pin is recorded in `docs/decisions/0001-toolchain-pins.md`. Runtime dependencies are `jsonschema` and `ruamel.yaml` only.
- KTD2. **One capped `dev` service.** Compose project `dc-data-contracts-toolkit` with the workspace labels, the host UID, 1.00 CPU and 1280m with `memswap_limit` equal, and only the repo mounted. `scripts/check_compose.py`, adapted from streaming's checker, keeps the running-total budget over every `jobs.team=dc` container, the key allowlist, `memory.events`, the restart rules and rendered negative controls (workspace `CLAUDE.md`). Each CI run uses a unique compose project name with a teardown proof (streaming `docs/solutions/workflow-issues/compose-down-leaves-a-running-one-off-and-its-network.md`). The Makefile uses `bash -euo pipefail` and `inherit_errexit`.
- KTD3. **One safe parser for every input.** `parser.py` is the only reader of contracts, samples, indicator manifests, policies and results:
  - It opens with `O_NOFOLLOW`, checks that the file is regular, and caps the size at 1 MiB.
  - It decodes strict UTF-8 and rejects lone surrogates and C0/C1/U+2028/U+2029 in keys.
  - YAML uses `ruamel.yaml` in its pure safe YAML 1.2 mode. A custom constructor refuses every tag, anchor and alias and every non-JSON scalar, and builds every float-resolved scalar as `Decimal` from its source text, never through `float()`.
  - JSON uses `json.loads` with `object_pairs_hook` (rejecting duplicate keys), `parse_float=Decimal`, and `parse_constant` that refuses NaN and infinities.
  - Nesting is capped at 32 during parsing. A pre-scan of the bytes counts bracket and indentation depth before the recursive parsers run, and `RecursionError` is mapped to the same stable code, so very deep input exits 3 instead of crashing.
  - Every failure is exit 3 with a path-and-rule message that never echoes the value.
- KTD4. **A normalised schema model (`model.py`) separate from validation.**
  - Normalisation inlines local `#/$defs/<name>` references, refusing cycles, chains of references and anything else.
  - Each property becomes a `FieldSpec`: allowed type set, nullability, enum or `const` set, numeric interval (inclusive or exclusive, as `Decimal`), string length interval, pattern string, and annotations.
  - The object level keeps `required`, `additionalProperties` (true, false, or a schema) and `x-*` extensions.
  - Anything outside R9 becomes an `Unsupported(path, rule)` marker, never dropped.
  - Payload validation uses the `jsonschema` 2020-12 validator on the raw schema, with `format` not asserted. The model is used only for compatibility.
- KTD5. **The compatibility evaluator works per key on allowed-value sets.**
  - For every key K in the union of old properties, new properties and an `*unknown*` sentinel, it computes `Old(K)` (the values an old-valid payload may hold at K, including absence when K is not required) and `New(K)` (the values the new contract accepts there). An undeclared K takes its object's `additionalProperties` domain.
  - Compatible means `Old(K) ⊆ New(K)` for every K, presence included. Because the subset has no cross-field constraints, per-key containment is exactly `L(old) ⊆ L(new)`.
  - Each domain is a small algebra over type, nullability, an enum set, a numeric interval with an integer flag, a length interval and pattern equality. Containment is decided exactly, and failures produce a witness value that is in Old and not in New.
  - If any required key has an empty `Old(K)`, `L(old)` is empty. The comparison then gives a `contradictory_old` finding with decision `review_required`, and skips per-key incompatibility and witnesses.
  - Any `Unsupported` marker on either side, or a pattern or `x-*` difference, short-circuits that key to review.
  - The output also carries metadata-policy findings from a separate `policies.py`, covering semantics, classification and retention changes.
- KTD6. **The decision lattice.** The structural result is `compatible`, `incompatible` or `review_required`. The final decision is the worst of the structural result and the policy findings, ordered `error` > `incompatible` > `review_required` > `compatible`. Incompatible beats review because a known break must block even when other keys need review. Exit codes follow R14.
- KTD7. **Witnesses are optional and complete when given.**
  - An incompatible key's witness is extended to a full old-valid payload. Values for the other required keys come, in order, from the old contract's own samples, from enum or `const` values, or from minimal values when a key has no pattern.
  - When completion cannot build an old-valid payload, the finding is reported without a witness and with code `witness_unavailable`, and the decision stays `incompatible`. This happens, for example, when a required key has a pattern and there is no sample to take a value from.
  - A constructed witness is checked against both schemas with `jsonschema` before it is reported. Only a constructed witness that fails this check gives `error` with `witness_inconsistent`.
- KTD8. **The independent oracle is a hand-written matrix plus a differential check.**
  - The change-category matrix in `tests/compatibility-matrix/` lists old schema, new schema, expected decision, expected finding codes and, where defined, an expected witness key. It is written by hand.
  - `tests/differential/` enumerates small finite domains, generates payloads valid under the old schema with a seeded generator, and validates them with `jsonschema` against the new one. Any payload that the evaluator called compatible but the new schema rejects is a defect.
  - The generator and its expectations live under `oracle/` and run in a separate `oracle` service that mounts only `oracle/` and the matrix fixtures. That service has `jsonschema` but not `src/` (workspace oracle rule, streaming KTD57).
- KTD9. **The result schema is a versioned JSON Schema in the package.**
  - `results.py` builds the result, validates it against `result.v1.json` before writing, and sorts findings by (path, code, sample ID).
  - `input_hashes` are the SHA-256 of the raw input bytes.
  - Human output is rendered from the same result object, with every untrusted string escaped (C*/Z* characters to visible escapes).
  - `--output` writes to a temporary file in the same directory, fsyncs it and renames it.
- KTD10. **The consumer gate is a small standard-library script shipped in the package (`data_contracts/gate.py`) and runnable alone.** It requires `result_version == 1`, validates the result shape, and passes only `valid` or `compatible`. Everything else, including unreadable input, fails with an explanation.
- KTD11. **Distribution.**
  - The build backend (`hatchling`) is hash-locked in `requirements.lock`.
  - `python -m build --wheel --no-isolation` runs in the container from a fresh `git archive` export in a temporary directory, with `SOURCE_DATE_EPOCH` set and file modes normalised, producing `data_contracts-0.1.0-py3-none-any.whl`. No network is used and no stale `build/` state can enter.
  - Two builds, from two separate clean exports, one of them from a fresh clone, must give the same SHA-256.
  - ~~The release commit is tagged `v0.1.0` locally.~~ **Correction (team lead, 2026-10-14): no git tags, ever.** The wheel's version field (`0.1.0`) and its SHA-256 identify the release.
  - Streaming copies the wheel into `vendor/` and pins it in `requirements.lock` with `--hash`.
- KTD12. **Streaming integration is a v0.1.1 change in `streaming-reference-platform`** made by the DC implementer. **Correction (team lead, 2026-10-14): it goes on a separate streaming branch, `feat/v0.1.1-contracts`, and never touches streaming's `master`.** It adds:
  - `contracts/booking-event.contract.yaml`, an envelope wrapping the existing v1 schema;
  - a `make contract-check` target in `make ci` that runs validate and check-samples;
  - two CI examples: a compatible optional-field change, and a required-field or semantic break that must exit nonzero.
  Streaming's own contract tests stay, because the toolkit supplements them and does not replace them (requirement doc, "Consuming repositories").

M0 decisions (implementer, autonomous, 2026-10-14):

- KTD13. **Toolchain details.**
  - `Dockerfile` has three stages on the one pinned base: `base` (the host-UID `app` user), `dev` (Debian `locales=2.41-12+deb13u4` with en_US.UTF-8 and tr_TR.UTF-8, then `requirements.lock`) and `oracle` (`requirements-oracle.lock` only).
  - The new pins, resolved on 2026-10-14, are `build 1.6.1`, `hatchling 1.32.4` and `ruamel.yaml 0.19.1` (`docs/decisions/0001-toolchain-pins.md`).
  - `make lock` runs uv 0.13.0 in a capped, labelled one-off of the pinned base image under `run_exclusive.sh`, so locking needs no dev image.
  - pytest runs with `--import-mode=importlib`, so test modules may share a basename.
- KTD14. **The `oracle` service exists from M0.**
  - It runs at 0.20 CPU and 256m (swap equal) as the host user, in the `tools` profile.
  - It mounts `oracle/` at `/oracle/bin` and `tests/compatibility-matrix/` at `/oracle/matrix`, both read-only.
  - Its M0 check (`oracle/check.py`) proves four things: the mount set; that `data_contracts` cannot be imported; that no `data_contracts` directory or `pyproject.toml` exists anywhere on the filesystem; and the jsonschema pin.
  - `tests/infra/test_oracle_isolation.sh` shows that the check fails when `src/` is mounted under `/oracle`, or when the package is mounted into site-packages.
  - U9 adds the walk by content (an image manifest, as in streaming KTD57) and the differential check.
- KTD15. **Compose-check adaptations** (`scripts/check_compose.py`, from streaming).
  - Services and budget:
    - dev and the oracle both run as the host user in the `tools` profile.
    - The checked combinations are `dev`, `oracle` and `tools` (both together: 1.20 CPUs, 1536 MiB).
    - The running total over every `jobs.team=dc` container is inclusive at 3.00 CPUs and 5120 MiB.
  - Mounts, ports and resources:
    - Only dev may bind the repo root. Any other service binding it, or a directory above it, fails `repo_mount`.
    - Published ports are not allowed: `ports` is outside the allowlist, and running `PortBindings` fail `port_published`.
    - No external volume or network is allowed.
  - Negatives: eleven are required, each rendered from `tests/infra/negative/<reason>.yaml`:
    - bind_outside_repo, cap_add, docker_socket, host_network, oracle_mounts, over_budget;
    - privileged, repo_mount, swap_not_capped, unlabelled, user_mismatch.
  - Restarts: no stack is long-lived, so there is no identity baseline. Any `RestartCount` fails `container_restarted`.
  - Unreadable facts exit 2 and name the file and the error type, never the content.
- KTD16. **The teardown is proven.**
  - `run_project.sh down` tears down through `scripts/lib_teardown.sh` in three steps. It stops every container labelled with the project, including one-offs that `down` leaves running. It then runs `down -v --remove-orphans`. Finally it fails unless no container, network or volume of the project is left.
  - The last line of `docs/evidence/raw/teardown-<project>.log` is the teardown proof.
  - If ownership cannot be confirmed, for example because a docker call failed, `down` refuses with exit 3.
- KTD17. **errexit and controls.**
  - Make recipes run under `bash -euo pipefail -O inherit_errexit`.
  - `tests/infra/test_errexit.sh` fails one chosen docker or git call in each of `docker_facts.sh`, `run_exclusive.sh`, `run_project.sh down` and `lib_teardown.sh`, and each case has a control that passes.
  - `scripts/m0_controls.sh` runs mutation controls in a marked scratch clone of HEAD (`scripts/controls.sh`, `scripts/scratch.sh`). Each mutation must fail its guarding test at the assertion under test.
  - Shell mutations go through `host_control` with `ERREXIT_SOURCE` pointing at the clone.
- KTD18. **Evidence headers record the pins as the run sees them.** `scripts/evidence.py header` adds the pinned base image, the SHA-256 of both lock files and the versions the dev process imports for jsonschema, ruamel.yaml, pytest, build and hatchling. With `--expect-limits 1.00 1280` (as `make ci` runs it inside dev) it also reads this container's cgroup v2 `memory.max`, `memory.swap.max` and `cpu.max` and fails unless they are exactly 1280 MiB, 0 and 1.00 CPU, so the header proves in-run that dev is capped with no swap. Errors from `env-check` never echo the time zone or locale value they rejected.

M1 decisions (implementer, autonomous, 2026-10-14):

- KTD19. **The subset is one table in code.**
  - `src/data_contracts/subset.py` maps every JSON Schema 2020-12 keyword to a category (compared, review, annotation, unsupported, rejected) and to where it may appear (root, property).
  - Any keyword not in the table is rejected as unknown, so a misspelling is an error. `x-*` extensions are review.
  - `format` is review: it is not asserted, and any change needs review.
  - `$id` is allowed only at the root.
  - An untyped `enum` or `const` takes its members' types. A bool member is boolean, never integer.
  - Draft-07 and 2019-09 spellings (`definitions`, `dependencies`, `$recursiveRef`) and OpenAPI's `nullable` are rejected.
  - The table in `docs/supported-subset.md` is rendered from this module by `scripts/render_subset_doc.py` (`make subset-doc`; renamed in M2 to `scripts/render_doc_tables.py` and `make doc-tables`, KTD27), and a drift test compares them.
  - Later units (U4, U6) take their keyword rules from this module.
- KTD20. **The feature inventory reads a vendored copy.**
  - Streaming's `contracts/booking-envelope/v1.schema.json` is copied byte for byte to `tests/vendor/streaming/`, from streaming `master` at `6ad319e`. `tests/vendor/streaming/SOURCE.md` records the source and its SHA-256.
  - `tests/test_feature_inventory.py` walks the root and every property schema: `properties`, `$defs` and an `additionalProperties` schema. Every keyword must be mapped, allowed where it appears, and analysable (compared, review or annotation).
  - The test pins the exact (location, keyword) to category table, two-sided, and it pins the recorded hash.
  - Streaming uses 17 (location, keyword) features. None of them is unsupported or rejected.
- KTD21. **Envelope format v1 details** (`docs/format.md`).
  - Identity and owner: `name` matches `^[a-z][a-z0-9_]{0,63}$`, `version` is 1 to 2^31-1, and `owner.team` matches `^[a-z0-9][a-z0-9-]{0,63}$`.
  - Classification pointers must name declared top-level properties, but not every property needs a classification.
  - `semantics` has three parts:
    - `keys`: pointer to a role (`event_identity`, `entity_identity` or `entity_revision`);
    - `money`: pointer to `{unit: minor|major, currency_field: pointer}`;
    - `timestamps`: pointer to `{meaning, timezone}`.
  - The indicator manifest is `{manifest_version: 1, indicators: [{id, description}]}`.
  - The policy file also holds the input limits (1 MiB, depth 32).
  - Streaming's example values:
    - retention is 7 days, its Kafka replay horizon;
    - the indicator ids are streaming's quality checks (`quality/evaluator.py`);
    - the semantics declare `event_id`, `booking_id` and `booking_version` as keys, `amount_minor` in minor units with `currency`, and three UTC timestamps.
- KTD22. **The examples are hand-written and checked independently of the toolkit.**
  - `tests/test_examples.py` reads them with ruamel.yaml's pure safe loader and with jsonschema directly. It checks four things:
    - `booking-v1.yaml`'s schema equals the vendored schema exactly;
    - `booking-v2.yaml` differs from v1 only by the version, an optional closed-enum `channel` and its classification;
    - the metadata is consistent with the policy and the indicator manifest;
    - each example payload gives exactly its expected (JSON Pointer, rule) errors.
  - `x-status-by-event-type` is not enforced by payload validation. A payload that breaks it is valid to the validator, and this is documented.
  - Escape-sensitive text (the `\u` escapes in the patterns) is written from pieces and checked for raw separators, as the workspace rule requires.

- KTD23. **`deprecated` is review (team lead decision, 2026-10-14).**
  - A field newly marked deprecated, or no longer marked, is a signal a consumer should see, so any difference in `deprecated` needs review. Like `x-*` and `format`, it is never validated.
  - `readOnly` and `writeOnly` stay annotation.
  - The doc table is regenerated, `test_categories_decided_by_name` pins the category, and the M1 control `deprecated-as-annotation` proves the test catches a revert.
  - From now on, test IDs are read with `make collect ARGS=...`: a `run_exclusive` dev run of `pytest --collect-only` in a run project of its own. There are no more bare `docker run` calls.

M2 decisions (implementer, autonomous, 2026-10-14):

- KTD24. **Parser details (`src/data_contracts/parser.py`, refines KTD3).**
  - **YAML comes from ruamel.yaml's event stream (`YAML(typ="safe", pure=True).parse`).** No constructor runs. The values are built here with a stack, so depth is counted on the start events and 100,000 levels fail at level 33 without recursion.
  - **Refused YAML forms:**
    - any tag, including the non-specific `!` (ruamel reports it as tag `'!'`; untagged nodes have none);
    - any anchor, alias, merge key `<<`, directive or second document.
  - **Plain scalar resolution.** Plain scalars follow the YAML 1.2 core schema, limited to JSON values. A plain scalar that YAML 1.1 reads differently is refused as `ambiguous_scalar`, not read as a string: `yes`/`no`/`on`/`off`/`y`/`n`, dates, `0o`/`0x`/`0b`, underscores, sexagesimal, a leading zero, `+1`, `.5`, `1.2.3` or `=`. A misread enum member or bound is worse than a quoting requirement.
  - **Raw line separators in YAML source.** Raw U+0085, U+2028 and U+2029 are refused anywhere in the source. ruamel.yaml folds a raw NEL in a plain scalar into a space; this was observed in the dev image. A bare CR and any YAML non-printable character are refused too.
  - **Numbers.** A number is at most 64 characters. Values with a fraction or an exponent become `Decimal`, the rest `int`; nothing becomes a float.
  - **JSON depth.** Depth is checked by a bracket scan outside strings before `json.loads`. `RecursionError` maps to the same code.
  - **Keys.** A key must not contain a lone surrogate, C0, C1, U+2028 or U+2029. In error pointers, keys are shown only when they look like a field name (`[A-Za-z0-9_.$@:+/~-]{1,64}`, RFC 6901 escaped); any other key becomes `<?>`. Values never appear in an error.
  - **Files.** A file is opened with `O_NOFOLLOW | O_NONBLOCK`. `fstat` must report a regular file, and the size is checked before and while reading. The extension chooses the parser, and a BOM is refused.
  - **File tests on both filesystems.** These tests run on the container's own filesystem and on the repo's NTFS mount. Both support FIFOs and symlinks, as verified in the dev image.
  - **Linear-time resolution (simplify review).** The first `_AMBIGUOUS` pattern had two adjacent overlapping classes (`[0-9_.]*[0-9][0-9_.]*`) and backtracked quadratically: about 140 s for a 100,000-character plain scalar, and hours inside the 1 MiB cap. It is now `(?=[0-9_.]*[0-9])[0-9_.]+`, which matches the same language. A test parses 300,000-character scalars in a child with a 10 s timeout, so a regression fails instead of hanging; an in-process time check had made the control hang for hours. The control `ambiguous-regex-backtracks` restores the old pattern to show that the test catches it.
- KTD25. **Envelope check details (`src/data_contracts/envelope.py`).**
  - **Findings.** 24 stable finding codes, each with a JSON Pointer, are sorted by (path, code) and deduplicated. Configuration errors (`indicator_manifest_missing`, `invalid_indicator_manifest`, `invalid_policy`) are exit 3, separate from findings.
  - **No cascade.** Without a usable schema (missing, or not an object), pointers are not cross-checked against fields, so one broken schema gives one finding.
  - **Schema checks.** The schema is checked in four ways:
    - the 2020-12 meta-schema, with errors reported by path only;
    - the root must be `type: object`;
    - `$schema`, if present, must be the 2020-12 URI;
    - the subset keyword table applied to every subschema (root, property, nested).
  - **What counts as an error.** Unknown and rejected keywords, and `$id`/`$schema` below the root, are errors. Unsupported keywords are not: compatibility marks them for review. `$ref` must be `#/$defs/<name>` and resolve. A `$ref` inside `$defs`, or one whose target is itself a reference, is `reference_chain`.
  - **Classifications.** A classification value that is not a string is `wrong_type`. A pointer below a top-level property never names a field.
  - **The policy file.** It is validated with these bounds: the retention domain within 1..36500, `max_bytes` up to 64 MiB, `max_depth` up to 256, and a vocabulary of unique identifiers. Duplicates in the policy and the manifest are found with sets, so a large file stays linear.
  - **The result records its policy.** `EnvelopeResult` carries the `Policy`, including `policy_version`, so the results format (M5) can publish it.
  - **Reference fixes (simplify review).** A boolean schema in `$defs` is a valid target, not a crash. A root `$defs` entry is recognised by its position (`["schema", "$defs", name]`), not by the key name `$defs`, so a property named `$defs` is not mistaken for one. Both are covered by a case and a control.
- KTD26. **The published envelope schema.**
  - `src/data_contracts/schemas/envelope.v1.json` is the structural JSON Schema of format v1.
  - A test runs every envelope case through it and through the checks. The schema must reject exactly the cases with a structural finding.
  - Cross-checks against the policy, the manifest and the payload schema belong to the checks alone.
- KTD27. **Tooling.**
  - `make pytest ARGS=...`, `make py ARGS=...` and `make collect ARGS=...` run in dev under `run_exclusive`, each in a run project of its own. Ad hoc runs use these and never a bare `docker run`.
  - `scripts/render_subset_doc.py` is renamed `scripts/render_doc_tables.py` (`make doc-tables`). It also renders the error-code table of `docs/format.md`, which a drift test checks.
  - `tests/test_no_line_splitting.py` is an AST guard. It rejects `splitlines`, `readlines`, `read_text`, `write_text` and `io.TextIOWrapper` in `src/`. It also rejects every way of opening a file in text mode: `open`, `io.open`, `codecs.open`, `Path.open` and `os.fdopen`. It shows that it finds each of those forms; `os.open` returns a descriptor and is allowed.

M2 review fixes (2026-10-14):

- KTD28. **Definitions are leaf schemas (team lead decision).**
  - Any `$ref` at or below a root `$defs` entry is `reference_chain`, wherever it sits: under `not`, `anyOf`, `items` or any other applicator. A cycle through an applicator otherwise passed the check, and `jsonschema` then recursed until `RecursionError` during payload validation; a test demonstrates this.
  - `$dynamicRef` and `$dynamicAnchor` are rejected in the subset (KTD19 table regenerated).
  - The published schema's `format_version` is `{"type": "integer", "const": 1}`, so it agrees with the checks on integral decimals. Under `const` alone, `Decimal("1")` equals 1. `version` and `retention.days` were already `type: integer`. The two-sided schema test has `format-version-decimal`, `format-version-decimal-point` and `retention-integral-decimal` cases, and `docs/format.md` says it.
- KTD29. **Further fixes from the review (implementer).**
  - **No cascades for nested structures.** A `properties` or `$defs` that is present but not an object gives one `invalid_schema`. Pointers are then not cross-checked against fields, and references are not resolved into the malformed `$defs`.
  - **One finding per pointer.** The more specific rule wins: `invalid_schema` ranks last, and otherwise `FINDING_RULES` order decides.
  - **Distinct bad keys stay distinct.** A key segment that is not shown is `<?N>`, N its 1-based position in its object, in the parser and in every envelope path, including meta-schema error paths. So two bad keys never collapse into one finding.
  - **One adversarial corpus over every envelope pattern.** The corpus is NEL, U+2028, U+2029, C1 (0x80, 0x9F), DEL, NUL, TAB, LF and CR, at the start, middle and end of a valid value. It runs against each pattern: name, team, identifier, pointer, timezone and free-text meaning. Each check must reject every case in Python and in the matching pattern of `envelope.v1.json`.
  - **An exponent cap.** A number whose adjusted exponent is beyond ±1000 is `number_out_of_range` (exit 3). A 64-character literal can still name `10**999999999`.

M3 decisions (implementer, autonomous, 2026-10-14):

- KTD30. **Sample validation details (`src/data_contracts/payloads.py`).**
  - **The precondition.** `check_samples(schema, directory)` expects a schema that has passed the envelope checks; the CLI (M5) runs those first.
  - **Reading samples.** Samples are read by the M2 parser with the policy's limits. They are validated by `Draft202012Validator` with no format checker, so `format` is not asserted.
  - **Numbers.** A number written with a fraction or an exponent is an exact `Decimal` and never matches `type: integer`; this is consistent with KTD28. JSON Schema would count `1.0` as an integer. The stricter reading matches streaming, which refuses non-integer forms while parsing.
  - **Findings.**
    - Each finding is (sample, path, code, rule), sorted. The codes are `sample_invalid` (rule: the keyword), `sample_unreadable` (rule: the parser's code) and `sample_not_json_or_yaml`.
    - `required` and `additionalProperties: false` give field-level paths: each missing or unexpected field, not the parent object. An unexpected key that is not a field name is shown as `<?N>`.
    - There is one finding per (path, rule).
  - **Sample IDs.** A sample ID is the path relative to the samples directory, with every character outside printable ASCII escaped. Symlinks are not followed: a symlinked file or directory is `sample_unreadable` (`symlink`). Files that are not samples are reported, never skipped.
  - **Configuration errors (exit 3).** These are `samples_not_a_directory`, `samples_unreadable`, `no_samples` and `too_many_samples` (more than 10,000 files).
  - **Verbose mode (R6).** It adds the value, rendered JSON-like with everything outside printable ASCII escaped and cut at 120 characters. By default no value is kept, so none can reach output.
  - **R7.** `unsupported` lists the schema pointers payload validation checks but the compatibility subset does not: unsupported keywords, keywords outside their places, and non-scalar property types. Only the outermost one is listed.
  - **One code table.** `src/data_contracts/codes.py` holds every code (input, configuration, envelope finding, sample finding), and `docs/format.md` renders it. A test checks that no code is defined twice.
- KTD31. **DoS-style samples are tested in a child with a timeout.**
  - The cases are: a 1 MiB sample with 80,000 unknown fields, a 1 MiB string against the id pattern, 10,000 samples, and depth 100,000. Each runs in a child process with a timeout, so a regression fails instead of hanging. The control `quadratic-ordinals` proves this.
  - **Open question for the team lead: contract patterns.** A contract's own `pattern` runs in Python's `re`, which has no timeout. A catastrophically backtracking pattern written by a contract author, such as `^(a+)+$`, can stall payload validation on a crafted sample. M3 does not guard against this. Contract changes are reviewed content in the consuming repository. A guard (validation in a child with a deadline, or a pattern lint) can be added if wanted.

- KTD32. **Fixes from the M3 simplify review (implementer).**
  - **Ordinals once per object.** `with_ordinals` memoises each object's `{key: ordinal}` per payload. It had cost O(width) per error: about 14 s for one sample whose 40,000 extra keys each fail an `additionalProperties` schema.
  - **`required` expanded once.** Each `required` or `additionalProperties` application is expanded once. jsonschema yields one error per missing name, and each had re-expanded the whole list: about 56 s for 20,000 names.
  - **Verbose rendering stops early.** It stops once past 120 characters, with byte-identical output. A test checks it against an independent full renderer.
  - **`patternProperties` patterns are compiled once.**
  - **Non-regular entries are judged before the extension.** A symlink or FIFO is `sample_unreadable` whatever its name. The extension rule is the parser's own (`kind_of`), so a file named `.json` is not a sample.
  - **Missing fields stay distinct.** A missing field that is not field-like is shown as `<?N>`, N its position in `required`, so two such fields never collapse.
  - **The directory walk is bounded.** It counts directories too (at most 2 × `MAX_SAMPLES` entries) and lists lazily. An unlistable entry is `samples_unreadable`.
  - **Patterns must compile.** A new envelope finding, `invalid_pattern`, reports a `pattern` or `patternProperties` key that does not compile in Python's `re`, so validation can never crash on one.
  - **Tests and controls.** DoS tests (each in a child with a timeout) cover the two quadratic cases and huge verbose values. There is a control for each fix. `make m1-controls` was repaired: it still named the moved expectation file.
  - **No stale control targets.** `tests/infra/test_control_targets.sh` (in `test-host`) parses every controls script with bash and fails unless each control's target text occurs exactly once in its file. Two M3 controls and the moved M1 file were stale before it existed.

KTD31 round (2026-10-14):

- KTD33. **Sample validation is bounded (team lead decision; supersedes KTD31's open question).**
  - **The worker.** One validation worker is started with `forkserver`, with `data_contracts.payloads` preloaded. It receives the schema once, sets `RLIMIT_AS` to `validation.worker_memory_mib`, and reads, parses and validates each sample. Only `(sample ID, finding rows)` crosses back.
  - **Per-sample deadline.** The parent waits at most `validation.sample_deadline_ms` per sample (default 2000). On a miss it kills the worker, records `sample_validation_timeout` (rule: the deadline in ms), and starts a fresh worker only when another sample needs it.
  - **Total deadline.** All samples share `validation.total_deadline_ms` (default 600000), counted from the first worker being ready, so start-up is not charged against a sample. Once it is spent, each remaining sample is `sample_not_checked` (rule: the total deadline in ms). This includes a sample whose wait the total cut short.
  - **Aborted workers.** A worker that raises any exception on a sample (for example `RecursionError` or `MemoryError`) gives `sample_validation_aborted`, with the exception's type name as the rule and never its message. One that dies gives the same code with rule `worker_exit` (or `protocol` for an answer of the wrong shape), and a fresh worker takes the remaining samples (KTD37).
  - **Decision.** These three outcomes make the decision `review_required` (exit 2, per R14), never valid. Any invalid, unreadable or non-sample file still makes it `invalid` (exit 1).
  - **Recorded in the result.** The policy gains a `validation` block with bounds. Both deadlines and a notice that the outcome is deadline- and host-dependent are recorded in each result.
  - **Not done.** The optional nested-quantifier lint was not added; the deadline makes it unnecessary for safety.
- KTD34. **`enum` and `const` are typed by written form (team lead P3; implementer's choice of "type strictly").**
  - Payload validation uses `jsonschema`'s 2020-12 validator, extended with an `enum` and a `const` whose equality (`payloads.same_value`) never equates an int with a Decimal, or a bool with a number. Decimals compare by value, and containers member by member.
  - So `1.0` does not match `const: 1`, consistent with `type: integer` (KTD28, KTD30).
  - For M4, this means compatibility types every value by its Python type: `int` is integer, `Decimal` is number. An untyped enum's members carry their own types, and no integral decimal is ever treated as an integer.

M4 decisions (implementer, autonomous, 2026-10-14):

- KTD35. **Model and evaluator details (U6, U7, U8; refines KTD4-KTD7).**
  - **Kinds.** Values are typed by kind: `null`, `boolean`, `int`, `decimal` and `string`, plus opaque `object` and `array`. `number` is `int` and `decimal` (KTD34). An untyped, unconstrained property admits every kind.
  - **What the model keeps.**
    - The model inlines `#/$defs` references.
    - `const` becomes a one-member enum, and enum members outside a `type` are dropped. With both `enum` and `const`, the members are their intersection (KTD37).
    - The review keywords are kept: `pattern`, `format`, `deprecated` and `x-*`.
    - These become markers: unsupported keywords, keywords outside their places, a non-scalar `type` or enum member, and `$ref` with non-annotation siblings.
    - A broken or chained reference, and a rejected or unknown keyword, raise `ModelError` (defence in depth; the envelope checks report them first).
  - **Keys and domains.**
    - The keys are every property either side declares or requires, plus `*` (path `/*`) for every undeclared name.
    - Each domain is a set per kind: enum members, an integer interval, a decimal interval, a string length interval (with the unchanged pattern), or opaque. Integer bounds are normalised: `exclusiveMinimum` 0 is `minimum` 1, and a decimal bound is rounded inward.
  - **Short-circuits to review.**
    - Markers at the root make the whole comparison review: `patternProperties` and similar constrain every key.
    - Markers at a key make that key review (`unsupported`, rule: the schema pointer).
    - A key declared on both sides is review on a change of declared type (R12; a nullability-only change is structural), pattern, format, extensions or `deprecated`.
    - A pattern that takes part in a containment the evaluator cannot decide is review (`pattern_undecidable`, KTD37): a new or different pattern on the new side of any key, tightened length bounds under an unchanged pattern, and a patterned old string against an enum. Relaxed bounds under an unchanged pattern stay compatible. When `pattern_changed` is already reported for the key, `pattern_undecidable` is not repeated.
    - A required old key with an empty domain gives `contradictory_old` for the whole comparison, with no per-key findings.
  - **Incompatible codes.** The codes are `required_added`, `field_removed`, `open_value_excluded`, `unknown_field_excluded`, `kind_removed`, `enum_contracted` and `bound_tightened`. The reason depends on where the key is declared.
  - **Witnesses.**
    - The witness value is searched in kind order: int, decimal, string, boolean, null, object, array. So AE1's witness is numeric.
    - Within a kind, the old boundary value comes first. When the old side is unbounded, the value is one past the new bound.
    - Decimal witnesses keep a fraction (`2.0`) so they stay decimals when written out.
    - Each required key gets a value: the first sample whose value lies in the old domain, otherwise a minimal value. A patterned key with no sample gives `witness_unavailable`, and the decision stays `incompatible`.
    - Every witness is checked with the strict validator under old (valid) and new (invalid). A failure is `witness_inconsistent`, which makes the decision `error`.
  - **The decision** is `worst()` over error > incompatible > review_required > compatible, mapped to exit codes 3, 1, 2 and 0 (R14).
  - **Metadata (`policies.py`).**
    - Semantics changes are review: key roles, money units and timestamp meaning, added, removed or changed. A name change is review too.
    - Classification, retention, indicator and owner changes are metadata findings and never change the decision.
    - `compatibility.compare(old, new)` keeps the structural result and the metadata findings apart, and combines their decisions.

- KTD36. **The matrix and the oracle (U9; refines KTD8, meets the U9 exit criterion).**
  - **The matrix.** `tests/compatibility-matrix/matrix.json` holds 58 hand-written rows (17 compatible, 24 incompatible, 17 review; 100 after KTD38), schema-level and envelope-level.
    - They cover every row of the requirement doc's change table plus the Risks edges: type, nullability, pattern/format/extension, contradictory domains, the unknown-field policy and witness construction.
    - Overall they hold accepted, rejected and review cases.
    - `tests/compatibility/test_matrix.py` checks the evaluator against each row (decision, the set of (path, code), metadata, the witness key) and checks every witness independently. Every row is a valid contract pair.
    - `scripts/matrix_report.py` publishes counts by category, expected against observed.
  - **The evaluator's record.** `scripts/evaluate_matrix.py` (`make matrix`) writes what the evaluator decided to `tests/compatibility-matrix/evaluated.json`, through the canonical writer (`jsonout.py`; decimals keep their fraction). A drift test compares it byte for byte. The oracle reads this file, never the evaluator's code.
  - **The differential (`oracle/differential.py`).** It uses the standard library and jsonschema only, with its own strict `enum`/`const` (KTD34).
    - Payloads come from a pool drawn from both schemas: members, values at and around every bound and length, a few of each kind, and the samples. They are formed by one-key variations of a valid base, and by 25 seeded random payloads per seed for seeds 1-20.
    - Any old-valid payload the new schema rejects is a counterexample, reported as `row: counterexample at /key`. This applies to a row the evaluator, or the matrix, calls compatible.
    - Every recorded witness must be valid under old and invalid under new.
    - The three planted evaluator errors are made in a scratch clone. `evaluated.json` is regenerated there and the clone's oracle is run, through `clone_control` in `scripts/controls.sh`. The oracle reports each one at its key: enum contraction treated as compatible (h1, `/c`), a missing integer bound check (j1, `/n`) and `additionalProperties: true` ignored (b1, `/note`).
  - **The walk by content (`oracle/check.py`).**
    - The oracle image build writes `/opt/oracle-image.json` with `oracle/manifest.py`, the same walk and record format `check.py` uses at run time: every file's SHA-256, size, mode and owner, every directory's mode and owner, and every symlink's target. Exactly `/proc`, `/sys` and `/dev` are not walked (`/sysdata` is). A directory the runtime user cannot list must be in the manifest.
    - Outside `/oracle`, each file must match its entry. A root-only file the runtime user cannot read is compared by size, mode and owner. Only Docker's own run-time files are exempt: `/etc/hosts`, `/etc/hostname`, `/etc/resolv.conf`, `/etc/mtab`, `/.dockerenv` and `docker-init`.
    - Under `/oracle` only `bin/{check.py,differential.py,manifest.py,README.md}` and `matrix/{matrix.json,evaluated.json}` may exist, each matrix document with its version field. The matrix README moved to `oracle/README.md`.
    - The M0 name checks remain as a second layer.
    - `tests/infra/test_oracle_isolation.sh` shows each case failing. A `src/` module renamed inside `/oracle` fails as `unexpected_in_oracle`. Renamed outside, it fails as `not_in_image`, and only the walk sees it. Put in place of an image file, it fails as `changed`.
    - Four controls weaken the walk, and each makes its case fail (the fourth skips every path that merely starts with `/sys`).

- KTD37. **Soundness fixes from the M4 simplify review (implementer, 2026-10-14).** The review found cases the evaluator called compatible without a proof. Each fix has a test and a mutation control (`scripts/m3_controls.sh`, `scripts/m4_controls.sh`).
  - **Patterns.** A new or different pattern on the new side of any key is `pattern_undecidable` (review), on declared and undeclared keys alike: an open object gaining a patterned property, or a key removed under a patterned `additionalProperties`, is never compatible. It replaces `pattern_bounds_changed`. Other kinds the key admits are checked first, so an integer witness still makes it incompatible.
  - **Review does not hide a break.** The review codes of a key are reported, and the key's containment is still decided. A narrowing type change (number to integer) is incompatible with a witness, and `type_changed` is reported beside it.
  - **enum and const together** admit their intersection, not the last one written.
  - **Exact enum checks.** A decimal interval is within a finite enum only when it is a single point that is a member. A string length range is within an enum only when it admits only the empty string and the enum has it. The candidate strings go past `z` (to non-ASCII letters), so an enum of every one-letter string still gives a witness.
  - **Extension values keep their kind.** Canonical text comes from `jsonout.dumps`, so `x-scale: 1.0` and `x-scale: "1.0"` differ.
  - **Speed.** Identical specs are skipped when absence is no less allowed; domains are cached per side and key; witness base values come from one pass over the samples; validators are built on first use. Strict `enum` membership in payload validation is an index lookup: five fields sharing a 50,000-member enum, against 2,000 samples, run in a child under a 10 s limit (about 1 s with the index; a linear scan misses the limit).
  - **Worker.** A worker that died on a sample is replaced for the remaining samples, and any exception in it is that sample's `sample_validation_aborted`. The total deadline counts a replacement's start-up.
  - **Oracle.** `oracle/manifest.py` is shared by the image build and `check.py`. The pool gains non-ASCII strings, strings past every enum letter, and decimal midpoints. A row the matrix calls compatible for which no old-valid payload was generated is a problem, not a pass. The oracle's review codes are a constant that a dev test checks against `compatibility.REVIEW`.
  - **Not applied.** A `Failure` dataclass for the evaluator's (reason, value) pairs, and reuse of the integer-pair helper: both were judged churn. The optional nested-quantifier lint is still not added.

- KTD38. **M4 review fixes (team lead, after rev-dc's review; 2026-10-14).**
  - **Boolean definitions.** `$ref` is resolved before `true`/`false` is handled, so `$defs: {d: true}` is every value and `{d: false}` none (a `$ref` sibling is still a marker). Before, a reference to a boolean definition crashed the model.
  - **Internal errors.** An unexpected exception in `compare_schemas` or the metadata comparison is never raised to the caller: it is one finding, `internal_error` at `""`, whose rule is the exception's type name only (never its message), with decision `error` and exit 3. An uncaught exception would end a Python process with exit 1, the incompatible class. **For M5:** the CLI's `main` maps any exception that reaches it to the same exit 3 and type-name-only message.
  - **Witnesses read back.** A reported witness, written with `jsonout`, must read back through the toolkit's own JSON reader as the same payload; otherwise the finding says `witness_unavailable`. A decimal witness keeps its exponent form (`1E+400` is never expanded to 401 digits, which the reader refuses as `number_too_long`), and among the failing kinds the first whose witness value fits the reader's 64-character number limit is chosen (a `number` bound of `1E+400` gives the decimal witness, not a 401-digit integer).
  - **The oracle confirms breaks independently.** For every row the matrix calls incompatible, except the one that declares `witness_unavailable` (w1), the oracle's own pool must produce an old-valid, new-invalid payload. For every review and incompatible row, the class of the recorded codes (structural codes and metadata review codes, both written out in the oracle and compared with the toolkit's by a dev test) must be the class the matrix expects. A minimal base payload (each required key set to the first pool value its own property schema accepts) is built when the samples and random payloads give none.
  - **Oracle self-hardening.** `check.py` fails unless Python runs with `-I`, no `PYTHON*` variable differs from the image's own (recorded at build time in `/opt/oracle-env.json`, which the manifest covers; names are reported, never values), and `/proc/self/mountinfo` shows exactly the expected mounts: outside `/proc`, `/sys` and `/dev` only `/`, Docker's `/etc` files, docker-init and the two read-only `/oracle` mounts; inside those trees only kernel and memory filesystems. So a host directory mounted under `/dev/shm`, which the walk skips, is caught.
  - **Matrix coverage.** 100 rows (20 compatible, 34 incompatible, 46 review): six `$defs`/`$ref` rows (including `true` and `false` definitions and a `$ref` with a sibling), one review row per unsupported keyword (28, `kw-<keyword>`), and more raised-`minLength`, tightened `maxLength`/`maximum`/`exclusiveMaximum` and null-removal rows. A test checks that every compared, review or unsupported keyword of `subset.KEYWORDS` appears in some row. The 28 keyword rows were typed as one (keyword, value) list and expanded into the matrix's row format by a one-off text edit; the rows themselves are the hand-written record, and `test_every_unsupported_keyword_has_its_own_review_row` checks each.
  - **Controls.** Planted evaluator errors for `maxLength`, null removal, `required_added` and an upper bound, each reported by the oracle as a counterexample; a dropped `unsupported` code, reported as a code-class mismatch; a wrong incompatible expectation in the matrix, reported as "no counterexample"; and three weakenings of the self-hardening, each failing its isolation case.
  - **Run projects.** `check-compose`, `test-py`, `test-host`, `oracle-check` and `evidence-header` run in run projects of their own when called alone (their `*-steps` targets are what `make ci` runs), so no network of the interactive project is left behind. `make lock` stays a single `docker run --rm` (no compose project). The leftover `dc-data-contracts-toolkit_default` network was this implementer's (a standalone `make test-py`) and was removed.

M5 decisions (implementer, autonomous, 2026-10-14):

- KTD39. **CLI, result v1 and the gate (U10; refines KTD9, KTD10).**
  - **Commands.** `validate`, `check-samples` and `compatibility`, each with `--policy`, `--format human|json` and `--output`. `check-samples` and `compatibility` run the envelope checks first: an invalid envelope makes the decision `invalid` (exit 1) and nothing else runs. `compatibility --samples DIR` takes old payloads for witnesses only; an unreadable one is listed in `details.samples_ignored`, never a verdict. `--direction` accepts only `old-producer-to-new-consumer`.
  - **Exit codes never come from Python.** argparse's `error` raises instead of exiting 2: a bad command line prints one fixed `usage_error` line (no argument echoed) and exits 3. Any exception from a run becomes `internal_error` with the type name only (KTD38), exit 3; `--help` stays exit 0.
  - **The result object.** Keys: `result_version`, `operation`, `direction`, `decision`, `exit_code`, `findings`, `witnesses`, `input_hashes`, `tool_version`, `policy_version`, `notices`, `details`. Each finding has all of `code`, `severity`, `path`, `explanation`, `rule`, `input`, `sample`, `value`, `witness_id` (null when absent), sorted by (path, code, sample, input, rule). Witnesses are a map `w1`, `w2`, ... numbered after sorting (the doc's "optional witness ID"). `exit_code` is in the result so a reader can cross-check the process's exit code. `result.v1.json` ties decision to exit code and operation to direction, and `finish()` validates every result before it is printed or written.
  - **Input hashes by role.** `sha256:` of the raw bytes each input actually read, keyed `contract`/`old`/`new`/`policy`/`indicators`, and per sample ID under `samples`. Sample digests come from the validation worker, from the same bytes it parsed (the worker answer is now `(sample, digest, rows)`), so a file changed between listing and reading is hashed as read.
  - **Redaction (R6).** A witness built while `--samples` was given may hold sample values, so without `--verbose` it is `null` (its finding keeps the `witness_id`) and a notice says why. Witnesses built without samples hold only values the evaluator constructed and are shown.
  - **Human output** is rendered from the same object: a `decision:` line and one `finding:` line per finding, so a test reads both formats back and compares decision and codes on every matrix row. Every input string passes `_printable` (non-printable-ASCII to `\uXXXX`, backslashes kept, as these strings were escaped where they were made).
  - **`--output`** writes JSON through `mkstemp` in the target directory, fsync, `os.replace`, then fsyncs the directory. On failure the temporary file (ours) is removed and the result becomes `output_unwritable`, exit 3; stdout still gets the (error) result.
  - **The gate** (`data_contracts/gate.py`, console script `data-contract-gate`) imports the standard library only (an AST test) and runs from a copy. It refuses duplicate keys (a duplicated `decision` would otherwise read as the last one), NaN, non-UTF-8, more than 64 MiB, any `result_version` but the integer 1, unknown keys, a decision not of the operation, an `exit_code` not of the decision, `--exit-code` disagreeing with `exit_code`, and a passing decision carrying a blocking finding. It passes only `valid` and `compatible`. Any exception, interrupts included, is a fail (exit 1).
  - **The consumer CI script** (`examples/ci-consumer/contract-gate.sh`) runs each step as `set +e; ( set -e; ... ); rc=$?; set -e`, gates each result with the command's exit code, runs every step, and exits 0 only if all passed. `tests/cli/test_ci_gate.py` puts a counting shim on `PATH` and fails each call in turn (exit 7, killed, or exit 0 without a passing result); the script must exit nonzero every time.
  - **Version.** `data_contracts.__version__` is the tool version in results; a test keeps it equal to `pyproject.toml`'s version field.
  - **Simplify review (three sub-reviewers).** Applied:
    - `Result` derives its direction from the operation.
    - One packaged-schema loader (`envelope.packaged_schema`) is shared by the envelope and result schemas.
    - `results.hash_text` writes every `sha256:` value.
    - The result validator is built once (`functools.cache`).
    - `--indicators` is declared once for all three commands.
    - `Result.error` takes `input_name` and `rule` by keyword only.
    - The `--samples` loop has no exception used for control flow.
    - The human finding line is assembled plainly.
    - The placeholder digest in `check_samples` is gone.

    Skipped:
    - Constants for decision and operation strings: they match the schema's enums, so this would be churn.
    - A shared sample-reading helper for the worker and `--samples`: their error handling differs (the worker needs the unsupported-extension distinction).
    - Lazy imports for `validate`: they save tens of milliseconds.
    - Replaying recorded command outputs in `test_ci_gate.py`: real runs are the point of that test.
    - A shared escape-formatting helper: `_printable` and `payloads.escape` deliberately differ on backslashes.
    - Building `results.EXIT_CODES` from `compatibility.EXIT_CODES`: the explicit table is clearer.
    - Replacing `current_input` with a context manager: it works, and the refactor touches every step.

- KTD40. **M5 review P3s (team lead, 2026-10-14).**
  - **The gate checks the step.** `--operation NAME` refuses a result of another operation, and `--input ROLE=FILE` (repeatable; roles `contract`, `old`, `new`, `policy`, `indicators`) refuses a result whose input hash for ROLE is not the SHA-256 of FILE. `contract-gate.sh` passes both for every step, so a passing result of another step or of other contract files cannot pass for this one. Arguments are parsed by hand (argparse would exit 2 and echo the value); a repeated, unknown or empty option is a fail.
  - **Exit 0-3 unconditionally.** `cli.main` wraps argument parsing, the run, result building and output in a last resort: any `BaseException` except `SystemExit(0)` (`--help`) prints one fixed line, `data-contract: internal_error: no result could be built or written (exit 3)`, and returns 3.

M6 decisions (implementer, autonomous, 2026-10-14):

- KTD41. **The release: wheel, smoke test, benchmark and streaming integration (U11, U12; refines KTD11, KTD12).**
  - **No network, proven.**
    - The wheel is built in a `builder` compose service. It is dev's image (same build target and tag), capped like dev, mounts only the repo, has profile `build`, and sets `network_mode: none`.
    - `scripts/check_compose.py` accepts `network_mode` only as `none`, and only for the builder. Any other value, or `none` on another service, still fails. A test pins the builder's config.
    - Each build first checks, inside the run, that the only interface is `lo` and that a connection to an outside address fails. The report records both.
  - **Two builds, one hash.** `make wheel` (`scripts/build_wheel.sh`) exports HEAD twice: with `git archive`, and from a fresh `git clone --no-local`.
    - Each export is copied into the container's own `/tmp`, because the workspace mount is NTFS, which keeps no file modes. There the modes are normalised to 644/755 and the umask to 022.
    - Each export is then built with `python -m build --wheel --no-isolation`, with `PIP_NO_INDEX=1`.
    - The two wheels must be byte-identical before one is copied to `dist/`. The report goes to `docs/evidence/raw/m6/wheel-<stamp>.json`.
  - **SOURCE_DATE_EPOCH** is the commit time of the last commit touching `src/` or `pyproject.toml`, not of HEAD. A later commit that changes only docs or tests rebuilds the same bytes, so a consumer's pinned hash stays valid.
  - **The wheel's name** is `data_contracts_toolkit-0.1.0-py3-none-any.whl`. The distribution is `data-contracts-toolkit`, normalised; the plan's `data_contracts-0.1.0` named the import package. Console scripts: `data-contract`, `data-contract-gate`.
  - **Clean venv** (`make wheel-smoke`, `scripts/wheel_smoke.py`). The runtime dependencies come by hash from the new `requirements-runtime.lock`, compiled by `make lock` from `requirements-runtime.in`; the other two locks were unchanged by the regeneration. The wheel comes by its SHA-256, and a copy with one byte added is refused by the same hash.
    - The smoke test runs from outside the checkout.
    - It checks that the imported package is the venv's.
    - It runs every example and the consumer CI script with their expected exit codes.
  - **The consumer script** takes `--indicators MANIFEST`, passed to every step and to the gate as `--input indicators=...`.
  - **Benchmark** (`make bench`, `scripts/bench.py`).
    - Sets: small (10 fields plus `id`, 50 samples, 20 runs) and large (200 plus `id`, 2,000 samples, 5 runs), generated from fixed seeds into the container's `/tmp`. Every fifth sample has one wrongly typed value.
    - Each operation runs in process through `cli.main`.
    - The report gives min, median, inclusive nearest-rank p90 and max per operation, with the versions, the CPU limit, the sizes and a SHA-256 of the generated inputs. A test shows the same seed gives the same digest.
    - There is no throughput target.
  - **Release checklist.** `docs/evidence/release-checklist.md` maps R1-R19 and X1-X4. `tests/test_release_checklist.py` is two-sided: it checks for missing, extra and duplicate IDs, statuses, evidence links, and that each ID keeps its pinned status (X4 pending, every other row passed). It also checks the requirement IDs against the plan.
  - **Streaming integration** (its KTD77, branch `feat/v0.1.1-contracts` from `master`, never `master`). Deviations from U12's file list:
    - The toolkit is pinned in a separate `requirements-contracts.lock`, constrained by streaming's `requirements.lock` and installed only into dev, so the runtime images are unchanged.
    - The released contract is kept as `contracts/booking-event.baseline.contract.yaml`, with `contracts/quality-indicators.yaml` and `contracts/contract-samples/` beside it.
    - The test is `tests/python/test_data_contract.py`, because pytest runs in dev, where the wheel is installed.
    - The samples are stored as `.yaml` (JSON text), because streaming's fixture manifest hashes every JSON file under `contracts/`.
  - **Simplify review (three sub-reviewers, findings in files).** Applied:
    - The running-container check now allows `NetworkMode: none` only for the builder's service, as the config check does; a test covers both sides.
    - The fresh clone is `--no-checkout`.
    - The smoke test's checks have explicit keys and a `gated` flag instead of parsing their names.
    - The benchmark lists its integer fields once and takes the median from `statistics`; the generated bytes are unchanged.
    - The checklist rows are parsed once.
    - In streaming: the Makefile comment order, and the script's own name in its usage text.

    Skipped:
    - A YAML anchor shared by dev and the builder: the rendered config is what the checks read, and two explicit blocks are clearer.
    - A bind-mounted install in streaming's Dockerfile: the wheel is 50 KB.
  - **Verification pass (implementer, 2026-10-18).** A second simplify read of the M6 scripts found nothing to change; `src/` and `pyproject.toml` stay untouched so the wheel hash pinned by streaming (`9abb3144...c102e8`) holds. `make ci FACTS=<dir>` must be given a directory that does not exist yet. Streaming's `docs/evidence/v0.1.1.md` was missing at first and is now on its branch (`9e7c0f3`).
  - **Release review round (implementer, 2026-10-18).** Evidence-only fixes; `src/` and `pyproject.toml` stay unchanged so the wheel hash holds. The control logs committed as evidence are the full `log:` files of `run_exclusive.sh` (its `tail -n 15` is only the console echo and was the cause of the truncated m2-m5 logs, because the earlier copy was taken from the console); `m6.md` counts controls from them. The checklist test pins every ID's status, and `m0-controls` joined the M6 evidence run.
  - **Follow-ups for v0.1.1 of the toolkit (deferred, they change `src/`, so a new wheel hash and a new streaming pin):** (a) bind the samples set in the gate (`INPUT_ROLES` has no `samples` role, so a check-samples result is bound to the contract and indicators but not to which samples were checked; the script writes fresh results, so the risk is low); (b) record `requirements-runtime.lock` in the evidence header's lock hashes (`scripts/evidence.py` is outside `src/`, but the header test and every earlier header format would change, and the smoke report already carries the installed set). Both were left out to keep the released wheel and its pin unchanged.
    - Caching or replaying the gate runs in tests: real runs are the point.
    - A shared JSON-report helper for the scripts: they differ in encoding.

### High-Level Technical Design

```mermaid
flowchart TB
  IN[contract YAML/JSON, samples, indicators, policy] --> P[parser: safe YAML 1.2 / JSON, Decimal, caps]
  P --> E[envelope checks: keys, owner, version, classifications, retention, indicators]
  E --> V[payload validator: jsonschema 2020-12]
  E --> N[normaliser: inline local $defs, FieldSpec model, Unsupported markers]
  N --> C[evaluator: per-key Old(K) subset New(K), witnesses]
  E --> PO[policies: semantics, classification, retention diffs]
  C --> R[result v1: decision lattice, sorted findings, hashes]
  PO --> R
  V --> R
  R --> O[human + JSON output, exit code, atomic --output]
  O --> G[gate.py in consumer CI: fail closed]
```

Per-key decision (directional; KTD5):

```text
for K in keys(old) ∪ keys(new) ∪ {*unknown*}:
    if unsupported(old, K) or unsupported(new, K) or pattern/x-* differ: review(K)
    elif Old(K) is empty and K required in old:                        finding contradictory_old
    elif not Old(K) ⊆ New(K):                                          incompatible(K, witness ∈ Old(K) \ New(K))
decision = worst(structural, policy findings)
```

### Output Structure

```text
data-contracts-toolkit/
  Dockerfile  compose.yaml  Makefile  pyproject.toml  requirements.lock  README.md
  src/data_contracts/  parser.py envelope.py model.py payloads.py compatibility.py
                       policies.py results.py gate.py cli.py schemas/{envelope.v1.json,result.v1.json}
  policy/default.policy.yaml
  examples/  booking-v1.yaml booking-v2.yaml indicators.yaml payloads/ ci-consumer/
  oracle/    differential generator (standard library + jsonschema only)
  tests/     parser/ envelopes/ payloads/ compatibility-matrix/ differential/ cli/ integration/ infra/
  scripts/   check_compose.py docker_facts.sh run_project.sh lib_teardown.sh
  docs/      format.md compatibility-direction.md supported-subset.md integration.md decisions/ evidence/ plans/
```

### Assumptions

These were inferred without the user and stay labelled until reviewed:
- The streaming booking schema's features are the full M1 field list. M1 confirms this by extraction, and anything else found there becomes either a subset addition with fixtures or a review rule.
- The `oracle` service may install `jsonschema`, because its isolation is from this package's code, not from the validator, and the differential check needs a validator.
- A 1 MiB input cap and depth 32 are ample for real contracts. Both are configurable in policy and recorded in each result.
- Performance sets are 50 and 5,000 properties, and 100 and 10,000 samples, seeded.

### Risks

| Risk | Mitigation |
|---|---|
| The per-key model misses a cross-field interaction | The subset excludes cross-field keywords, any such keyword is `Unsupported`, and the differential check probes it |
| Exclusive versus inclusive bounds and integer-versus-number edge cases (for example `exclusiveMinimum: 0` on integers equals `minimum: 1`) | The interval algebra normalises integer domains, and matrix rows cover each edge |
| ruamel.yaml's safe mode still resolves some YAML 1.2 types | Its resolver output is allowlisted to str, int, Decimal, bool, None, list and dict; other types are rejected, with a test per type |
| Streaming v0.1.1 work collides with a released repo | The streaming branch `feat/v0.1.1-contracts` only (never `master`; team lead correction, 2026-10-14), explicit pathspecs, and streaming's own `make verify` rerun as evidence |

---

## Implementation Units

| U-ID | Title | Key files | Depends on |
|---|---|---|---|
| U1 | Container, compose checks, Makefile, evidence tooling | `Dockerfile`, `compose.yaml`, `scripts/` | none |
| U2 | Contract needs from streaming, formats and examples | `docs/format.md`, `docs/supported-subset.md`, `examples/`, `policy/` | U1 |
| U3 | Safe parser | `src/data_contracts/parser.py` | U1 |
| U4 | Envelope checks | `src/data_contracts/envelope.py`, `schemas/envelope.v1.json` | U2, U3 |
| U5 | Payload validation | `src/data_contracts/payloads.py` | U4 |
| U6 | Normaliser and schema model | `src/data_contracts/model.py` | U4 |
| U7 | Compatibility evaluator and witnesses | `src/data_contracts/compatibility.py` | U6 |
| U8 | Metadata policies | `src/data_contracts/policies.py` | U4 |
| U9 | Change-category matrix and differential oracle | `tests/compatibility-matrix/`, `oracle/` | U7, U8 |
| U10 | Results, CLI, gate | `results.py`, `cli.py`, `gate.py`, `schemas/result.v1.json` | U5, U7, U8 |
| U11 | Package build, measurement, docs | `pyproject.toml`, `scripts/bench.py`, `docs/` | U9, U10 |
| U12 | Streaming integration (streaming v0.1.1) | streaming repo: `contracts/`, `vendor/`, `Makefile` | U11 |

### Milestone M0 - Toolchain

Exit: the capped dev service runs, `check_compose` passes with every negative control failing for its own reason, and pins and in-run checks are in `docs/evidence/m0.md`.

### U1. Container, compose checks, Makefile, evidence tooling

**Goal:** a reproducible toolchain that satisfies the workspace rules within the track budget.
**Requirements:** R18; KTD1, KTD2.
**Dependencies:** none.
**Files:** `Dockerfile`, `compose.yaml`, `Makefile`, `requirements.lock`, `pyproject.toml`, `scripts/check_compose.py`, `scripts/docker_facts.sh`, `scripts/run_project.sh`, `scripts/lib_teardown.sh`, `scripts/evidence.py`, `tests/infra/`, `docs/decisions/0001-toolchain-pins.md`.
**Approach:** adapt streaming's scripts, trimmed to one service plus `oracle`. Invoke scripts through interpreters (NTFS exec bit), add the invisible-character text test, and use strict bash with the errexit wrapper.
**Execution note:** configuration; prove it with smoke checks and negative controls.
**Test scenarios:**
- Rendered negatives each fail for their own reason: unlabelled, privileged, socket, over budget, uncapped swap, wrong user, bind outside repo, cap_add, host network, oracle mounts.
- The running total counts other DC containers.
- A unique project per run, and the teardown proves nothing remains.
- An errexit mutation check fails at the chosen call.
**Verification:** `make ci` on the skeleton passes, and `m0.md` records digests, limits and in-run TZ and locale.

### Milestone M1 - Contract needs (doc step 1)

Exit: a supported-field list derived from streaming's real contract, versioned envelope examples and the policy file are reviewable, and every streaming schema feature is mapped to supported, review or rejected.

### U2. Contract needs from streaming, formats and examples

**Goal:** ground the subset in the first consumer's actual contract.
**Requirements:** R1, R4, R9, R11; KTD4.
**Dependencies:** U1.
**Files:** `docs/format.md`, `docs/supported-subset.md`, `docs/compatibility-direction.md`, `examples/booking-v1.yaml`, `examples/booking-v2.yaml`, `examples/indicators.yaml`, `examples/payloads/`, `policy/default.policy.yaml`, `tests/test_feature_inventory.py`.
**Approach:** inventory every keyword used in streaming's `contracts/booking-envelope/v1.schema.json` and map each one to a subset rule. The examples are hand-written, not generated by the toolkit.
**Test scenarios:**
- The inventory test fails when the streaming schema uses a keyword absent from the mapping table. It reads a vendored copy recorded by SHA-256.
**Verification:** the docs and examples are committed, and `m1.md` lists each feature's mapping.

### Milestone M2 - Parser and envelope (doc step 2)

Exit: malformed, duplicate-key, unsafe-tag and invalid-reference fixtures fail predictably with stable codes and paths.

### U3. Safe parser

**Goal:** KTD3.
**Requirements:** R2.
**Dependencies:** U1.
**Files:** `src/data_contracts/parser.py`, `tests/parser/`.
**Execution note:** test-first, with an adversarial corpus.
**Test scenarios:**
- Duplicate keys in YAML and JSON.
- `!!python/object`, `!!binary`, custom tags, anchors and aliases.
- YAML 1.1 forms (`yes`, `2026-10-13`, `0o17`, `1_000`) parse per YAML 1.2, or are rejected, never coerced into a date.
- A long-fraction YAML bound (`0.1000000000000000055511151231257827`) survives exactly as `Decimal`.
- NaN and `.inf`.
- A lone surrogate, and U+2028 in a key.
- Depth 33, and depth 100,000 (exit 3 with the stable code, no crash).
- 1 MiB plus 1 byte.
- A symlink, a FIFO (with a timeout) and a directory.
- Every message is checked by a canary for the absence of the offending value.

**Verification:** every case gets exit 3 with a stable code.

### U4. Envelope checks

**Goal:** R1, R3, R4.
**Requirements:** R1, R3, R4.
**Dependencies:** U2, U3.
**Files:** `src/data_contracts/envelope.py`, `src/data_contracts/schemas/envelope.v1.json`, `tests/envelopes/`.
**Test scenarios:**
- Missing owner.
- An empty `owner.team`.
- An unknown key at the top level and at nested levels.
- `format_version` 2.
- A version of 0.
- A classification on a missing JSON Pointer, and a pointer with `~1` escapes.
- An unknown classification value.
- Retention of 0 and 3651.
- A duplicate indicator.
- An indicator absent from the manifest.
- A missing manifest (a configuration error, exit 3, distinct from invalid).
- Each output states that the checks are metadata only.

**Verification:** each case gives the exact code and path.

### Milestone M3 - Payload validation (doc step 3)

Exit: all sample expectations produce stable field-level findings, with values redacted by default.

### U5. Payload validation

**Goal:** R5-R7.
**Requirements:** R5, R6, R7.
**Dependencies:** U4.
**Files:** `src/data_contracts/payloads.py`, `tests/payloads/`.
**Approach:** the sample ID is the file's path relative to the samples directory. The pinned validator runs with `format` not asserted, and findings carry the validator keyword as rule ID.
**Test scenarios:**
- A wrong scalar type.
- A missing required field.
- An unknown field under `additionalProperties: false`.
- A pattern mismatch, with the value redacted.
- A big integer.
- A Decimal against an integer bound.
- Verbose mode shows the value only when it is enabled.
- Ordering is stable under file renames and shuffles.
- An empty samples directory is a configuration error.

**Verification:** a sample matrix with expected findings, compared exactly.

### Milestone M4 - Compatibility (doc step 4)

Exit: every supported change category has accepted, rejected and review fixtures. The independent matrix and the differential oracle agree with the evaluator, with planted-error controls.

### U6. Normaliser and schema model

**Goal:** KTD4.
**Requirements:** R9, R11.
**Dependencies:** U4.
**Files:** `src/data_contracts/model.py`, `tests/model/`.
**Test scenarios:**
- Inlining a local `$defs` reference.
- A cyclic or chained reference.
- An external reference.
- `const` becomes a one-member enum.
- A type list with `"null"`.
- `nullable: true` is rejected.
- `exclusiveMinimum` on an integer is normalised.
- Unsupported (`oneOf`, nested object, array, `if`) gives a marker with path and rule.
- Reordered properties give an identical model.

**Verification:** model equality tests pass.

### U7. Compatibility evaluator and witnesses

**Goal:** KTD5-KTD7.
**Requirements:** R8, R10, R11, R12.
**Dependencies:** U6.
**Files:** `src/data_contracts/compatibility.py`, `tests/compatibility/`.
**Execution note:** test-first from the doc's change table.
**Test scenarios:**
- Covers AE1. An open object with a typed optional addition is incompatible, with a numeric `note` witness.
- Covers AE2. A closed object with an optional addition is compatible.
- A required addition, optional becoming required, and a property removed under a closed object are each incompatible.
- Required becoming optional is compatible.
- Enum expansion is compatible; contraction is incompatible, with a witness.
- Relaxed bounds are compatible; tightened bounds are incompatible, with the boundary value as witness.
- An exclusive bound changed to the equivalent inclusive integer bound is compatible.
- Covers AE5. Integer becoming number is review required.
- A pattern change or an `x-*` change is review required.
- A contradictory old domain gives the `contradictory_old` finding.
- Nullability added is compatible; nullability removed is incompatible, with a null witness.
- Every witness validates under old and fails under new, per the `jsonschema` check.
- A required patterned key with no sample gives `incompatible` with `witness_unavailable`, not an error.
- With samples present, the witness uses the sample's value.
- A contradictory old schema (a required key with `minimum` above `maximum`) gives `review_required` with `contradictory_old`, and no per-key findings.

**Verification:** all cases pass, and the witness self-check is never bypassed.

### U8. Metadata policies

**Goal:** semantic and metadata findings separate from the structural result.
**Requirements:** R4, R11.
**Dependencies:** U4.
**Files:** `src/data_contracts/policies.py`, `tests/policies/`.
**Test scenarios:**
- Covers AE3. A change of `semantics.money` unit is review.
- A change of key fields is review.
- A change of timestamp meaning is review.
- A classification change is reported as metadata.
- A retention change is reported.
- An unchanged envelope gives no findings.

**Verification:** policy findings stay separate in the result.

### U9. Change-category matrix and differential oracle

**Goal:** KTD8; R17.
**Requirements:** R10, R17.
**Dependencies:** U7, U8.
**Files:** `tests/compatibility-matrix/*.json`, `oracle/differential.py`, `oracle/README.md`, the `oracle` compose service, `tests/infra/test_oracle_isolation.sh`.
**Test scenarios:**
- Every row of the doc's change table, plus each edge in Risks, has at least one accepted, rejected or review fixture.
- The matrix report publishes counts by category, expected against observed.
- The differential oracle finds no counterexample at seeds 1-20.
- Planted errors make the oracle report each one at its key:
  - an evaluator mutation that treats enum contraction as compatible;
  - a missing bound check;
  - ignoring `additionalProperties: true`.
- The oracle walk proves `src/` is absent by content, not by name. **Exit criterion (team lead, 2026-10-14):**
  - The oracle image build writes a manifest of every file it contains, with its path and SHA-256 (as streaming KTD57 does).
  - The walk allows a file outside `/oracle` only if its path and hash are in that manifest. Under `/oracle`, it allows only the oracle's own scripts and the matrix fixtures.
  - A copy of a `src/` module under an innocent name and path, inside or outside `/oracle`, must fail the check. `tests/infra/test_oracle_isolation.sh` proves this.
  - The M0 name checks (no `data_contracts` directory, not importable) stay as a second layer only.

**Verification:** `docs/evidence/m4.md` holds the matrix report, the planted-control results and the content-walk controls (renamed `src/` copies rejected).

### Milestone M5 - CLI and results (doc step 5)

Exit: JSON and human output agree, exit codes work in a shell pipeline, and the gate fails closed.

### U10. Results, CLI, gate

**Goal:** R13-R16; KTD9, KTD10.
**Requirements:** R13, R14, R15, R16.
**Dependencies:** U5, U7, U8.
**Files:** `src/data_contracts/results.py`, `src/data_contracts/cli.py`, `src/data_contracts/gate.py`, `src/data_contracts/schemas/result.v1.json`, `tests/cli/`.
**Test scenarios:**
- Each decision maps to its exit code in a `set -o pipefail` pipeline.
- Human and JSON output carry identical decisions and finding codes for every matrix fixture.
- Findings are sorted, and output is byte-identical across repeated runs under two locales and TZs (asserted in-run).
- `--output` into a read-only directory gives exit 3 and leaves no partial file.
- An interrupted write leaves the old file intact.
- Covers AE6. The gate fails `result_version` 2.
- The gate fails a truncated JSON file, `review_required` and `error`.
- The gate passes `compatible` and `valid`.
- No timestamps or absolute paths appear in compared fields.

**Verification:** a CLI matrix test, and a shell pipeline example in `examples/ci-consumer/`.

### Milestone M6 - Package, streaming integration, release (doc step 6)

Exit:
- A reproducible wheel exists, versioned `0.1.0` by its version field (no git tag; team lead correction, 2026-10-14).
- Streaming installs it hash-pinned; its compatible example passes and its breaking example blocks.
- Performance and matrix reports are published.
- The release checklist is backed by evidence.

### U11. Package build, measurement, docs

**Goal:** R18 (toolkit side), R19, KTD11.
**Requirements:** R18, R19.
**Dependencies:** U9, U10.
**Files:** `pyproject.toml`, `scripts/bench.py`, `docs/integration.md`, `docs/evidence/release-checklist.md`, `README.md`.
**Test scenarios:**
- Two builds from separate clean exports, one from a fresh clone, give an identical wheel SHA-256 with no network.
- The wheel installs into a clean venv in a fresh container and runs every example.
- The bench records distributions for the seeded sets, with versions and sizes.
- The checklist test is two-sided over R1-R19.

**Verification:** `m6.md` with the build hashes, the bench and the checklist.

### U12. Streaming integration (streaming v0.1.1)

**Correction (team lead, 2026-10-14):** this work is done on streaming branch `feat/v0.1.1-contracts`, created from streaming's `master`. It never commits to or merges into streaming's `master`, and no git tag is made.

**Goal:** R18 (consumer side), KTD12.
**Requirements:** R16, R18.
**Dependencies:** U11.
**Files (streaming repo):**
- `vendor/data_contracts-0.1.0-py3-none-any.whl`
- `requirements.lock`
- `contracts/booking-event.contract.yaml`
- `contracts/examples/{compatible,breaking}/`
- `Makefile` (`contract-check`, in `make ci`)
- `tests/infra/test_contract_gate.sh`
- `docs/plans/` (a KTD entry)
- `docs/evidence/v0.1.1.md`

**Approach:** work on a feature branch in streaming. Its existing contract tests stay unchanged.
**Test scenarios:**
- `contract-check` passes on the real contract and samples.
- The compatible example (an optional field added to a closed object) exits 0.
- The breaking example (a required field added, or a money-unit change) exits 1 or 2 and fails `make ci`.
- A wheel with a wrong hash fails installation.

**Verification:** streaming `make verify` passes, and `v0.1.1.md` records the toolkit version, wheel hash and decisions.

---

## Verification Contract

| Gate | Command | Applies to |
|---|---|---|
| Compose rules and negative controls | `make check-compose` | every milestone |
| Unit and matrix tests | `make test` | M2 onward |
| Oracle (isolated service) | `make oracle-check` | M4 onward |
| CLI matrix and gate | `make test-cli` | M5 onward |
| Build reproducibility and bench | `make wheel`, `make wheel-smoke`, `make bench` (KTD41; there is no `release-check` target) | M6 |
| Local CI (everything above for completed milestones) | `make ci` | every milestone |
| Streaming consumer | streaming `make ci` / `make verify` | M6 |

Each milestone writes `docs/evidence/m<N>.md` with the commit, the dirty flag, versions and in-run conditions. A check that did not run is recorded as `pending: <reason>`. Hosted CI is pending.

## Definition of Done

- Every R1-R19 has a passing unit and evidence, or is pending with a reason.
- The doc's test-matrix rows each map to fixtures.
- `make ci` passes from a clean clone, and streaming `make verify` passes with the toolkit gate.
- Decisions are recorded in this plan's KTDs.
- No dead code, disabled tests or scratch-only scripts remain.
- Docs are synced and `DC/STATUS.md` is updated.
