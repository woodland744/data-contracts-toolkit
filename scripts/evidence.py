"""Evidence helpers that run inside dev (ported from streaming-reference-platform).

  env-check   assert, inside this run, that the process is in UTC and that each requested
              locale really activates; print what the runtime reports as JSON
  header      combine host-collected Docker facts (scripts/docker_facts.sh) with git state, the
              toolchain pins as this run sees them, in-run environment checks and check statuses
              into one JSON header that evidence markdown embeds; with --expect-limits it also
              asserts the CPU, memory and swap limits the kernel applies to this container

A check status is exactly `passed`, `failed`, `unavailable` or `pending: <reason>`.
"""

import argparse
import hashlib
import json
import locale
import os
import re
import subprocess
import sys
import time
from importlib import metadata
from pathlib import Path

from facts import read_json, read_processes

REPO = Path(__file__).resolve().parents[1]
LOCALES = ["en_US.UTF-8", "tr_TR.UTF-8"]
STATUS = re.compile(r"(passed|failed|unavailable|pending: \S.*)\Z")
TOOLS = ["jsonschema", "ruamel.yaml", "pytest", "build", "hatchling"]
LOCKS = ["requirements.lock", "requirements-oracle.lock"]
MIB = 1024**2
FROM_LINE = re.compile(r"^FROM\s+(?:--\S+\s+)*(\S+@sha256:[0-9a-f]{64})", re.IGNORECASE | re.MULTILINE)

# Run in a child per locale: setlocale(LC_ALL, "") raises when the locale is not installed,
# and the weekday name shows the locale's data is in use (2026-10-12 is a Monday).
LOCALE_CHILD = """
import json, locale, time
active = locale.setlocale(locale.LC_ALL, "")
weekday = time.strftime("%A", time.struct_time((2026, 10, 12, 0, 0, 0, 0, 285, 0)))
print(json.dumps({"active": active, "collate": locale.setlocale(locale.LC_COLLATE), "weekday": weekday}))
"""


class CheckFailed(Exception):
    pass


def check_tz():
    tz = {"TZ": os.environ.get("TZ"), "tzname": list(time.tzname), "utc_offset_seconds": -time.timezone}
    if tz["TZ"] != "UTC" or time.tzname != ("UTC", "UTC") or time.timezone != 0:
        raise CheckFailed("time zone is not UTC")
    return tz


def check_locale(name):
    env = {**os.environ, "LC_ALL": name, "LANG": name}
    child = subprocess.run([sys.executable, "-c", LOCALE_CHILD], capture_output=True, text=True, env=env)
    if child.returncode != 0:
        raise CheckFailed(f"cannot activate LC_ALL={name}")
    report = json.loads(child.stdout)
    if report["active"] != name:
        raise CheckFailed(f"cannot activate LC_ALL={name}: the C library reports another locale")
    return {"requested": name, **report}


def check_own_locale():
    """This process's own LC_ALL must activate too, or every later check runs under C."""
    wanted = os.environ.get("LC_ALL")
    try:
        active = locale.setlocale(locale.LC_ALL, "")
    except locale.Error:
        raise CheckFailed(f"cannot activate LC_ALL={wanted}") from None
    if wanted and active != wanted:
        raise CheckFailed(f"cannot activate LC_ALL={wanted}: the C library reports another locale")
    return active


def check_cgroup(root, cpus, mib):
    """This process's cgroup v2 limits must be CPUS and MIB, with no swap beyond the memory limit."""
    try:
        memory, swap, cpu = ((root / name).read_bytes().decode("ascii").strip()
                             for name in ("memory.max", "memory.swap.max", "cpu.max"))
    except (OSError, UnicodeDecodeError):
        raise CheckFailed("cannot read the cgroup limits") from None
    quota, _, period = cpu.partition(" ")
    if memory != str(int(mib) * MIB):
        raise CheckFailed(f"memory limit is not {mib} MiB")
    if swap != "0":
        raise CheckFailed("swap is not capped at the memory limit")
    if not (quota.isdigit() and period.isdigit()) or abs(int(quota) / int(period) - float(cpus)) > 1e-9:
        raise CheckFailed(f"CPU limit is not {cpus}")
    return {"cpus": int(quota) / int(period), "memory_max_mib": int(memory) / MIB, "swap_max_mib": 0.0,
            "uid": os.getuid(), "gid": os.getgid()}


