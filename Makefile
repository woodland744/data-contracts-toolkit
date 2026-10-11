# Command surface (U1). Everything runs in containers; the host needs Docker, Compose and git.
# Scripts are called through their interpreter because the workspace mount drops exec bits.

# Recipes run in bash with errexit and pipefail. A command substitution inside an argument is
# not checked even then, so a recipe assigns it to a variable first (workspace CLAUDE.md).
SHELL := bash
.SHELLFLAGS := -euo pipefail -O inherit_errexit -c

export UID := $(shell id -u)
export GID := $(shell id -g)

COMPOSE := docker compose
DEV := $(COMPOSE) run --rm --no-deps dev
EXCLUSIVE := bash scripts/run_exclusive.sh
# CI runs in a compose project of its own and tears down only that project (KTD2); the *-steps
# targets are what runs inside it.
RUN_PROJECT := bash scripts/run_project.sh
RAW := docs/evidence/raw
STAMP := $(shell date -u +%Y%m%dT%H%M%SZ)
FACTS ?= $(RAW)/facts-$(STAMP)
# The pinned base, read from the Dockerfile so a re-pin cannot leave the lock on another base.
BASE_IMAGE := $(shell sed -n 's/^FROM \(python[^ ]*@sha256:[0-9a-f]\{64\}\) AS base$$/\1/p' Dockerfile)
UV := uv==0.13.0

.PHONY: help build down facts check-compose check-compose-steps test-py test-py-steps test-host test-host-steps \
	oracle-check oracle-check-steps evidence-header evidence-header-steps ci ci-steps \
	lock m0-controls m0-controls-steps m1-controls m1-controls-steps m2-controls m2-controls-steps m3-controls m3-controls-steps m4-controls m4-controls-steps m5-controls m5-controls-steps m6-controls m6-controls-steps wheel wheel-steps wheel-smoke wheel-smoke-steps bench bench-steps doc-tables doc-tables-steps matrix matrix-steps matrix-report matrix-report-steps collect collect-steps pytest pytest-steps py py-steps

help:
	@echo "build ci check-compose test-py test-host oracle-check m0-controls m1-controls m2-controls m3-controls m4-controls m5-controls m6-controls wheel wheel-smoke bench matrix doc-tables collect lock down"

build:
	$(COMPOSE) --profile '*' build

# The interactive project only; run projects tear themselves down (scripts/run_project.sh).
down:
	$(COMPOSE) --profile '*' down -v --remove-orphans

# One facts directory per make run; targets in the same run (make ci) share it.
facts:
	test -d $(FACTS) || bash scripts/docker_facts.sh $(FACTS)

# Each target that starts containers runs in a compose project of its own and tears down only that
# project (scripts/run_project.sh), so no network or volume of the interactive project is left behind;
# the *-steps targets are what runs inside it (make ci runs them all in one project).
check-compose:
	$(RUN_PROJECT) compose check-compose-steps
check-compose-steps: facts
	$(EXCLUSIVE) check-compose -- $(DEV) python scripts/check_compose.py --facts $(FACTS)

# The compose tests read the live `docker compose config` from the facts directory.
test-py:
	$(RUN_PROJECT) testpy test-py-steps
test-py-steps: facts
	$(EXCLUSIVE) test-py -- $(DEV) env DCT_FACTS=$(FACTS) python -m pytest

# Host-side tests: they need the Docker CLI, so they cannot run in dev.
test-host:
	$(RUN_PROJECT) testhost test-host-steps
test-host-steps:
	$(EXCLUSIVE) test-host -- bash tests/infra/test_run_exclusive.sh
	bash tests/infra/test_errexit.sh
	bash tests/infra/test_teardown.sh
	bash tests/infra/test_scratch.sh
	bash tests/infra/test_run_project.sh
	bash tests/infra/test_oracle_isolation.sh
	bash tests/infra/test_control_targets.sh

# The oracle container (KTD8, KTD36): isolation by content, self-hardening, and the differential check.
oracle-check:
	$(RUN_PROJECT) oracle oracle-check-steps
oracle-check-steps:
	$(EXCLUSIVE) --starts oracle oracle-check -- $(COMPOSE) run --rm --no-deps oracle

evidence-header:
	$(RUN_PROJECT) header evidence-header-steps FACTS=$(FACTS) STAMP=$(STAMP) CHECKS="$(CHECKS)"
evidence-header-steps:
	$(EXCLUSIVE) evidence-header -- $(DEV) python scripts/evidence.py header --expect-limits 1.00 1280 \
		--facts $(FACTS) --out $(RAW)/header-$(STAMP).json $(CHECKS)

# Local CI: each step must exit 0 before the next runs, so the header lists them as passed.
ci:
	$(RUN_PROJECT) ci ci-steps
ci-steps: build
	$(MAKE) check-compose-steps FACTS=$(FACTS)
	$(MAKE) test-py-steps FACTS=$(FACTS)
	$(MAKE) test-host-steps
	$(MAKE) oracle-check-steps
	$(MAKE) evidence-header-steps FACTS=$(FACTS) STAMP=$(STAMP) \
		CHECKS="--check check-compose=passed --check test-py=passed --check test-host=passed --check oracle-check=passed"

