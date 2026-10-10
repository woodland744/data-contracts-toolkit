# Contract envelope, format_version 1

A contract is one YAML 1.2 or JSON file holding an **envelope**. The envelope's `format_version` is the toolkit's format. It is separate from any `schema_version` inside the payloads. Examples: `examples/booking-v1.yaml` (streaming's real contract) and `examples/booking-v2.yaml`.

## Parsing (applies to every input: contracts, indicator manifests, policies, results)

- YAML 1.2, read from the parser's event stream with no constructors:
  - Every tag (including `!`, `!!str` and `!!binary`), anchor, alias, merge key (`<<`) and directive (`%YAML`, `%TAG`) is refused. So is more than one document.
  - Unquoted values are resolved by the YAML 1.2 core schema, limited to JSON values: null, booleans, integers and decimals.
  - An unquoted value that YAML 1.1 reads differently is refused, never coerced. This covers `yes`, `no`, `on`, `off`, `y`, `n`, dates and timestamps, `0o17`, `0x1F`, `1_000`, `1:20`, `017`, `+1`, `.5` and `1.2.3`. Quote such a value to make it a string.
  - Raw U+0085, U+2028 and U+2029 are refused anywhere in YAML source, because the YAML parser would fold or split them. So are a carriage return without a following line feed, and control or non-printable characters. Write any of them as an escape in a double-quoted string.
  - Duplicate keys are refused in YAML and JSON alike. Keys must be strings.
  - Numbers are exact decimals, never floats. NaN and infinities are refused. So is any number written with more than 64 characters, and any number whose magnitude is beyond 10^1000 or below 10^-1000 (`number_out_of_range`). A short literal such as `1e999999999` would otherwise name an enormous value.
- Nesting depth is counted while parsing (the YAML events, or a scan of the JSON brackets before `json.loads`). Depth 33 or more fails as `too_deep` without recursion.
- A file is opened without following symlinks and without blocking (a FIFO is refused). It must be a regular file whose name ends in `.json`, `.yaml` or `.yml`. A byte order mark is refused.
- Strings and keys must be valid UTF-8 with no lone surrogates, including escaped ones such as a lone `\ud800` escape. Keys must not contain C0, C1, U+2028 or U+2029.
- Limits come from the policy: 1 MiB per file and nesting depth 32 by default.
- Nothing is fetched. Every schema is inline.

## Elements

| Key | Required | Rule |
|---|---|---|
| `format_version` | yes | the integer `1`. `format_version`, `version` and `retention.days` must be JSON integers: `1.0` or `1e0` is an exact decimal, not an integer, and is refused. `schemas/envelope.v1.json` agrees, with `type: integer`. |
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
- A money entry has exactly `unit` and `currency_field`. The `unit` is `minor` (integer minor units of the currency) or `major`.
- A timestamp entry has exactly `meaning` and `timezone`. `meaning` is 1 to 200 characters with no control or line separator characters. `timezone` matches `[A-Za-z0-9_+:/-]{1,64}`, for example `UTC`.
- Every pointer, including `currency_field`, must name a declared top-level property. A pointer below a property (`/a/b`) never does.
- A structurally compatible change that adds, removes or changes any `semantics` entry is still `review_required` (R11). The structure says nothing about key identity, money units or timestamp meaning.

## Indicator manifest

```yaml
manifest_version: 1
indicators:
  - {id: completeness, description: Every eligible event is accepted by its deadline.}
```

`manifest_version` is 1. Each entry has exactly `id` and `description`. Ids are unique and match `^[a-z][a-z0-9_]{0,63}$`, and a description is non-empty with no control or line separator characters.

How problems are reported:
- A contract that references an id the manifest lacks gets the finding `unresolved_indicator` (exit 1).
- A contract that references indicators while no manifest is given is a configuration error, `indicator_manifest_missing` (exit 3). So is a malformed manifest (`invalid_indicator_manifest`).
- Neither of these is ever reported as an incompatible schema.

## Policy

`policy/default.policy.yaml`, `policy_version: 1`:

| Key | Default | Meaning |
|---|---|---|
| `classifications` | `[public, internal, personal]` | the local classification vocabulary; illustrative and configurable, not a compliance assessment |
| `retention_days` | `{min: 1, max: 3650}` | the allowed `retention.days` domain |
| `limits` | `{max_bytes: 1048576, max_depth: 32}` | input caps for every parsed file |
| `validation` | `{sample_deadline_ms: 2000, total_deadline_ms: 600000, worker_memory_mib: 512}` | bounded sample validation (10 to 60000 ms per sample, 1000 to 3600000 ms in total and at least the per-sample deadline, 128 to 4096 MiB) |

The policy file has exactly these keys, with these bounds:
- `policy_version` is 1;
- the vocabulary is a non-empty list of unique identifiers;
- `retention_days.min` and `max` are integers with 1 ≤ min ≤ max ≤ 36500;
- `limits.max_bytes` is 1 to 64 MiB, and `limits.max_depth` is 1 to 256.

A policy that breaks any of these is a configuration error, `invalid_policy` (exit 3). Every envelope result records the policy it was checked against, including its `policy_version`. The result format (M5) publishes it.

## Checking samples

`check-samples` validates every file below a samples directory against the contract's schema, after the envelope checks pass. The samples are read by the same parser, and validated by the pinned jsonschema 2020-12 validator with `format` not asserted (R5).

**Sample IDs.**
- A sample's ID is its path relative to the samples directory, with `/` separators. Results are sorted by ID, so creation order never matters.
- Every character outside printable ASCII in a file name is shown escaped (`\uXXXX`).
- Symlinks are not followed. A symlink, FIFO or other non-file is reported as `sample_unreadable` with the parser's code.
- A file that does not end in `.json`, `.yaml` or `.yml` is reported as `sample_not_json_or_yaml`, never skipped.

**Findings.** Each finding is (sample, JSON Pointer, code, rule), and the rule is the failing keyword.
- A `required` finding names each missing field (`/currency`).
- An `additionalProperties` finding names each unexpected field (`/note`), not their parent object. An unexpected key that does not look like a field name is shown by position (`/<?14>`).

**Numbers.**
- Numbers are compared exactly: `9007199254740992` fails `maximum: 9007199254740991`.
- A number written with a fraction or an exponent (`1.0`, `1e3`) is an exact decimal, so it fails `type: integer`. This matches the envelope rules (KTD28, KTD30).
- `enum` and `const` are typed the same way (KTD34): a decimal never equals an integer member, so `1.0` does not match `1`, and an integer never matches a decimal member. Booleans never equal numbers. Two decimals compare by value, so `1.50` matches `1.5`.

**Redaction (R6).** Values are redacted by default: a finding names the place and the rule only. Field names are part of the path and are not redacted. A name that does not look like a field name is shown as `<?N>`: N is its position in the payload object, or in `required` for a missing field. Verbose mode adds the offending value, rendered as JSON with every character outside printable ASCII escaped, and cut at 120 characters.

**Bounded validation (KTD33).**
- Samples are validated in one worker process, which gets the schema once. It reads, parses and validates each sample under an address-space cap (`validation.worker_memory_mib`). Only the sample's ID and its outcome come back.
- Each sample must finish within `validation.sample_deadline_ms` (default 2000). Otherwise the worker is killed, the sample is `sample_validation_timeout` (rule: the deadline in ms), and a fresh worker takes the remaining samples.
- All samples share `validation.total_deadline_ms` (default 600000), counted from the first worker being ready. Once it is spent, each remaining sample is `sample_not_checked`. A worker that stops on a sample (for example on unbounded recursion) gives `sample_validation_aborted`.
- These outcomes depend on the deadline and on the host. They are never treated as valid: they make the decision `review_required` (exit 2), unless some sample is invalid (`invalid`, exit 1). The result records both deadlines and says so.
- This guards against a contract pattern that backtracks catastrophically, such as `^(a+)+$`, on a crafted sample.

**Unsupported constructs (R7).** The result lists the schema pointers that payload validation checks but the compatibility subset does not: unsupported keywords, keywords outside the places their rule allows, and non-scalar property types.

**Configuration errors (exit 3).** Each of these is a configuration error:
- a missing path, or a file or symlink in place of the directory;
- a directory that cannot be listed;
- an empty directory;
- more than 10,000 files, or more than 20,000 entries counting directories.

A contract whose `pattern` or `patternProperties` key does not compile gets the envelope finding `invalid_pattern`, so payload validation never meets it.

## Commands and results (result_version 1)

```text
data-contract validate CONTRACT [--indicators FILE]
data-contract check-samples CONTRACT DIRECTORY [--indicators FILE] [--verbose]
data-contract compatibility OLD NEW [--direction old-producer-to-new-consumer] [--samples DIRECTORY] [--indicators FILE] [--verbose]
common options: [--policy FILE] [--format human|json] [--output FILE]
```

`check-samples` and `compatibility` check the envelopes first; an invalid envelope makes the decision `invalid` and nothing else is checked. `--samples` gives `compatibility` old payloads to build witnesses from (an unreadable one is listed in `details.samples_ignored` and otherwise ignored).

Every run builds one result, the JSON object below (`src/data_contracts/schemas/result.v1.json`, checked before it is written), printed as text (`--format human`, the default) or JSON. `--output FILE` also writes the JSON to FILE through a new file in the same directory, fsynced and renamed into place: a failed write leaves the old file as it was and no partial file, and gives `output_unwritable` (exit 3).

| Field | Meaning |
|---|---|
| `result_version` | 1. A reader must refuse any other value (R16). |
| `operation`, `direction` | `validate`, `check-samples` or `compatibility`; the direction is `old-producer-to-new-consumer` for `compatibility` and `null` otherwise. |
| `decision`, `exit_code` | `valid` or `compatible` (0), `invalid` or `incompatible` (1), `review_required` (2), `error` (3). |
| `findings[]` | `code`, `severity`, `path` (JSON Pointer), `explanation` (the rule text), `rule`, `input` (which input: `contract`, `old`, `new`, `samples`, `policy`, `indicators`, `output`), `sample`, `value` (only with `--verbose`) and `witness_id`. Sorted by (path, code, sample, input, rule). |
| `witnesses` | Witness payloads by id (`w1`, `w2`, ... in finding order). A witness built while `--samples` was given may hold sample values, so it is `null` unless `--verbose` is given (R6). |
| `input_hashes` | `sha256:` of the raw bytes of each input actually read, keyed by role (`contract`, `old`, `new`, `policy`, `indicators`) and, for samples, by sample ID (`null` for a file that was not read). File paths are never recorded. |
| `tool_version`, `policy_version` | The toolkit's version and the policy's (`null` when the policy could not be read). |
| `notices`, `details` | Fixed notices (declared metadata enforces nothing at runtime; sample timing is host-dependent; redacted witnesses), and per-operation details (sample deadlines, count, compatibility gaps). |

Nothing in a result holds a time or a local path, and the same inputs give the same bytes under any locale or time zone. The human output shows the same decision and finding codes, one `finding:` line each; every string from an input is shown with characters outside printable ASCII escaped.

Exit codes: 0 pass, 1 invalid or incompatible, 2 review required, 3 an input, configuration or run error. A bad command line is `usage_error` and any unexpected failure is `internal_error` (its rule is the exception's type name only); both exit 3, so Python's own exit codes (1 and 2) never appear. If even that result cannot be built or written, `data-contract` prints one fixed `internal_error` line to standard error and exits 3.

**The consumer gate.** `data-contract-gate RESULT.json [--exit-code N] [--operation NAME] [--input ROLE=FILE]...` (also `python -m data_contracts.gate`, or a copy of `gate.py`, which uses the standard library only) exits 0 only for a well-formed result with `result_version` 1 whose decision is `valid` or `compatible`, whose `exit_code` matches the decision and, with `--exit-code`, the command's own exit code. With `--operation` the result must be of that operation, and with `--input ROLE=FILE` its input hash for ROLE (`contract`, `old`, `new`, `policy`, `indicators`) must be the SHA-256 of FILE. Anything else exits 1 with one line naming the rule, never a value from the file. `examples/ci-consumer/contract-gate.sh` is a consumer CI step built on both.

## Errors and findings

Every problem has a stable code. **Input** errors (the parser) and **configuration** errors (policy, indicator manifest) stop the run with exit 3: the contract could not be checked. **Findings** describe an invalid envelope, exit 1.

Each one names the JSON Pointer of its place and the rule below, and never the offending value. File-level input errors have no pointer. Input errors also carry the line and column when the parser knows them; findings carry the pointer only. A key appears in a path when it looks like a field name. Any other key is shown as `<?N>`, where N is its 1-based position in its object, so two such keys never share a path.

There is at most one finding per pointer, and the more specific rule wins. The meta-schema's generic `invalid_schema` gives way to a rule code at the same place (for example `rejected_keyword` for a nested `$id: 5`). Otherwise the order of the table below decides. A malformed schema, `properties` or `$defs` is reported once, and pointers or references into it are then not cross-checked.

<!-- error-codes:start (scripts/render_doc_tables.py) -->

| Code | Kind | Exit | Rule |
|---|---|---|---|
| `not_found` | input | 3 | the file does not exist |
| `symlink` | input | 3 | the path is a symbolic link; pass the file itself |
| `not_regular_file` | input | 3 | the path is not a regular file |
| `unreadable` | input | 3 | the file cannot be read |
| `too_large` | input | 3 | the file is larger than the size limit |
| `unsupported_extension` | input | 3 | the file name must end in .json, .yaml or .yml |
| `invalid_utf8` | input | 3 | the file is not valid UTF-8 |
| `bom` | input | 3 | a byte order mark is not allowed |
| `line_separator` | input | 3 | a raw U+0085, U+2028 or U+2029 is not allowed in YAML; write it as an escape |
| `bare_carriage_return` | input | 3 | a carriage return must be followed by a line feed |
| `invalid_character` | input | 3 | a control or non-printable character is not allowed in YAML |
| `invalid_yaml` | input | 3 | the YAML is malformed |
| `invalid_json` | input | 3 | the JSON is malformed |
| `multiple_documents` | input | 3 | only one YAML document is allowed |
| `empty_document` | input | 3 | the document is empty |
| `directive_not_allowed` | input | 3 | YAML directives (%YAML, %TAG) are not allowed |
| `tag_not_allowed` | input | 3 | YAML tags are not allowed |
| `anchor_not_allowed` | input | 3 | YAML anchors are not allowed |
| `alias_not_allowed` | input | 3 | YAML aliases are not allowed |
| `merge_key` | input | 3 | the YAML merge key << is not allowed |
| `too_deep` | input | 3 | nesting is deeper than the depth limit |
| `duplicate_key` | input | 3 | a key appears twice in one object |
| `non_string_key` | input | 3 | object keys must be strings |
| `key_character` | input | 3 | a key contains a control or line separator character |
| `lone_surrogate` | input | 3 | a string contains a lone surrogate |
| `nan_or_infinity` | input | 3 | NaN and infinities are not allowed |
| `number_too_long` | input | 3 | a number is longer than 64 characters |
| `number_out_of_range` | input | 3 | a number's magnitude is beyond 10^1000 or below 10^-1000 |
| `ambiguous_scalar` | input | 3 | an unquoted value that YAML 1.1 and 1.2 read differently (dates, yes/no, octal, underscores, sexagesimal); quote it |
| `indicator_manifest_missing` | configuration | 3 | the contract references quality indicators but no indicator manifest was given |
| `invalid_indicator_manifest` | configuration | 3 | the indicator manifest is not valid |
| `invalid_policy` | configuration | 3 | the policy is not valid |
| `samples_not_a_directory` | configuration | 3 | the samples path is not a directory (symlinks are not followed) |
| `samples_unreadable` | configuration | 3 | a directory below the samples path cannot be listed |
| `no_samples` | configuration | 3 | the samples directory holds no files |
| `too_many_samples` | configuration | 3 | the samples directory holds more entries than the limit (docs/format.md) |
| `validation_worker_failed` | configuration | 3 | the sample validation worker could not start |
| `envelope_not_object` | envelope finding | 1 | the envelope must be an object |
| `unknown_key` | envelope finding | 1 | this key is not part of the envelope format |
| `missing_element` | envelope finding | 1 | a required element is missing |
| `wrong_type` | envelope finding | 1 | the element has the wrong type |
| `unsupported_format_version` | envelope finding | 1 | format_version must be the integer 1 |
| `invalid_name` | envelope finding | 1 | name must match [a-z][a-z0-9_]{0,63} |
| `invalid_version` | envelope finding | 1 | version must be an integer from 1 to 2147483647 |
| `invalid_owner_team` | envelope finding | 1 | owner.team must match [a-z0-9][a-z0-9-]{0,63} |
| `invalid_pointer` | envelope finding | 1 | not a JSON Pointer (RFC 6901) to a field |
| `unknown_classification_path` | envelope finding | 1 | the pointer does not name a declared top-level property |
| `unknown_classification` | envelope finding | 1 | the classification is not in the policy's vocabulary |
| `retention_out_of_domain` | envelope finding | 1 | retention.days is outside the policy's allowed domain |
| `invalid_indicator_id` | envelope finding | 1 | an indicator id must match [a-z][a-z0-9_]{0,63} |
| `duplicate_indicator` | envelope finding | 1 | the indicator is listed twice |
| `unresolved_indicator` | envelope finding | 1 | the indicator is not in the indicator manifest |
| `invalid_semantics` | envelope finding | 1 | the semantic declaration is not valid |
| `unknown_semantics_path` | envelope finding | 1 | the pointer does not name a declared top-level property |
| `schema_not_object` | envelope finding | 1 | the schema's root must be type object |
| `unsupported_dialect` | envelope finding | 1 | $schema must be https://json-schema.org/draft/2020-12/schema |
| `invalid_schema` | envelope finding | 1 | the schema is not valid under the 2020-12 meta-schema at this keyword |
| `unknown_keyword` | envelope finding | 1 | the keyword is not a JSON Schema 2020-12 keyword (extensions start with x-) |
| `rejected_keyword` | envelope finding | 1 | the keyword is rejected by the supported subset (docs/supported-subset.md) |
| `invalid_reference` | envelope finding | 1 | $ref must be #/$defs/<name> naming an existing definition |
| `reference_chain` | envelope finding | 1 | a definition must be a leaf: no $ref inside $defs, and no $ref to a definition that is one |
| `invalid_pattern` | envelope finding | 1 | the regular expression does not compile (payload validation runs it with Python's re) |
| `sample_invalid` | sample finding | 1 | the sample does not satisfy the schema at this path; the rule is the failing keyword |
| `sample_unreadable` | sample finding | 1 | the sample cannot be read or parsed; the rule is the parser's code |
| `sample_not_json_or_yaml` | sample finding | 1 | a file in the samples directory does not end in .json, .yaml or .yml |
| `sample_validation_timeout` | sample finding | 2 | validation did not finish within the per-sample deadline (the rule, in ms); the worker was replaced |
| `sample_not_checked` | sample finding | 2 | the total deadline (the rule, in ms) ran out before this sample was validated |
| `sample_validation_aborted` | sample finding | 2 | the validation worker stopped on this sample (the rule names why) |
| `required_added` | compatibility finding | 1 | the new schema requires a field an old payload may omit |
| `field_removed` | compatibility finding | 1 | an old payload may hold this field; the new schema no longer accepts it |
| `open_value_excluded` | compatibility finding | 1 | the old schema accepted any value here (undeclared); the new declaration excludes some |
| `unknown_field_excluded` | compatibility finding | 1 | the old schema accepted undeclared fields the new one excludes |
| `kind_removed` | compatibility finding | 1 | a kind of value (null, integer, decimal, string, ...) the old schema accepted is gone |
| `enum_contracted` | compatibility finding | 1 | an allowed value was removed |
| `bound_tightened` | compatibility finding | 1 | a numeric or length bound excludes an old valid value |
| `unsupported` | compatibility finding | 2 | a construct outside the supported subset (the rule names its schema pointer) |
| `type_changed` | compatibility finding | 2 | the declared type changed; a type change needs review, even when wider (R12) |
| `pattern_changed` | compatibility finding | 2 | the pattern changed; patterns are compared as text, not reasoned about |
| `format_changed` | compatibility finding | 2 | the format changed |
| `extension_changed` | compatibility finding | 2 | an x-* extension changed (the rule names it) |
| `deprecated_changed` | compatibility finding | 2 | the deprecated flag changed |
| `pattern_undecidable` | compatibility finding | 2 | a pattern takes part in a containment the evaluator cannot decide (a new or different pattern, tighter length bounds under a pattern, or patterned strings against an enum) |
| `contradictory_old` | compatibility finding | 2 | no value satisfies this required field in the old schema, so no old payload exists |
| `witness_unavailable` | compatibility finding | - | no full old-valid payload could be built (for example a required patterned field without a sample); the decision stands |
| `witness_inconsistent` | compatibility finding | 3 | a constructed witness failed its own check; nothing is reported as a witness |
| `internal_error` | compatibility finding | 3 | the evaluator failed unexpectedly (the rule names the exception type, never its message); nothing is decided |
| `semantics_changed` | metadata finding | 2 | a semantic declaration (key role, money unit or timestamp meaning) was added, removed or changed; it needs review even when the structure is compatible |
| `name_changed` | metadata finding | 2 | the contract's name changed: the two files describe different contracts |
| `classification_changed` | metadata finding | - | a declared classification was added, removed or changed (metadata only) |
| `retention_changed` | metadata finding | - | the declared retention changed (metadata only) |
| `indicators_changed` | metadata finding | - | the declared quality indicators changed (metadata only) |
| `owner_changed` | metadata finding | - | the owning team changed (metadata only) |
| `usage_error` | run | 3 | the command line is not valid (see --help) |
| `output_unwritable` | run | 3 | the result could not be written to the --output path; no partial file was left |

<!-- error-codes:end -->
