#!/usr/bin/env bash
# M1 mutation controls: each mutation, made in a scratch clone of HEAD, must make its guarding test
# fail at the assertion under test (scripts/controls.sh). Run it through `make m1-controls`.
set -euo pipefail
shopt -s inherit_errexit
cd "$(dirname "$0")/.."
# shellcheck source=scripts/controls.sh
source scripts/controls.sh
controls_setup m1-controls

# The mapping table
control pattern-mapped-as-compared src/data_contracts/subset.py \
  '    "pattern": _rule(REVIEW, [PROPERTY],' \
  '    "pattern": _rule(COMPARED, [PROPERTY],' \
  tests/test_feature_inventory.py::test_the_streaming_feature_table_is_exactly_the_expected_one \
  'assert found == EXPECTED'

control unknown-keyword-taken-as-extension src/data_contracts/subset.py \
  '    if keyword.startswith(EXTENSION_PREFIX):' \
  '    if True:' \
  "tests/test_feature_inventory.py::test_the_inventory_reports_a_keyword_outside_the_mapping[unmapped]" \
  'assert problems(schema) == [expected]'

control bool-typed-as-integer src/data_contracts/subset.py \
  '    if isinstance(value, bool):
        return "boolean"
' \
  '' \
  "tests/test_feature_inventory.py::test_effective_types[enum-members]" \
  'assert subset.effective_types(schema) == types'

control doc-table-not-rerendered src/data_contracts/subset.py \
  '"presence of each key"' \
  '"presence of every key"' \
  tests/test_feature_inventory.py::test_the_subset_doc_table_is_rendered_from_the_mapping \
  'assert text[start:end + len(subset.TABLE_END)] == subset.render_table()'

control deprecated-as-annotation src/data_contracts/subset.py \
  '    "deprecated": _rule(REVIEW, _BOTH,' \
  '    "deprecated": _rule(ANNOTATION, _BOTH,' \
  "tests/test_feature_inventory.py::test_categories_decided_by_name[deprecated-review]" \
  'assert subset.rule_for(keyword).category == category'

# The vendored contract and the examples
control vendored-copy-edited tests/vendor/streaming/booking-envelope.v1.schema.json \
  '"currency": {"enum": ["EUR", "JPY", "USD"]}' \
  '"currency": {"enum": ["EUR", "JPY", "USD", "GBP"]}' \
  tests/test_feature_inventory.py::test_the_vendored_contract_is_the_recorded_copy \
  'assert hashlib.sha256(VENDORED.read_bytes()).hexdigest() == VENDORED_SHA256'

control example-schema-drifts examples/booking-v1.yaml \
  '    amount_minor: {type: integer, minimum: 0, maximum: 9007199254740991}' \
  '    amount_minor: {type: integer, minimum: 1, maximum: 9007199254740991}' \
  tests/test_examples.py::test_booking_v1_wraps_streamings_schema_unchanged \
  'assert v1["schema"] == vendored'

control v2-opens-the-schema examples/booking-v2.yaml \
  '  additionalProperties: false
  required:' \
  '  additionalProperties: true
  required:' \
  tests/test_examples.py::test_booking_v2_adds_exactly_one_optional_property \
  'assert v2 == expected'

control payload-expectation-wrong examples/payloads.expected-jsonschema.json \
  '{"path": "/amount_minor", "rule": "minimum"}, ' \
  '' \
  "tests/test_examples.py::test_each_example_payload_gives_its_expected_errors[negative-amount-and-version.json]" \
  'assert errors == sorted((e["path"], e["rule"]) for e in expected["errors"])'

[ "$failures" -eq 0 ] || { echo "m1_controls: $failures control(s) did not fail as required" >&2; exit 1; }
echo "m1_controls: passed (every mutation failed its guarding test at the assertion under test)"
