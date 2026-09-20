# Compatibility direction

The toolkit evaluates one direction, **`old-producer-to-new-consumer`** (R8). A change passes only when every payload valid under the old contract is also valid under the new one, within the supported subset (`docs/supported-subset.md`).

Let `L(c)` be the set of payloads contract `c` accepts. A structural pass requires `L(old) ⊆ L(new)`. This direction says nothing about an old consumer reading new producers' messages; the reverse and full directions are deferred.

## How it is decided (KTD5)

The evaluator works per key. For every key `K` in the old properties, the new properties and an `*unknown*` key standing for every undeclared name:

- `Old(K)` is the set of values an old-valid payload may hold at `K`, including *absent* when `K` is not required. An undeclared `K` takes the old `additionalProperties` domain.
- `New(K)` is the set of values the new contract accepts there.
- The change is compatible when `Old(K) ⊆ New(K)` for every `K`. The subset has no cross-field keywords, so per-key containment is exactly `L(old) ⊆ L(new)`.

Each domain combines a type set with nullability, an enum set, a numeric interval (inclusive or exclusive, exact decimals, with integer domains normalised) and a string-length interval. A pattern is compared only for byte equality.

A failing key comes with a **witness** when one can be built: a full payload that is valid under old and invalid under new, checked against both schemas before it is reported. When no full payload can be built, the finding says `witness_unavailable`.

If the old contract's domain for some required key is empty, `L(old)` is empty. The result is then `contradictory_old` with `review_required`, never a vacuous pass.

The final decision is the worst of the structural result and the metadata findings, in the order `error` > `incompatible` > `review_required` > `compatible` (KTD6). A known break blocks even when other keys need review.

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
