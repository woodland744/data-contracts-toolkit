#!/usr/bin/env bash
# M3 mutation controls: each mutation, made in a scratch clone of HEAD, must make its guarding test
# fail at the assertion under test (scripts/controls.sh). Run it through `make m3-controls`.
set -euo pipefail
shopt -s inherit_errexit
cd "$(dirname "$0")/.."
# shellcheck source=scripts/controls.sh
source scripts/controls.sh
controls_setup m3-controls
T=tests/payloads/test_payloads.py

control values-not-redacted src/data_contracts/payloads.py \
  '            shown = render_value(value) if verbose and present else None' \
  '            shown = render_value(value) if present else None' \
  "$T::test_no_finding_echoes_a_value_by_default" \
  'assert CANARY not in shown'

control values-not-escaped src/data_contracts/payloads.py \
  "        emit('\"' + escape(value[:MAX_VALUE_CHARS + 1]))  # each character renders to at least one" \
  "        emit('\"' + value[:MAX_VALUE_CHARS + 1])  # each character renders to at least one" \
  "$T::test_verbose_values_are_escaped_and_truncated" \
  'assert found["/event_id"].value == '"'"'"a\\u2028b\\u001bc"'"'"

control sample-ids-not-escaped src/data_contracts/payloads.py \
  '                    sample = prefix + escape(entry.name)' \
  '                    sample = prefix + entry.name' \
  "$T::test_sample_ids_are_escaped" \
  'assert [f.sample for f in result.findings] == ["bad\\u001bname\\u2028.json"]'

control required-at-parent src/data_contracts/payloads.py \
  '    if error.validator == "required" and isinstance(instance, dict):' \
  '    if False:' \
  "$T::test_the_sample_matrix_gives_exactly_its_findings" \
  'assert rows(result) == EXPECTED["findings"]'

control additional-at-parent src/data_contracts/payloads.py \
  '    if error.validator == "additionalProperties" and isinstance(instance, dict):' \
  '    if False:' \
  "$T::test_the_sample_matrix_gives_exactly_its_findings" \
  'assert rows(result) == EXPECTED["findings"]'

control non-sample-files-skipped src/data_contracts/payloads.py \
  '            return None, [SampleFinding(sample, "", "sample_not_json_or_yaml", "")]' \
  '            return None, []' \
  "$T::test_the_sample_matrix_gives_exactly_its_findings" \
  'assert rows(result) == EXPECTED["findings"]'

control empty-directory-allowed src/data_contracts/payloads.py \
  '    if not found:
        raise ConfigError("no_samples")' \
  '    if False:
        raise ConfigError("no_samples")' \
  "$T::test_an_empty_samples_directory_is_a_configuration_error" \
  'assert err is not None and (err.code, err.exit_code) == ("no_samples", 3)'

control symlinked-directories-followed src/data_contracts/payloads.py \
  '            if entry.is_dir(follow_symlinks=False):' \
  '            if entry.is_dir():' \
  "$T::test_a_symlinked_directory_inside_is_not_followed" \
  'assert rows(payloads.check_samples(schema, samples)) == [["linked.yaml", "", "sample_unreadable", "symlink"]]'

control format-asserted src/data_contracts/payloads.py \
  '    return StrictValidator(schema)' \
  '    return StrictValidator(schema, format_checker=StrictValidator.FORMAT_CHECKER)' \
  "$T::test_format_is_not_asserted" \
  'assert payloads.check_payload(payloads.validator_for(formatted), payload, "s.json") == []'

