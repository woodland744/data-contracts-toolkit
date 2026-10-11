#!/usr/bin/env bash
# Every mutation control's OLD text must occur exactly once in its file at HEAD (as bash parses the
# script), so a refactor cannot leave a control that fails for a missing target instead of at the
# assertion under test. Pure bash: runs on the host in test-host.
set -euo pipefail
shopt -s inherit_errexit

repo=$(cd "$(dirname "$0")/../.." && pwd)
cd "$repo"
bad=0
checked=0
for script in scripts/m0_controls.sh scripts/m1_controls.sh scripts/m2_controls.sh scripts/m3_controls.sh \
    scripts/m4_controls.sh scripts/m5_controls.sh scripts/m6_controls.sh; do
  control() {
    local text rest count
    text=$(cat "$2"; printf x)
    text=${text%x}
    rest=${text//"$3"/}
    count=$(( (${#text} - ${#rest}) / ${#3} ))
    checked=$((checked + 1))
    if [ "$count" -ne 1 ]; then
      echo "FAIL: $script $1: the target text occurs $count times in $2" >&2
      bad=$((bad + 1))
    fi
  }
  host_control() { control "$@"; }
  clone_control() { control "$@"; }
  run_control() { control "$@"; }
  # the variables the scripts use in their arguments
  P=tests/parser/test_parser.py E=tests/envelopes/test_envelope.py T=tests/payloads/test_payloads.py facts=facts
  C=tests/compatibility/test_compatibility.py EVALUATE_THEN_ORACLE=()
  L=tests/cli/test_cli.py G=tests/cli/test_gate.py S=tests/cli/test_ci_gate.py
  W=tests/test_wheel_build.py B=tests/test_bench.py R=tests/test_release_checklist.py
  compose_env=()
  body=$(sed -n '/^controls_setup/,$p' "$script" | sed '1d' | grep -v 'failures\|^echo')
  eval "$body"
done
[ "$checked" -ge 60 ] || { echo "FAIL: only $checked controls found; the parse is wrong" >&2; exit 1; }
[ "$bad" -eq 0 ] || { echo "test_control_targets: $bad stale control target(s)" >&2; exit 1; }
echo "test_control_targets: passed ($checked controls)"
