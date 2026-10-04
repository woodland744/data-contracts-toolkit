# Compatibility direction

The toolkit evaluates one direction, **`old-producer-to-new-consumer`** (R8). A change passes only when every payload valid under the old contract is also valid under the new one, within the supported subset (`docs/supported-subset.md`).

Let `L(c)` be the set of payloads contract `c` accepts. A structural pass requires `L(old) ⊆ L(new)`. This direction says nothing about an old consumer reading new producers' messages; the reverse and full directions are deferred.

## How it is decided (KTD5)

The evaluator works per key. For every key `K` in the old properties, the new properties and an `*unknown*` key standing for every undeclared name:

- `Old(K)` is the set of values an old-valid payload may hold at `K`, including *absent* when `K` is not required. An undeclared `K` takes the old `additionalProperties` domain.
- `New(K)` is the set of values the new contract accepts there.
- The change is compatible when `Old(K) ⊆ New(K)` for every `K`. The subset has no cross-field keywords, so per-key containment is exactly `L(old) ⊆ L(new)`.

Each domain combines a type set with nullability, an enum set (with both `enum` and `const`, their intersection), a numeric interval (inclusive or exclusive, exact decimals, with integer domains normalised) and a string-length interval. The evaluator does no regex reasoning: where a pattern takes part in a containment it cannot decide, the key is review (`pattern_undecidable`). A key is compatible only on a proof.

A failing key comes with a **witness** when one can be built: a full payload that is valid under old and invalid under new, checked against both schemas before it is reported. When no full payload can be built, the finding says `witness_unavailable`.

If the old contract's domain for some required key is empty, `L(old)` is empty. The result is then `contradictory_old` with `review_required`, never a vacuous pass.

The final decision is the worst of the structural result and the metadata findings, in the order `error` > `incompatible` > `review_required` > `compatible` (KTD6). A known break blocks even when other keys need review.

## Findings

Each finding names the payload key it concerns: `/name` for a declared field, `/*` for every undeclared field, and `""` for the whole object. Each also carries a stable code (the table in `docs/format.md`). An incompatible finding carries a witness payload. Values are typed by their written form (KTD34): `1.0` is a decimal, not the integer `1`, and decimal witnesses are written with their fraction.

- **Incompatible** (exit 1). The codes are `required_added`, `field_removed`, `open_value_excluded`, `unknown_field_excluded`, `kind_removed`, `enum_contracted` and `bound_tightened`.
- **Review** (exit 2).
  - These codes are review: `unsupported` (the rule names the construct's schema pointer), `type_changed`, `pattern_changed`, `format_changed`, `extension_changed` and `deprecated_changed`.
  - So is `pattern_undecidable`: a new or different pattern on any key's new side (including a property added to an open object), tighter length bounds under an unchanged pattern, or a patterned string against an enum.
  - A review code does not stop the check: a key whose type narrows is incompatible with a witness, and `type_changed` is reported beside it.
  - So is `contradictory_old`. It replaces every per-key finding.
  - An unsupported construct at the root, such as `patternProperties`, makes the whole comparison review.
- **Error** (exit 3). `witness_inconsistent`: a constructed witness failed its own check, and nothing is reported as a witness. `internal_error`: the evaluator failed unexpectedly; the rule names the exception type only.
- **Info.** `witness_unavailable`: no whole old-valid payload could be built, for example a required patterned field with no sample, or one that would not read back as input (an integer longer than 64 characters). The decision stays incompatible. Every reported witness reads back through the toolkit's JSON reader as the same payload.

**Metadata.** Envelope comparisons add metadata findings, kept apart from the structural result. Semantics and name changes are review. Classification, retention, indicator and owner changes are reported only.

**The oracle.** The evaluator's decisions over the hand-written matrix (`tests/compatibility-matrix/`) are checked by an independent oracle in an isolated container (`oracle/README.md`).

## Change categories (requirement doc table)

| Change, all else equal | Decision | Why |
|---|---|---|
| Add an optional property; the old schema rejects unknown fields | compatible | old payloads never hold the key |
| Add a constrained optional property; the old schema allows unknown fields | incompatible if `Old(K)`, taken from old `additionalProperties`, holds a value the new property rejects | e.g. old `additionalProperties: true` accepts `{"note": 5}`; new `note: {type: string}` rejects it (witness `{"note": 5}` plus the required keys) |
| Add a required property | incompatible | an old payload may lack it |
| Make an optional property required | incompatible | an old payload may lack it |
| Make a required property optional | compatible structurally; metadata policy may require review | absence was not old-valid, so nothing old is excluded |
| Remove a property; the new schema rejects unknown fields | incompatible | an old payload may hold it |
| Add enum members | compatible | `Old ⊆ New` |
| Remove enum members | incompatible | witness: a removed member |
| Relax a numeric or string-length bound | compatible | |
| Tighten a bound | incompatible when an old-valid value is excluded | witness: the excluded boundary value; `exclusiveMinimum: 0` on integers equals `minimum: 1`, so that rewrite is compatible |
| Change key identity, money units or timestamp meaning (`semantics`) | review_required | the structure cannot show meaning |
| Change a `pattern`, `format` or `x-*` value | review_required | no regex reasoning; extensions carry rules the validator does not check |
| Any type change, including a wider one (integer to number) | review_required | it can change application representation or money semantics (R12) |
| Nullability added (`"string"` to `["string", "null"]`) | compatible | `Old ⊆ New` |
| Nullability removed | incompatible | witness: `null` |
| Introduce an unsupported construct | review_required | the exact path and rule are reported |

## The example change: booking v1 to v2

`examples/booking-v2.yaml` adds one optional property, `channel: {enum: [web, mobile, agent]}`, and keeps `additionalProperties: false`.

Every key except `channel` has identical domains. For `channel`, `Old(channel)` contains only *absent*, because the old schema is closed. `New(channel)` contains *absent* (the key is not required) and the three members. Absent is in New, so the change is **compatible**. The new classification, `/channel: internal`, is metadata and changes no semantics entry.

The streaming integration (U12) also adds a breaking example: a required-field or semantic change that must exit nonzero.
