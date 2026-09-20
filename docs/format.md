# Contract envelope, format_version 1

A contract is one YAML 1.2 or JSON file holding an **envelope**. The envelope's `format_version` is the toolkit's format. It is separate from any `schema_version` inside the payloads. Examples: `examples/booking-v1.yaml` (streaming's real contract) and `examples/booking-v2.yaml`.

## Parsing (applies to every input: contracts, indicator manifests, policies, results)

- YAML 1.2 through a safe loader:
  - Tags, anchors and aliases are refused. So are non-JSON scalars (dates, timestamps, binary, sets).
  - Duplicate keys are refused in YAML and JSON alike.
  - Numbers are exact decimals, never floats. NaN and infinities are refused.
- Strings and keys must be valid UTF-8 with no lone surrogates. Keys must not contain C0, C1, U+2028 or U+2029.
- Limits come from the policy: 1 MiB per file and nesting depth 32 by default.
- Nothing is fetched. Every schema is inline.

## Elements

| Key | Required | Rule |
|---|---|---|
| `format_version` | yes | the integer `1` |
| `name` | yes | `^[a-z][a-z0-9_]{0,63}$`, the stable contract identity |
| `version` | yes | integer `1` to `2147483647`, the contract's revision |
| `owner.team` | yes | non-empty identifier `^[a-z0-9][a-z0-9-]{0,63}$`; no network lookup |
| `schema` | yes | a JSON Schema in the supported subset (`docs/supported-subset.md`) |
| `classifications` | yes | map of JSON Pointer (RFC 6901, `/field`) to a classification from the policy; each pointer must name a declared property |
| `retention.days` | yes | integer inside the policy's `retention_days` domain |
| `quality.indicators` | yes | list of unique ids, each resolved against a supplied indicator manifest |
| `semantics` | no | semantic metadata (below); any change between versions needs review |

Any other key, at any level of the envelope, is rejected. The regular expressions above end the match explicitly (`(?![\s\S])` in the implementation), so a trailing line terminator never passes.

`classifications`, `retention` and `quality` are **declared metadata**. The toolkit checks that they are well formed and consistent with the policy and the manifest. It does not classify data, delete anything after `retention.days`, or measure any indicator (R4).

## Semantics (optional)

```yaml
semantics:
  keys:                       # JSON Pointer -> role
    /event_id: event_identity
    /booking_id: entity_identity
    /booking_version: entity_revision
  money:                      # JSON Pointer -> unit and the field holding the currency
    /amount_minor: {unit: minor, currency_field: /currency}
  timestamps:                 # JSON Pointer -> meaning and time zone
    /event_time: {meaning: business event time, timezone: UTC}
```

- Key roles are `event_identity`, `entity_identity` and `entity_revision`.
- The money `unit` is `minor` (integer minor units of the currency) or `major`.
- Every pointer, including `currency_field`, must name a declared property.
- A structurally compatible change that adds, removes or changes any `semantics` entry is still `review_required` (R11). The structure says nothing about key identity, money units or timestamp meaning.

## Indicator manifest

```yaml
manifest_version: 1
indicators:
  - {id: completeness, description: Every eligible event is accepted by its deadline.}
```

Ids are unique and match `^[a-z][a-z0-9_]{0,63}$`. A contract that references an unknown id is a configuration error (exit 3), not an incompatible schema.

## Policy

`policy/default.policy.yaml`, `policy_version: 1`:

| Key | Default | Meaning |
|---|---|---|
| `classifications` | `[public, internal, personal]` | the local classification vocabulary; illustrative and configurable, not a compliance assessment |
| `retention_days` | `{min: 1, max: 3650}` | the allowed `retention.days` domain |
| `limits` | `{max_bytes: 1048576, max_depth: 32}` | input caps for every parsed file |

Every result records the `policy_version` it was checked against.
