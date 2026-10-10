"""The data-contract command (R13-R15; KTD9, KTD38, KTD39).

  data-contract validate CONTRACT [--indicators FILE]
  data-contract check-samples CONTRACT DIRECTORY [--indicators FILE] [--verbose]
  data-contract compatibility OLD NEW [--direction old-producer-to-new-consumer] [--samples DIRECTORY]
                              [--indicators FILE] [--verbose]
  common: [--policy FILE] [--format human|json] [--output FILE]

Every run builds one result (results.py) and prints it as text or JSON; --output also writes the JSON
atomically. The exit code is the result's: 0 pass, 1 invalid or incompatible, 2 review required, 3 error.
A bad command line is usage_error, and any unexpected exception is internal_error with its type name only,
both exit 3: Python's own exit codes (1 for an uncaught exception, 2 for argparse) never escape (KTD38).
"""

import argparse
import sys

from . import compatibility, envelope, parser, payloads, results


class UsageError(Exception):
    pass


class _Parser(argparse.ArgumentParser):
    def error(self, message):  # argparse would print the offending argument and exit 2
        raise UsageError()


def build_parser():
    top = _Parser(prog="data-contract", description="Validate data contracts and payloads, and check contract "
                  "changes for compatibility (old producer to new consumer).")
    commands = top.add_subparsers(dest="operation", required=True, parser_class=_Parser)

    def command(name, help_text):
        sub = commands.add_parser(name, help=help_text)
        sub.add_argument("--policy", help="the metadata policy (default: the built-in policy_version 1)")
        sub.add_argument("--format", choices=("human", "json"), default="human")
        sub.add_argument("--output", help="also write the JSON result here, atomically")
        sub.add_argument("--indicators", help="the quality indicator manifest")
        return sub

    validate = command("validate", "check one contract envelope")
    validate.add_argument("contract")
    samples = command("check-samples", "check a contract, then validate every sample file below a directory")
    samples.add_argument("contract")
    samples.add_argument("directory")
    samples.add_argument("--verbose", action="store_true", help="show offending sample values (escaped)")
    compare = command("compatibility", "check that every payload valid under OLD is valid under NEW")
    compare.add_argument("old")
    compare.add_argument("new")
    compare.add_argument("--direction", choices=(results.DIRECTION,), default=results.DIRECTION)
    compare.add_argument("--samples", help="old payloads to build witnesses from")
    compare.add_argument("--verbose", action="store_true", help="show witnesses built from sample values")
    return top


LAST_RESORT = "data-contract: internal_error: no result could be built or written (exit 3)"


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    try:
        try:
            args = build_parser().parse_args(argv)
        except UsageError:
            print(f"data-contract: usage_error: {results.RUN_RULES['usage_error']}", file=sys.stderr)
            return parser.EXIT_CODE
        return _main(args)
    except SystemExit as stop:
        if stop.code == 0:  # --help
            raise
        return _last_resort()
    except BaseException:  # noqa: BLE001 - last resort, interrupts included: the exit code is still 0-3
        return _last_resort()


def _last_resort():
    try:
        print(LAST_RESORT, file=sys.stderr)
    except BaseException:  # noqa: BLE001
        pass
    return parser.EXIT_CODE


def _main(args):
    try:
        value = run(args)
    except Exception as exc:  # noqa: BLE001 - never Python's exit 1; the type name only (KTD38)
        value = _internal_error(args, exc)
    if args.output is not None:
        try:
            results.write_atomically(args.output, results.to_json(value))
        except Exception:  # noqa: BLE001 - OSError, or anything else while writing: no partial file is left
            failed = results.Result(args.operation)
            failed.input_hashes, failed.policy_version = value["input_hashes"], value["policy_version"]
            failed.error("output_unwritable", results.RUN_RULES["output_unwritable"], input_name="output")
            value = failed.finish()
    _emit(results.to_json(value) if args.format == "json" else results.to_human(value))
    return value["exit_code"]


def _internal_error(args, exc):
    failed = results.Result(args.operation)
    failed.error("internal_error", compatibility.COMPAT_RULES["internal_error"], rule=type(exc).__name__)
    return failed.finish()


