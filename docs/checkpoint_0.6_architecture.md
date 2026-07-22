# PolicyProof checkpoint 0.6 architecture

## Trust and tenancy boundary

```text
HTTP request
  -> HMAC/OIDC-compatible bearer claims
  -> active tenant membership check
  -> permission decision
  -> TenantScopedRepository
  -> immutable resource-to-tenant binding
  -> SQLite or PostgreSQL repository
```

A token is not sufficient by itself. Its tenant and roles must be a subset of an active persisted membership. Cross-tenant resource access deliberately returns not-found semantics to avoid identifier enumeration. Authenticated actor identity overrides actor fields supplied in request bodies.

## Roles

- `VIEWER`: read tenant resources.
- `VERIFIER`: read and run verification/evaluation.
- `EDITOR`: ingest documents and edit/build policy models.
- `REVIEWER`: approve policy artifacts and run policy suites.
- `PUBLISHER`: publish vetted versions and inspect audit evidence.
- `WORKER`: lease, heartbeat, and fail build jobs.
- `ADMIN`: all permissions, including tenant administration.

## Persistence

Local mode uses SQLite. Production mode selects `PostgresRepository` when `POLICYPROOF_DATABASE_URL` begins with `postgresql://` or `postgres://`. The PostgreSQL adapter inherits the complete repository contract, translates the conservative DB-API SQL subset, applies packaged migrations, and overrides job leasing with:

```sql
SELECT ...
ORDER BY build_id, ordinal
LIMIT 1
FOR UPDATE SKIP LOCKED;
```

This permits concurrent build workers without duplicate leases.

## Isolated execution

Solver and provider operations can run in spawned child processes. Each task has:

- wall-clock timeout;
- CPU limit;
- writable-heap limit on supported POSIX hosts;
- forced termination and join on timeout;
- typed crash/timeout results;
- operation metrics.

The API exposes isolated verification separately so deployments can opt into the stronger process boundary without changing the deterministic solver kernel.

## Symbol retrieval

The retrieval layer has a provider-neutral embedding protocol and a deterministic local fallback based on signed feature hashing. Search uses a hybrid semantic/lexical score. Embeddings are versioned by model ID and policy semantic hash. Merge previews enumerate impacted rules, aliases, sort incompatibilities, and name collisions before composition changes are accepted.

## Observability

The dependency-free telemetry layer emits:

- request IDs through `X-Request-ID`;
- structured operation logs;
- counters and histograms with bounded label names;
- Prometheus text exposition at `/metrics`;
- isolated-task outcome and latency metrics.

No natural-language policy content, claims, tokens, or raw provider outputs are metric labels.
