# PolicyProof — source-bound neurosymbolic policy verification

PolicyProof 0.11.5 is an executable research vertical slice for converting natural-language policies and claims into a reviewable typed DSL and verifying them with a symbolic solver.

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

## Implemented through 0.11.5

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
- Content-addressed benchmark-governance packages with double-annotation consensus, adjudication records, stable split assignment, source-manifest binding, and leakage diagnostics.
- A 1,200-case / 2,400-annotation adjudication fixture for exercising the governance workflow without claiming human review.
- Repeated three-translator live-certification protocol with provider metadata, latency and usage accounting, semantic stability, exact alignment/finding checks, false-positive gates, and hash-verified run artifacts.
- Persisted tenant-scoped blind annotation projects with balanced independent assignments, lifecycle controls, consensus, and adjudication.
- Content-addressed human-evaluation exports that preserve fixture provenance and source-corpus binding.
- Baseline/candidate certification drift analysis with case-level regression reasons and new false-positive `VALID` blocking.
- Environment-keyed release attestations binding benchmark, certification, provider, model, prompt, operator, and claims.
- Dedicated `/annotate` browser workspace plus annotation and release-governance CLI commands.
- Asymmetric OIDC JWT validation with HTTPS/static JWKS, nested claim mapping, and membership-bounded roles.
- Transaction-local PostgreSQL tenant request scopes and forced row-level-security policies.
- Hybrid PDF/OCR ingestion with page ranges, visual bounding boxes, confidence gates, and explicit extraction gaps.
- Strict learned-embedding adapter with batching, normalized vectors, environment-based selection, and fallback warnings.
- Content-addressed retrieval certification with top-1 accuracy, recall@k, MRR, case rankings, and release thresholds.
- Sandboxed evaluation artifact paths under `POLICYPROOF_EVAL_ROOT`, with traversal and symlink escape prevention.
- Deterministic OIDC clocks, parsed JWKS key caching, normalized PDF page ranges, conflict-safe annotation writes, incremental audit verification, and aggregate annotation progress.
- Repository-local checkpoint engineering skill under `.agents/skills`.
- Skill Verification regression foundation with 20 rule kinds, hash-chained execution traces, conservative findings, and strict structured translator intake.
- Deterministic Skill Verification corpus with 50 example skill packages, 5,000 synthetic traces, 15,000 simulated translator outputs, and 1,200 verification vectors.
- Manifest verification, JSON Schemas, replay provider, semantic fingerprints, corpus regression runner, and CLI workflows for Skill Verification assets.
- Optional API-key-backed live structured-output transport adapted from the supplied ScheduleProof module, with explicit opt-in, bounded retries, exact semantic caching, sanitized failures, and no implicit fallback.
- Live claim translation, redundant ensemble verification, and source-bound policy-unit formalization through API and CLI while retaining deterministic intake and solver authority.
- Phase-1 test hardening adds 164 deterministic CLI, API-authentication, middleware, dependency, repository-factory, and request-contract cases.
- Phase-2 storage hardening adds 142 SQLite, tenancy, PostgreSQL-adapter, and live PostgreSQL integration cases, bringing collection to 527 tests.
- Phase-3 formal-kernel hardening adds 162 deterministic typechecker, evaluator, SMT-LIB, verification-control, witness, and cvc5-adapter cases, bringing collection to 689 tests.
- Phase-4 evaluation and Skill Verification hardening adds 220 deterministic corpus, governance, annotation, certification, trace-integrity, and rule-semantics cases, bringing collection to 909 tests.
- SQLite now validates pagination, membership roles, verification/refinement bindings, bundle immutability, expired-job terminal state, and tenant-level audit visibility.
- PostgreSQL migration execution now preserves procedural blocks and quoted semicolons, pre-binds tenant-owned generated resources before RLS-protected inserts, and has a dedicated PostgreSQL 16 CI job.
- CI records branch coverage and uploads `coverage.xml`; the complete solver-backed suite still requires the normal environment with `z3-solver`.

## Documentation

Start with [the documentation map](docs/index.md), [completion assessment](docs/completion_assessment.md), and [roadmap to 1.0](docs/roadmap_to_1.0.md).

## Run

```bash
python -m pip install -e '.[dev,operations,llm]'
pytest
policyproof demo
policyproof assurance-demo
policyproof refinement-demo
policyproof document-demo
policyproof certification-demo
policyproof retrieval-certification-demo
policyproof llm-status
policyproof verify-corpus evals/corpus/v0.1
policyproof run-corpus-regression evals/corpus/v0.1 --limit 600
policyproof verify-skill-corpus evals/skill_corpus
policyproof run-skill-corpus-regression evals/skill_corpus
policyproof run-pilot-benchmark evals/corpus/v0.1 evals/pilot/v0.1/manifest.json
policyproof verify-benchmark-package evals/adjudicated/v0.1 --corpus-root evals/corpus/v0.1
policyproof run-live-certification-replay evals/corpus/v0.1 evals/adjudicated/v0.1 --limit 120
policyproof create-annotation-project ./policyproof.db evals/adjudicated/v0.1 evals/corpus/v0.1 --name "Human review" --created-by admin --activate
policyproof compare-certification-runs baseline.json candidate.json
uvicorn app.main:app --app-dir backend --reload
```

Open:

