# PolicyProof checkpoint 0.10.0 report

## Delivered

- Asymmetric OIDC JWT verification with static or HTTPS JWKS providers.
- Strict issuer, audience, key-ID, algorithm, timestamp, tenant, subject, and role validation.
- Nested claim mapping, role prefixes, and persisted-membership enforcement.
- Repository request scopes and PostgreSQL transaction-local tenant settings.
- PostgreSQL migration `0003_tenant_rls.sql` with forced RLS across tenant resources, child records, annotation data, and audit events.
- Hybrid PDF ingestion with visual text boxes and injected OCR fallback.
- Blocking low-confidence OCR gaps and `PDF_HYBRID` parser evidence.
- OpenAI-compatible HTTPS embedding adapter with batching, response validation, vector normalization, and stable model identity.
- Environment-based embedding backend selection with explicit deterministic-fallback warnings.
- Content-addressed symbol-retrieval certification with top-1, recall@k, MRR, thresholds, and case rankings.
- New retrieval-certification CLI demo and expanded enterprise operations documentation.

## Validation

- 107 automated tests passed.
- Ruff lint passed.
- Ruff formatting check passed.
- mypy passed across 75 source files.
- Python bytecode compilation passed.
- The full 6,000-query / 18,000-output corpus passed integrity validation.
- A 600-case / 1,800-output stratified regression passed.
- The retrieval-certification demo passed its configured recall and MRR gates.
- Clean archive extraction and retesting passed.

## Limitations

- No live OIDC provider or JWKS endpoint was contacted.
- No live PostgreSQL server was available; RLS was statically and contract-tested, not database-integration-tested.
- The repository does not ship a PDF rasterizer or OCR engine; deployments inject one through the OCR provider protocol.
- No live learned embedding API was called, and no target-domain semantic-retrieval claim is made.
- The single-connection PostgreSQL compatibility adapter serializes request scopes; a production pool remains the next operational improvement.
