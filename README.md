# PolicyProof — source-bound neurosymbolic policy verification

PolicyProof 0.2.1 is an executable research vertical slice for converting natural-language policies and claims into a reviewable typed DSL and verifying them with a symbolic solver.

The trust boundary is explicit:

```text
source document -> stable spans -> typed policy-unit proposal -> deterministic diagnostics
                -> versioned policy model -> human publication

natural-language statement -> typed claim batches from independent translators
                           -> semantic alignment -> Z3 verification
                           -> independent evidence checking
```

The LLM is not the logical authority. Provider output must conform to a closed Pydantic schema, bind to exact source spans or an exact policy semantic hash, pass deterministic validation, and then pass the solver-backed verification path.

## Implemented through 0.2.1

- Quantifier-free PolicyDSL for Boolean, integer, real, and enum expressions.
- Exact rational normalization, typechecking, canonicalization, semantic hashes, rendering, and Z3 compilation.
- Review-remediation hardening: order-independent policy hashes, exact Real division, sort-correct bounds and multiplication, non-ambiguous solver-unknown propagation, deep immutability, complexity limits, sanitised API failures, and explicit independent-check failure verdicts.
- Conservative `VALID`, `INVALID`, `SATISFIABLE_BUT_NOT_ENTAILED`, `IMPOSSIBLE_PREMISES`, and `SOLVER_UNKNOWN` verdicts.
- Unsat-core evidence and independently checked witness assignments.
- Unicode/document normalization with deterministic source-span IDs and normalized offsets.
- Source-bound `PolicyUnitEnvelope` intake with actionable repair diagnostics.
- Multi-claim alignment across redundant translator outputs, with claim-level abstention.
- SQLite model/version/document persistence and hash-chained audit events.
- Draft and publication lifecycle for policy-model versions.
- Provider-neutral structured-output adapters, including a deterministic fixture provider and an optional injected Responses-style client adapter.
- A review workspace at `/review` for document ingestion, stable-span inspection, and policy-unit diagnostics.
- FastAPI endpoints and 29 automated tests.

## Run

```bash
python -m pip install -e '.[dev]'
pytest
policyproof demo
policyproof document-demo
uvicorn app.main:app --app-dir backend --reload
```

Open:

- `http://127.0.0.1:8000/review` for the review workspace;
- `http://127.0.0.1:8000/docs` for API documentation.

For file-backed persistence:

```bash
export POLICYPROOF_DB_PATH=./policyproof.db
policyproof init-db ./policyproof.db
uvicorn app.main:app --app-dir backend --reload
```

## Main API surfaces

```text
POST /api/documents
GET  /api/documents/{document_id}
POST /api/policy-units/diagnose
POST /api/policy-units/validate
POST /api/policy-models/versions
POST /api/policy-models/versions/{version_id}/publish
GET  /api/policy-models/{model_id}/versions
GET  /api/audit-events
POST /api/verifications
POST /api/verifications/ensemble
POST /api/verifications/ensemble-batch
```

## Examples

- `examples/source_policy.md`: sample natural-language source.
- `examples/normalized_document.json`: deterministic document and span artifact.
- `examples/policy_unit_proposal.json`: source-bound policy-unit proposal.
- `examples/park_policy.json`: executable policy model.
- `examples/claims.json`: verification claims.

## Current boundary

PolicyProof still requires human review before publication. It does not yet perform autonomous document-wide autoformalization, symbol clustering and merge review, symbolic test-case generation, policy-model repair, answer revision, or benchmark certification. The default accepted logic fragment remains quantifier-free and instance-centric; strings, quantifiers, temporal logic, implicit defeasible priorities, and unrestricted first-order reasoning are outside the production tier.
