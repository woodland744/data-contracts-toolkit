#!/usr/bin/env bash
# M0 mutation controls: each mutation, made in a scratch clone of HEAD, must make its guarding test
# fail at the assertion under test (scripts/controls.sh). Run it through `make m0-controls`.
# Usage: bash scripts/m0_controls.sh FACTS_DIR   (the facts the compose tests read)
set -euo pipefail
shopt -s inherit_errexit
cd "$(dirname "$0")/.."
facts=${1:?usage: m0_controls.sh FACTS_DIR}
# shellcheck source=scripts/controls.sh
source scripts/controls.sh
controls_setup m0-controls
compose_env=("DCT_FACTS=/workspace/$facts")

# KTD2: the compose check
control swap-not-checked scripts/check_compose.py \
  '        elif svc.get("memswap_limit") != svc["mem_limit"]:' \
  '        elif False:' \
  tests/infra/test_check_compose.py::test_live_config_passes \
  'assert result.returncode == 0, result.stdout + result.stderr' "${compose_env[@]}"

control running-total-counts-only-this-project scripts/check_compose.py \
  '            continue  # another dc repo or project: it counts toward the track budget only' \
  '            total_cpus -= cpus; total_mib -= mem / 1024**2; continue' \
  tests/infra/test_check_compose.py::test_other_dc_repo_containers_count_toward_the_budget \
  'assert result.returncode == 1' "${compose_env[@]}"

control budget-exclusive scripts/check_compose.py \
  '    if total_cpus > BUDGET_CPUS + 1e-9 or total_mib > BUDGET_MIB:' \
  '    if total_cpus >= BUDGET_CPUS or total_mib >= BUDGET_MIB:' \
  tests/infra/test_check_compose.py::test_other_dc_repo_containers_exactly_at_the_budget_pass \
  'assert result.returncode == 0, result.stdout' "${compose_env[@]}"

control negative-any-reason scripts/check_compose.py \
  '        details = [d for r, d in found if r == reason]' \
  '        details = [d for r, d in found]' \
  tests/infra/test_check_compose.py::test_negative_control_failing_for_another_reason_fails_the_check \
  'assert result.returncode == 1' "${compose_env[@]}"

control restart-ignored scripts/check_compose.py \
  '        if c.get("RestartCount"):' \
  '        if False:' \
  "tests/infra/test_check_compose.py::test_running_container_violation_fails[container_restarted-<lambda>]" \
  'assert result.returncode == 1' "${compose_env[@]}"

# Text hygiene: U+2028 must be reported
control hygiene-misses-line-separator tests/test_text_hygiene.py \
  'INVISIBLE = {"Cc", "Cf", "Zl", "Zp"}' \
  'INVISIBLE = {"Cc", "Cf", "Zp"}' \
  tests/test_text_hygiene.py::test_the_check_reports_each_kind_without_echoing_the_line \
  'assert result == [("x.md", 2, code)] and canary not in repr(result)'

# Evidence headers: a status must match whole
control status-prefix-match scripts/evidence.py \
  'STATUS = re.compile(r"(passed|failed|unavailable|pending: \S.*)\Z")' \
  'STATUS = re.compile(r"(passed|failed|unavailable|pending: \S.*)")' \
  "tests/infra/test_evidence.py::test_header_rejects_any_other_status[passed!]" \
  'assert result.returncode == 2'

# errexit (host side): a substitution used as an argument, and a function called from a condition
host_control facts-substitution-as-argument scripts/docker_facts.sh \
  'porcelain=$(git -C "$repo" status --porcelain)
dirty=false
[ -z "$porcelain" ] || dirty=true' \
  'dirty=false
[ -z "$(git -C "$repo" status --porcelain)" ] || dirty=true' \
  'FAIL: docker_facts.sh recorded facts after git status failed' \
  bash tests/infra/test_errexit.sh

host_control owned-in-a-condition scripts/run_project.sh \
  '  ( set -e; owned "$project" "$token" )
  rc=$?' \
  '  owned "$project" "$token" && rc=0 || rc=$?' \
  'FAIL: run_project.sh down went on after docker ps failed' \
  bash tests/infra/test_errexit.sh

[ "$failures" -eq 0 ] || { echo "m0_controls: $failures control(s) did not fail as required" >&2; exit 1; }
echo "m0_controls: passed (every mutation failed its guarding test at the assertion under test)"
