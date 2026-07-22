# PolicyProof checkpoint 0.6.0 report

## Delivered

Checkpoint 0.6 adds the operational layer around the existing formalization and verification kernel:

- PostgreSQL repository selection, packaged migration, advisory locking, and concurrent queue leasing;
- signed bearer authentication, persisted users/tenants/memberships, RBAC, and authenticated actor attribution;
- immutable tenant-resource ownership and tenant-scoped repository enforcement;
- spawned solver and structured-provider processes with limits and forced termination;
- provider-neutral embedding retrieval, deterministic fallback vectors, persisted symbol indexes, and merge previews;
- request IDs, structured telemetry, Prometheus metrics, deployment assets, and bootstrap/token CLI workflows;
- bearer-token support in the browser review workspace.

## Validation

The final repository passed:

- 79 automated tests;
- Ruff lint and formatting checks;
- mypy over 66 source files;
- Python bytecode compilation;
- reviewer JavaScript syntax validation;
- editable package installation and CLI smoke tests;
- complete 6,000-query / 18,000-output corpus integrity validation;
- a 600-case / 1,800-output stratified corpus regression;
- clean ZIP extraction followed by the same automated test suite.

## PostgreSQL validation boundary

The PostgreSQL adapter, packaged migration, SQL translation, conflict handling, and locking SQL are covered by unit and static checks. This execution environment did not provide a PostgreSQL server or the optional `psycopg` package, so a live database integration run was not performed. The deployment Compose file provides the intended live integration path.

## Security boundary

Application-level tenant enforcement is complete for API repository access. PostgreSQL database administrators can still access all rows because database-level row-level security is not enabled in this checkpoint. External OIDC lifecycle, MFA, revocation, and enterprise directory synchronization are also outside this checkpoint.

## Research boundary

The local deterministic embedder and synthetic corpus are engineering fixtures. They do not establish live embedding quality, natural-language translation accuracy, or the paper's reported soundness. Those claims require held-out human-authored data and live-provider certification.
