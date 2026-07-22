# PolicyProof — source-bound neurosymbolic policy verification

PolicyProof 0.7.0 is an executable research vertical slice for converting natural-language policies and claims into a reviewable typed DSL and verifying them with a symbolic solver.

The trust boundary is explicit:

```text
source document -> stable spans -> resumable policy-unit jobs -> deterministic diagnostics
                -> controlled symbol composition -> versioned model -> human publication

natural-language statement -> typed claim batches from independent translators
                           -> semantic alignment -> Z3 verification
                           -> optional cvc5 validity replay -> immutable bundle

non-valid answer -> solver-grounded feedback -> closed revision proposal
                 -> full retranslation and reverification -> bounded outcome
```

The LLM is not the logical authority. Provider output must conform to a closed Pydantic schema, bind to exact source spans or an exact policy semantic hash, pass deterministic validation, and then pass solver-backed verification.

## Implemented through 0.7.0

- Quantifier-free PolicyDSL for Boolean, integer, real, and enum expressions.
- Exact rational normalization, typechecking, canonicalization, structured-English rendering, Z3 compilation, and SMT-LIB export.
- Conservative verdicts including `TOO_COMPLEX`, `SOLVER_UNKNOWN`, and `INTERNAL_VALIDATION_ERROR`.
- Unsat-core evidence and independently checked witness assignments.
- Stable source normalization and source-bound policy-unit intake.
- Persisted document-wide builds with resumable span jobs.
- Deterministic symbol-link candidates, reversible merge decisions, conflict reports, canonical composition, and rule deduplication.
- Version review with source excerpts and edit-to-child-version semantics.
- Manual and solver-generated policy tests.
- Multi-claim alignment across redundant translators with group-local solver timeout handling.
- SQLite policy/document/build/verification persistence and hash-chained audit events.
- Immutable, hash-checked verification bundles containing exact SMT queries.
- Evaluation metrics for soundness, false-positive rate, precision, recall, accuracy, and latency.
- Review workspace at `/review` with source highlighting and build controls.
- Deterministic local corpus with 6,000 user queries and 18,000 structured translator outputs across six synthetic domains.
- Local corpus replay provider, integrity verification, JSON Schemas, adversarial output fixtures, and stratified regression runner.
- Optional high-assurance cvc5 replay of accepted `VALID` queries with typed disagreement/unknown handling.
- Bounded answer refinement that rejects new facts and re-verifies each revision from scratch.
- Persisted refinement histories and audit events.
- First-class `AliasDecl` vocabulary declarations.
- Deterministic source-coverage reports and semantic policy-version diffs.
- Wilson 95% metric intervals and conservative evaluation release-gate diagnostics.
- Structured Markdown, text, and text-native PDF ingestion with section trees, table cells, cross-references, page ranges, and explicit extraction gaps.
- Provider-driven policy-build workers with atomic leases, heartbeats, bounded retries, and dead-letter handling.
- Persisted per-rule and per-declaration review decisions with latest-decision semantics and accountable rationale.
- Persisted mandatory policy-test suites, immutable run evidence, and optional strict publication gates.
- Publication-readiness reports combining typechecking, lint, source coverage, human review, and test status.
- Repeated-run translation certification based on normalized claim semantics rather than raw JSON.
- Expanded browser review workspace for draft creation, target-level review, readiness evidence, and gated publication.
- PostgreSQL repository support with packaged migrations and `FOR UPDATE SKIP LOCKED` worker leasing.
- Signed bearer authentication, persisted tenant memberships, RBAC, and tenant-scoped resource ownership.
- Spawned, killable solver/provider processes with CPU, writable-heap, and wall-clock limits.
- Hybrid embedding/lexical symbol retrieval, persistent versioned vectors, and merge-impact previews.
- Request IDs, structured telemetry, Prometheus metrics, and hardened container deployment.
- Route-level RBAC, persistent token revocation, complete tenant audit filtering, and split authentication/observability middleware.
- PolicyLogicBench pilot manifests and replayable release reports with exact per-finding metrics.
- 87 automated tests plus Ruff and mypy quality gates.

## Run

```bash
python -m pip install -e '.[dev,operations]'
pytest
policyproof demo
policyproof assurance-demo
policyproof refinement-demo
policyproof document-demo
policyproof certification-demo
policyproof verify-corpus evals/corpus/v0.1
policyproof run-corpus-regression evals/corpus/v0.1 --limit 600
policyproof run-pilot-benchmark evals/corpus/v0.1 evals/pilot/v0.1/manifest.json
uvicorn app.main:app --app-dir backend --reload
```

Open:

- `http://127.0.0.1:8000/review` for source review and resumable build controls;
- `http://127.0.0.1:8000/docs` for the API.

For file-backed persistence:

```bash
export POLICYPROOF_DB_PATH=./policyproof.db
policyproof init-db ./policyproof.db
uvicorn app.main:app --app-dir backend --reload
```

For PostgreSQL and required authentication:

