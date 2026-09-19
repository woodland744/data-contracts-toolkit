# 0001 - Toolchain pins

Status: accepted (M0, 2026-10-14). Plan: KTD1, KTD13.

## Base image

| Pin | Value | Resolved |
|---|---|---|
| Python base | `python:3.12-slim-trixie@sha256:a6e34c598f2467ed0e9a8d349809fcd8b5c603269512df273a0bb1784edc11b1` | the digest streaming-reference-platform already runs (its 0001) |
| Debian `locales` | `2.41-12+deb13u4` (en_US.UTF-8 and tr_TR.UTF-8 generated) | installed by the dev build on 2026-10-14 |

Both images (`dev`, `oracle`) build from this one base. The dev image installs `locales` so the
evidence header's in-run locale checks activate a real locale and prove it by the weekday name.

## Python packages (`requirements.in` -> `requirements.lock`)

| Package | Pin | Why |
|---|---|---|
| jsonschema | 4.26.0 | runtime: payload validation (Draft 2020-12); the same pin as streaming |
| ruamel.yaml | 0.19.1 | runtime: safe YAML 1.2 parsing (KTD3); latest on 2026-10-14 |
| pytest | 9.1.1 | tests; the same pin as streaming |
| build | 1.6.1 | the offline wheel build (KTD11); latest on 2026-10-14 |
| hatchling | 1.32.4 | the build backend (KTD11), also pinned in `pyproject.toml`; latest on 2026-10-14 |

Transitive dependencies are pinned with hashes in `requirements.lock` and installed with
`pip install --require-hashes`. The oracle image installs only `requirements-oracle.lock`:
jsonschema 4.26.0 and its dependencies, nothing of this package (KTD8).

The runtime dependencies in `pyproject.toml` are jsonschema and ruamel.yaml only (KTD1).

## Regenerating the locks

`make lock` resolves both locks with uv 0.13.0 (`uv pip compile --generate-hashes
--python-version 3.12 --python-platform x86_64-unknown-linux-gnu`) inside a one-off container of
the pinned base image: labelled `jobs.team=dc` / `jobs.repo=data-contracts-toolkit`, capped at
1 CPU and 1280m with swap equal, run as the host user, mounting only the repo, under
`scripts/run_exclusive.sh`. It needs no dev image, so a fresh clone can lock before its first
build. The first locks were made this way: the three new packages unpinned, then pinned in
`requirements.in` at the resolved versions and locked again; the second lock was byte-identical
to the first.
