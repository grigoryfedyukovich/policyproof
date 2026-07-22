# Implementation status — checkpoint 0.10.1

## Enterprise identity and isolation

- Self-hosted HMAC and asymmetric OIDC bearer verification are implemented.
- OIDC supports static and cached HTTPS JWKS providers, nested claim paths, and role prefixes.
- Persisted membership remains authoritative after token validation.
- PostgreSQL request scopes establish transaction-local tenant settings.
- Forced PostgreSQL RLS policies cover tenant resources, dependent records, annotations, and audit events.

## Document and retrieval providers

- PDF extraction can retain page-level visual text fragments.
- Empty pages can use an injected OCR provider with confidence gates and box provenance.
- Learned HTTPS embedding providers are supported through a strict OpenAI-compatible adapter.
- Deterministic hash embeddings remain the explicit offline fallback.
- Retrieval certification reports top-1 accuracy, recall@k, MRR, thresholds, rankings, and a content hash.

## Quality gates

- 180 tests pass.
- Ruff and formatting pass.
- mypy passes across 75 source files.
- Full corpus integrity passes.
- A 600-case stratified regression passes.

## Documentation and test hardening

- Added a centralized documentation map, system reference, completion assessment, test strategy, traceability matrix, security model, release checklist, and roadmap to 1.0.
- Added ADRs for the core trust decisions.
- Added route-authorization and documentation-integrity contract tests.
- Added broad OIDC, HMAC, embedding, OCR/PDF, semantic-hash, canonicalization, exact-arithmetic, and verdict-precedence matrices.
- Added a reproducible CI workflow and contributor requirements for trust-boundary changes.

## Explicit limitations

- OIDC, PostgreSQL RLS, OCR, and learned embeddings were exercised with local contracts and fixtures, not live services.
- Production PostgreSQL should use a connection pool with one connection per request.
- OCR and learned-retrieval quality require target-domain evaluation.
- Independent human benchmark collection and repeated live-model certification remain deployment activities.
