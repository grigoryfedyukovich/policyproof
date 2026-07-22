# Checkpoint 0.3 architecture

```text
NormalizedDocument
  └─ persisted SourceSpan jobs
       ├─ PENDING
       ├─ REPAIR_REQUIRED + deterministic diagnostics
       └─ ACCEPTED + source-bound PolicyUnitEnvelope
                 │
                 ▼
Document-wide Build Coordinator
  ├─ resumable SQLite job state
  ├─ optional base policy version binding
  ├─ deterministic symbol candidate retrieval
  ├─ exact-name/alias auto-merge
  ├─ explicit human merge/keep-separate decisions
  └─ composition conflict and repair report
                 │
                 ▼
Composed draft PolicyModule
  ├─ canonical symbol rewrites
  ├─ semantic rule deduplication
  ├─ lint and satisfiability gate
  └─ explicit draft-version creation

PolicyModule
  ├─ manual symbolic tests
  ├─ generated per-rule entailment tests
  ├─ non-vacuity witnesses
  └─ violating witnesses with the target rule disabled

Recorded verification
  ├─ immutable policy, claim, and result payloads
  ├─ exact SMT-LIB queries
  ├─ solver version
  ├─ audit-chain head
  └─ SHA-256 verification bundle

EvaluationCase[]
  └─ soundness, FPR, precision, recall, accuracy,
     finding distribution, and p50/p95 latency
```

## Trust boundaries

- A build span cannot become `ACCEPTED` until the structured proposal is bound to the exact document/span and passes deterministic typechecking.
- Composition never mutates a published version. It produces a reviewable draft module and explicit conflict report.
- Symbol merges are reversible inputs. Incompatible sorts never auto-merge.
- Generated policy tests derive expected findings and witnesses from Z3, not an LLM.
- Verification bundles are content hashed and revalidated when loaded.
- Evaluation treats only `VALID` as a positive approval, matching the paper's conservative guardrail framing.
