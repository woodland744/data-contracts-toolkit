#!/usr/bin/env bash
# M2 mutation controls: each mutation, made in a scratch clone of HEAD, must make its guarding test
# fail at the assertion under test (scripts/controls.sh). Run it through `make m2-controls`.
set -euo pipefail
shopt -s inherit_errexit
cd "$(dirname "$0")/.."
# shellcheck source=scripts/controls.sh
source scripts/controls.sh
controls_setup m2-controls
P=tests/parser/test_parser.py
E=tests/envelopes/test_envelope.py

# The parser (U3)
control json-duplicate-keys-kept src/data_contracts/parser.py \
  '            if key in out:' \
  '            if False:' \
  "$P::test_duplicate_keys_are_rejected_with_their_path[json-nested]" \
  'assert code_and_pointer(func, text) == ("duplicate_key", pointer)'

control yaml-duplicate-keys-kept src/data_contracts/parser.py \
  '    if key in container.value:' \
  '    if False:' \
  "$P::test_duplicate_keys_are_rejected_with_their_path[yaml-nested]" \
  'assert code_and_pointer(func, text) == ("duplicate_key", pointer)'

control tags-allowed src/data_contracts/parser.py \
  '            if event.tag is not None:' \
  '            if False:' \
  "$P::test_every_tag_is_rejected[a: !!binary aGk=-/a]" \
  'assert code_and_pointer(yaml, text) == ("tag_not_allowed", pointer)'

control anchors-allowed src/data_contracts/parser.py \
  '            if event.anchor is not None:' \
  '            if False:' \
  "$P::test_anchors_and_aliases_are_rejected" \
  'assert code_and_pointer(yaml, "a: &x 1\nb: 2") == ("anchor_not_allowed", "/a")'

control json-depth-not-scanned src/data_contracts/parser.py \
  '            if depth > max_depth:' \
  '            if False:' \
  "$P::test_depth_32_parses_and_33_is_rejected[json]" \
  'assert error(func, too_deep).code == "too_deep"'

control yaml-depth-not-counted src/data_contracts/parser.py \
  '                if len(stack) >= limits.max_depth:' \
  '                if False:' \
  "$P::test_depth_32_parses_and_33_is_rejected[yaml-block]" \
  'assert error(func, too_deep).code == "too_deep"'

control yaml-1-1-forms-read-as-strings src/data_contracts/parser.py \
  '    if _AMBIGUOUS.match(value):' \
  '    if False:' \
  "$P::test_yaml_1_1_forms_are_rejected_never_coerced[a: yes]" \
  'assert code_and_pointer(yaml, text) == ("ambiguous_scalar", "/a")'

control decimals-become-floats src/data_contracts/parser.py \
  '        return int(value) if _JSON_INT.match(value) else Decimal(value)' \
  '        return int(value) if _JSON_INT.match(value) else float(value)' \
  "$P::test_types_are_exact_never_float" \
  'assert type(value["a"]) is int and type(value["b"]) is Decimal and type(value["c"]) is Decimal'

control raw-nel-passed-to-yaml src/data_contracts/parser.py \
  '    for pattern, code in ((_YAML_LINE_SEPARATOR, "line_separator"), (_BARE_CR, "bare_carriage_return"),' \
  '    for pattern, code in ((_BARE_CR, "bare_carriage_return"),' \
  "$P::test_raw_line_separators_are_rejected_anywhere_in_yaml[U+0085]" \
  'err = error(yaml, "a: 1\nb: x" + char + "y\n")'

control symlinks-followed src/data_contracts/parser.py \
  '        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)' \
  '        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)' \
  "$P::test_a_symlink_is_rejected[repo]" \
  'assert error(parser.load, root / "link.yaml").code == "symlink"'

control fifo-blocks src/data_contracts/parser.py \
  '        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)' \
  '        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)' \
  "$P::test_a_fifo_is_rejected_without_blocking[repo]" \
  'child = subprocess.run('

control json-error-echoes-the-document src/data_contracts/parser.py \
  '        raise InputError("invalid_json", "", exc.lineno, exc.colno) from None' \
  '        raise InputError("invalid_json", exc.doc, exc.lineno, exc.colno) from None' \
  "$P::test_no_error_echoes_the_offending_value[js-16]" \
  'assert CANARY not in shown'

