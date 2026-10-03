"""The oracle service's check (KTD8, KTD36), run as: python -I /oracle/bin/check.py.

1. Walk by content (the U9 exit criterion): every file and symlink outside /oracle must be in the image
   manifest that the image build wrote (/opt/oracle-image.json: path to SHA-256, size, mode and owner,
   or the link target), with the same content (root-only files the runtime user cannot read: the same
   size, mode and owner), except the few files Docker itself puts into every container. Under /oracle only
   the oracle's own scripts (bin/: ORACLE_FILES) and the matrix fixtures (matrix/: MATRIX_FILES, each a
   JSON document of the expected shape) may exist. So a copy of the toolkit's code fails under any name,
   inside or outside /oracle, and so does an image file whose content was replaced.
2. Second layer, by name: /oracle holds exactly its two mounts, `data_contracts` is not importable,
   and no directory named data_contracts and no pyproject.toml exists anywhere.
3. The validator the differential check needs is present at its pin.
4. The differential check (differential.py) over seeds 1-20.
Prints one JSON report and exits 0 only if every step holds.
"""

import hashlib
import importlib.util
import json
import os
import sys
from importlib import metadata

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import differential  # noqa: E402

ROOT = "/oracle"
EXPECTED_MOUNTS = {"bin", "matrix"}
ORACLE_FILES = {"check.py", "differential.py", "README.md"}
MATRIX_FILES = {"matrix.json": "matrix_version", "evaluated.json": "evaluated_version"}
MANIFEST = "/opt/oracle-image.json"
SKIP = ("/proc", "/sys", "/dev")
# Files Docker writes into every container at run time (docker-init with init: true).
DOCKER_MANAGED = {"/etc/hosts", "/etc/hostname", "/etc/resolv.conf", "/etc/mtab", "/.dockerenv", "/sbin/docker-init",
                  "/usr/sbin/docker-init"}
FORBIDDEN_DIRS = {"data_contracts"}
FORBIDDEN_FILES = {"pyproject.toml"}
JSONSCHEMA = "4.26.0"


def matches(path, expected):
    """Whether a path still is what the manifest recorded: the same symlink target, or the same SHA-256.
    A root-only file the runtime user cannot read is compared by size, mode and owner instead; a mount
    from the host belongs to the host user, so its content is always read."""
    if os.path.islink(path):
        return expected == ["link:" + os.readlink(path)]
    info = os.lstat(path)
    try:
        handle = open(path, "rb")
    except PermissionError:
        return len(expected) == 4 and expected[1:] == [info.st_size, info.st_mode, info.st_uid]
    digest = hashlib.sha256()
    with handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return expected[0] == digest.hexdigest()


def entries():
    """Every non-directory path (and every symlink, also to a directory) outside /proc, /sys and /dev."""
    for top, dirs, files in os.walk("/"):
        if top.startswith(SKIP) or top in SKIP:
            dirs[:] = []
            continue
        links = [d for d in dirs if os.path.islink(os.path.join(top, d))]
        dirs[:] = [d for d in dirs if d not in links and os.path.join(top, d) not in SKIP]
        for name in files + links:
            yield os.path.join(top, name)


def walk(manifest):
    problems = []
    for path in entries():
        if path == MANIFEST or path in DOCKER_MANAGED:
            continue
        if path == ROOT or path.startswith(ROOT + "/"):
            problems += _oracle_file(path)
            continue
        if not (os.path.isfile(path) or os.path.islink(path)):
            continue  # a socket or FIFO: no content to compare
        expected = manifest.get(path)
        if expected is None:
            problems.append(f"not_in_image {path}")
        elif not matches(path, expected):
            problems.append(f"changed {path}")
    return problems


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


def names():
    found = []
    for top, dirs, files in os.walk("/"):
        if top.startswith(SKIP):
            dirs[:] = []
            continue
        found += [os.path.join(top, d) for d in dirs if d in FORBIDDEN_DIRS]
        found += [os.path.join(top, f) for f in files if f in FORBIDDEN_FILES]
    return sorted(found)


def main():
    with open(MANIFEST, "rb") as handle:
        manifest = json.loads(handle.read())
    walk_problems = sorted(walk(manifest))
    mounts = set(os.listdir(ROOT))
    forbidden = names()
    importable = importlib.util.find_spec("data_contracts") is not None
    version = metadata.version("jsonschema")
    problems, summary = differential.check(differential.load(differential.MATRIX),
                                           differential.load(differential.EVALUATED), list(range(1, 21)))
    report = {
        "walk_problems": walk_problems,
        "manifest_entries": len(manifest),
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
