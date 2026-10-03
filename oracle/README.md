# The oracle

An independent check of the compatibility evaluator (KTD8, KTD36). It runs in the `oracle` compose
service, which mounts only this directory (at `/oracle/bin`) and `tests/compatibility-matrix`
(at `/oracle/matrix`), read-only, in an image with jsonschema and nothing of the toolkit.

- `differential.py` generates payloads that each old schema in the hand-written matrix accepts and
  checks the evaluator's recorded decisions (`evaluated.json`) and witnesses against them.
- `check.py` first proves the isolation by content: every file outside `/oracle` must match the image
  manifest written at build time (`/opt/oracle-image.json`), and under `/oracle` only these scripts and
  the two matrix documents may exist. Then it runs the differential check over seeds 1-20.

`matrix.json` is written by hand. `evaluated.json` is written by `scripts/evaluate_matrix.py`
(`make matrix`) and drift-tested.
