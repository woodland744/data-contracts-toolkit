"""One offline wheel build from a clean export (KTD11, KTD41), run in the `builder` service (no network).

Usage: python scripts/wheel_build.py EXPORT_DIR OUT_DIR SOURCE_DATE_EPOCH REPORT.json
       python scripts/wheel_build.py --combine SCRATCH COMMIT SOURCE_DATE_EPOCH REPORT.json

It first proves the container has no network (only the loopback interface, and a connection to an outside
address fails), copies the export into the container's own /tmp (the workspace mount is NTFS, which keeps
no file modes) and normalises its modes (directories 755, files 644) and the umask, then runs
`python -m build --wheel --no-isolation` there with SOURCE_DATE_EPOCH and PIP_NO_INDEX set. The report records
what the run saw: the interfaces, the failed connection, the tool versions, and the wheel's name and SHA-256.
--combine compares the two builds under SCRATCH (out-archive, out-clone) byte for byte, copies the wheel to
dist/ only if they are identical, and writes the combined report.
"""

import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
from importlib import metadata
from pathlib import Path


def network_state():
    interfaces = sorted(os.listdir("/sys/class/net"))
    try:
        socket.create_connection(("1.1.1.1", 443), timeout=3).close()
        outside = "connected"
    except OSError as exc:
        outside = f"refused: {type(exc).__name__} errno {exc.errno}"
    return {"interfaces": interfaces, "outside_connection": outside}


def normalise(root):
    for here, _, files in os.walk(root):
        os.chmod(here, 0o755)
        for name in files:
            os.chmod(os.path.join(here, name), 0o644)


def combine(argv):
    scratch, commit, epoch, report_path = Path(argv[0]), argv[1], int(argv[2]), Path(argv[3])
    builds = {name: json.loads((scratch / f"report-{source}.json").read_bytes())
              for name, source in {"archive": "archive", "fresh_clone": "clone"}.items()}
    wheel = builds["archive"]["wheel"]
    first, second = (scratch / "out-archive" / wheel).read_bytes(), (scratch / "out-clone" / wheel).read_bytes()
    identical = first == second and builds["fresh_clone"]["wheel"] == wheel
    report = {"commit": commit, "source_date_epoch": epoch,
              "source_date_epoch_from": "git log -1 --format=%ct HEAD -- src pyproject.toml",
              "builds": builds, "identical": identical, "wheel": wheel,
              "sha256": hashlib.sha256(first).hexdigest(), "size_bytes": len(first)}
    report_path.write_bytes((json.dumps(report, indent=2, sort_keys=True) + "\n").encode("ascii"))
    if not identical:
        print("wheel_build: the two builds differ", file=sys.stderr)
        return 1
    Path("dist").mkdir(exist_ok=True)
    (Path("dist") / wheel).write_bytes(first)
    print(f"wheel_build: dist/{wheel} sha256 {report['sha256']} (two builds identical; report {report_path})")
    return 0


def main(argv):
    if argv[:1] == ["--combine"]:
        return combine(argv[1:])
    export, out, epoch, report_path = Path(argv[0]), Path(argv[1]), argv[2], Path(argv[3])
    network = network_state()
    if network["interfaces"] != ["lo"] or network["outside_connection"] == "connected":
        print(f"wheel_build: the build container has a network: {network}", file=sys.stderr)
        return 1
    os.umask(0o022)
    local = Path(tempfile.mkdtemp(prefix="wheel-build-")) / "source"  # in the --rm container: gone with it
    shutil.copytree(export, local, copy_function=shutil.copyfile)
    normalise(local)
    env = dict(os.environ, SOURCE_DATE_EPOCH=epoch, PIP_NO_INDEX="1", PYTHONDONTWRITEBYTECODE="1")
    done = subprocess.run([sys.executable, "-m", "build", "--wheel", "--no-isolation", "--outdir", str(out),
                           str(local)], env=env, capture_output=True)
    sys.stdout.write(done.stdout.decode("utf-8", "replace"))
    sys.stderr.write(done.stderr.decode("utf-8", "replace"))
    if done.returncode != 0:
        return done.returncode
    wheels = sorted(out.glob("*.whl"))
    if len(wheels) != 1:
        print(f"wheel_build: expected one wheel, found {len(wheels)}", file=sys.stderr)
        return 1
    report = {
        "network": network,
        "source_date_epoch": int(epoch),
        "python": sys.version.split()[0],
        "build": metadata.version("build"),
        "hatchling": metadata.version("hatchling"),
        "wheel": wheels[0].name,
        "sha256": hashlib.sha256(wheels[0].read_bytes()).hexdigest(),
    }
    report_path.write_bytes((json.dumps(report, indent=2, sort_keys=True) + "\n").encode("ascii"))
    print(f"wheel_build: {report['wheel']} sha256 {report['sha256']}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
