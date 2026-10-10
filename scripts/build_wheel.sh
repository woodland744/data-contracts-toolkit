#!/usr/bin/env bash
# The reproducible wheel (KTD11, KTD41), through `make wheel`: two offline builds of HEAD in the `builder`
# service (no network), one from a `git archive` export of this checkout and one from an export of a fresh
# clone. Both must give the same SHA-256; the wheel is then copied to dist/ and a report is written to
# docs/evidence/raw/m6/wheel-<stamp>.json.
#
# SOURCE_DATE_EPOCH is the commit time of the last commit that changed what the wheel is built from
# (src/ and pyproject.toml), so a later commit that only touches docs or tests rebuilds the same bytes.
# The exports and the clone live in a marked scratch directory under docs/evidence/raw (scripts/scratch.sh).
set -euo pipefail
shopt -s inherit_errexit
cd "$(dirname "$0")/.."
repo=$(pwd)
export UID GID="${GID:-$(id -g)}"

commit=$(git rev-parse HEAD)
epoch=$(git log -1 --format=%ct HEAD -- src pyproject.toml)
[ -n "$epoch" ]
stamp=$(date -u +%Y%m%dT%H%M%SZ)
mkdir -p docs/evidence/raw/m6 dist

# shellcheck source=scripts/scratch.sh
source scripts/scratch.sh
scratch_reclaim "$repo/docs/evidence/raw"
scratch_create "$repo/docs/evidence/raw"
trap 'scratch_release' EXIT
rel=${scratch#"$repo"/}

mkdir "$scratch/export-archive" "$scratch/export-clone" "$scratch/out-archive" "$scratch/out-clone"
git archive --format=tar "$commit" | tar -x -C "$scratch/export-archive"
git clone --quiet --no-local --no-checkout "$repo" "$scratch/clone"
git -C "$scratch/clone" archive --format=tar "$commit" | tar -x -C "$scratch/export-clone"

for source in archive clone; do
  docker compose run --rm --no-deps builder python scripts/wheel_build.py "$rel/export-$source" \
    "$rel/out-$source" "$epoch" "$rel/report-$source.json"
done

report="docs/evidence/raw/m6/wheel-$stamp.json"
docker compose run --rm --no-deps builder python scripts/wheel_build.py --combine "$rel" "$commit" "$epoch" "$report"
