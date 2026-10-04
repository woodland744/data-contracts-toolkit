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
3. Self-hardening: Python runs isolated (-I), no PYTHON* variable is set beyond the image's own with
   their recorded values (names are reported, never values), and /proc/self/mountinfo shows exactly the expected mounts: outside /proc, /sys and /dev only
   the root, Docker's /etc files and docker-init, and the two read-only /oracle mounts; inside those trees
   only kernel and memory filesystems (a bind mount of a host directory there is a problem).
4. The validator the differential check needs is present at its pin.
5. The differential check (differential.py) over seeds 1-20.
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
IMAGE_ENV = "/opt/oracle-env.json"  # the image's own PYTHON* variables, recorded at build time
# Files Docker writes into every container at run time (docker-init with init: true).
DOCKER_MANAGED = {"/etc/hosts", "/etc/hostname", "/etc/resolv.conf", "/etc/mtab", "/.dockerenv", "/sbin/docker-init",
                  "/usr/sbin/docker-init"}
FORBIDDEN_DIRS = {"data_contracts"}
FORBIDDEN_FILES = {"pyproject.toml"}
JSONSCHEMA = "4.26.0"
EXPECTED_MOUNT_POINTS = {"/", "/etc/resolv.conf", "/etc/hostname", "/etc/hosts", "/sbin/docker-init",
                         "/usr/sbin/docker-init", "/oracle/bin", "/oracle/matrix"}
READ_ONLY_MOUNTS = {"/oracle/bin", "/oracle/matrix"}
KERNEL_FILESYSTEMS = {"proc", "sysfs", "tmpfs", "devpts", "mqueue", "cgroup", "cgroup2"}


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


def _unescape(field):
    """A mountinfo field: spaces, tabs, newlines and backslashes are written as octal escapes."""
    out, index = bytearray(), 0
    while index < len(field):
        if field[index:index + 1] == b"\\" and field[index + 1:index + 4].isdigit():
            out.append(int(field[index + 1:index + 4], 8))
            index += 4
        else:
            out += field[index:index + 1]
            index += 1
    return out.decode("utf-8", "replace")


def mounts_of(mountinfo):
    """(mount point, options, filesystem type) for each line of /proc/self/mountinfo (bytes)."""
    found = []
    for line in mountinfo.split(b"\n"):
        if not line:
            continue
        head, _, tail = line.partition(b" - ")
        fields = head.split(b" ")
        found.append((_unescape(fields[4]), fields[5].decode("ascii", "replace").split(","),
                      tail.split(b" ")[0].decode("ascii", "replace")))
    return found


def hardening(mountinfo, environ, isolated, image_env):
    """Problems with the interpreter and the mounts: names and mount points only, never values."""
    problems = [] if isolated else ["not_isolated"]
    found = manifest.python_environment(environ)
    problems += [f"python_env {name}" for name in sorted(found) if image_env.get(name) != found[name]]
    seen = set()
    for point, options, fstype in mounts_of(mountinfo):
        kernel_tree = manifest.skipped(point)
        if kernel_tree and fstype not in KERNEL_FILESYSTEMS:
            problems.append(f"unexpected_mount {point}")
        elif not kernel_tree:
            seen.add(point)
            if point not in EXPECTED_MOUNT_POINTS:
                problems.append(f"unexpected_mount {point}")
            elif point in READ_ONLY_MOUNTS and "ro" not in options:
                problems.append(f"writable_mount {point}")
    problems += [f"missing_mount {point}" for point in sorted(READ_ONLY_MOUNTS - seen)]
    return problems


def main():
    with open(IMAGE_ENV, "rb") as handle:
        image_env = json.loads(handle.read())
    with open("/proc/self/mountinfo", "rb") as handle:
        hardening_problems = hardening(handle.read(), dict(os.environ), sys.flags.isolated == 1, image_env)
    with open(MANIFEST, "rb") as handle:
        manifest_entries = json.loads(handle.read())
    walk_problems, forbidden = walk(manifest_entries)
    mounts = set(os.listdir(ROOT))
    importable = importlib.util.find_spec("data_contracts") is not None
    version = metadata.version("jsonschema")
    problems, summary = differential.check(differential.load(differential.MATRIX),
                                           differential.load(differential.EVALUATED), list(range(1, 21)))
    report = {
        "hardening_problems": hardening_problems,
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
    ok = (not hardening_problems and not walk_problems and report["mounts_ok"] and not importable and not forbidden and report["jsonschema_ok"]
          and not problems)
    report["result"] = "passed" if ok else "failed"
    print(json.dumps(report, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
