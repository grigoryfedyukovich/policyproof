# Implementation status - checkpoint 0.7.0

## Review remediation

- Tenant audit events are filtered server-side by resource ownership and no longer depend on a fixed global event window.
- Isolated verification/provider pipes close on success, crash, and timeout.
- Symbol embeddings use atomic upserts on SQLite and PostgreSQL.
- Route-level permission dependencies replace path-string authorization inference.
- Metrics require `VIEW_METRICS`; translation endpoints require `VERIFY`.
- Empty policy builds, stale version reporting, unary-reference merge previews, broad worker exception handling, and nested PostgreSQL savepoints are corrected.
- Required authentication rejects the development secret.
- Persisted JTI revocation is enforced on every authenticated request.

## Performance and diagnostics

- Linting reuses one solver and immutable lint results are cached by policy hash.
- Latest mandatory test runs are loaded in one query.
- Compiled policies are reused across tests, evaluation, corpus replay, and alignment.
- Evaluation reports exact finding accuracy, per-finding accuracy, and confusion matrices.
- `DEGRADED` alignment distinguishes missing translator support from solver-unknown partial results.

## Pilot checkpoint

- Added a content-addressed PolicyLogicBench pilot manifest and replay runner.
- Added CLI and API operations for manifest generation and pilot execution.
- The included pilot has 600 cases, 720 gold claims, 1,800 outputs, and six balanced synthetic domains.
- The stored run passed intake, alignment, exact-finding, zero-false-positive, and Wilson soundness gates.

## Quality gates

- 87 automated tests pass.
- Ruff lint and formatting pass.
- mypy passes across 69 source files.
- The complete 6,000-query / 18,000-output corpus validates.
- The 600-case corpus regression and 600-case pilot release gate pass.

## Explicit limitations

The benchmark remains synthetic. No live-model accuracy, real-policy soundness, live PostgreSQL integration, or learned-embedding quality claim is made by this checkpoint.
