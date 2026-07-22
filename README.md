# PolicyProof — source-bound neurosymbolic policy verification

PolicyProof 0.3.1 is an executable research vertical slice for converting natural-language policies and claims into a reviewable typed DSL and verifying them with a symbolic solver.

The trust boundary is explicit:

```text
source document -> stable spans -> resumable policy-unit jobs -> deterministic diagnostics
                -> controlled symbol composition -> versioned model -> human publication

natural-language statement -> typed claim batches from independent translators
                           -> semantic alignment -> Z3 verification
                           -> independent evidence checking -> immutable bundle
```

The LLM is not the logical authority. Provider output must conform to a closed Pydantic schema, bind to exact source spans or an exact policy semantic hash, pass deterministic validation, and then pass solver-backed verification.

## Implemented through 0.3.1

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
- 50 automated tests plus Ruff and mypy quality gates.
- Deterministic local corpus with 6,000 user queries and 18,000 structured translator outputs across six synthetic domains.
- Local corpus replay provider, integrity verification, JSON Schemas, adversarial output fixtures, and stratified regression runner.

## Run

```bash
python -m pip install -e '.[dev]'
pytest
policyproof demo
policyproof document-demo
policyproof verify-corpus evals/corpus/v0.1
policyproof run-corpus-regression evals/corpus/v0.1 --limit 120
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

## Main API surfaces

```text
POST /api/documents
GET  /api/documents/{document_id}
POST /api/policy-models/{model_id}/builds
GET  /api/builds/{build_id}
POST /api/builds/{build_id}/spans/{span_id}
POST /api/builds/{build_id}/compose
POST /api/builds/{build_id}/versions
GET  /api/policy-models/versions/{version_id}/review
POST /api/policy-models/versions/{version_id}/rules/{rule_id}
POST /api/policy-models/tests
POST /api/policy-models/tests/generate
POST /api/verifications
POST /api/verifications/ensemble-batch
POST /api/verifications/recorded
GET  /api/verifications/{verification_id}/bundle
POST /api/evaluations/run
GET  /api/audit-events
GET  /api/audit-events/verify
```

## Current boundary

PolicyProof still requires human review before publication. Live provider workers, embedding-backed symbol retrieval, mandatory source-coverage/test gates, cvc5 rechecking, answer revision, and statistically certified benchmark runs remain subsequent checkpoints. The accepted production fragment is quantifier-free and instance-centric; strings, quantifiers, temporal logic, implicit defeasible priorities, and unrestricted first-order reasoning remain outside the supported tier.
