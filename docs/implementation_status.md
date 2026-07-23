# Implementation status — checkpoint 0.11.5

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

- The repository collects 909 tests after the Phase-4 expansion.
- All 220 new local Phase-4 tests pass. Four live PostgreSQL tests remain guarded and skip unless an explicitly disposable PostgreSQL test database is configured.
- Python bytecode compilation passes for `backend` and `tests`.
- CI collects line and branch coverage, uploads `coverage.xml`, and runs the live PostgreSQL tests against PostgreSQL 16 in a dedicated job.
- The complete solver-backed suite, Ruff, mypy, and live PostgreSQL job were not rerun in this constrained workspace because `z3-solver`, Ruff, mypy, and psycopg/PostgreSQL are unavailable. The Phase-4 tests were run with a temporary import-only Z3 shim and do not execute native solver semantics. Earlier full-suite results remain historical evidence only.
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

- OIDC, OCR, and learned embeddings were exercised with local contracts and fixtures, not live services.
- Live PostgreSQL 16 migration, RLS, rollback, and concurrent-lease tests are implemented and mandatory in CI, but were not executable in this workspace.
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


## Checkpoint 0.11.3 Phase-2 storage hardening

- Added 142 storage-focused tests: 138 deterministic SQLite, tenancy, and PostgreSQL-adapter cases plus four live PostgreSQL integration cases.
- Added focused matrices for documents, versions, review decisions, policy-test suites, resumable build jobs, evidence bundles, refinements, translation runs, resource ownership, and annotation lifecycle.
- Added strict pagination and membership-role validation and strengthened persisted verification, refinement, and bundle identity checks.
- Expired jobs that exhaust their attempt budget now move their parent build to `FAILED`.
- Tenant audit listing includes tenant-level lifecycle events while excluding other tenants' resource events.
- PostgreSQL migration execution now preserves quoted semicolons, comments, dollar-quoted functions, and procedural `DO` blocks.
- PostgreSQL qmark translation preserves literal and commented question marks.
- Generated resource ownership is pre-bound inside the tenant request transaction before forced-RLS protected inserts.
- Corrected the annotation and adjudication RLS policy table names.
- Added a PostgreSQL 16 CI service job for migration idempotence, forced-RLS isolation, rollback, and concurrent leasing.

## Checkpoint 0.11.4 Phase-3 formal-kernel hardening

- Added 162 deterministic formal-core tests, increasing collection from 527 to 689.
- Added complete typechecker matrices for expression operators, sort promotion, static division rejection, declarations, aliases, bounds, complexity, rules, claims, and publication requirements.
- Added independent evaluator matrices for all operators, exact rational arithmetic, rule semantics, assignment types, enum membership, bounds, missing values, and rule failures.
- Added direct SMT-LIB query-construction tests and explicit rejection of unsupported query kinds.
- Added deterministic verification-control tests for every primary query stage, verdict path, failed unsat recheck, secondary-solver policy, missing model, and witness-validation failure.
- Added cvc5 adapter parser/command doubles for confirmed unsat, disagreement, unknown, unavailable, missing result, and native-boundary exceptions.
- Corrected explicit-logic detection so SMT-LIB comments cannot masquerade as a `set-logic` command.

## Checkpoint 0.11.5 Phase-4 evaluation and Skill Verification hardening

- Added 220 deterministic tests, increasing collection from 689 to 909.
- Added direct five-scenario semantic coverage for all 20 initial Skill Verification rule kinds: compliance, direct violation, missing evidence, ambiguous capture, and boundary behavior.
- Added trace-model and hash-chain tests for source references, event sequencing, duplicate identifiers, timestamps, canonical payloads, previous-hash links, event hashes, trace hashes, and tampering findings.
- Added SkillDSL translation tests for parsing, semantic fingerprints, strict package/trace/translator identity binding, accepted and rejected intake, and unknown target rules.
- Added policy corpus tests for deterministic generation, manifest integrity, absolute/traversal/symlink path rejection, missing files, byte/hash/count tampering, foreign-key lookups, leakage diagnostics, and sandbox behavior.
- Added benchmark-governance tests for source binding, consensus, adjudication, stable splits, self-hashes, warnings, record counts, path escapes, and content tampering.
- Added annotation and certification tests for project/source binding, blind case views, progress and adjudication queues, complete and incomplete exports, certification drift, release attestation signing/tampering, latency percentiles, provider usage, and one-finding-per-claim requirements.
- Corpus, benchmark, and Skill Verification stores now resolve roots and reject manifest paths that are absolute or escape through traversal or symlinks.
- Benchmark and Skill Verification integrity verification now checks declared JSONL record counts.
- Skill Verification corpus verification now enforces package/trace/rule relationships and translator identity in addition to file hashes and top-level counts.
