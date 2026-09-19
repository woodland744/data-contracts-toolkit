#!/usr/bin/env bash
# Controls for the oracle container (KTD8): oracle/check.py passes as composed, and fails at the
# check under test when this package is mounted into it (1) as an extra mount under /oracle (the
# mount set and the filesystem walk), or (2) into site-packages, where it becomes importable. Each
# run is a `compose run` of the oracle service with one extra read-only mount.
set -euo pipefail
shopt -s inherit_errexit

repo=$(cd "$(dirname "$0")/../.." && pwd)
cd "$repo"
export UID GID="${GID:-$(id -g)}"
failures=0
fail() { echo "FAIL: $*" >&2; failures=$((failures + 1)); }
pass() { echo "ok: $*"; }
mkdir -p docs/evidence/raw
scratch=$(mktemp -d "$repo/docs/evidence/raw/oracle-selftest.XXXXXX")
trap 'rm -rf "$scratch"' EXIT

oracle() {  # oracle NAME EXTRA_RUN_ARGS...: sets status and report_file (the check's output)
  local name=$1
  shift
  set +e
  bash scripts/run_exclusive.sh --starts oracle "oracle-selftest-$name" -- \
    docker compose run --rm --no-deps "$@" oracle > "$scratch/$name.out" 2>&1
  status=$?
  set -e
  report_file=$(sed -n 's/^log: //p' "$scratch/$name.out")
  [ -f "$report_file" ] || { echo "FAIL: no log for $name: $(cat "$scratch/$name.out")" >&2; exit 1; }
}
has() { grep -qxF -- "$1" "$report_file"; }  # has LINE: the report holds this exact line

oracle composed
if [ "$status" -eq 0 ] && has '  "result": "passed"' && has '  "mounts_ok": true,' && has '  "forbidden_paths": [],' \
   && has '  "package_importable": false,' && has '  "jsonschema": "4.26.0",' && has "  \"uid\": $UID,"; then
  pass "the oracle check passes as composed, as the host uid, with jsonschema 4.26.0"
else fail "the oracle check failed as composed (exit $status): $(cat "$report_file")"; fi

oracle extra-mount -v "$repo/src:/oracle/src:ro"
if [ "$status" -eq 1 ] && has '  "result": "failed"' && has '  "mounts_ok": false,' \
   && has '    "/oracle/src/data_contracts"' && has '  "package_importable": false,'; then
  pass "src/ mounted under /oracle fails the mount set and the walk"
else fail "src/ under /oracle: exit $status: $(cat "$report_file")"; fi

oracle site-packages -v "$repo/src/data_contracts:/usr/local/lib/python3.12/site-packages/data_contracts:ro"
if [ "$status" -eq 1 ] && has '  "result": "failed"' && has '  "mounts_ok": true,' && has '  "package_importable": true,' \
   && has '    "/usr/local/lib/python3.12/site-packages/data_contracts"'; then
  pass "the package mounted into site-packages is importable and fails the check"
else fail "site-packages mount: exit $status: $(cat "$report_file")"; fi

[ "$failures" -eq 0 ] || { echo "test_oracle_isolation: $failures failure(s)" >&2; exit 1; }
echo "test_oracle_isolation: passed"