control text-mode-split-added src/data_contracts/parser.py \
  '    line = text.count("\n", 0, offset) + 1' \
  '    line = len(text[:offset].splitlines()) or 1' \
  "tests/test_no_line_splitting.py::test_no_line_splitting_or_text_mode_reads[src/data_contracts/parser.py]" \
  'assert violations(ast.parse(path.read_bytes(), str(path))) == []'

control ambiguous-regex-backtracks src/data_contracts/parser.py \
  '    r"|[-+]?(?=[0-9_.]*[0-9])[0-9_.]+(?:[eE][-+]?[0-9]+)?"' \
  '    r"|[-+]?[0-9_.]*[0-9][0-9_.]*(?:[eE][-+]?[0-9]+)?"' \
  "$P::test_long_numeric_looking_plain_scalars_are_resolved_in_linear_time[digits]" \
  'assert child is not None and child.returncode == 0 and child.stdout.strip() == str(len(text) - 3).encode()'

# The envelope (U4)
control unknown-keys-ignored src/data_contracts/envelope.py \
  '        if key not in allowed:' \
  '        if False:' \
  "$E::test_each_case_gives_exactly_its_findings[unknown-top-key]" \
  'assert [(f.code, f.path) for f in result.findings] == expected'

control retention-domain-exclusive src/data_contracts/envelope.py \
  '            elif not policy.retention_min <= days <= policy.retention_max:' \
  '            elif not policy.retention_min < days <= policy.retention_max:' \
  "$E::test_each_case_gives_exactly_its_findings[retention-1]" \
  'assert [(f.code, f.path) for f in result.findings] == expected'

control bool-counts-as-integer src/data_contracts/envelope.py \
  '    return type(value) is int' \
  '    return isinstance(value, int)' \
  "$E::test_each_case_gives_exactly_its_findings[version-true]" \
  'assert [(f.code, f.path) for f in result.findings] == expected'

control reference-chain-allowed src/data_contracts/envelope.py \
  '    if in_root_defs or (isinstance(target, dict) and "$ref" in target):' \
  '    if False:' \
  "$E::test_each_case_gives_exactly_its_findings[schema-ref-chain]" \
  'assert [(f.code, f.path) for f in result.findings] == expected'

control defs-detected-by-key-name src/data_contracts/envelope.py \
  '    in_root_defs = len(path) == 3 and path[1] == "$defs"' \
  '    in_root_defs = path[-2:-1] == ["$defs"]' \
  "$E::test_each_case_gives_exactly_its_findings[schema-property-named-defs]" \
  'assert [(f.code, f.path) for f in result.findings] == expected'

control boolean-definition-crashes src/data_contracts/envelope.py \
  '    if in_root_defs or (isinstance(target, dict) and "$ref" in target):' \
  '    if in_root_defs or "$ref" in target:' \
  "$E::test_each_case_gives_exactly_its_findings[schema-boolean-definition]" \
  'result = envelope.check(changed(base, change), envelope.DEFAULT_POLICY, manifest)'

control missing-manifest-read-as-empty src/data_contracts/envelope.py \
  '        raise ConfigError("indicator_manifest_missing", "/quality/indicators")' \
  '        indicator_ids = frozenset()' \
  "$E::test_indicators_without_a_manifest_are_a_configuration_error" \
  'assert err is not None and (err.code, err.pointer, err.exit_code) == ('

control published-schema-drops-unique-items src/data_contracts/schemas/envelope.v1.json \
  '"type": "array", "uniqueItems": true,' \
  '"type": "array", "uniqueItems": false,' \
  "$E::test_the_envelope_schema_agrees_with_the_structural_checks[duplicate-indicator]" \
  'assert published.is_valid(changed(base, change)) == (not structural)'

control error-table-drifts-from-code src/data_contracts/envelope.py \
  '    "duplicate_indicator": "the indicator is listed twice",' \
  '    "duplicate_indicator": "the indicator appears twice",' \
  "$E::test_the_format_doc_lists_every_code_from_the_code" \
  'assert text[start:end + len(envelope.CODES_END)] == envelope.render_codes()'

[ "$failures" -eq 0 ] || { echo "m2_controls: $failures control(s) did not fail as required" >&2; exit 1; }
echo "m2_controls: passed (every mutation failed its guarding test at the assertion under test)"
