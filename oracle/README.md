# The oracle

An independent check of the compatibility evaluator (KTD8, KTD36). It runs in the `oracle` compose
service, which mounts only this directory (at `/oracle/bin`) and `tests/compatibility-matrix`
(at `/oracle/matrix`), read-only, in an image with jsonschema and nothing of the toolkit.

- `differential.py` generates payloads that each old schema in the hand-written matrix accepts and
  checks the evaluator's recorded decisions (`evaluated.json`) and witnesses against them.
- `manifest.py` is the walk and the record format. The image build runs it to write the manifest
  (`/opt/oracle-image.json`), and `check.py` imports it, so the two cannot disagree. Exactly `/proc`,
  `/sys` and `/dev` are skipped.
- `check.py` first proves the isolation by content: every file outside `/oracle` must match the image
  manifest, and under `/oracle` only these scripts and the two matrix documents may exist. Then it runs
  the differential check over seeds 1-20.

Known limits: `/dev` (with `/dev/shm`) is not walked; the manifest file itself is exempt (the compose
check guards the image); a file missing from the container is not reported; the scripts under
`/oracle/bin` are allowed by name (they are the mounted directory); a `__pycache__` there fails the walk.

`matrix.json` is written by hand. `evaluated.json` is written by `scripts/evaluate_matrix.py`
(`make matrix`) and drift-tested.