control nested-gaps-listed src/data_contracts/payloads.py \
  '        if location == subset.NESTED:
            continue' \
  '        if False:
            continue' \
  "$T::test_the_result_lists_constructs_compatibility_does_not_support" \
  'assert payloads.check_samples(widened, tmp_path).unsupported == ('

control quadratic-ordinals src/data_contracts/payloads.py \
  '        return [(base + [(key, ordinal)], value, True) for ordinal, (key, value) in enumerate(instance.items(), 1)' \
  '        return [(base + [(key, list(instance).index(key) + 1)], value, True) for ordinal, (key, value) in enumerate(instance.items(), 1)' \
  "$T::test_a_1_mib_sample_with_80000_unknown_fields" \
  'assert run_child(tmp_path, timeout=20) == ("1 80000", 0)'

# M3 simplify fixes (KTD32)
control ordinals-not-memoised src/data_contracts/parser.py \
  '            ordinals = cache.get(id(node))' \
  '            ordinals = None' \
  "$T::test_40000_wrongly_typed_extra_fields_under_an_additional_properties_schema" \
  'assert run_child(samples, timeout=20, schema=write_schema(tmp_path / "schema.json", open_schema)) == ('

control required-expanded-per-error src/data_contracts/payloads.py \
  '            if application in expanded:
                continue' \
  '            if False:
                continue' \
  "$T::test_20000_missing_required_fields" \
  'assert run_child(samples, timeout=20, schema=write_schema(tmp_path / "schema.json", strict)) == ("1 20000", 0)'

control rendering-unbounded src/data_contracts/payloads.py \
  "        emit('\"' + escape(value[:MAX_VALUE_CHARS + 1]))  # each character renders to at least one" \
  "        emit('\"' + escape(value))  # each character renders to at least one" \
  "$T::test_rendering_escapes_at_most_the_budget" \
  'assert sum(seen) <= payloads.MAX_VALUE_CHARS + 1'

control truncation-off-by-one src/data_contracts/payloads.py \
  '    return text if len(text) <= MAX_VALUE_CHARS else text[:MAX_VALUE_CHARS - 3] + "..."' \
  '    return text if len(text) <= MAX_VALUE_CHARS else text[:MAX_VALUE_CHARS - 2] + "..."' \
  "$T::test_budgeted_rendering_equals_full_rendering_then_cut[str200]" \
  'assert payloads.render_value(value) == expected'

control required-value-shown src/data_contracts/payloads.py \
  '                shown = render_value(value) if verbose and present else None' \
  '                shown = render_value(value) if verbose else None' \
  "$T::test_verbose_mode_shows_the_value_only_when_enabled" \
  'assert loud[("missing-currency.json", "/currency", "required")].value is None  # nothing to show'

control extension-before-file-type src/data_contracts/payloads.py \
  '        if not regular:
            parser.read_file(path, limits)  # refuses a symlink, FIFO or device with its own code
        kind = parser.kind_of(path)' \
  '        kind = parser.kind_of(path)
        if not regular:
            parser.read_file(path, limits)  # refuses a symlink, FIFO or device with its own code' \
  "$T::test_a_symlink_or_fifo_inside_is_an_unreadable_sample_whatever_its_name" \
  'assert rows(payloads.check_samples(schema, tmp_path)) == ['

control required-names-collapse src/data_contracts/payloads.py \
  '        return [(base + [(name, position)], None, False)' \
  '        return [(base + [name], None, False)' \
  "$T::test_missing_fields_that_are_not_field_names_stay_distinct" \
  'assert [(f.path, f.rule) for f in found] == [("/<?14>", "required"), ("/<?15>", "required")]'

control directories-not-counted src/data_contracts/payloads.py \
  '                    if entries > 2 * MAX_SAMPLES:' \
  '                    if False:' \
  "$T::test_too_many_directory_entries_is_a_configuration_error" \
  'assert err is not None and (err.code, err.exit_code) == ("too_many_samples", 3)'

control patterns-not-compiled src/data_contracts/envelope.py \
  '    if isinstance(node.get("pattern"), str) and not _compiles(node["pattern"]):' \
  '    if False:' \
  "tests/envelopes/test_envelope.py::test_each_case_gives_exactly_its_findings[schema-pattern-does-not-compile]" \
  'assert [(f.code, f.path) for f in result.findings] == expected'

# KTD31 round: bounded validation (KTD33) and strict enum/const (KTD34)
control deadline-removed src/data_contracts/payloads.py \
  '            if not self.conn.poll(wait):' \
  '            if not self.conn.poll(None):' \
  "$T::test_a_catastrophic_pattern_times_out_within_the_deadline" \
  'assert report is not None and report.get("rows") == [["a-slow.json", "", "sample_validation_timeout", "500"]], report'

control timeout-counted-as-valid src/data_contracts/payloads.py \
  '        return "review_required" if codes else "valid"' \
  '        return "valid"' \
  "$T::test_a_catastrophic_pattern_times_out_within_the_deadline" \
  'assert (report["decision"], report["exit"], report["deadlines"]) == ("review_required", 2, [500, 60000])'

control killed-worker-reused src/data_contracts/payloads.py \
  '            if outcome is None:  # no answer in time: kill, and start a fresh worker for the next sample
                worker.kill()
                worker = None' \
  '            if outcome is None:  # no answer in time: kill, and start a fresh worker for the next sample
                worker.kill()' \
  "$T::test_a_catastrophic_pattern_times_out_within_the_deadline" \
  'assert report is not None and report.get("rows") == [["a-slow.json", "", "sample_validation_timeout", "500"]], report'

control total-deadline-ignored src/data_contracts/payloads.py \
  '            wait = min(sample_s, total_s - (time.monotonic() - started))' \
  '            wait = sample_s' \
  "$T::test_the_total_deadline_stops_the_run" \
  'assert report is not None and report.get("rows") == ['

control enum-compared-by-value src/data_contracts/payloads.py \
  '    return StrictValidator(schema)' \
  '    return Draft202012Validator(schema)' \
  "$T::test_enum_and_const_are_typed_by_written_form[decimal-point]" \
  'assert (found == []) == matches, schema'

# M3/M4 simplify review: a dead worker is replaced, any worker exception is an outcome, enum lookups are indexed
control dead-worker-reused src/data_contracts/payloads.py \
  '            if worker.dead:  # it stopped on this sample: a fresh one takes the rest' \
  '            if False:  # it stopped on this sample: a fresh one takes the rest' \
  "$T::test_a_worker_that_dies_is_replaced_for_the_remaining_samples" \
  'assert rows(result) == [["a.json", "", "sample_validation_aborted", "worker_exit"]]'

control worker-catches-only-recursion src/data_contracts/payloads.py \
  '        except Exception as exc:  # noqa: BLE001' \
  '        except (RecursionError, MemoryError) as exc:  # noqa: BLE001' \
  "$T::test_any_worker_exception_is_an_aborted_sample_without_a_message" \
  'assert result.findings[0].rule in ("error", "PatternError")'

control enum-scanned-linearly src/data_contracts/payloads.py \
  '        found = (type(instance), instance) in scalars' \
  '        found = any(same_value(instance, member) for member in members)' \
  "$T::test_a_50000_member_enum_against_2000_samples" \
  'assert run_child(samples, timeout=10, schema=write_schema(tmp_path / "schema.json", wide)) == ("2000 8000", 0)'

[ "$failures" -eq 0 ] || { echo "m3_controls: $failures control(s) did not fail as required" >&2; exit 1; }
echo "m3_controls: passed (every mutation failed its guarding test at the assertion under test)"
