# A consuming repository's CI step

`contract-gate.sh OLD NEW [SAMPLES]` checks a proposed contract change with the installed toolkit and fails
closed. It needs `data-contract` and `data-contract-gate` on `PATH` (both come with the wheel).

```bash
bash contract-gate.sh contracts/booking-event.v1.yaml contracts/booking-event.yaml contracts/samples/
```

Each step (`validate`, then `check-samples` when samples are given, then `compatibility`) writes its JSON
result into a fresh private directory, and passes only when the command exits 0 and the gate passes the
result with that exit code, the step's operation and the hashes of the step's contract files. The script runs every step, reports each one, and exits 0 only when all passed.

A pipeline that only needs the exit code can rely on it directly, also through a pipe:

```bash
set -o pipefail
data-contract compatibility old.yaml new.yaml --format json | tee result.json
```

Exit codes: 0 pass, 1 invalid or incompatible, 2 review required, 3 error. Review is not a pass.