- `http://127.0.0.1:8000/review` for source review and resumable build controls;
- `http://127.0.0.1:8000/annotate` for blind benchmark annotation;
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

Enterprise identity, RLS, OCR, and embedding operations are specified in `docs/spec_0.10.0.md`; benchmark governance is specified in `docs/spec_0.8.0.md`; blind human evaluation and release attestation are specified in `docs/spec_0.9.0.md`.

For optional live structured-output calls:

```bash
export POLICYPROOF_LLM_PROVIDER=openai
export OPENAI_API_KEY='replace-with-a-secret-manager-injected-key'
export OPENAI_MODEL='gpt-5.6'
policyproof llm-status
```

Or, against a local model with no API key, via [Ollama](https://ollama.com):

```bash
export POLICYPROOF_LLM_PROVIDER=ollama
ollama serve
policyproof llm-status
```

See [`docs/llm_api_integration.md`](docs/llm_api_integration.md). The key is read only from the server environment; live output still passes the existing typed intake and solver pipeline.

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


## Skill Verification synthetic corpus

The repository includes a deterministic pre-empirical corpus under `evals/skill_corpus`:

- 50 example `SKILL.md` packages across ten domains;
- 5,000 integrity-protected execution traces;
- 15,000 simulated structured translator outputs;
- 1,200 deterministic verification vectors;
- all 20 initial SkillDSL rule kinds.

These assets test engineering contracts and do not establish live-model or real-agent performance. The normative design is in `docs/skill_verification_spec.md`; the phased implementation plan that delivered it has been removed now that the subsystem is shipped and tested.

```bash
policyproof verify-skill-corpus evals/skill_corpus
policyproof run-skill-corpus-regression evals/skill_corpus
```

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

## Adjudication fixture and live-certification protocol

Checkpoint 0.8 adds `evals/adjudicated/v0.1`, a content-addressed governance fixture containing 1,200 benchmark case references and two independent fixture records per case. Exact duplicate queries are assigned to one split as a group, source cases are bound to the original corpus manifest, and validation reports unresolved labels, fixture-only labels, and near-duplicate leakage.

```bash
policyproof generate-benchmark-fixture \
  evals/corpus/v0.1 evals/adjudicated/v0.1 \
  --case-count 1200 --overwrite
policyproof verify-benchmark-package \
  evals/adjudicated/v0.1 --corpus-root evals/corpus/v0.1
policyproof run-live-certification-replay \
  evals/corpus/v0.1 evals/adjudicated/v0.1 \
  --split TEST --limit 120 --repetitions 3 \
  --output evals/adjudicated/v0.1/live_certification_replay_report.json
```

The bundled annotations are deterministic fixtures, not human judgments. The replay provider is local and deterministic, not a live LLM. The same protocol accepts a network `StructuredOutputProvider` in deployment, but model-specific claims require repeated live runs on an independently adjudicated hidden test split.

## Human annotation and release governance

Checkpoint 0.9 turns sealed benchmark references into a persisted blind workflow:

```bash
policyproof create-annotation-project \
  ./policyproof.db evals/adjudicated/v0.1 evals/corpus/v0.1 \
  --name "Independent policy review" --created-by admin --activate

policyproof set-annotation-project-status \
  ./policyproof.db aproject_... FROZEN --actor admin

policyproof export-annotation-project \
  ./policyproof.db aproject_... evals/human/v1

policyproof compare-certification-runs baseline.json candidate.json

export POLICYPROOF_ATTESTATION_SECRET='replace-with-at-least-32-random-bytes'
policyproof sign-release-attestation certification.json \
  --project-id aproject_... --benchmark-hash <sha256> \
  --issued-by release-manager --claim "hidden test gate passed" \
  --output release-attestation.json
policyproof verify-release-attestation release-attestation.json
```

The browser annotation screen intentionally omits expected findings, fixture labels, prior annotations, and adjudication outcomes. Included benchmark labels and provider calls remain fixtures; genuine human and live-model evidence must be collected separately.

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
POST /api/evaluations/benchmark-fixture
POST /api/evaluations/benchmark-validate
POST /api/evaluations/annotation-projects
GET  /api/evaluations/annotation-projects
GET  /api/evaluations/annotation-projects/{project_id}
POST /api/evaluations/annotation-projects/{project_id}/status
POST /api/evaluations/annotation-projects/{project_id}/assignments/next
GET  /api/evaluations/annotation-assignments/{assignment_id}
POST /api/evaluations/annotation-assignments/{assignment_id}/annotation
POST /api/evaluations/annotation-assignments/{assignment_id}/release
GET  /api/evaluations/annotation-projects/{project_id}/progress
GET  /api/evaluations/annotation-projects/{project_id}/adjudication-queue
POST /api/evaluations/annotation-projects/{project_id}/adjudications
POST /api/evaluations/annotation-projects/{project_id}/export
POST /api/evaluations/certification-drift
POST /api/evaluations/release-attestations
POST /api/evaluations/release-attestations/verify
POST /api/evaluations/live-certification-replay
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

PolicyProof still requires human review before publication. OIDC, PostgreSQL RLS, OCR, and learned embeddings now have explicit adapters and trust contracts, but the included evidence uses local fixtures rather than live services. The deterministic hash embedder remains the default offline fallback. Real OCR accuracy, target-domain retrieval quality, production database isolation, independent human benchmark adjudication, and actual live-model certification must be established in the deployment environment.
