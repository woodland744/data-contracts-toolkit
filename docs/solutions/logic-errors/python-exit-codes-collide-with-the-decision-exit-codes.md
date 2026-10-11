---
title: Python's own exit codes collide with a CLI's decision exit codes (argparse exits 2, an uncaught exception exits 1)
date: 2026-10-18
category: logic-errors
module: src/data_contracts/cli.py, src/data_contracts/gate.py
problem_type: logic_error
component: tooling
severity: high
symptoms:
  - A mistyped command-line option exits 2, which the contract defines as review_required
  - An unexpected exception (for example a crash in the evaluator) exits 1, which means invalid or incompatible
  - A CI script that branches on the exit code reads a usage mistake or a crash as a real verdict
root_cause: wrong_api
resolution_type: code_fix
tags: [exit-codes, argparse, uncaught-exception, cli, gate, fail-closed]
---

# Python's own exit codes collide with a CLI's decision exit codes (argparse exits 2, an uncaught exception exits 1)

## Problem

The toolkit's exit codes carry the decision (requirement R14): 0 valid/compatible, 1 invalid or
incompatible, 2 review required, 3 error (`envelope.FINDING_EXIT_CODE = 1`,
`envelope.REVIEW_EXIT_CODE = 2`, `parser.EXIT_CODE = 3`). Python already uses two of those numbers for
its own failures: `argparse` prints the offending argument and exits 2 on a bad command line, and an
uncaught exception ends the interpreter with exit 1. So a typo in CI looks like "review required" and a
crash looks like "incompatible", and both also echo raw input into the log.

## Symptoms

- With argparse's default `error`, `data-contract compatibility old.yaml new.yaml --direction x` prints
  the usage text and the bad value and raises `SystemExit(2)`: exit 2 before KTD40's last resort, which
  now maps it to 3 but would still let the echo through. The `argparse-exit-2` control restores
  `super().error(message)`, and the `bad-direction` case fails at its no-echo assertion.
- During the M4 review, a reference to a boolean definition crashed the model; uncaught, that is exit 1,
  the incompatible class (KTD38).

## What Didn't Work

- Catching `Exception` only in the command body: argument parsing runs before it, `SystemExit` from
  argparse is not an `Exception`, and `KeyboardInterrupt` is not one either.
- Letting `--help` go through the same last resort: `--help` must stay exit 0 (`SystemExit(0)`).

## Solution

Three layers in `src/data_contracts/cli.py` (KTD38-KTD40):

```python
class _Parser(argparse.ArgumentParser):
    def error(self, message):  # argparse would print the offending argument and exit 2
        raise UsageError()
```

- `UsageError` prints one fixed `usage_error` line, never the argument, and returns 3.
- `_main` turns any `Exception` from a run into an `internal_error` result whose rule is the exception's
  type name only (never its message), decision `error`, exit 3.
- `main` wraps everything in a last resort: any `BaseException` except `SystemExit(0)` prints the fixed
  line `data-contract: internal_error: no result could be built or written (exit 3)` and returns 3.

The consumer gate (`src/data_contracts/gate.py`) is the mirror image: it fails closed, so any exception
there, interrupts included, is exit 1 (fail), and it parses its arguments by hand because argparse would
exit 2 and echo the value.

The M5 control `argparse-exit-2` restores `super().error(message)` in a scratch clone and must fail
`test_a_bad_command_line_is_exit_3_and_echoes_nothing` at its assertion (empty stdout, the fixed
`usage_error` line on stderr).

## Why This Works

Exit codes 1 and 2 are now produced only from a decision the toolkit made; every path that is not a
decision (usage, crash, interrupt, unwritable output) maps to 3, which CI treats as "no verdict". The
result JSON also carries `exit_code`, and the gate refuses a result whose `--exit-code` disagrees, so a
mismatch between process status and result is caught.

## Prevention

- When a CLI's exit codes mean something, list the interpreter's and the libraries' own exit paths
  (argparse 2, uncaught exception 1, `sys.exit(str)` 1, signals) and map each one explicitly.
- Test a bad option, an injected exception and an interrupt, and assert the exact exit code and that
  stderr echoes no argument.
- For a gate, the default is fail: every unexpected path must land on the failing code.

## Related Issues

- Workspace rule "Untrusted text never gains authority" (error messages name the rule, never the value).
