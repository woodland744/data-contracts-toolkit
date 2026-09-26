"""Run a pytest selection N times in fresh interpreters, for timing-sensitive tests (run in dev).

Usage: python scripts/repeat_tests.py N OUT.json PYTEST_ARGS...
Each run is a subprocess (`python -m pytest -q -p no:cacheprovider PYTEST_ARGS`); OUT.json records
every run's exit code, the pytest summary line and the wall time. Exit 0 only if every run passed.
"""

import json
import subprocess
import sys
import time
from pathlib import Path


def main(argv):
    count, out, args = int(argv[0]), Path(argv[1]), argv[2:]
    runs = []
    for index in range(count):
        started = time.monotonic()
        proc = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *args],
                              capture_output=True)
        lines = [line for line in proc.stdout.split(b"\n") if line.strip()]
        runs.append({"run": index + 1, "exit": proc.returncode, "seconds": round(time.monotonic() - started, 3),
                     "summary": lines[-1].decode("utf-8", "replace") if lines else ""})
        print(f"run {index + 1}/{count}: exit {proc.returncode} in {runs[-1]['seconds']} s: {runs[-1]['summary']}")
    passed = sum(run["exit"] == 0 for run in runs)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes((json.dumps({"args": args, "count": count, "passed": passed, "runs": runs}, indent=2) + "\n")
                    .encode("utf-8"))
    print(f"repeat_tests: {passed}/{count} runs passed; {out}")
    return 0 if passed == count else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
