# Implementation status — checkpoint 0.3.0

## Review remediation

- All seven checkpoint-2 bugs are fixed.
- All six checkpoint-2 code smells have concrete remediations.
- Policy publication is concurrency-safe within the SQLite process and guarded by an optimistic status update.
- Audit-chain verification no longer re-hashes the full chain on every list request.

## Document-wide policy builds

- Persisted, resumable build records with one job per stable source span.
- Span-level `PENDING`, `ACCEPTED`, `REPAIR_REQUIRED`, and `FAILED` states.
- Exact document/span/base-version binding on every submitted policy unit.
- Recomposition after repaired span output without restarting completed jobs.

## Composition and merge review

- Deterministic lexical symbol-candidate retrieval.
- Exact canonical-name and alias auto-merges for sort-compatible symbols.
- Explicit `MERGE` and `KEEP_SEPARATE` decisions with actor and reason.
- Type-conflict, declaration-ID, rule-ID, and composed-model conflict diagnostics.
- Canonical symbol rewriting, semantic rule deduplication, and provenance union.
- Draft policy-version creation only after a build has no blocking composition item.

## Policy inspection and testing

- Version review endpoint with deterministic structured English, canonical AST, and source excerpts.
- Rule edits create child draft versions instead of mutating existing versions.
- Manual symbolic test execution.
- Solver-generated entailment, non-vacuity, and rule-necessity witnesses.
- Expanded linting for missing provenance, rule satisfiability, vacuity/redundancy, nonlinear arithmetic, and disconnected rule components.

## Verification evidence and evaluation

- Distinct `TOO_COMPLEX` finding.
- SMT-LIB export for policy models and all three verification queries.
- Persisted verification records and immutable SHA-256 bundles.
- Bundles include exact policy/claim/result artifacts, solver queries, solver version, and audit hash.
- Evaluation harness reports soundness, false-positive rate, precision, recall, accuracy, finding counts, and p50/p95 latency.

## Quality gates

- 39 automated tests pass.
- Ruff lint and formatting pass.
- mypy passes across 44 source files.
- Python bytecode compilation and CLI smoke tests pass.

## Next checkpoint

1. Provider-driven document build workers with bounded repair attempts and lease/retry semantics.
2. Embedding-backed symbol retrieval and richer merge impact analysis.
3. Source-coverage accounting and required test-suite publication gates.
4. Version-to-version semantic difference tests.
5. Optional cvc5 recheck for accepted `VALID` findings.
6. Answer-revision loop using only verified proof slices and source text.
7. PolicyLogicBench dataset runner with confidence intervals and release certification reports.
