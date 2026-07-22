# Checkpoint 0.4 architecture

```text
Question + current answer
  -> translator A/B/C structured ClaimBatch outputs
  -> hash-bound intake and semantic alignment
  -> Z3 verdict and evidence
       |
       +-- non-VALID -> deterministic feedback package
       |                -> closed AnswerRevisionEnvelope
       |                -> reject declared new facts
       |                -> translate and verify from scratch
       |                -> stop after success / no-progress / manual-review / limit
       |
       +-- VALID in high-assurance mode
                        -> exact SMT-LIB validity query
                        -> cvc5 replay
                           + confirmed UNSAT -> VALID
                           + SAT disagreement -> INTERNAL_VALIDATION_ERROR
                           + unknown/unavailable -> SOLVER_UNKNOWN
```

## Trust boundaries

- The reviser never supplies logic, a verdict, or solver evidence.
- Every revised answer is treated as new untrusted natural language and passes the complete redundant-translation pipeline again.
- New factual assertions declared by the reviser block activation rather than being silently accepted.
- Repeated text hashes and repeated logical-translation fingerprints terminate the loop.
- cvc5 consumes the exact audit-exported SMT-LIB query, providing solver diversity without a second ad hoc translation layer.
- `AliasDecl` affects vocabulary resolution and review only; it never creates a solver variable or changes expression references.
- Source coverage and semantic diffs are deterministic review artifacts, not LLM judgments.

## Persisted evidence

A recorded refinement stores:

- exact policy model ID and semantic hash;
- original question and answer;
- every answer version and content hash;
- every aligned translation batch and finding;
- solver-grounded feedback supplied to the reviser;
- revision provider/model metadata;
- final status and answer;
- an append-only audit event.
