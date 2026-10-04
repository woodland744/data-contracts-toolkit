#!/usr/bin/env bash
# M4 mutation controls: each mutation, made in a scratch clone of HEAD, must make its guarding check fail
# at the assertion under test (scripts/controls.sh): pytest controls for the model, the evaluator and the
# policies; planted evaluator errors the isolated oracle must report at their key; and weakenings of the
# oracle's walk by content that tests/infra/test_oracle_isolation.sh must catch. Run it through
# `make m4-controls`.
set -euo pipefail
shopt -s inherit_errexit
cd "$(dirname "$0")/.."
# shellcheck source=scripts/controls.sh
source scripts/controls.sh
controls_setup m4-controls
C=tests/compatibility/test_compatibility.py
EVALUATE_THEN_ORACLE=(bash -c 'docker compose run --rm --no-deps dev python scripts/evaluate_matrix.py > /dev/null && docker compose run --rm --no-deps oracle')

# The model and the evaluator (U6, U7)
control exclusive-not-normalised src/data_contracts/model.py \
  '        lows.append(math.floor(spec.bound("exclusiveMinimum")) + 1)' \
  '        lows.append(math.floor(spec.bound("exclusiveMinimum")))' \
  "$C::test_relaxed_and_equivalent_bounds_are_compatible[exclusive-to-inclusive]" \
  'assert compare(with_props(n=old), with_props(n=new)).decision == "compatible"'

control witness-not-self-checked src/data_contracts/compatibility.py \
  '        if not (old_validator.is_valid(payload) and not new_validator.is_valid(payload)):' \
  '        if False:' \
  "$C::test_a_witness_that_fails_its_self_check_is_an_error" \
  'assert (result.decision, found(result)) == ("error", [("/c", "witness_inconsistent")])'

control type-change-not-review src/data_contracts/compatibility.py \
  '    if old.typed is not None and new.typed is not None and old.typed - {"null"} != new.typed - {"null"}:' \
  '    if False:' \
  "$C::test_ae5_integer_becoming_number_is_review_required" \
  'assert (result.decision, found(result)) == ("review_required", [("/amount_minor", "type_changed")])'

control contradictions-ignored src/data_contracts/compatibility.py \
  '    contradictions = [key for key in sorted(old.required) if not domain_of(old, key).parts]' \
  '    contradictions = []' \
  "$C::test_a_contradictory_old_schema_is_review_with_no_per_key_findings" \
  'assert (result.decision, found(result)) == ("review_required", [("/n", "contradictory_old")])'

control root-markers-ignored src/data_contracts/compatibility.py \
  '    if old.markers or new.markers:' \
  '    if False:' \
  "$C::test_root_markers_make_every_key_review" \
  'assert (result.decision, found(result)) == ("review_required", [("", "unsupported")])'

control pattern-bounds-decided src/data_contracts/compatibility.py \
  '        if old.pattern is not None:
            return REVIEW_MARK, "pattern_undecidable"
        length = old.min_len if' \
  '        length = old.min_len if' \
  "$C::test_review_changes[pattern-with-bounds]" \
  'assert (result.decision, found(result)) == ("review_required", [("/s", code)])'

control semantics-only-metadata src/data_contracts/policies.py \
  'SEVERITY = {"semantics_changed": "review_required",' \
  'SEVERITY = {"semantics_changed": "metadata",' \
  "tests/policies/test_policies.py::test_ae3_a_money_unit_change_alone_is_review_required_overall" \
  'assert (result.decision, result.exit_code) == ("review_required", 2)'

