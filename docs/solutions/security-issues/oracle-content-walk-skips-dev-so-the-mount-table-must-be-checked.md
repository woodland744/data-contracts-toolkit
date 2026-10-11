---
title: An oracle's content walk skips /proc, /sys and /dev, so code mounted under /dev/shm escapes it unless the mount table is checked
date: 2026-10-18
category: security-issues
module: oracle/check.py, oracle/manifest.py, tests/infra/test_oracle_isolation.sh
problem_type: security_issue
component: testing_framework
severity: medium
symptoms:
  - "A src/ module bind-mounted at /dev/shm/helpers is invisible to the filesystem walk, because the walk does not descend into /dev"
  - "PYTHONPATH or a non-isolated interpreter could load code from outside the walked tree"
root_cause: missing_validation
resolution_type: code_fix
tags: [oracle, isolation, mountinfo, dev-shm, python-isolated-mode, content-walk]
---

# An oracle's content walk skips /proc, /sys and /dev, so code mounted under /dev/shm escapes it unless the mount table is checked

## Problem

The differential oracle must run where the toolkit's code is absent (workspace rule; streaming KTD57).
DCT adopted streaming's walk by content: the oracle image records a manifest of every file at build
time, and `oracle/check.py` fails on any file outside `/oracle` that does not match it (KTD36). The walk
must skip `/proc`, `/sys` and `/dev` (kernel trees, not image content). The M4 review round (KTD38)
noted that a host directory mounted under one of those trees, for example `/dev/shm`, holds code
the walk never sees, and that the interpreter's own search path (`PYTHONPATH`, user site) can reach code too.

## Symptoms

- `-v "$repo/src/data_contracts:/dev/shm/helpers:ro"` on the oracle service puts the toolkit's code
  where the walk does not look.
- A `PYTHON*` variable set at run time changes what `import` finds without changing any file.

## What Didn't Work

- Only extending the walk into `/dev`: device nodes and kernel memory filesystems are not image
  content, and a narrower skip rule is easy to get wrong (one of the controls skips every path that
  merely starts with `/sys`, and its case must fail).
- Name checks (no `data_contracts` directory anywhere): kept as a second layer, but a rename defeats
  them (see the streaming learning below).

## Solution

`oracle/check.py` adds self-hardening (KTD38) next to the walk:

- Python must run isolated (`sys.flags.isolated == 1`, `-I`), else `not_isolated`.
- No `PYTHON*` variable may differ from the image's own, recorded at build time in
  `/opt/oracle-env.json` (covered by the manifest); only names are reported, never values.
- `/proc/self/mountinfo` must show exactly the expected mounts: outside the kernel trees only `/`,
  Docker's `/etc` files, docker-init and the two read-only `/oracle` mounts; inside `/proc`, `/sys` and
  `/dev` only kernel and memory filesystems. Anything else is `unexpected_mount <point>`, and an
  expected read-only mount without `ro` is `writable_mount`.

`tests/infra/test_oracle_isolation.sh` case 7 mounts `src/` at `/dev/shm/helpers` and requires
`"unexpected_mount /dev/shm/helpers"`; further cases set `PYTHONPATH` and drop `-I`. Three controls
weaken the hardening and must make their cases fail.

## Why This Works

Any file the oracle process can open is either image content (checked by the manifest walk) or comes
from a mount (checked by the mount table), and the interpreter can only search paths its environment
and flags allow (checked by isolation and the recorded environment). The walk alone covers only the
first.

## Prevention

- A "the code is absent" proof covers three channels: files (walk by content), mounts (mount table),
  and interpreter search paths (`-I`, recorded `PYTHON*`).
- Every directory a walk skips needs its own rule, with a case that mounts code there.

## Related Issues

- streaming: `../streaming-reference-platform/docs/solutions/security-issues/oracle-isolation-walk-must-judge-content-not-names.md`
  (the walk by content this extends).
- streaming: `../streaming-reference-platform/docs/solutions/design-patterns/static-import-guard-needs-a-runtime-audit-hook.md`.
