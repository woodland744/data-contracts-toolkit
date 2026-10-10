"""The wheel in a clean venv (U11, KTD41), run in a fresh dev container by `make wheel-smoke`.

Usage: python scripts/wheel_smoke.py REPORT.json

1. A new venv (no system site-packages) gets the runtime dependencies from requirements-runtime.lock and the
   wheel in dist/ by its SHA-256, both with --require-hashes; a copy of the wheel with one byte changed must
   be refused by the same hash.
2. From a directory outside the checkout, the venv's `data-contract` and `data-contract-gate` run every
   example with its expected exit code, and the consumer CI script runs on the examples. The installed
   package must be the venv's (never the checkout's src/).
The report lists each check with its expected and observed outcome; exit 0 only if all hold.
"""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
EX = REPO / "examples"


def run(command, cwd, env=None):
    done = subprocess.run([str(c) for c in command], cwd=cwd, env=env, capture_output=True, timeout=600)
    return done.returncode, done.stdout.decode("utf-8", "replace"), done.stderr.decode("utf-8", "replace")


def main(argv):
    report_path = REPO / argv[0]
    wheels = sorted((REPO / "dist").glob("*.whl"))
    assert len(wheels) == 1, "dist/ must hold exactly one wheel (make wheel)"
    wheel = wheels[0]
    digest = hashlib.sha256(wheel.read_bytes()).hexdigest()
    checks = []

    def check(name, expected, observed, detail=""):
        checks.append({"check": name, "expected": expected, "observed": observed, "ok": expected == observed,
                       "detail": detail[-2000:]})

    work = Path(tempfile.mkdtemp(prefix="wheel-smoke-"))
    try:
        venv = work / "venv"
        code, out, err = run([sys.executable, "-m", "venv", venv], work)
        check("venv created", 0, code, err)
        pip = [venv / "bin" / "python", "-m", "pip", "--disable-pip-version-check", "install", "--no-cache-dir"]
        code, out, err = run(pip + ["--require-hashes", "-r", REPO / "requirements-runtime.lock"], work)
        check("runtime dependencies installed by hash", 0, code, err)
        tampered_dir = work / "tampered"
        tampered_dir.mkdir()
        tampered = tampered_dir / wheel.name
        tampered.write_bytes(wheel.read_bytes() + b"\0")
        for key, name, path, expected in (("changed", "a changed wheel is refused by its hash", tampered, 1),
                                          ("wheel", "the wheel installed by its hash", wheel, 0)):
            requirement = work / f"{key}.txt"
            requirement.write_bytes(f"data-contracts-toolkit @ file://{path} --hash=sha256:{digest}\n".encode())
            code, out, err = run(pip + ["--no-deps", "--require-hashes", "-r", requirement], work)
            check(name, expected, min(code, 1), err)
            if expected:
                check("the refusal names the hash mismatch", True, "DO NOT MATCH THE HASHES" in err)
        bin_dir = venv / "bin"
        env = {"PATH": f"{bin_dir}:/usr/bin:/bin", "HOME": str(work), "LC_ALL": "C.UTF-8", "TZ": "UTC"}
        code, out, err = run([bin_dir / "python", "-c", "import data_contracts; print(data_contracts.__file__, "
                              "data_contracts.__version__)"], work, env)
        location, _, version = out.strip().rpartition(" ")
        check("the venv's package is imported", True, location.startswith(str(venv)), out + err)
        check("the version", "0.1.0", version)
        # (name, arguments, expected exit code, whether a result file is written and gated)
        examples = [
            ("validate v1", ["validate", EX / "booking-v1.yaml", "--indicators", EX / "indicators.yaml"], 0, True),
            ("check-samples (three invalid payloads)",
             ["check-samples", EX / "booking-v1.yaml", EX / "payloads", "--indicators", EX / "indicators.yaml"], 1,
             True),
            ("compatibility v1 -> v2", ["compatibility", EX / "booking-v1.yaml", EX / "booking-v2.yaml",
                                        "--indicators", EX / "indicators.yaml"], 0, True),
            ("compatibility v2 -> v1", ["compatibility", EX / "booking-v2.yaml", EX / "booking-v1.yaml",
                                        "--indicators", EX / "indicators.yaml"], 1, True),
            ("validate without the manifest", ["validate", EX / "booking-v1.yaml"], 3, True),
            ("a bad command line", ["frobnicate"], 3, False),
        ]
        for index, (name, args, expected, gated) in enumerate(examples):
            result = work / f"result-{index}.json"
            code, _, err = run([bin_dir / "data-contract", *args, "--format", "json", "--output", result], work, env)
            check(f"data-contract {name}", expected, code, err)
            if gated:
                gate_code, out, err = run([bin_dir / "data-contract-gate", result, "--exit-code", code], work, env)
                check(f"data-contract-gate on {name}", 0 if expected == 0 else 1, gate_code, err)
        for name, args, expected in (
                ("compatible change", [EX / "booking-v1.yaml", EX / "booking-v2.yaml"], 0),
                ("breaking change", [EX / "booking-v2.yaml", EX / "booking-v1.yaml"], 1)):
            code, out, err = run(["bash", EX / "ci-consumer" / "contract-gate.sh", "--indicators",
                                  EX / "indicators.yaml", *args], work, dict(env, TMPDIR=str(work)))
            check(f"contract-gate.sh, {name}", expected, code, out + err)
    finally:
        shutil.rmtree(work)  # ours: made by mkdtemp above
    report = {"wheel": wheel.name, "sha256": digest, "python": sys.version.split()[0], "checks": checks,
              "passed": sum(c["ok"] for c in checks), "total": len(checks)}
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_bytes((json.dumps(report, indent=2) + "\n").encode("utf-8"))
    for c in checks:
        print(f"{'ok' if c['ok'] else 'FAIL'}: {c['check']} (expected {c['expected']}, observed {c['observed']})")
    print(f"wheel_smoke: {report['passed']}/{report['total']} checks; {report_path.relative_to(REPO)}")
    return 0 if report["passed"] == report["total"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