control evaluation-not-regenerated tests/compatibility-matrix/evaluated.json \
  '"b1": {
   "decision": "incompatible",' \
  '"b1": {
   "decision": "compatible",' \
  "tests/compatibility/test_matrix.py::test_the_committed_evaluation_is_current" \
  'assert committed == evaluate_matrix.render(MATRIX)'

# Soundness fixes from the simplify review (KTD37)
control new-pattern-ignored src/data_contracts/compatibility.py \
  '        if new.pattern is not None and new.pattern != old.pattern:' \
  '        if False:' \
  "$C::test_a_pattern_on_a_one_sided_key_is_never_compatible[open-object-gains-patterned-property]" \
  'assert (result.decision, found(result)) == ("review_required", [(path, "pattern_undecidable")])'

control const-ignored-beside-enum src/data_contracts/model.py \
  '        members = found if members is None else members & found' \
  '        members = found if members is None else members' \
  "$C::test_enum_and_const_together_admit_only_their_intersection" \
  'assert found(result) == [("/c", "enum_contracted")]'

control decimal-interval-as-a-point src/data_contracts/compatibility.py \
  '    if old.single_point():' \
  '    if True:' \
  "$C::test_a_decimal_interval_is_never_within_a_finite_enum" \
  'assert found(result) == [("/x", "enum_contracted")]'

control string-candidates-letters-only src/data_contracts/compatibility.py \
  '    for index in range(len(new.values) + 1):' \
  '    for index in range(min(26, len(new.values) + 1)):' \
  "$C::test_short_strings_are_never_within_a_letter_enum" \
  'assert found(result) == [("/s", "enum_contracted")]'

control extensions-compared-as-strings src/data_contracts/model.py \
  '    return jsonout.dumps(value)' \
  '    return jsonout.dumps(str(value))' \
  "$C::test_an_extension_value_changing_kind_is_review" \
  'assert found(result) == [("/s", "extension_changed")]'

control review-hides-break src/data_contracts/compatibility.py \
  '        findings += [CompatFinding(path(key), code) for code in review]' \
  '        findings += [CompatFinding(path(key), code) for code in review]
        if review:
            continue' \
  "$C::test_a_known_break_is_reported_beside_a_review_of_the_same_key" \
  'assert result.decision == "incompatible"'

clone_control walk-skips-lookalikes oracle/manifest.py \
  '    return path in SKIP or path.startswith(tuple(top + "/" for top in SKIP))' \
  '    return path.startswith(SKIP)' \
  'FAIL: a src/ module under /sysdata' \
  bash tests/infra/test_oracle_isolation.sh

# KTD38: boolean definitions, internal errors, witnesses that read back
control boolean-definition-not-resolved src/data_contracts/model.py \
  '    if schema is True:' \
  '    if schema is True and markers:' \
  "$C::test_a_reference_to_a_boolean_definition_is_compared[true-to-string]" \
  'assert found(result) == expected'

control internal-error-called-compatible src/data_contracts/compatibility.py \
  '        return CompatResult((internal_error(exc),))' \
  '        return CompatResult(())' \
  "$C::test_an_unexpected_exception_is_an_internal_error_with_its_type_name_only" \
  'assert (result.decision, result.exit_code, found(result)) == ("error", 3, [("", "internal_error")])'

control internal-error-echoes-message src/data_contracts/compatibility.py \
  '    return CompatFinding("", "internal_error", type(exc).__name__)' \
  '    return CompatFinding("", "internal_error", str(exc))' \
  "$C::test_an_unexpected_exception_is_an_internal_error_with_its_type_name_only" \
  'assert result.findings[0].rule == "_Boom"'

control unreadable-witness-reported src/data_contracts/compatibility.py \
  '        if not _readable(payload):' \
  '        if False:' \
  "$C::test_a_witness_that_cannot_be_written_as_input_is_unavailable" \
  'assert (result.decision, found(result)) == ("incompatible", [("/n", "bound_tightened"), ("/n", "witness_unavailable")])'

control decimal-exponent-expanded src/data_contracts/compatibility.py \
  '    if value.as_tuple().exponent >= 0 and "E" not in str(value):
        value = Decimal(f"{value}.0")' \
  '    if value.as_tuple().exponent >= 0:
        value = Decimal(f"{int(value)}.0")' \
  "$C::test_a_decimal_witness_keeps_its_exponent_form" \
  'assert found(result) == [("/x", "bound_tightened")]'

control unwritable-kind-preferred src/data_contracts/compatibility.py \
  '        elif _writable(failure[1]):' \
  '        elif True:' \
  "$C::test_a_decimal_witness_keeps_its_exponent_form" \
  'assert found(result) == [("/x", "bound_tightened")]'

# Planted evaluator errors for the oracle's independent checks (KTD38): each break the evaluator then misses
# is a counterexample, and each recorded code class that differs from the matrix is reported.
clone_control planted-max-length-ignored src/data_contracts/compatibility.py \
  '        if old.min_len >= new.min_len and (new.max_len is None or (old.max_len is not None and old.max_len <= new.max_len)):' \
  '        if old.min_len >= new.min_len:' \
  'j2: counterexample at /s (evaluator said compatible)' \
  "${EVALUATE_THEN_ORACLE[@]}"

clone_control planted-null-removal-ignored src/data_contracts/compatibility.py \
  '    if new is None:
        return "kind_removed", pick(old)' \
  '    if new is None:
        return None if isinstance(old, Members) and None in old.values else ("kind_removed", pick(old))' \
  'r4: counterexample at /s (evaluator said compatible)' \
  "${EVALUATE_THEN_ORACLE[@]}"

clone_control planted-required-added-ignored src/data_contracts/compatibility.py \
  '    if old.absent and not new.absent:' \
  '    if False:' \
  'c1: counterexample at /b (evaluator said compatible)' \
  "${EVALUATE_THEN_ORACLE[@]}"

clone_control planted-upper-bound-ignored src/data_contracts/compatibility.py \
  '                and (new.high is None or (old.high is not None and old.high <= new.high)))' \
  '                and True)' \
  't4: counterexample at /n (evaluator said compatible)' \
  "${EVALUATE_THEN_ORACLE[@]}"

clone_control planted-unsupported-dropped src/data_contracts/compatibility.py \
  '        if markers:
            findings += [CompatFinding(path(key), "unsupported", m.path) for m in sorted(set(markers))]
            continue' \
  '        if markers:
            continue' \
  'kw-allOf: recorded codes are of class compatible, the matrix expects review_required' \
  "${EVALUATE_THEN_ORACLE[@]}"

# A wrong incompatible expectation in the matrix: the oracle's own pool finds no counterexample
clone_control planted-incompatible-expectation tests/compatibility-matrix/matrix.json \
  '"n": {"type": "integer", "exclusiveMaximum": 11}}, "required": ["id"], "additionalProperties": false},
     "expected": {"decision": "compatible", "findings": []}},' \
  '"n": {"type": "integer", "exclusiveMaximum": 11}}, "required": ["id"], "additionalProperties": false},
     "expected": {"decision": "incompatible", "findings": [["/n", "bound_tightened"]], "witness_key": "/n"}},' \
  "t6: no counterexample in the oracle's pool (the matrix says incompatible)" \
  bash -c 'docker compose run --rm --no-deps oracle'

