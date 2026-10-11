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
  '        return int(value) if _JSON_INT.match(value) else _decimal(value, pointer(path), mark)' \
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
  '        elif not policy.retention_min <= days <= policy.retention_max:' \
  '        elif not policy.retention_min < days <= policy.retention_max:' \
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
  '    in_root_defs = len(path) >= 3 and path[1] == "$defs"' \
  '    in_root_defs = "$defs" in [p[0] if isinstance(p, tuple) else p for p in path]' \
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
  "tests/test_codes.py::test_the_format_doc_lists_every_code_from_the_code" \
  'assert text[start:end + len(codes.CODES_END)] == codes.render_codes()'

# M2 review fixes (KTD28, KTD29)
control defs-leaf-only-at-top src/data_contracts/envelope.py \
  '    in_root_defs = len(path) >= 3 and path[1] == "$defs"' \
  '    in_root_defs = len(path) == 3 and path[1] == "$defs"' \
  "$E::test_each_case_gives_exactly_its_findings[schema-defs-cycle-through-not]" \
  'assert [(f.code, f.path) for f in result.findings] == expected'

control dynamic-ref-unsupported src/data_contracts/subset.py \
  '    "$dynamicRef": _rule(REJECTED, _BOTH,' \
  '    "$dynamicRef": _rule(UNSUPPORTED, _BOTH,' \
  "$E::test_each_case_gives_exactly_its_findings[schema-dynamic-ref]" \
  'assert [(f.code, f.path) for f in result.findings] == expected'

control malformed-properties-cascades src/data_contracts/envelope.py \
  '    return set(properties) if isinstance(properties, dict) else None' \
  '    return set(properties) if isinstance(properties, dict) else set()' \
  "$E::test_each_case_gives_exactly_its_findings[schema-properties-not-an-object]" \
  'assert [(f.code, f.path) for f in result.findings] == expected'

control malformed-defs-cascades src/data_contracts/envelope.py \
  '    definitions = schema.get("$defs", {}) if isinstance(schema.get("$defs", {}), dict) else None' \
  '    definitions = schema.get("$defs", {}) if isinstance(schema.get("$defs", {}), dict) else {}' \
  "$E::test_each_case_gives_exactly_its_findings[schema-defs-not-an-object]" \
  'assert [(f.code, f.path) for f in result.findings] == expected'

control published-format-version-untyped src/data_contracts/schemas/envelope.v1.json \
  '"format_version": {"type": "integer", "const": 1},' \
  '"format_version": {"const": 1},' \
  "$E::test_the_envelope_schema_agrees_with_the_structural_checks[format-version-decimal]" \
  'assert published.is_valid(changed(base, change)) == (not structural)'

control two-findings-per-pointer src/data_contracts/envelope.py \
  '    return EnvelopeResult(one_per_path(found), policy)' \
  '    return EnvelopeResult(tuple(sorted(set(found))), policy)' \
  "$E::test_each_case_gives_exactly_its_findings[schema-ref-not-a-string]" \
  'assert [(f.code, f.path) for f in result.findings] == expected'

control bad-keys-collapse src/data_contracts/envelope.py \
  '            fail("unknown_key", pointer(path + [(key, ordinal)]))' \
  '            fail("unknown_key", pointer(path + [key]))' \
  "$E::test_each_case_gives_exactly_its_findings[two-bad-keys-stay-two]" \
  'assert [(f.code, f.path) for f in result.findings] == expected'

control name-pattern-dollar-anchor src/data_contracts/envelope.py \
  'NAME = re.compile(r"[a-z][a-z0-9_]{0,63}(?![\s\S])")' \
  'NAME = re.compile(r"[a-z][a-z0-9_]{0,63}$")' \
  "$E::test_every_envelope_pattern_rejects_the_adversarial_corpus_in_python_and_in_the_schema[name]" \
  'assert (label, accepts(text), published.is_valid(text)) == (label, False, False)'

control published-name-pattern-dollar-anchor src/data_contracts/schemas/envelope.v1.json \
  '"name": {"type": "string", "pattern": "^[a-z][a-z0-9_]{0,63}(?![\\s\\S])"},' \
  '"name": {"type": "string", "pattern": "^[a-z][a-z0-9_]{0,63}$"},' \
  "$E::test_every_envelope_pattern_rejects_the_adversarial_corpus_in_python_and_in_the_schema[name]" \
  'assert (label, accepts(text), published.is_valid(text)) == (label, False, False)'

control exponent-uncapped src/data_contracts/parser.py \
  '    if abs(value.adjusted()) > MAX_EXPONENT:' \
  '    if False:' \
  "$P::test_exponents_beyond_1000_are_rejected[json-big]" \
  'assert code_and_pointer(func, text) == ("number_out_of_range", "/a" if func is yaml else "")'

[ "$failures" -eq 0 ] || { echo "m2_controls: $failures control(s) did not fail as required" >&2; exit 1; }
echo "m2_controls: passed (every mutation failed its guarding test at the assertion under test)"
