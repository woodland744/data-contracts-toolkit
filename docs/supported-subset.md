# Supported schema subset

Dialect: JSON Schema 2020-12 (`https://json-schema.org/draft/2020-12/schema`), validated by
jsonschema 4.26.0. `format` is not asserted. The rules below are `src/data_contracts/subset.py`,
the one source the toolkit's checks use (KTD4).

## Shape

A contract schema is a **root object** whose properties are **scalar property schemas**:

- The root has `"type": "object"`, `properties`, `required` and `additionalProperties`. `additionalProperties` is `true`, `false` or a property schema, and it sets the domain of undeclared keys.
- A property schema admits only `string`, `integer`, `number` and `boolean` values. Nullability is written only as a type list containing `"null"`, for example `["string", "null"]`. OpenAPI's `nullable` is rejected.
- A property without `type` takes the types of its `enum` or `const` members. Streaming's `event_type`, `status`, `currency` and `schema_version` are written this way.
- `$ref` is allowed only as `#/$defs/<name>`, and is inlined before comparison. Definitions are leaf schemas: any `$ref` at or below a `$defs` entry is a `reference_chain`, so no cycle (through `not`, `anyOf` or any other applicator) can reach payload validation. External references and anything else are errors, and nothing is ever fetched. `$dynamicRef` and `$dynamicAnchor` are rejected.
- Nested objects and arrays (a property of `type` `object` or `array`) are outside the subset. Payload validation still checks them, but compatibility marks them Unsupported, which means `review_required`.

## Categories

| Category | Payload validation | Compatibility (old producer to new consumer) |
|---|---|---|
| compared | checked | normalised into the per-key model and compared (`docs/compatibility-direction.md`) |
| review | checked, except `x-*`, `format` and `deprecated` | equal on both sides: no finding; any difference: `review_required` |
| annotation | ignored | ignored |
| unsupported | checked where jsonschema supports it | `review_required` with the exact path and rule (R7, R11) |
| rejected | the contract is an error | the contract is an error |

A keyword in none of these rows is rejected as **unknown**, unless it starts with `x-`. Rejecting unknown keywords keeps a misspelling from being silently ignored.

## Keyword table

<!-- keyword-table:start (scripts/render_doc_tables.py) -->

