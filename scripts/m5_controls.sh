#!/usr/bin/env bash
# M5 mutation controls: each mutation, made in a scratch clone of HEAD, must make its guarding test fail
# at the assertion under test (scripts/controls.sh): the CLI, the result format, the consumer gate and the
# consumer CI script. Run it through `make m5-controls`.
set -euo pipefail
shopt -s inherit_errexit
cd "$(dirname "$0")/.."
# shellcheck source=scripts/controls.sh
source scripts/controls.sh
controls_setup m5-controls
L=tests/cli/test_cli.py
G=tests/cli/test_gate.py
S=tests/cli/test_ci_gate.py

# The CLI and the result (U10). Since KTD40's last resort maps argparse's exit 2 to 3, letting argparse handle
# a bad command line shows as its usage text, which echoes the arguments.
control argparse-exit-2 src/data_contracts/cli.py \
  '        raise UsageError()' \
  '        super().error(message)' \
  "$L::test_a_bad_command_line_is_exit_3_and_echoes_nothing[bad-direction]" \
  'assert captured.out == "" and captured.err == f"data-contract: usage_error: {results.RUN_RULES['"'"'usage_error'"'"']}\n"'

control internal-error-echoes-message src/data_contracts/cli.py \
  'rule=type(exc).__name__)' \
  'rule=str(exc))' \
  "$L::test_an_unexpected_exception_is_internal_error_exit_3_with_its_type_name_only[compatibility]" \
  'assert value["findings"][0]["rule"] == "_Boom"'

control review-exits-0 src/data_contracts/cli.py \
  '    return value["exit_code"]' \
  '    return 0 if value["exit_code"] == 2 else value["exit_code"]' \
  "$L::test_each_decision_gives_its_exit_code_through_a_pipefail_pipeline[review]" \
  'assert done.returncode == expected'

control output-failure-ignored src/data_contracts/cli.py \
  '            value = failed.finish()' \
  '            pass' \
  "$L::test_output_into_a_read_only_directory_is_exit_3_and_leaves_nothing" \
  'assert json_summary(value) == ("error", 3, ["output_unwritable"])'

control output-written-in-place src/data_contracts/results.py \
  '    handle, temporary = tempfile.mkstemp(prefix=".data-contract-", suffix=".tmp", dir=directory)' \
  '    handle, temporary = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC), path' \
  "$L::test_an_interrupted_write_leaves_the_old_file_intact" \
  'assert out.read_bytes() == b"old result\n" and sorted(p.name for p in tmp_path.iterdir()) == ["result.json"]'

control temporary-file-left src/data_contracts/results.py \
  '            os.unlink(temporary)' \
  '            pass' \
  "$L::test_an_interrupted_write_leaves_the_old_file_intact" \
  'assert out.read_bytes() == b"old result\n" and sorted(p.name for p in tmp_path.iterdir()) == ["result.json"]'

control findings-unsorted src/data_contracts/results.py \
  '                                                     f["rule"] or ""))' \
  '                                                     f["rule"] or ""), reverse=True)' \
  "$L::test_findings_are_sorted_and_carry_no_paths_or_times" \
  'assert keys == sorted(keys) and len(keys) >= 2'

control result-not-checked src/data_contracts/results.py \
  '        check(value)
        return value' \
  '        return value' \
  "$L::test_finish_refuses_a_result_that_does_not_match_the_schema" \
  'with pytest.raises(ValueError):'

control human-not-escaped src/data_contracts/results.py \
  '    return "".join(char if 0x20 <= ord(char) <= 0x7E else' \
  '    return text or "".join(char if 0x20 <= ord(char) <= 0x7E else' \
  "$L::test_human_rendering_escapes_every_string_it_is_given" \
  'assert all(0x20 <= ord(c) <= 0x7E or c == "\n" for c in text)'

control sample-witnesses-shown src/data_contracts/cli.py \
  '    redact = bool(samples) and not args.verbose' \
  '    redact = False' \
  "$L::test_witnesses_built_from_samples_are_redacted_without_verbose" \
  'assert quiet["decision"] == "incompatible" and quiet["witnesses"] == {"w1": None}'

control sample-digest-missing src/data_contracts/payloads.py \
  '    digest = hashlib.sha256(data).hexdigest()' \
  '    digest = None' \
  "$L::test_check_samples_reports_the_example_payloads" \
  'assert hashes["created.json"] == results.digest((EXAMPLES / "payloads" / "created.json").read_bytes())'

# The consumer gate (KTD10)
control gate-reads-any-version src/data_contracts/gate.py \
  '    if not (_is_int(value["result_version"]) and value["result_version"] == RESULT_VERSION):' \
  '    if False:' \
  "$G::test_ae6_the_gate_fails_result_version_2_with_an_explanation" \
  'assert gate_run(path, "--exit-code", "0") == 1'