def environment(locales, limits=None, cgroup_root=None):
    env = {"tz": check_tz(), "process_locale": check_own_locale(),
           "locales": [check_locale(name) for name in locales],
           "python": sys.version.split()[0]}
    if limits:
        env["cgroup"] = check_cgroup(cgroup_root, *limits)
    return env


def pins(repo):
    """The pinned base images, the lock files' SHA-256 and the tool versions this process imports."""
    return {
        "base_images": sorted(set(FROM_LINE.findall((repo / "Dockerfile").read_text("utf-8")))),
        "locks": {name: hashlib.sha256((repo / name).read_bytes()).hexdigest() for name in LOCKS},
        "tools": {name: metadata.version(name) for name in TOOLS},
    }


def services(facts):
    """Per running container: limits, configured user, process uids, memory and image."""
    images = {img["Id"]: img for img in read_json(facts / "images.json")}
    procs = read_processes(facts)
    result = {}
    for c in read_json(facts / "containers.json"):
        image = images.get(c["Image"], {})
        entry = procs.get(c["Id"], {})
        result[c["Name"].lstrip("/")] = {
            "service": c["Config"]["Labels"].get("com.docker.compose.service"),
            "image": c["Config"]["Image"],
            "image_id": c["Image"],
            "repo_digests": image.get("RepoDigests", []),
            "user": c["Config"]["User"],
            "process_uids": sorted({p["uid"] for p in entry.get("procs", [])}),
            "cpus": c["HostConfig"]["NanoCpus"] / 1e9,
            "memory_limit_mib": c["HostConfig"]["Memory"] / 1024**2,
            "swap_limit_mib": c["HostConfig"]["MemorySwap"] / 1024**2,
            "cgroup_memory_current_mib": round(int(entry.get("memory_current", 0)) / 1024**2, 1),
            "memory_events": entry.get("memory_events"),
            "rss_mib": round(sum(p["rss_kb"] for p in entry.get("procs", [])) / 1024, 1),
        }
    return result


def parse_check(text):
    name, sep, status = text.partition("=")
    if not sep or not name or not STATUS.match(status):
        raise argparse.ArgumentTypeError("status must be passed, failed, unavailable or 'pending: <reason>'")
    return name, status


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    env_p = sub.add_parser("env-check")
    header_p = sub.add_parser("header")
    for p in (env_p, header_p):
        p.add_argument("--locale", action="append", dest="locales", help="default: en_US.UTF-8, tr_TR.UTF-8")
    header_p.add_argument("--facts", type=Path, required=True)
    header_p.add_argument("--out", type=Path, required=True)
    header_p.add_argument("--repo", type=Path, default=REPO)
    header_p.add_argument("--expect-limits", nargs=2, metavar=("CPUS", "MIB"),
                          help="assert this container's cgroup limits, e.g. 1.00 1280")
    header_p.add_argument("--cgroup-root", type=Path, default=Path("/sys/fs/cgroup"))
    header_p.add_argument("--check", action="append", type=parse_check, default=[], metavar="NAME=STATUS")
    args = parser.parse_args(argv)

    try:
        env = environment(args.locales or LOCALES, getattr(args, "expect_limits", None),
                          getattr(args, "cgroup_root", None))
    except CheckFailed as exc:
        print(f"env-check failed: {exc}", file=sys.stderr)
        return 1
    if args.command == "env-check":
        print(json.dumps(env, indent=2, ensure_ascii=False))
        return 0

    host = read_json(args.facts / "host.json")
    header = {
        "collected_at": host["collected_at"],
        "git": {"commit": host["git_commit"], "dirty": host["git_dirty"]},
        "host": {k: host.get(k) for k in ("uid", "gid", "docker_version", "compose_version", "compose_project")},
        "environment": env,
        "pins": pins(args.repo),
        "services": services(args.facts),
        "checks": dict(args.check),
    }
    args.out.write_text(json.dumps(header, indent=2, ensure_ascii=False) + "\n", "utf-8")
    print(f"evidence header: {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
