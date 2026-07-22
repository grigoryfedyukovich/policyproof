# Implementation status — checkpoint 0.4.0

## High-assurance verification

- Added optional cvc5 replay for every accepted `VALID` finding in high-assurance mode.
- Replays the exact exported `PREMISES_AND_NOT_CONCLUSION` SMT-LIB query rather than rebuilding it through another AST compiler.
- Distinguishes confirmed unsatisfiability, solver disagreement, unknown/timeout, unavailable bindings, and replay errors.
- A cvc5 `SAT` disagreement becomes `INTERNAL_VALIDATION_ERROR`; required rechecks that return unknown or unavailable become `SOLVER_UNKNOWN`.
- Secondary-solver version and status are embedded in evidence and immutable verification bundles.

## Solver-grounded answer refinement

- Added a closed `AnswerRevisionEnvelope` and provider-neutral `AnswerRevisionService`.
- Added a bounded refinement coordinator that translates and verifies every answer from scratch through the redundant translator ensemble.
- Revision inputs are restricted to the question, current answer, finding types, proof slices, witness differences, relevant rule renderings, and optional source excerpts.
- The loop stops on verified answers, repeated answer hashes, repeated logical translation fingerprints, unsupported additions, provider failures, manual-review findings, or the configured iteration limit.
- `IMPOSSIBLE_PREMISES`, policy-model failures, unsupported policy vocabulary, solver unknown, and internal validation failures are never auto-revised.
- Added deterministic replay API support, SQLite persistence, retrieval, and hash-chained audit events for refinement runs.

## Policy model and review extensions

- Added `AliasDecl` as a first-class, provenance-bearing declaration that resolves natural-language vocabulary to one canonical symbol without creating solver variables.
- Added source-coverage accounting over formalized, ambiguous, unsupported, and unaccounted source ranges.
- Added policy semantic diffs for declarations, rules, semantic hashes, and regression-claim finding changes.
- Added Wilson 95% confidence intervals and conservative release-gate reporting to evaluation output.

## API and CLI

- Added high-assurance options to direct, ensemble, and recorded verification requests.
- Added `POST /api/verifications/refine-replay` and `GET /api/refinements/{id}`.
- Added `POST /api/policy-models/source-coverage`.
- Added `POST /api/policy-models/semantic-diff`.
- Added `policyproof assurance-demo` and `policyproof refinement-demo`.

## Quality gates

- 62 automated tests pass.
- Ruff lint and formatting pass.
- mypy passes across 51 source files.
- Python bytecode compilation passes.
- High-assurance and refinement CLI smoke tests pass.
- The existing 6,000-query / 18,000-output local corpus remains integrity-valid and unchanged.

## Important interpretation

cvc5 replay increases implementation diversity for accepted validity findings, but it does not prove that the natural-language translation or policy model is correct. Answer refinement is conservative and bounded; it may defer to a human or policy-model review rather than manufacture an apparently valid answer.

## Next checkpoint

1. Provider-driven build workers with lease, heartbeat, retry, and dead-letter semantics.
2. Embedding-backed symbol retrieval with deterministic fallback and merge-impact previews.
3. Persisted publication test suites and enforceable source-coverage/test gates.
4. Human-authored PolicyLogicBench ingestion, adjudication metadata, repeated-run analysis, and certification reports.
5. PostgreSQL migration, authentication/authorization, isolated solver workers, and operational telemetry.
