"""Timing over seeded fixture sets (R19, KTD41), run in dev by `make bench`. No throughput target.

Usage: python scripts/bench.py OUT_PREFIX      (writes OUT_PREFIX.json and OUT_PREFIX.md)

Each set is generated from a seed into the container's own /tmp (not the workspace mount): a contract with N
properties of mixed kinds, a v2 that adds one optional property (compatible), and M sample payloads of which
every fifth has one wrongly typed value. Each operation (validate, check-samples, compatibility) runs R times
in process through cli.main with the output discarded; the report gives min, median, p90 (inclusive nearest
rank) and max per operation, with the tool and library versions, the CPU limit, the input sizes and a SHA-256
over the generated files (the same seed gives the same digest).
"""

import contextlib
import hashlib
import io
import json
import math
import random
import shutil
import statistics
import sys
import tempfile
import time
from importlib import metadata
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))
from data_contracts import __version__, cli, jsonout  # noqa: E402

SETS = (("small", 20260101, 10, 50, 20), ("large", 20260102, 200, 2000, 5))  # name, seed, fields, samples, runs
OPERATIONS = ("validate", "check-samples", "compatibility")
KINDS = ("integer", "number", "string", "enum", "boolean", "nullable")


def property_schema(rng, kind):
    if kind == "integer":
        low = rng.randint(-1000, 1000)
        return {"type": "integer", "minimum": low, "maximum": low + rng.randint(1, 10_000)}
    if kind == "number":
        return {"type": "number", "minimum": 0, "exclusiveMaximum": rng.randint(1, 10**6)}
    if kind == "string":
        return {"type": "string", "minLength": 1, "maxLength": rng.randint(8, 64)}
    if kind == "enum":
        return {"enum": [f"v{i}" for i in range(rng.randint(2, 12))]}
    if kind == "boolean":
        return {"type": "boolean"}
    return {"type": ["string", "null"], "maxLength": 32}


def value_for(rng, schema):
    kind = schema.get("type")
    if kind == "integer":
        return rng.randint(schema["minimum"], schema["maximum"])
    if kind == "number":
        return rng.randint(0, schema["exclusiveMaximum"] - 1)
    if kind == "string":
        return "s" * rng.randint(1, schema["maxLength"])
    if kind == "boolean":
        return rng.random() < 0.5
    if "enum" in schema:
        return rng.choice(schema["enum"])
    return None if rng.random() < 0.3 else "n" * rng.randint(0, 32)


def generate(directory, seed, fields, samples):
    """Write v1.json, v2.json and samples/*.json under directory; return the sizes and a digest of the files."""
    rng = random.Random(seed)
    properties = {"id": {"type": "string", "minLength": 1}}
    for index in range(fields):
        properties[f"f{index:03d}"] = property_schema(rng, KINDS[index % len(KINDS)])
    required = ["id"] + sorted(name for name in properties if name != "id" and rng.random() < 0.5)
    schema = {"type": "object", "properties": properties, "required": required, "additionalProperties": False}
    envelope = {"format_version": 1, "name": "bench_event", "version": 1, "owner": {"team": "bench"},
                "schema": schema, "classifications": {}, "retention": {"days": 30}, "quality": {"indicators": []}}
    v2 = json.loads(jsonout.dumps(envelope))
    v2["version"] = 2
    v2["schema"]["properties"]["added_note"] = {"type": "string"}
    directory.mkdir(parents=True)
    (directory / "v1.json").write_bytes(jsonout.dumps(envelope).encode("ascii"))
    (directory / "v2.json").write_bytes(jsonout.dumps(v2).encode("ascii"))
    sample_dir = directory / "samples"
    sample_dir.mkdir()
    invalid = 0
    integers = [n for n in properties if n != "id" and properties[n].get("type") == "integer"]
    for index in range(samples):
        payload = {"id": f"e{index}"}
        for name, sub in properties.items():
            if name != "id" and (name in required or rng.random() < 0.7):
                payload[name] = value_for(rng, sub)
        if index % 5 == 4:
            victim = rng.choice(integers)
            payload[victim] = "not a number"
            invalid += 1
        (sample_dir / f"s{index:05d}.json").write_bytes(jsonout.dumps(payload).encode("ascii"))
    digest = hashlib.sha256()
    total = 0
    for path in sorted(directory.rglob("*.json")):
        data = path.read_bytes()
        total += len(data)
        digest.update(path.relative_to(directory).as_posix().encode() + b"\0" + data)
    return {"fields": fields + 1, "samples": samples, "invalid_samples": invalid,
            "contract_bytes": (directory / "v1.json").stat().st_size, "total_bytes": total,
            "inputs_sha256": digest.hexdigest()}