def _emit(text):
    try:
        sys.stdout.write(text)
        sys.stdout.flush()
    except (OSError, ValueError):  # a closed stdout: the exit code still tells
        pass


def run(args):
    result = results.Result(args.operation)
    try:
        _run(args, result)
    except parser.InputError as exc:
        result.error(exc.code, parser.RULES[exc.code], exc.pointer, input_name=result.current_input)
    except envelope.ConfigError as exc:
        result.error(exc.code, envelope.CONFIG_RULES[exc.code], exc.pointer, input_name=result.current_input)
    return result.finish()


def _load(result, role, path, limits):
    """Parse one input, recording its hash under its role (the path itself is never recorded)."""
    result.current_input = role
    value, raw = parser.load(path, limits)
    result.input_hashes[role] = results.digest(raw)
    return value


def _run(args, result):
    result.current_input = "policy"
    policy = envelope.DEFAULT_POLICY
    if args.policy is not None:
        raw = parser.read_file(args.policy)
        result.input_hashes["policy"] = results.digest(raw)
        policy = envelope.policy_from_value(parser.parse(raw, parser.kind_of(args.policy)))
    result.policy_version = policy.version
    indicator_ids = None
    if args.indicators is not None:
        indicator_ids = envelope.manifest_from_value(_load(result, "indicators", args.indicators, policy.limits))
    roles = ("old", "new") if args.operation == "compatibility" else ("contract",)
    paths = (args.old, args.new) if args.operation == "compatibility" else (args.contract,)
    contracts = {}
    for role, path in zip(roles, paths):
        contracts[role] = _load(result, role, path, policy.limits)
    result.notices.append(envelope.NOTICE)
    invalid = False
    for role in roles:
        result.current_input = role
        checked = envelope.check(contracts[role], policy, indicator_ids)
        result.envelope_findings(checked.findings, role)
        invalid = invalid or bool(checked.findings)
    if invalid:
        result.decision = "invalid"
        if args.operation != "validate":
            result.notices.append(results.ENVELOPE_INVALID)
        return
    if args.operation == "validate":
        result.decision = "valid"
    elif args.operation == "check-samples":
        _check_samples(args, result, contracts["contract"], policy)
    else:
        _compare(args, result, contracts["old"], contracts["new"], policy)


def _check_samples(args, result, contract, policy):
    result.current_input = "samples"
    checked = payloads.check_samples(contract["schema"], args.directory, policy, args.verbose)
    result.input_hashes["samples"] = {sample: None if hexdigest is None else results.hash_text(hexdigest)
                                      for sample, hexdigest in checked.digests}
    result.sample_findings(checked.findings)
    result.decision = checked.decision
    result.notices.append(checked.notice)
    result.details.update({"samples_checked": len(checked.samples), "verbose": checked.verbose,
                           "sample_deadline_ms": checked.sample_deadline_ms,
                           "total_deadline_ms": checked.total_deadline_ms,
                           "compatibility_gaps": list(checked.unsupported)})


def _compare(args, result, old, new, policy):
    samples = []
    if args.samples is not None:
        result.current_input = "samples"
        hashes, ignored = {}, []
        for sample, path, regular in payloads.sample_files(args.samples):
            hashes[sample] = None
            try:
                if regular:
                    raw = parser.read_file(path, policy.limits)
                    hashes[sample] = results.digest(raw)
                    samples.append(parser.parse(raw, parser.kind_of(path), policy.limits))
                    continue
            except parser.InputError:
                pass
            ignored.append(sample)  # not a regular file, or not readable as JSON or YAML
        result.input_hashes["samples"] = hashes
        result.details["samples_ignored"] = ignored  # unreadable files: only witness material, never a verdict
    result.current_input = None
    comparison = compatibility.compare(old, new, samples)
    redact = bool(samples) and not args.verbose
    result.compatibility_findings(comparison, redact)
    if redact:
        result.notices.append(results.WITNESS_REDACTED)
    result.decision = comparison.decision
    result.details["verbose"] = args.verbose


if __name__ == "__main__":
    sys.exit(main())
