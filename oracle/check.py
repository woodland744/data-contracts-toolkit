"""The oracle service's isolation check (KTD8), run as: python -I /oracle/bin/check.py.

M0 proves the container is what the oracle needs and nothing more:
1. /oracle holds exactly its two read-only mounts, bin (these scripts) and matrix (the
   hand-written change-category matrix).
2. This package is absent: `data_contracts` is not importable, and no directory named
   data_contracts and no pyproject.toml exists anywhere on the filesystem.
3. The validator the differential check needs is present at its pin.
Prints one JSON report and exits 0 only if every step holds. U9 adds the differential
generator, its planted-error controls and the walk by content.
"""

import importlib.util
import json
import os
import sys
from importlib import metadata

ROOT = "/oracle"
EXPECTED_MOUNTS = {"bin", "matrix"}
FORBIDDEN_DIRS = {"data_contracts"}
FORBIDDEN_FILES = {"pyproject.toml"}
SKIP = ("/proc", "/sys", "/dev")
JSONSCHEMA = "4.26.0"


def walk_forbidden():
    found = []
    for top, dirs, files in os.walk("/"):
        if top.startswith(SKIP):
            dirs[:] = []
            continue
        found += [os.path.join(top, d) for d in dirs if d in FORBIDDEN_DIRS]
        found += [os.path.join(top, f) for f in files if f in FORBIDDEN_FILES]
    return sorted(found)


def main():
    mounts = set(os.listdir(ROOT))
    forbidden = walk_forbidden()
    importable = importlib.util.find_spec("data_contracts") is not None
    version = metadata.version("jsonschema")
    matrix = sorted(os.listdir(os.path.join(ROOT, "matrix")))
    report = {
        "mounts": sorted(mounts),
        "mounts_ok": mounts == EXPECTED_MOUNTS,
        "package_importable": importable,
        "forbidden_paths": forbidden,
        "jsonschema": version,
        "jsonschema_ok": version == JSONSCHEMA,
        "matrix_files": len(matrix),
        "uid": os.getuid(),
    }
    ok = report["mounts_ok"] and not importable and not forbidden and report["jsonschema_ok"]
    report["result"] = "passed" if ok else "failed"
    print(json.dumps(report, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
