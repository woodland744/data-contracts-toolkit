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
  tests/infra/test_check_compose.py::test_uncapped_swap_is_reported_with_its_values \
  'assert "FAIL swap_not_capped: dev memswap_limit 2684354560 != mem_limit 1342177280" in result.stdout' \
  "${compose_env[@]}"

control running-total-counts-only-this-project scripts/check_compose.py \
  '            continue  # another dc repo or project: it counts toward the track budget only' \
  '            total_cpus -= cpus; total_mib -= mem / 1024**2; continue' \
  tests/infra/test_check_compose.py::test_other_dc_repo_containers_count_toward_the_budget \
  'assert "FAIL over_budget_running: dc containers hold 3.10 CPUs and 5120 MiB" in result.stdout' \
  "${compose_env[@]}"

control budget-exclusive scripts/check_compose.py \
  '    if total_cpus > BUDGET_CPUS + 1e-9 or total_mib > BUDGET_MIB:' \
  '    if total_cpus >= BUDGET_CPUS or total_mib >= BUDGET_MIB:' \
  tests/infra/test_check_compose.py::test_other_dc_repo_containers_exactly_at_the_budget_pass \
  'assert "FAIL over_budget_running" not in result.stdout' "${compose_env[@]}"

control negative-any-reason scripts/check_compose.py \
  '        details = [d for r, d in found if r == reason]' \
  '        details = [d for r, d in found]' \
  tests/infra/test_check_compose.py::test_negative_control_failing_for_another_reason_fails_the_check \
  'assert "negative privileged: NOT rejected for privileged (got docker_socket)" in result.stdout' \
  "${compose_env[@]}"

control restart-ignored scripts/check_compose.py \
  '        if c.get("RestartCount"):' \
  '        if False:' \
  tests/infra/test_check_compose.py::test_a_restarted_container_fails_with_its_count \
  'assert f"FAIL container_restarted: {LIVE}-dev-1 restarted 2 time(s); memory.events were reset" in result.stdout' \
  "${compose_env[@]}"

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
  'assert "status must be passed, failed, unavailable or '"'"'pending: <reason>'"'"'" in result.stderr'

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
