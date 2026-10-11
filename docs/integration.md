# Using the toolkit from another repository

How a consuming repository installs the toolkit and gates contract changes in its CI. streaming-reference-platform
v0.1.1 (branch `feat/v0.1.1-contracts`, its KTD77) is the worked example.

## Install the wheel by its hash

1. Copy the released wheel into the repository, for example `vendor/data_contracts_toolkit-0.1.0-py3-none-any.whl`.
   Check its SHA-256 against the one recorded in `docs/evidence/m6.md` here. Never copy the toolkit's source.
2. Name it by path in a requirements input, and compile a hash lock:

   ```text
   # requirements-contracts.in
   data-contracts-toolkit @ ./vendor/data_contracts_toolkit-0.1.0-py3-none-any.whl
   ```

   `uv pip compile --generate-hashes -c requirements.lock -o requirements-contracts.lock requirements-contracts.in`
   pins the wheel by its hash and adds `ruamel.yaml`. The constraint keeps packages the repository already
   pins (here `jsonschema` 4.26.0) at their versions.
3. Install with `pip install --require-hashes -r requirements-contracts.lock` from the directory the `./vendor`
   path is relative to. A changed wheel is refused ("THESE PACKAGES DO NOT MATCH THE HASHES").

## Gate changes in CI

Keep the released contract as a baseline, and compare every proposed contract against it:

```bash
bash contract-gate.sh --indicators contracts/quality-indicators.yaml \
  contracts/booking-event.baseline.contract.yaml contracts/booking-event.contract.yaml contracts/contract-samples
```

`contract-gate.sh` is `examples/ci-consumer/contract-gate.sh` here: a consumer script, not toolkit source. It runs
`validate`, `check-samples` and `compatibility`, and gates each JSON result with `data-contract-gate`. The gate
cross-checks the command's exit code, the step's operation and the hashes of the step's files. The script
exits 0 only when every step passed, so `review_required` blocks as `incompatible` does.

To gate in a pipeline without the script:

```bash
set -o pipefail
data-contract compatibility old.yaml new.yaml --format json --output result.json
data-contract-gate result.json --exit-code "$?" --operation compatibility --input old=old.yaml --input new=new.yaml
```

Here `$?` is read right after the command, before anything else runs. Under `set -e`, run the command as
`set +e; data-contract ...; rc=$?; set -e` and pass `"$rc"`.

## What a pass means

A pass is structural: every payload the old schema accepts is accepted by the new one, within the supported
subset. Classifications, retention and quality indicators are declared metadata. The toolkit checks them
against the policy, and enforces nothing at runtime.
