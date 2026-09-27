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
  "        return '\"' + escape(value) + '\"'" \
  "        return '\"' + value + '\"'" \
  "$T::test_verbose_values_are_escaped_and_truncated" \
  'assert found["/event_id"].value == '"'"'"a\\u2028b\\u001bc"'"'"

control sample-ids-not-escaped src/data_contracts/payloads.py \
  '                found.append(("/".join(escape(part) for part in parts + [entry.name]), entry.path))' \
  '                found.append(("/".join(parts + [entry.name]), entry.path))' \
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
  '            findings.append(SampleFinding(sample, "", "sample_not_json_or_yaml", ""))' \
  '            pass' \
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
  '    return Draft202012Validator(schema)  # no format checker' \
  '    return Draft202012Validator(schema, format_checker=Draft202012Validator.FORMAT_CHECKER)  # no format checker' \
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

[ "$failures" -eq 0 ] || { echo "m3_controls: $failures control(s) did not fail as required" >&2; exit 1; }
echo "m3_controls: passed (every mutation failed its guarding test at the assertion under test)"
