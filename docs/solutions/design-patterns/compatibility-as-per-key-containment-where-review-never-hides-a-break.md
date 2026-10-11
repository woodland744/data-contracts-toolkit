---
title: Decide schema compatibility as per-key value-set containment, and never let a review code hide a proven break
date: 2026-10-18
category: design-patterns
module: src/data_contracts/model.py, src/data_contracts/compatibility.py, oracle/differential.py
problem_type: design_pattern
component: data_model
related_components: [testing_framework]
severity: high
applies_when:
  - Deciding whether every payload valid under an old JSON Schema is valid under a new one
  - A schema subset has no cross-field constraints, so per-key reasoning is exact
  - Some keywords (pattern, format, extensions) cannot be compared exactly
tags: [compatibility, json-schema, containment, witness, pattern-undecidable, review-required, differential-oracle]
---

# Decide schema compatibility as per-key value-set containment, and never let a review code hide a proven break

## Context

The toolkit answers "is every payload valid under OLD also valid under NEW?" (old producer, new
consumer). A rule list of "safe" and "breaking" edits is easy to write and unsound: the M4 simplify
review found several cases the first evaluator called compatible without a proof (KTD37); the oracle
then gained controls that plant such errors and must report each one (KTD36, KTD38).

## Guidance

1. **Per key, compare allowed-value sets** (KTD5, KTD35). For every key K in old properties, new
   properties and a sentinel `*` for undeclared names, build `Old(K)` (values an old-valid payload may
   hold at K, absence included when K is not required, `additionalProperties` for undeclared K) and
   `New(K)`. Compatible means `Old(K)` is a subset of `New(K)` for every K. With no cross-field
   constraints in the subset, this is exactly language containment.
2. **Domains are small and exact**: per kind (`null`, `boolean`, `int`, `decimal`, `string`, opaque
   `object`/`array`), an enum set, an integer interval (bounds normalised to inclusive integers, a decimal bound rounded
   inward) or a decimal interval (exact bounds with their inclusivity), a length interval, and an unchanged pattern.
3. **What cannot be decided is review, explicitly**: any new or different pattern on the new side of
   a key is `pattern_undecidable`, as is tightening length bounds under an unchanged pattern, or a
   patterned old string against an enum. Relaxed bounds under an unchanged pattern stay compatible.
4. **Review never hides a break** (KTD37). A key's review codes are reported and its containment is
   still decided over the kinds that can be compared. A narrowing type change (number to integer)
   yields `kind_removed` with a witness next to `type_changed`. The final decision is the worst of
   error > incompatible > review_required > compatible.
5. **A contradictory old schema** (a required key with an empty `Old(K)`) admits no payload at all,
   so the comparison is `contradictory_old` (review) and no per-key findings or witnesses are made.
6. **Every incompatible finding gets a witness if one can be built**: a full old-valid payload,
   checked by the strict validator as valid under old and invalid under new, that reads back through
   the toolkit's own reader unchanged. Otherwise `witness_unavailable`, and the decision stays
   incompatible.
7. **Check it with an independent oracle**: a hand-written matrix (100 rows) and a differential check
   in a separate `oracle` service that generates old-valid payloads from both schemas' boundary
   values and seeded random payloads, and reports any the new schema rejects for a row called
   compatible. The oracle must also find a counterexample for every row the matrix calls incompatible,
   except the one row (w1) whose witness is declared unavailable.

## Why This Matters

The unsound cases were all of the form "some key needs review, so stop": an open object gaining a
patterned property, a key removed under a patterned `additionalProperties`, a number narrowed to an
integer. If review short-circuits the key, a real break ships as "needs review" and a reviewer who
approves the pattern change also approves the break without seeing it. Deciding containment for the
remaining kinds and reporting both codes makes the break block.

## When to Apply

- Any contract compatibility check (data contracts, event schemas, API payloads) that must be sound
  for the old-to-new direction.

## Examples

- Matrix row `r2` (`tests/compatibility-matrix/matrix.json`): optional `x` goes from `type: number` to
  `type: integer`: expected `incompatible`, findings `kind_removed` and `type_changed` at `/x`, witness
  key `/x` (a decimal value).
- Planted evaluator errors the oracle reports at their keys (scratch-clone controls in
  `scripts/m4_controls.sh`): enum contraction treated as compatible (`h1: counterexample at /c`), a
  missing integer bound check (`j1`, `/n`), `additionalProperties: true` ignored (`b1`, `/note`).

## Related

- `docs/solutions/logic-errors/jsonschema-enum-and-const-treat-1-and-1-point-0-as-equal.md`
  (values are typed by written form in both the evaluator and payload validation).
- streaming: `../streaming-reference-platform/docs/solutions/test-failures/oracle-needs-cases-where-the-wrong-rule-disagrees.md`.