def percentile(values, fraction):
    """Inclusive nearest rank: the smallest value with at least `fraction` of the values at or below it."""
    ordered = sorted(values)
    return ordered[max(1, math.ceil(fraction * len(ordered))) - 1]


def summary(seconds):
    ordered = sorted(seconds)
    return {"runs": len(ordered), "min_s": round(ordered[0], 4), "median_s": round(statistics.median(ordered), 4),
            "p90_s": round(percentile(ordered, 0.9), 4), "max_s": round(ordered[-1], 4)}


def time_operation(directory, operation, runs):
    argv = {"validate": ["validate", directory / "v1.json"],
            "check-samples": ["check-samples", directory / "v1.json", directory / "samples"],
            "compatibility": ["compatibility", directory / "v1.json", directory / "v2.json"]}[operation]
    expected = {"validate": 0, "check-samples": 1, "compatibility": 0}[operation]
    seconds = []
    for _ in range(runs):
        started = time.perf_counter()
        with contextlib.redirect_stdout(io.StringIO()):
            code = cli.main([str(a) for a in argv] + ["--format", "json"])
        seconds.append(time.perf_counter() - started)
        if code != expected:
            raise SystemExit(f"bench: {operation} exited {code}, expected {expected}")
    return seconds


def cpu_limit():
    try:
        quota, period = Path("/sys/fs/cgroup/cpu.max").read_text().split()
        return None if quota == "max" else round(int(quota) / int(period), 2)
    except (OSError, ValueError):
        return None


def main(argv):
    prefix = REPO / argv[0]
    work = Path(tempfile.mkdtemp(prefix="bench-"))
    sets = []
    try:
        for name, seed, fields, samples, runs in SETS:
            directory = work / name
            sizes = generate(directory, seed, fields, samples)
            timings = {op: summary(time_operation(directory, op, runs)) for op in OPERATIONS}
            sets.append({"set": name, "seed": seed, **sizes, "timings": timings})
            print(f"bench: {name} done")
    finally:
        shutil.rmtree(work)  # ours: made by mkdtemp above
    report = {"tool_version": __version__, "python": sys.version.split()[0],
              "jsonschema": metadata.version("jsonschema"), "ruamel.yaml": metadata.version("ruamel.yaml"),
              "cpu_limit": cpu_limit(), "measured": "in-process cli.main, output discarded, inputs in /tmp",
              "sets": sets}
    prefix.parent.mkdir(parents=True, exist_ok=True)
    prefix.with_suffix(".json").write_bytes((json.dumps(report, indent=2) + "\n").encode("ascii"))
    lines = ["| Set | Fields | Samples | Operation | Runs | Min s | Median s | p90 s | Max s |",
             "|---|---|---|---|---|---|---|---|---|"]
    for entry in sets:
        for op, t in entry["timings"].items():
            lines.append(f"| {entry['set']} | {entry['fields']} | {entry['samples']} | {op} | {t['runs']} | "
                         f"{t['min_s']} | {t['median_s']} | {t['p90_s']} | {t['max_s']} |")
    prefix.with_suffix(".md").write_bytes(("\n".join(lines) + "\n").encode("ascii"))
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