control gate-takes-bool-as-int src/data_contracts/gate.py \
  '    return isinstance(value, int) and not isinstance(value, bool)' \
  '    return isinstance(value, int)' \
  "$G::test_the_gate_fails_a_malformed_or_inconsistent_result[version-bool]" \
  'assert gate_run(mutated(tmp_path, produced["compatible"][0], change)) == 1'

control gate-ignores-exit-code src/data_contracts/gate.py \
  '    if exit_code is not None and exit_code != value["exit_code"]:' \
  '    if False:' \
  "$G::test_the_gate_fails_a_disagreeing_exit_code" \
  'assert gate_run(path, "--exit-code", code) == 1'

control gate-ignores-blocking-findings src/data_contracts/gate.py \
  '    if any(item["severity"] in BLOCKING for item in findings):' \
  '    if False:' \
  "$G::test_the_gate_fails_a_malformed_or_inconsistent_result[blocking-finding-on-pass]" \
  'assert gate_run(mutated(tmp_path, produced["compatible"][0], change)) == 1'

control gate-keeps-the-last-duplicate src/data_contracts/gate.py \
  '        raise Refused("malformed result: a key appears twice in one object")' \
  '        pass' \
  "$G::test_the_gate_fails_a_duplicated_key_that_would_hide_the_decision" \
  'assert gate_run(path) == 1'

control gate-passes-review src/data_contracts/gate.py \
  'PASSING = {"valid", "compatible"}' \
  'PASSING = {"valid", "compatible", "review_required"}' \
  "$G::test_the_gate_fails_review_required" \
  'assert capsys.readouterr().err == "gate: fail: the decision is review_required, not a pass\n"'

# The consumer CI script (examples/ci-consumer/contract-gate.sh)
control script-skips-the-gate examples/ci-consumer/contract-gate.sh \
  '  ( set -e; data-contract-gate "$work/$name.json" --exit-code "$rc" --operation "$1" "${inputs[@]}" )
  gate_rc=$?' \
  '  gate_rc=0' \
  "$S::test_a_command_that_exits_0_without_a_passing_result_fails_the_script[1-noop]" \
  'assert code == 1 and calls == PASSING_CALLS, (fault, call)'

control script-errexit-on-a-failing-step examples/ci-consumer/contract-gate.sh \
  '  set +e
  ( set -e; data-contract "$@"' \
  '  ( set -e; data-contract "$@"' \
  "$S::test_a_breaking_or_review_change_fails[breaking]" \
  'assert code == 1 and calls == PASSING_CALLS'

control script-ignores-failed-steps examples/ci-consumer/contract-gate.sh \
  'if [ "$failed" -ne 0 ]; then' \
  'if false; then' \
  "$S::test_a_breaking_or_review_change_fails[review]" \
  'assert code == 1 and calls == PASSING_CALLS'

# The M5 review's P3s (KTD40): the gate checks the step's operation and files; exit 0-3 holds unconditionally
control gate-ignores-operation src/data_contracts/gate.py \
  '    if step_operation is not None and step_operation != operation:' \
  '    if False:' \
  "$G::test_the_gate_checks_the_operation_and_the_input_files" \
  'assert gate_run(path, "--operation", "validate") == 1'

control gate-ignores-input-files src/data_contracts/gate.py \
  '        if value["input_hashes"].get(role) != expected:' \
  '        if False:' \
  "$G::test_the_gate_checks_the_operation_and_the_input_files" \
  'assert gate_run(path, "--input", f"old={V2}", "--input", f"new={V2}") == 1'

control script-drops-the-operation examples/ci-consumer/contract-gate.sh \
  '--exit-code "$rc" --operation "$1" "${inputs[@]}" )' \
  '--exit-code "$rc" "${inputs[@]}" )' \
  "$S::test_a_passing_result_of_another_step_or_file_fails_the_script[check-samples-replaced-by-validate]" \
  'assert code == 1 and calls == PASSING_CALLS, (call, err)'

control script-drops-the-input-files examples/ci-consumer/contract-gate.sh \
  '    inputs+=(--input "$1")' \
  '    true' \
  "$S::test_a_passing_result_of_another_step_or_file_fails_the_script[validate-of-old]" \
  'assert code == 1 and calls == PASSING_CALLS, (call, err)'

control no-last-resort src/data_contracts/cli.py \
  '    except BaseException:  # noqa: BLE001 - last resort, interrupts included: the exit code is still 0-3
        return _last_resort()' \
  '    except BaseException:  # noqa: BLE001 - last resort, interrupts included: the exit code is still 0-3
        raise' \
  "$L::test_exit_3_holds_even_when_no_result_can_be_built[_Boom]" \
  'assert cli.main(["validate", str(V1)]) == 3'

[ "$failures" -eq 0 ] || { echo "m5_controls: $failures control(s) did not fail as required" >&2; exit 1; }
echo "m5_controls: passed (every mutation failed its guarding test at the assertion under test)"
