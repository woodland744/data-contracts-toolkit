# Vendored streaming contract

`booking-envelope.v1.schema.json` is a byte-for-byte copy of
`streaming-reference-platform/contracts/booking-envelope/v1.schema.json`:

| Field | Value |
|---|---|
| Source repository | `DC/streaming-reference-platform`, branch `master` |
| Source commit | `6ad319e0e8ebb5ed0e21865db5dcbd54a26a0994` |
| Git blob | `1cceb3161b17067bcaf4f75680a9c98f1d8e3c31` |
| SHA-256 | `29d4cf3e040c9131973ccc2169a29676370a001c67facb41a2c0a808dde79005` |
| Copied | 2026-10-14 (M1), with `cp` |

`tests/test_feature_inventory.py` checks the SHA-256 and maps every keyword the file uses to
a rule of the supported subset (`src/data_contracts/subset.py`). To take a newer streaming
contract, copy the file again, update this table and the test's recorded hash, and map any
new keyword. The inventory test fails until every new keyword is mapped.
