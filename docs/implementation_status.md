# Implementation status — checkpoint 0.3.1

## Synthetic specification and fixture corpus

- Added a normative local synthetic-corpus specification covering scope, non-claims, file contracts, generation determinism, integrity checks, mock-provider behavior, leakage controls, and release gates.
- Added six synthetic domain policy models spanning `Int`, `Real`, `>=`, and `<=` reasoning.
- Generated and stored 6,000 local natural-language queries and 18,000 translator outputs in checksummed JSONL shards.
- Exported JSON Schemas for corpus cases, outputs, manifests, and translation envelopes.
- Added clean single-claim, clean multi-claim, semantic-disagreement, declared-ambiguity, unsupported, adversarial, and partial-intake-failure categories.
- Added exact policy-model ID and semantic-hash binding for every query.

## Mocks and offline execution

- Added `CorpusReplayProvider`, implementing the same structured-output provider protocol as a live model adapter.
- Accepted fixtures replay exactly; intentionally malformed fixtures preserve provider/intake failure behavior.
- Added random-access `CorpusStore`, streaming JSONL readers, policy loading, and output lookup by case and translator.
- Added deterministic corpus generation and integrity-verification CLI commands.
- Added a stratified regression runner that checks translator intake expectations, batch alignment outcomes, and direct solver findings for typed gold claims.

## Corpus distribution

- 6 policy models.
- 1,000 queries per domain.
- 3,600 clean single-claim queries.
- 900 clean multi-claim queries.
- 300 semantic-disagreement queries.
- 300 declared-ambiguity queries.
- 450 unsupported queries.
- 450 adversarial/intake-failure queries.
- 16,794 accepted structured outputs and 1,206 intentionally rejected outputs.

## Quality gates

- 50 automated tests pass.
- Ruff lint and formatting pass.
- mypy passes across 46 source files.
- Full corpus integrity validation passes for all 6,000 queries and 18,000 outputs.
- A 600-case stratified end-to-end regression run passes with 1,800 outputs and 300 typed gold claims checked.
- Python bytecode compilation and CLI smoke tests pass.

## Important interpretation

The local corpus demonstrates deterministic engineering behavior and regression resistance. It is synthetic and does not establish live-model natural-language accuracy, soundness, or recall. Human-authored, held-out PolicyLogicBench data remains required for release certification.

## Next checkpoint

1. Optional cvc5 recheck for accepted `VALID` findings.
2. Answer-revision loop using verified proof slices and source text.
3. Provider-driven document build workers with bounded repair attempts and lease/retry semantics.
4. Embedding-backed symbol retrieval and richer merge impact analysis.
5. Source-coverage accounting and required test-suite publication gates.
6. Version-to-version semantic difference tests.
7. Human-authored PolicyLogicBench runner with confidence intervals and release certification reports.
