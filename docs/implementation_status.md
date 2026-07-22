# Implementation status - checkpoint 0.5.0

## Structured ingestion

- Plain text and Markdown produce stable normalized spans plus section hierarchy.
- Markdown tables produce source-bound rows and cells.
- Section and anchor references are resolved when possible; unresolved references are explicit gaps.
- Text-native PDFs are extracted with bounded `pypdf` processing and page-range evidence.
- Empty or failed PDF pages are recorded rather than silently omitted.
- Structured documents are persisted and retrievable independently of raw normalized documents.

## Build execution

- Span jobs support atomic lease ownership, heartbeat extension, retries, and dead letters.
- Attempts and terminal errors are persisted and audit chained.
- `PolicyBuildWorker` invokes a provider through the existing formalization service and then reuses deterministic policy-unit intake.

## Review and policy tests

- Rule, symbol, enum, and alias decisions are append-only with reviewer and rationale.
- Latest decisions determine the review summary.
- Policy test suites and complete solver-backed runs are persisted per policy version.
- Optional strict publication gates require complete persisted approvals and passing latest mandatory runs.

## Publication evidence

- Readiness reports combine typechecking, linting, review decisions, source coverage, and test results.
- Publication repeats gate checks transactionally and records gate evidence in the audit chain.

## Certification

- Repeated structured outputs are graded by canonical premise/conclusion semantics.
- Reports include parse success, semantic match, and stability rates.
- The existing 6,000-query / 18,000-output local corpus is preserved for broad regression.

## Interfaces

- Added structured document, build lease, review, test-suite, readiness, and certification endpoints.
- Expanded `/review` through draft creation, target review, readiness, and gated publication.
- Added `policyproof certification-demo` and enriched `document-demo`.

## Quality gates

- 72 tests pass.
- Ruff and mypy pass.
- Bytecode compilation and reviewer JavaScript syntax checks pass.
- Structured ingestion and certification CLI demos pass.

## Next checkpoint

1. Embedding-backed symbol retrieval with deterministic fallback and merge-impact previews.
2. PostgreSQL repository and transactional queue adapter.
3. Authentication, RBAC, tenant isolation, and reviewer-role enforcement.
4. Isolated solver and provider worker processes with telemetry and cancellation.
5. Human-authored PolicyLogicBench ingestion, adjudication, repeated live runs, and certification reports.
6. OCR and visual source-coordinate review for scanned policies.
