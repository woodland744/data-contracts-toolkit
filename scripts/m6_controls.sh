#!/usr/bin/env bash
# M6 mutation controls: each mutation, made in a scratch clone of HEAD, must make its guarding test fail at
# the assertion under test (scripts/controls.sh): the wheel build's comparison, the benchmark's seeding and
# statistics, and the release checklist's check. Run it through `make m6-controls`.
set -euo pipefail
shopt -s inherit_errexit
cd "$(dirname "$0")/.."
# shellcheck source=scripts/controls.sh
source scripts/controls.sh
controls_setup m6-controls
W=tests/test_wheel_build.py
B=tests/test_bench.py
R=tests/test_release_checklist.py

control builds-never-compared scripts/wheel_build.py \
  '    identical = first == second and builds["fresh_clone"]["wheel"] == wheel' \
  '    identical = True' \
  "$W::test_differing_builds_fail_and_nothing_reaches_dist" \
  'assert (code, report["identical"]) == (1, False)'

control modes-kept scripts/wheel_build.py \
  '            os.chmod(os.path.join(here, name), 0o644)' \
  '            pass' \
  "$W::test_modes_are_normalised" \
  'assert stat.S_IMODE(script.stat().st_mode) == 0o644'

control bench-unseeded scripts/bench.py \
  '    rng = random.Random(seed)' \
  '    rng = random.Random()' \
  "$B::test_the_same_seed_gives_the_same_inputs_and_another_seed_does_not" \
  'assert first == again and first["inputs_sha256"] != other["inputs_sha256"]'

control p90-exclusive scripts/bench.py \
  '    return ordered[max(1, math.ceil(fraction * len(ordered))) - 1]' \
  '    return ordered[min(len(ordered) - 1, int(fraction * len(ordered)))]' \
  "$B::test_p90_is_the_inclusive_nearest_rank" \
  'assert bench.percentile(values, fraction) == expected'

control checklist-ignores-dead-links tests/test_release_checklist.py \
  '        found += [f"{item} links {link}, which does not exist" for link in links if not (base / link).is_file()]' \
  '        found += []' \
  "$R::test_the_check_rejects_each_broken_row[dead-link]" \
  'assert any(message in problem for problem in problems(change(text), CHECKLIST.parent)), problems('

control checklist-lets-hosted-ci-pass tests/test_release_checklist.py \
  '    if not statuses.get("X4", "").startswith("pending: "):' \
  '    if False:' \
  "$R::test_the_check_rejects_each_broken_row[x4-passed]" \
  'assert any(message in problem for problem in problems(change(text), CHECKLIST.parent)), problems('

control checklist-lets-a-downgrade-pass tests/test_release_checklist.py \
  '    found += [f"{i} must be passed" for i in EXPECTED if i != "X4" and statuses.get(i) != "passed"]' \
  '    found += []' \
  "$R::test_the_check_rejects_each_broken_row[r5-downgraded]" \
  'assert any(message in problem for problem in problems(change(text), CHECKLIST.parent)), problems('

[ "$failures" -eq 0 ] || { echo "m6_controls: $failures control(s) did not fail as required" >&2; exit 1; }
echo "m6_controls: passed (every mutation failed its guarding test at the assertion under test)"