```bash
export POLICYPROOF_DATABASE_URL='postgresql://policyproof:password@localhost/policyproof'
export POLICYPROOF_AUTH_REQUIRED=true
export POLICYPROOF_AUTH_SECRET='replace-with-at-least-32-random-bytes'
policyproof init-db "$POLICYPROOF_DATABASE_URL"
policyproof bootstrap-tenant "$POLICYPROOF_DATABASE_URL" \
  --tenant-id acme --tenant-name 'Acme Compliance' \
  --user-id admin@acme.example --roles ADMIN
policyproof issue-token "$POLICYPROOF_DATABASE_URL" \
  --tenant-id acme --user-id admin@acme.example \
  --secret "$POLICYPROOF_AUTH_SECRET"
```

Operational details are in `docs/checkpoint_0.6_operations.md`; the 0.7 release gate is specified in `docs/spec_0.7.0.md`.

## Local synthetic corpus

The repository includes a fully local, deterministic fixture corpus under
`evals/corpus/v0.1`:

- 6 synthetic policy models;
- 6,000 natural-language verification queries;
- 18,000 simulated structured LLM outputs;
- clean single-claim and multi-claim translations;
- semantic reordering and double-negation equivalence;
- translator disagreement and declared ambiguity;
- unsupported requests;
- stale policy hashes, unknown symbols, malformed JSON, extra fields, duplicate claim IDs, and partial intake failures.

The corpus is for engineering regression and provider mocking, not for reporting live-model accuracy. Its normative contract is in `docs/synthetic_corpus_spec.md`.

Regenerate it deterministically:

```bash
policyproof generate-corpus evals/corpus/v0.1 --overwrite
```

Validate every artifact and record:

```bash
policyproof verify-corpus evals/corpus/v0.1
```

Run a stratified end-to-end sample through intake, alignment, and verification:

```bash
policyproof run-corpus-regression evals/corpus/v0.1 --limit 600
```

Use `--limit 0` for the complete corpus.


## PolicyLogicBench pilot

Checkpoint 0.7 adds a content-addressed release manifest under `evals/pilot/v0.1`. It selects 600 cases, 720 gold claims, and 1,800 translator outputs from the local synthetic corpus and checks exact intake, redundant-translation alignment, and four-way solver findings.

```bash
policyproof generate-pilot-benchmark \
  evals/corpus/v0.1 evals/pilot/v0.1/manifest.json \
  --single-per-domain-finding 20 --multi-per-domain 20 --overwrite
policyproof run-pilot-benchmark \
  evals/corpus/v0.1 evals/pilot/v0.1/manifest.json
```

The stored checkpoint run passed the local release gate with zero false positives and exact finding accuracy of 1.0. This remains a synthetic regression result, not evidence of live-model or real-domain soundness.

## Main API surfaces

```text
POST /api/documents
POST /api/documents/structured
GET  /api/documents
GET  /api/documents/{document_id}
GET  /api/documents/{document_id}/structure
POST /api/policy-models/{model_id}/builds
GET  /api/builds/{build_id}
POST /api/build-jobs/lease
POST /api/build-jobs/{job_id}/heartbeat
POST /api/build-jobs/{job_id}/fail
POST /api/builds/{build_id}/spans/{span_id}
POST /api/builds/{build_id}/compose
POST /api/builds/{build_id}/versions
GET  /api/policy-models/versions/{version_id}/review
GET  /api/policy-models/versions/{version_id}/readiness
POST /api/policy-models/versions/{version_id}/reviews
GET  /api/policy-models/versions/{version_id}/reviews
POST /api/policy-models/versions/{version_id}/test-suites
GET  /api/policy-models/versions/{version_id}/test-suites
POST /api/policy-models/test-suites/{suite_id}/status
POST /api/policy-models/test-suites/{suite_id}/runs
POST /api/policy-models/versions/{version_id}/rules/{rule_id}
POST /api/policy-models/tests
POST /api/policy-models/tests/generate
POST /api/verifications
POST /api/verifications/ensemble-batch
POST /api/verifications/recorded
GET  /api/verifications/{verification_id}/bundle
POST /api/verifications/refine-replay
GET  /api/refinements/{refinement_id}
POST /api/policy-models/source-coverage
POST /api/policy-models/semantic-diff
POST /api/evaluations/run
POST /api/evaluations/translation-certification-replay
POST /api/evaluations/pilot
GET  /api/session
POST /api/session/revoke
POST /api/tenants
POST /api/tenants/{tenant_id}/users
PUT  /api/tenants/{tenant_id}/users/{user_id}/membership
POST /api/symbols/search
POST /api/symbols/merge-preview
POST /api/policy-models/versions/{version_id}/symbol-index
POST /api/verifications/isolated
GET  /metrics
GET  /api/audit-events
GET  /api/audit-events/verify
```

## Current boundary

PolicyProof still requires human review before publication. Authentication and tenant isolation are enforced at the application repository boundary; PostgreSQL row-level security is not yet enabled. The built-in HMAC token service supports persisted JTI revocation and is suitable for controlled self-hosted deployments, while enterprise identity lifecycle should be supplied by an OIDC gateway. The deterministic hash embedder is an offline fallback and does not establish live semantic-retrieval quality. Scanned-document OCR, visual PDF coordinates, human-authored benchmark adjudication, learned-embedding certification, and live-model certification remain subsequent work.