# Both locks, resolved for the image's platform in a capped, labelled one-off of the pinned base
# image (no dev image needed, so a fresh clone can lock before its first build; KTD13).
lock:
	test -n "$(BASE_IMAGE)"
	$(EXCLUSIVE) lock -- docker run --rm --cpus 1 --memory 1280m --memory-swap 1280m \
		--label jobs.team=dc --label jobs.repo=data-contracts-toolkit --user $(UID):$(GID) \
		-e HOME=/tmp -v "$(CURDIR):/workspace" -w /workspace $(BASE_IMAGE) sh -c '\
		pip install -q --user $(UV) && \
		for name in requirements requirements-oracle requirements-runtime; do \
			/tmp/.local/bin/uv pip compile --quiet --generate-hashes --python-version 3.12 \
				--python-platform x86_64-unknown-linux-gnu --no-header -o $$name.lock $$name.in || exit 1; \
		done'

# pytest --collect-only in dev, in a run project of its own (test IDs for controls): make collect ARGS="tests/x.py".
collect:
	$(RUN_PROJECT) collect collect-steps ARGS="$(ARGS)"
collect-steps:
	$(EXCLUSIVE) collect -- $(DEV) python -m pytest --collect-only -q $(ARGS)

# Any pytest selection, or any Python file, in dev, in a run project of its own:
#   make pytest ARGS="tests/parser -k depth"      make py ARGS="docs/evidence/raw/explore.py"
pytest:
	$(RUN_PROJECT) pytest pytest-steps ARGS="$(ARGS)"
pytest-steps:
	$(EXCLUSIVE) pytest -- $(DEV) python -m pytest $(ARGS)
py:
	$(RUN_PROJECT) py py-steps ARGS="$(ARGS)"
py-steps:
	$(EXCLUSIVE) py -- $(DEV) python $(ARGS)

# The evaluator's decisions over the hand-written matrix (tests/compatibility-matrix/evaluated.json,
# drift-tested and read by the isolated oracle), and the matrix report as evidence.
matrix:
	$(RUN_PROJECT) matrix matrix-steps
matrix-steps:
	$(EXCLUSIVE) matrix -- $(DEV) python scripts/evaluate_matrix.py
matrix-report:
	$(RUN_PROJECT) report matrix-report-steps
matrix-report-steps:
	mkdir -p $(RAW)/m4
	$(EXCLUSIVE) matrix-report -- $(DEV) python scripts/matrix_report.py $(RAW)/m4/matrix-report-$(STAMP).md

# The rendered doc tables (drift-tested): the keyword table of docs/supported-subset.md (subset.py) and the
# error codes of docs/format.md (parser.py, envelope.py).
doc-tables:
	$(RUN_PROJECT) docs doc-tables-steps
doc-tables-steps:
	$(EXCLUSIVE) doc-tables -- $(DEV) python scripts/render_doc_tables.py

# The reproducible wheel (KTD11, KTD41): two offline builds of HEAD in the builder service (no network),
# from a git archive export and from a fresh clone's export; identical SHA-256 or the target fails.
wheel:
	$(RUN_PROJECT) wheel wheel-steps
wheel-steps:
	$(EXCLUSIVE) --starts builder wheel -- bash scripts/build_wheel.sh

# The wheel in a clean venv in a fresh dev container: runtime dependencies hash-pinned from
# requirements-runtime.lock, the wheel by its SHA-256, then every example through the installed commands.
wheel-smoke:
	$(RUN_PROJECT) smoke wheel-smoke-steps
wheel-smoke-steps:
	$(EXCLUSIVE) wheel-smoke -- $(DEV) python scripts/wheel_smoke.py $(RAW)/m6/wheel-smoke-$(STAMP).json

# Timing over seeded small and large fixture sets (R19, KTD41): distributions, no throughput target.
bench:
	$(RUN_PROJECT) bench bench-steps
bench-steps:
	$(EXCLUSIVE) bench -- $(DEV) python scripts/bench.py $(RAW)/m6/bench-$(STAMP)

# Mutation controls in a scratch clone of HEAD (scripts/m0_controls.sh), in a run project.
m0-controls:
	$(RUN_PROJECT) m0 m0-controls-steps
m0-controls-steps: facts
	$(EXCLUSIVE) m0-controls -- bash scripts/m0_controls.sh $(FACTS)
m1-controls:
	$(RUN_PROJECT) m1 m1-controls-steps
m1-controls-steps:
	$(EXCLUSIVE) m1-controls -- bash scripts/m1_controls.sh
m2-controls:
	$(RUN_PROJECT) m2 m2-controls-steps
m2-controls-steps:
	$(EXCLUSIVE) m2-controls -- bash scripts/m2_controls.sh
m3-controls:
	$(RUN_PROJECT) m3 m3-controls-steps
m3-controls-steps:
	$(EXCLUSIVE) m3-controls -- bash scripts/m3_controls.sh
m4-controls:
	$(RUN_PROJECT) m4 m4-controls-steps
m4-controls-steps:
	$(EXCLUSIVE) m4-controls -- bash scripts/m4_controls.sh
m5-controls:
	$(RUN_PROJECT) m5 m5-controls-steps
m5-controls-steps:
	$(EXCLUSIVE) m5-controls -- bash scripts/m5_controls.sh
m6-controls:
	$(RUN_PROJECT) m6 m6-controls-steps
m6-controls-steps:
	$(EXCLUSIVE) m6-controls -- bash scripts/m6_controls.sh
