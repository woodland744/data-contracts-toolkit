# Concepts

> Shared domain vocabulary for this project — entities, named processes, and status concepts with project-specific meaning. Seeded with core domain vocabulary, then accretes as ce-compound and ce-compound-refresh process learnings; direct edits are fine. Glossary only, not a spec or catch-all.

## Contracts

### Contract
One file holding an Envelope: the versioned agreement between a producer and its consumers about the payloads one stream or table carries.

### Envelope
The contract's top-level structure: identity (name, version, owning team), the payload Schema, Declared metadata and optional Semantics. Its format has its own version, separate from any version field inside payloads.

### Supported subset
The part of JSON Schema a contract may use. Every keyword is classified as compared, review, annotation, unsupported or rejected; an unknown keyword is an error, so a misspelling never passes silently.

### Declared metadata
The classifications, retention and quality indicators a contract states about its data. The toolkit checks that they are well formed and consistent with the Policy and the Indicator manifest; it never classifies, deletes or measures anything itself.

### Semantics
Optional statements of meaning the structure cannot express: which fields identify an event, an entity or a revision, the unit of a money field and where its currency is, and what a timestamp means. Any change to them needs review even when the structure is compatible.

### Policy
The settings a run is judged against: the allowed classifications and retention range, input limits, and validation deadlines. The result records which policy version was used.

### Indicator manifest
The list of quality indicator identifiers a consuming repository actually measures; a contract's indicators must resolve against it.

## Checks and outcomes

### Decision
The single outcome of a run: valid, invalid or review_required for a contract or its samples; compatible, incompatible or review_required for a change; error when no verdict could be reached. Each maps to one exit code, and only a decision may produce exit codes 1 and 2.

When several apply, the worst wins: error, then incompatible, then review_required, then compatible. A known break therefore blocks even when other keys need review.

### Finding
One reason behind a decision: a code, a location (a JSON Pointer), the rule it broke and, where relevant, the sample. Findings never carry an input value unless verbose output was asked for.

### Compatibility direction
The only question the toolkit asks of a change: is every payload valid under the old contract also valid under the new one (old producer to new consumer)?

### Allowed-value set
For one key, the values a valid payload may hold there, absence included when the key is optional. Compatibility is containment of the old key's set in the new one's, key by key, including a catch-all key for undeclared names.

### Witness
A complete payload that is valid under the old contract and invalid under the new one, proving an incompatible finding. It is checked against both schemas before it is reported; when none can be built the finding says so and stays incompatible.

### Review required
A decision for what the toolkit cannot or should not judge alone: semantic changes and a renamed contract, type, pattern, format, extension and deprecation changes, unsupported keywords, an old schema no payload can satisfy, and validation that ran out of time. It never reads as a pass. Changes to Declared metadata are reported but never change the decision.

### Result
The versioned, machine-readable record of one run: the decision, its exit code, the findings, witnesses, the hashes of every input read, and the tool and policy versions. Human output is rendered from the same record.

### Gate
The consumer-side check that turns a Result into pass or fail. It passes only valid or compatible, refuses a result of another operation or of other input files, and fails closed on anything unexpected.

## Assurance

### Oracle
An independent check of the compatibility evaluator: a hand-written change matrix plus a differential run that generates old-valid payloads and validates them against the new schema. It runs where the toolkit's code is provably absent and reads only the evaluator's recorded decisions.

### Control
A deliberate mutation of code, tests or scripts, made in a scratch clone, that must make one named test fail at the assertion under test. A suite of controls proves the tests can fail for the reason they claim.

### Evidence header
The record at the start of a milestone's evidence of the conditions a run actually saw: commit, pinned images and lock hashes, imported tool versions and the container's own limits, checked inside the run.
