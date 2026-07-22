# Checkpoint 0.10.2 review remediation

This checkpoint addresses the findings in the full review of PolicyProof 0.10.1.

## Security and correctness

| Review finding | Resolution |
|---|---|
| P0 evaluation filesystem path injection | Added `EvaluationPathSandbox`, `POLICYPROOF_EVAL_ROOT`, symlink-aware containment checks, root-deletion prevention, sanitized API errors, and route integration for pilot, fixture generation, validation, certification, project creation, and export. |
| OIDC explicit clock ignored by PyJWT | Disables PyJWT timestamp checks only when a trusted `now` is supplied, then performs deterministic `iat`, `exp`, and `nbf` checks. |
| Duplicate annotation/adjudication returned HTTP 500 | Maps SQLite and PostgreSQL unique violations to `StorageConflictError`, producing conflict responses. |
| Assignment release TOCTOU | Checks conditional-update row count before writing the audit event. |
| PDF page ranges used pre-normalization offsets | Normalizes each page before joining and computes ranges over the exact normalized document text. |
| Interpolated assignment status in SQL | Replaced the enum f-string with a bound parameter. |
| Per-request corpus reload | Added a bounded content-hash-keyed `CorpusStore` cache and verifies the sealed corpus manifest before use. |
| Per-request OIDC key parsing | Added a parsed-signing-key cache invalidated by JWKS content hash. |

## Performance and maintainability

| Review finding | Resolution |
|---|---|
| Progress loaded four full tables | Added derived annotation label columns and a single aggregate case-state query after the project lookup. |
| Export materialized complete JSONL strings | Changed benchmark and annotation exports to iterative writes. |
| Drift comparison used `Any` | Typed baseline and candidate as `LiveCertificationRun`. |
| Project filesystem content could change silently | Bound project access to the recorded corpus manifest hash; real benchmark manifests are checked when filesystem-backed. |
| Benchmark manifest used a zero-hash draft | Added `create_benchmark_manifest`, which computes the canonical hash before constructing the model. |
| OIDC algorithm validation was too broad | Added an explicit signature-algorithm allowlist. |
| Forced audit verification always loaded the full chain | Added a verified sequence/hash watermark; forced checks are incremental unless `full=true` is requested. |
| JSONL shard writer had split finalization logic | Replaced it with explicit bounded batches and context-managed shard writes. |
| Annotation case routes repeated project lookups | Added `get_annotation_case_context` to retrieve project and case together. |
| `PARTIAL` and `DEGRADED` overlapped | New results use one `PARTIAL` status with structured degradation reasons; `DEGRADED` remains only as a legacy wire enum. |

## Additional PostgreSQL corrections

- Corrected the expired-lease update statement.
- Corrected annotation RLS table names.
- Added migration `0004_annotation_progress.sql` for derived resolution columns, indexes, and RLS policies.

## Validation

- 195 automated tests pass.
- Ruff lint and format checks pass.
- mypy passes across 76 source files.
- New tests cover every P0-P2 review finding and the principal performance/security remediations.
