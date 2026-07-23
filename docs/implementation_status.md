# Implementation status — checkpoint 0.11.2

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

- The repository collects 385 tests after the Phase-1 expansion.
- All 164 new Phase-1 tests pass in the constrained workspace with a test-only Z3 import shim; 51 affected existing documentation, security, provider, and skill-corpus tests also pass.
- Python bytecode compilation passes for `backend` and `tests`.
- CI is configured to collect line and branch coverage and upload `coverage.xml`.
- The complete solver-backed suite, Ruff, and mypy were not rerun here because `z3-solver`, Ruff, and mypy are unavailable from the configured package index. Earlier full-suite results remain historical evidence only.
- Full corpus integrity and the 600-case regression remain historical evidence from the unchanged corpus checkpoint.

## Documentation and test hardening

- Added a centralized documentation map, system reference, completion assessment, test strategy, traceability matrix, security model, release checklist, and roadmap to 1.0.
- Added ADRs for the core trust decisions.
- Added route-authorization and documentation-integrity contract tests.
- Added broad OIDC, HMAC, embedding, OCR/PDF, semantic-hash, canonicalization, exact-arithmetic, and verdict-precedence matrices.
- Added a reproducible CI workflow and contributor requirements for trust-boundary changes.

## Checkpoint 0.10.2 review remediation

- Evaluation API paths are restricted to a configured storage root.
- OIDC timestamp validation and signing-key caching are deterministic and bounded.
- PDF page provenance uses normalized offsets.
- Annotation writes, release transitions, progress reporting, and source bindings are concurrency-safe and scalable.
- Audit verification is incremental by default, with explicit full-chain verification.
- A compact external specification defines external artifact storage and integration contracts.

## Explicit limitations

- OIDC, PostgreSQL RLS, OCR, and learned embeddings were exercised with local contracts and fixtures, not live services.
- Production PostgreSQL should use a connection pool with one connection per request.
- OCR and learned-retrieval quality require target-domain evaluation.
- Independent human benchmark collection and repeated live-model certification remain deployment activities.

## Checkpoint 0.10.3 repository-local skill

- Added a Codex-compatible engineering skill under `.agents/skills`.
- Added reusable task guides and templates.
- Added repository tests for skill layout and manifest integrity.

## Checkpoint 0.11.0 Skill Verification foundation

- Added a versioned 20-kind SkillDSL rule catalog and strict structured translator envelopes.
- Added finite execution traces with SHA-256 event chains and conservative missing-evidence semantics.
- Added deterministic rule evaluation and semantic translation fingerprints.
- Added 50 example skill packages, 5,000 synthetic traces, 15,000 translator outputs, and 1,200 regression vectors.
- Added corpus manifests, JSON Schemas, tamper detection, replay, regression, CLI commands, and repository tests.
- Solver compilation, persistence, review UI, and empirical studies remain deferred.

## Checkpoint 0.11.1 live LLM API integration

- Optional live access is explicitly enabled with `POLICYPROOF_LLM_PROVIDER=openai`; an API key alone does not activate outbound calls.
- API credentials are read from the server environment into `SecretStr` and are absent from HTTP request schemas, logs, status output, and evidence bundles.
- The adapter supports typed Responses parsing and a JSON-schema Chat Completions compatibility mode, with optional base URL and API-key header configuration.
- Provider calls have bounded attempts, stable sanitized failure categories, request/response/usage metadata, and an exact TTL/LRU semantic cache.
- Live translations remain bound to exact policy semantic hashes and pass deterministic intake before verification.
- Live policy-unit proposals remain bound to exact documents and spans and are never published automatically.
- Eleven new deterministic tests use fake clients and fixture providers. No live network/model-quality claim is made.


## Checkpoint 0.11.2 Phase-1 test hardening

- Refactored CLI parser construction and dispatch into independently testable functions without changing command behavior.
- Added a complete 29-command parser/dispatch matrix plus argument, failure-gate, repository-close, and secret-presence tests.
- Added direct missing-authentication coverage for every protected API operation and exact API-inventory/OpenAPI security contracts.
- Added focused request-ID, authentication middleware, permission dependency, repository-factory, telemetry, and sanitized-exception tests.
- Restricted accepted request IDs to printable ASCII and preserved the request ID on sanitized internal-error responses.
- Corrected the API inventory from 77 to 81 operations, including the four live-LLM routes.
- Added branch-coverage configuration and CI artifact publication.
