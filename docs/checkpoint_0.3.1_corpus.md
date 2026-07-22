# Checkpoint 0.3.1 — Local Synthetic Corpus, Tests, and Mocks

## Delivered

- Extended the main specification with a local synthetic query/output corpus requirement.
- Added a normative 14-section corpus specification covering scope, non-claims, taxonomy, schemas, storage, determinism, integrity, mocking, tests, release gates, and leakage controls.
- Added six deterministic synthetic policy domains.
- Generated 6,000 local natural-language user queries.
- Generated 18,000 stored structured translator outputs, exactly three per query.
- Added checksummed JSONL shards, manifest, manifest checksum, policy files, and exported JSON Schemas.
- Added `CorpusStore` for streaming and random-access fixture use.
- Added `CorpusReplayProvider` implementing the production structured-output provider protocol.
- Added deterministic generator, integrity checker, and stratified regression runner.
- Added CLI commands:
  - `policyproof generate-corpus`
  - `policyproof verify-corpus`
  - `policyproof run-corpus-regression`

## Query distribution

| Category | Queries |
|---|---:|
| Clean single-claim | 3,600 |
| Clean multi-claim | 900 |
| Semantic disagreement | 300 |
| Declared ambiguity | 300 |
| Unsupported | 450 |
| Adversarial/intake failure | 450 |
| **Total** | **6,000** |

Each of the six domains contributes 1,000 queries.

## Output distribution

- 18,000 total translator outputs.
- 16,794 expected to pass structured intake.
- 1,206 intentionally expected to fail intake.
- Variants include canonical output, commutative reordering, double negation, opposite conclusion, declared ambiguity, unsupported fragments, stale hashes, unknown symbols, extra fields, malformed JSON, and duplicate claim IDs.

## Validation completed

- 50 automated tests passed.
- Ruff lint and formatting passed.
- mypy passed across 46 source files.
- Python bytecode compilation passed.
- Full corpus manifest, SHA-256, schema, count, policy-binding, and relationship validation passed.
- All 18,000 translator outputs were checked against their declared intake expectation.
- A 600-case stratified end-to-end run passed:
  - 1,800 outputs checked;
  - 300 typed gold claims directly verified;
  - expected batch alignment outcomes confirmed.
- A clean regeneration produced an identical manifest and identical shard hashes.

## Interpretation

This checkpoint substantially expands deterministic engineering coverage and offline mocks. The synthetic corpus is not a substitute for held-out human evaluation and must not be cited as evidence of live-model accuracy, soundness, or recall.