| Keyword | Category | Where | Rule |
|---|---|---|---|
| `$schema` | annotation | root | must be https://json-schema.org/draft/2020-12/schema; any other dialect is an error |
| `$id` | annotation | root | root only: a nested $id changes reference resolution and is rejected |
| `type` | compared | root and property | root: "object"; property: a scalar type or a list of them, "null" for nullability |
| `properties` | compared | root | each value is a property schema |
| `required` | compared | root | presence of each key |
| `additionalProperties` | compared | root | true, false or a property schema: the domain of undeclared keys |
| `$defs` | compared | root | property schemas reached by $ref; inlined before comparison |
| `$ref` | compared | property | `#/$defs/<name>` only, no chains or cycles; anything else is an error |
| `enum` | compared | property | finite set of scalar members; without type, the members' types |
| `const` | compared | property | a one-member enum |
| `minimum` | compared | property | inclusive lower bound, exact decimal |
| `maximum` | compared | property | inclusive upper bound, exact decimal |
| `exclusiveMinimum` | compared | property | exclusive lower bound, exact decimal |
| `exclusiveMaximum` | compared | property | exclusive upper bound, exact decimal |
| `minLength` | compared | property | string length lower bound (code points) |
| `maxLength` | compared | property | string length upper bound (code points) |
| `pattern` | review | property | byte-identical on both sides is equal; any other change needs review |
| `format` | review | property | not asserted by validation; any change needs review |
| `title` | annotation | root and property | ignored |
| `description` | annotation | root and property | ignored |
| `$comment` | annotation | root and property | ignored |
| `examples` | annotation | root and property | ignored |
| `default` | annotation | root and property | ignored; never applied to payloads |
| `deprecated` | review | root and property | not validated; a field newly marked or unmarked deprecated needs review |
| `readOnly` | annotation | root and property | ignored |
| `writeOnly` | annotation | root and property | ignored |
| `allOf` | unsupported | root and property | validated for payloads; compatibility review_required |
| `anyOf` | unsupported | root and property | validated for payloads; compatibility review_required |
| `oneOf` | unsupported | root and property | validated for payloads; compatibility review_required |
| `not` | unsupported | root and property | validated for payloads; compatibility review_required |
| `if` | unsupported | root and property | validated for payloads; compatibility review_required |
| `then` | unsupported | root and property | validated for payloads; compatibility review_required |
| `else` | unsupported | root and property | validated for payloads; compatibility review_required |
| `dependentRequired` | unsupported | root and property | validated for payloads; compatibility review_required |
| `dependentSchemas` | unsupported | root and property | validated for payloads; compatibility review_required |
| `propertyNames` | unsupported | root and property | validated for payloads; compatibility review_required |
| `patternProperties` | unsupported | root and property | validated for payloads; compatibility review_required |
| `minProperties` | unsupported | root and property | validated for payloads; compatibility review_required |
| `maxProperties` | unsupported | root and property | validated for payloads; compatibility review_required |
| `unevaluatedProperties` | unsupported | root and property | validated for payloads; compatibility review_required |
| `items` | unsupported | root and property | validated for payloads; compatibility review_required |
| `prefixItems` | unsupported | root and property | validated for payloads; compatibility review_required |
| `contains` | unsupported | root and property | validated for payloads; compatibility review_required |
| `minContains` | unsupported | root and property | validated for payloads; compatibility review_required |
| `maxContains` | unsupported | root and property | validated for payloads; compatibility review_required |
| `minItems` | unsupported | root and property | validated for payloads; compatibility review_required |
| `maxItems` | unsupported | root and property | validated for payloads; compatibility review_required |
| `uniqueItems` | unsupported | root and property | validated for payloads; compatibility review_required |
| `unevaluatedItems` | unsupported | root and property | validated for payloads; compatibility review_required |
| `multipleOf` | unsupported | root and property | validated for payloads; compatibility review_required |
| `contentEncoding` | unsupported | root and property | validated for payloads; compatibility review_required |
| `contentMediaType` | unsupported | root and property | validated for payloads; compatibility review_required |
| `contentSchema` | unsupported | root and property | validated for payloads; compatibility review_required |
| `$anchor` | unsupported | root and property | validated for payloads; compatibility review_required |
| `$vocabulary` | rejected | root and property | custom vocabularies are not supported |
| `$dynamicRef` | rejected | root and property | dynamic references are not supported (only #/$defs/<name>) |
| `$dynamicAnchor` | rejected | root and property | dynamic references are not supported (only #/$defs/<name>) |
| `$recursiveRef` | rejected | root and property | draft 2019-09; not part of 2020-12 |
| `$recursiveAnchor` | rejected | root and property | draft 2019-09; not part of 2020-12 |
| `definitions` | rejected | root and property | draft-07 spelling; use $defs |
| `dependencies` | rejected | root and property | draft-07; use dependentRequired or dependentSchemas |
| `nullable` | rejected | root and property | OpenAPI; write a type list with "null" |
| `x-*` | review | root and property | x-*: extension, ignored by validation; any change needs review |

<!-- keyword-table:end -->

## Streaming's booking contract, feature by feature

The first consumer's contract is `streaming-reference-platform/contracts/booking-envelope/v1.schema.json`. It is vendored at `tests/vendor/streaming/` and recorded by SHA-256. Every keyword it uses maps to a rule that lets the toolkit analyse it: none is unsupported or rejected. `tests/test_feature_inventory.py` fails if the contract starts using a keyword that the table lacks, or uses one where its rule does not allow it.

| Where | Keyword | Category | How the streaming contract uses it |
|---|---|---|---|
| root | `$schema` | annotation | the 2020-12 dialect URI |
| root | `$id` | annotation | the contract's identifier URI |
| root | `title`, `description` | annotation | prose, including the runtime check order |
| root | `type` | compared | `"object"` |
| root | `additionalProperties` | compared | `false`: a closed object |
| root | `required` | compared | all 13 properties |
| root | `properties` | compared | 13 scalar properties |
| root | `$defs` | compared | `id` and `timestamp`, both reached by `$ref` |
| root | `x-status-by-event-type` | review | a cross-field rule that streaming enforces at runtime; the toolkit neither validates nor compares it, and any change needs review |
| property | `$ref` | compared | `#/$defs/id` (4 properties), `#/$defs/timestamp` (3) |
| property | `enum` | compared | untyped string enums: `event_type`, `status`, `currency` |
| property | `const` | compared | `schema_version: {const: 1}`, an untyped integer one-member enum |
| property | `type` | compared | `integer` on `booking_version` and `amount_minor`; `string` on both `$defs` |
| property | `minimum`, `maximum` | compared | integer bounds `[1, 2^53-1]` and `[0, 2^53-1]`, exact |
| property | `pattern` | review | the `id` and `timestamp` patterns: identical on both sides compares equal, and any change needs review (no regex reasoning) |

What this means for compatibility checks on the streaming contract:
- Adding an optional property, or adding enum members, is decided structurally.
- So are widening or tightening the integer bounds and making a property optional or required.
- Changing a pattern or the status rule always needs review.
- `x-status-by-event-type` is not enforced by payload validation. The example payload `status-mismatch-not-checked.json` is valid to the validator, and streaming rejects it at runtime.