# The oracle's self-hardening (KTD38): each weakening must fail its case in test_oracle_isolation.sh
clone_control mounts-in-kernel-trees-ignored oracle/check.py \
  '        if kernel_tree and fstype not in KERNEL_FILESYSTEMS:' \
  '        if False:' \
  'FAIL: a src/ mount under /dev/shm' \
  bash tests/infra/test_oracle_isolation.sh

clone_control python-env-ignored oracle/check.py \
  '    problems += [f"python_env {name}" for name in sorted(found) if image_env.get(name) != found[name]]' \
  '    problems += []' \
  'FAIL: a PYTHON* variable' \
  bash tests/infra/test_oracle_isolation.sh

clone_control isolation-flag-ignored oracle/check.py \
  '    problems = [] if isolated else ["not_isolated"]' \
  '    problems = []' \
  'FAIL: the check run without -I' \
  bash tests/infra/test_oracle_isolation.sh

# Planted evaluator errors (U9): the evaluator in the clone is mutated, evaluated.json is regenerated
# there, and the isolated oracle (the clone's compose file mounts the clone's matrix) must report each
# error at its key.
clone_control planted-enum-contraction-compatible src/data_contracts/compatibility.py \
  '        return (reason, min(missing, key=_order)) if missing else None' \
  '        return None' \
  'h1: counterexample at /c (evaluator said compatible)' \
  "${EVALUATE_THEN_ORACLE[@]}"

clone_control planted-bound-check-missing src/data_contracts/compatibility.py \
  '        return ((new.low is None or (old.low is not None and old.low >= new.low))' \
  '        return True or ((new.low is None or (old.low is not None and old.low >= new.low))' \
  'j1: counterexample at /n (evaluator said compatible)' \
  "${EVALUATE_THEN_ORACLE[@]}"

clone_control planted-additional-true-ignored src/data_contracts/model.py \
  '    additional = schema.get("additionalProperties", True)' \
  '    additional = schema.get("additionalProperties", True) if schema.get("additionalProperties", True) is not True else False' \
  'b1: counterexample at /note (evaluator said compatible)' \
  "${EVALUATE_THEN_ORACLE[@]}"

# The oracle's walk by content (KTD36): each weakening must fail its case in test_oracle_isolation.sh
clone_control walk-ignores-unknown-files oracle/check.py \
  '            problems.append(f"not_in_image {path}")' \
  '            pass' \
  'FAIL: a src/ module renamed outside /oracle' \
  bash tests/infra/test_oracle_isolation.sh

clone_control walk-ignores-changed-content oracle/check.py \
  '        elif not manifest.matches(path, expected):' \
  '        elif False:' \
  'FAIL: an image file replaced by a src/ module' \
  bash tests/infra/test_oracle_isolation.sh

clone_control walk-allows-anything-in-oracle oracle/check.py \
  '    return [f"unexpected_in_oracle {path}"]


def _unescape(field):' \
  '    return []


def _unescape(field):' \
  'FAIL: a src/ module renamed inside /oracle' \
  bash tests/infra/test_oracle_isolation.sh

[ "$failures" -eq 0 ] || { echo "m4_controls: $failures control(s) did not fail as required" >&2; exit 1; }
echo "m4_controls: passed (every mutation failed its guarding check at the assertion under test)"
