# Implementation status - checkpoint 0.6.0

## Production persistence

- Added a full-contract PostgreSQL repository adapter selected by database URL.
- Added packaged, idempotent PostgreSQL schema migration.
- PostgreSQL build-job leasing uses `FOR UPDATE SKIP LOCKED`.
- SQLite remains the zero-infrastructure local and test backend.

## Authentication and tenancy

- Added signed bearer tokens with issuer, expiry, tenant, role, and token-ID claims.
- Added persisted tenants, users, active memberships, and immutable resource ownership bindings.
- Added role-based permission enforcement for read, verification, editing, review, publication, worker, audit, and tenant administration operations.
- API audit attribution uses the authenticated principal rather than caller-supplied actor strings.
- Cross-tenant access returns not-found semantics.

## Worker isolation

- Added killable child-process execution for solver and structured-provider operations.
- Added wall-clock, CPU, and writable-heap limits with typed timeout/crash handling.
- Added an isolated verification API endpoint.

## Symbol retrieval

- Added provider-neutral embedding interfaces and deterministic offline embeddings.
- Added hybrid semantic/lexical symbol search.
- Added persisted symbol embedding records keyed by policy semantic hash.
- Added merge-impact previews for rules, aliases, sort compatibility, and collisions.

## Observability and deployment

- Added request IDs, structured operation events, counters, histograms, and Prometheus exposition.
- Added a non-root Docker image and PostgreSQL Compose deployment.
- Added tenant bootstrap and token issuance CLI commands.

## Quality gates

- 79 automated tests pass.
- Ruff lint and formatting pass.
- mypy passes across 66 source files.
- Bytecode compilation, CLI demos, and clean-archive tests pass.
- Existing 6,000-query / 18,000-output corpus assets remain intact.

## Explicit limitations

- PostgreSQL RLS is not yet enabled; isolation is enforced at the application repository boundary.
- Live embedding-provider certification and live-model corpus runs require deployment credentials and are not claimed by this checkpoint.
- OCR, visual PDF coordinates, external OIDC administration, and the human-authored PolicyLogicBench remain future work.
