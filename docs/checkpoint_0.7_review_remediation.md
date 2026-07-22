# Checkpoint 0.7 review remediation

This checkpoint addresses the findings in the PolicyProof 0.6.0 code review before adding the 0.7 pilot-release gate.

## Correctness and security fixes

| Review finding | Resolution |
|---|---|
| Tenant audit events truncated by a global 500-row window | Added a tenant-filtered repository query that joins audit events to tenant resource bindings. No global sampling window is used. |
| Pipe descriptors leaked after isolated timeout/crash | Receiver endpoints are closed in `finally` blocks for verification and provider execution. |
| Translation-run and span-job events absent from tenant audit views | Tenant audit filtering now uses resource ownership generically, including translation runs, span jobs, bundles, and future bound resource types. |
| PostgreSQL symbol-vector DELETE/INSERT race | Replaced with one atomic `INSERT ... ON CONFLICT DO UPDATE`. |
| Policy tests recompiled the module for every witness query | Reused one `CompiledPolicy` throughout test generation. |
| Translation endpoints required policy-edit permission | Every route now declares a route-level permission; translation validation and clustering require `VERIFY`. |
| Fragile path-string permission router | Removed. FastAPI dependencies now make authorization explicit on every protected route. |
| Unary `NOT` references omitted from merge impact | Expression traversal now includes the unary `arg` field. |
| Stale health version | Health and OpenAPI derive version from the package `__version__`. |
| Empty builds could compose into empty policies | Composition rejects zero-job builds and invalid build states. |
| Worker swallowed programming faults | Expected provider/intake failures are handled; unexpected exceptions propagate to the supervisor. |
| Nested PostgreSQL savepoint on version creation | Extracted an unlocked creation kernel shared by SQLite and PostgreSQL. |
| Metrics publicly exposed | `/metrics` requires `VIEW_METRICS` when authentication is required. |
| Required auth accepted the development secret | Startup rejects the known development secret in required-auth mode. |
| Token revocation absent | Added persisted JTI revocation, request-time checks, audit records, and a self-revocation endpoint. |

## Performance and diagnostic fixes

- Linting reuses one solver with `push`/`pop` instead of constructing approximately four solvers per rule.
- Publication readiness fetches latest mandatory-suite runs in one query and caches immutable lint results by policy semantic hash.
- Evaluation and corpus regression compile once per policy semantic hash and pass compiled policies through ensemble and direct verification.
- `CompiledPolicy` stores its semantic hash, avoiding repeated full-module hashing.
- Exact per-finding accuracy and a finding confusion matrix supplement the binary `VALID`/not-`VALID` metrics.
- Alignment distinguishes solver-degraded `PARTIAL` results from quorum-degraded `DEGRADED` results.
- The deterministic hash embedder is explicitly disclosed through API warnings rather than presented as a learned semantic model.
- Authentication, tenant binding, request context, and telemetry were split into focused middleware modules.
- Alias targets are normalized in linter connectivity analysis.

## Verification

The remediation is covered by checkpoint-specific tests for route authorization, metrics access, token revocation, tenant audit history, isolated descriptor cleanup, unary-reference merge previews, empty-build rejection, exact finding metrics, and pilot-manifest replay.
