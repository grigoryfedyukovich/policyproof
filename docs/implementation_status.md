# Implementation status — checkpoint 0.2.0

## Complete in this checkpoint

### Source documents

- Deterministic Unicode and line-ending normalization.
- Stable content-derived document and source-span IDs.
- Block classification for headings, paragraphs, list items, table rows, and code blocks.
- Normalized offsets plus line/column coordinates.
- SQLite-backed document and span storage.

### Policy model builder boundary

- Closed `PolicyUnitEnvelope` structured-output schema.
- Exact document, span, base-module ID, and semantic-hash binding.
- Provenance range validation relative to each source span.
- Deterministic diagnostics for schema failures, unknown spans, bad ranges, missing provenance, duplicate declarations/rules, unknown symbols, ambiguous aliases, and semantic duplicate rules.
- Validated provisional policy-module composition.
- Review UI for source-to-proposal inspection and diagnostics.

### Answer verifier boundary

- Multiple claims per translator output.
- Solver-based strict semantic equivalence with explicit `EQUIVALENT`, `DIFFERENT`, `VACUOUS`, and `UNKNOWN` comparison states.
- Conservative one-to-one claim alignment across translators.
- Claim-level confidence, missing-translator reporting, and abstention.
- Batch ensemble endpoint while retaining the original one-claim compatibility endpoint.

### Persistence and audit

- Draft, published, and archived policy-model versions.
- Publication checks for type safety, blocking ambiguities, and linter errors.
- One active published version per model.
- Translation-run metadata storage.
- Append-only SHA-256 hash-chained audit events with chain verification.

### Provider integration boundary

- Provider-neutral structured-output protocol.
- Deterministic fixture provider for tests and offline development.
- Optional injected Responses-style client adapter without importing a network SDK into the trusted kernel.
- Bounded claim and policy-unit service payloads containing vocabulary and source spans, never solver code.

### Verification

- 18 automated tests pass.
- Python bytecode compilation and CLI demos pass.

## Next implementation checkpoint

1. Document-wide build orchestration with resumable span jobs.
2. Symbol candidate retrieval, clustering, and human merge decisions.
3. Policy-unit composition conflicts and targeted repair requests.
4. Structured-English rule editor and source-highlight review UI.
5. Manual and solver-generated policy test cases.
6. Immutable verification bundles containing policy version, translations, solver evidence, and audit hashes.
7. Evaluation harness for soundness, false-positive rate, recall, latency, and translation disagreement.
