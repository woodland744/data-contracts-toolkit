"""The oracle service's check (KTD8, KTD36), run as: python -I /oracle/bin/check.py.

1. Walk by content (the U9 exit criterion; manifest.py, the walk the image build used too): every file
   and symlink outside /oracle must be in the image manifest (/opt/oracle-image.json: path to SHA-256,
   size, mode and owner, or the link target), with the same content (root-only files the runtime user
   cannot read: the same size, mode and owner), except the few files Docker itself puts into every
   container. A directory the runtime user cannot list must be one of the image's, with the same mode
   and owner. Only /proc, /sys and /dev (exactly those trees) are not walked. Under /oracle only
   the oracle's own scripts (bin/: ORACLE_FILES) and the matrix fixtures (matrix/: MATRIX_FILES, each a
   JSON document of the expected shape) may exist. So a copy of the toolkit's code fails under any name,
   inside or outside /oracle, and so does an image file whose content was replaced.
2. Second layer, by name: /oracle holds exactly its two mounts, `data_contracts` is not importable,
   and no directory named data_contracts and no pyproject.toml exists anywhere.
3. The validator the differential check needs is present at its pin.
4. The differential check (differential.py) over seeds 1-20.
Prints one JSON report and exits 0 only if every step holds.
"""

import importlib.util
import json
import os
import sys
from importlib import metadata

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import differential  # noqa: E402
import manifest  # noqa: E402

ROOT = "/oracle"
EXPECTED_MOUNTS = {"bin", "matrix"}
ORACLE_FILES = {"check.py", "differential.py", "manifest.py", "README.md"}
MATRIX_FILES = {"matrix.json": "matrix_version", "evaluated.json": "evaluated_version"}
MANIFEST = "/opt/oracle-image.json"
# Files Docker writes into every container at run time (docker-init with init: true).
DOCKER_MANAGED = {"/etc/hosts", "/etc/hostname", "/etc/resolv.conf", "/etc/mtab", "/.dockerenv", "/sbin/docker-init",
                  "/usr/sbin/docker-init"}
FORBIDDEN_DIRS = {"data_contracts"}
FORBIDDEN_FILES = {"pyproject.toml"}
JSONSCHEMA = "4.26.0"


def walk(manifest_entries):
    """(walk problems, forbidden names) from one pass over the filesystem."""
    problems, forbidden, unreadable = [], [], []
    for path in manifest.walk("/", unreadable):
        base = os.path.basename(path)
        is_dir = os.path.isdir(path) and not os.path.islink(path)
        if (is_dir and base in FORBIDDEN_DIRS) or (not is_dir and base in FORBIDDEN_FILES):
            forbidden.append(path)
        if is_dir or path == MANIFEST or path in DOCKER_MANAGED:
            continue
        if path == ROOT or path.startswith(ROOT + "/"):
            problems += _oracle_file(path)
            continue
        expected = manifest_entries.get(path)
        if expected is None:
            problems.append(f"not_in_image {path}")
        elif not manifest.matches(path, expected):
            problems.append(f"changed {path}")
    for path in unreadable:  # a directory the runtime user cannot list must be one of the image's own
        try:
            same = manifest.record(path) == manifest_entries.get(path)
        except OSError:
            same = False
        if not same:
            problems.append(f"unreadable_dir {path}")
    return sorted(problems), sorted(forbidden)


def _oracle_file(path):
    relative = path[len(ROOT) + 1:]
    folder, _, name = relative.partition("/")
    if os.path.islink(path) or "/" in name:
        return [f"unexpected_in_oracle {path}"]
    if folder == "bin" and name in ORACLE_FILES:
        return []
    if folder == "matrix" and name in MATRIX_FILES:
        try:
            with open(path, "rb") as handle:
                document = json.loads(handle.read())
        except (OSError, ValueError):
            return [f"not_a_matrix_document {path}"]
        return [] if isinstance(document, dict) and document.get(MATRIX_FILES[name]) == 1 else [
            f"not_a_matrix_document {path}"]
    return [f"unexpected_in_oracle {path}"]


def main():
    with open(MANIFEST, "rb") as handle:
        manifest_entries = json.loads(handle.read())
    walk_problems, forbidden = walk(manifest_entries)
    mounts = set(os.listdir(ROOT))
    importable = importlib.util.find_spec("data_contracts") is not None
    version = metadata.version("jsonschema")
    problems, summary = differential.check(differential.load(differential.MATRIX),
                                           differential.load(differential.EVALUATED), list(range(1, 21)))
    report = {
        "walk_problems": walk_problems,
        "manifest_entries": len(manifest_entries),
        "mounts": sorted(mounts),
        "mounts_ok": mounts == EXPECTED_MOUNTS,
        "package_importable": importable,
        "forbidden_paths": forbidden,
        "jsonschema": version,
        "jsonschema_ok": version == JSONSCHEMA,
        "differential": summary,
        "differential_problems": problems,
        "uid": os.getuid(),
    }
    ok = (not walk_problems and report["mounts_ok"] and not importable and not forbidden and report["jsonschema_ok"]
          and not problems)
    report["result"] = "passed" if ok else "failed"
    print(json.dumps(report, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
