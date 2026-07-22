# PolicyProof operational specification 0.6.0

## Objective

Checkpoint 0.6 converts the single-process research application into a tenant-aware operational platform without weakening the deterministic DSL and solver trust boundary.

## Security invariants

1. Every authenticated request has one user and one tenant.
2. Token roles must be a subset of the user's active persisted membership roles.
3. Every persisted root resource has one immutable tenant binding.
4. A tenant-scoped repository must check ownership before every read or mutation.
5. Cross-tenant identifiers produce not-found responses, not permission-oracle responses.
6. Request-body actor, reviewer, runner, and creator strings are never authoritative when authentication is active.
7. Publication requires the `PUBLISH_POLICY` permission in addition to all existing semantic gates.
8. Worker lease endpoints require the `RUN_WORKER` permission.

## Token contract

Required claims: `iss`, `sub`, `tenant_id`, `roles`, `iat`, `exp`, and `jti`. The built-in service uses HMAC-SHA256 and constant-time signature comparison. Required-mode secrets must contain at least 32 bytes. Maximum token lifetime is 24 hours.

## Repository contract

`create_repository()` selects SQLite paths and URLs or PostgreSQL URLs. Both implementations support the complete domain repository methods. PostgreSQL transactions must commit or roll back without closing the shared connection. Atomic queue leasing must use row locking with `SKIP LOCKED`.

## Tenant resources

Bindings cover documents, policy models, policy versions, policy builds, span jobs, test suites, verifications, verification bundles, refinements, and translation runs. Bindings cannot be reassigned to another tenant.

## Isolated execution

Child tasks receive only serialized typed inputs or a trusted provider adapter. The supervisor must terminate timed-out children, join them, surface a typed timeout, and record duration/outcome metrics. Child exceptions must not expose tracebacks through public API responses.

## Symbol retrieval

An embedding backend returns fixed-dimension vectors and a stable model ID. Stored vectors are keyed by model ID, policy semantic hash, symbol ID, and embedding model. Search combines cosine similarity with deterministic lexical overlap. Merge previews are read-only and enumerate all affected rule and alias IDs.

## Telemetry

Metrics use a bounded label vocabulary. User text, source text, claims, tokens, arbitrary IDs, and provider outputs are prohibited as metric labels. The service emits request IDs and Prometheus counters/histograms. Structured logs may include operation names, status, durations, trace IDs, and non-content metadata.

## Acceptance tests

- expired and tampered tokens are rejected;
- insufficient roles return 403;
- role claims exceeding membership are rejected;
- one tenant cannot read another tenant's document;
- resource ownership cannot be rebound;
- deterministic symbol search returns relevant candidates;
- merge preview enumerates impacted rules;
- embedding records round-trip through storage;
- isolated verification returns the same checked finding as in-process verification;
- PostgreSQL parameter and conflict translations are deterministic;
- all prior checkpoint tests remain green.
