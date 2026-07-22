# Checkpoint 0.2 architecture

```text
NormalizedDocument
  ├─ content-derived document_id
  └─ SourceSpan[]
       ├─ stable span_id
       ├─ normalized offsets
       └─ line/column coordinates

PolicyUnitEnvelope
  ├─ document_id + span_ids
  ├─ optional base module ID + semantic hash
  ├─ declarations and rules with SourceRef provenance
  ├─ ambiguities
  └─ unsupported fragments
          │
          ▼
Deterministic policy-unit intake
  ├─ schema validation
  ├─ provenance validation
  ├─ base-version binding
  ├─ typechecking
  ├─ canonicalization
  └─ repair diagnostics
          │
          ▼
Versioned PolicyModule ── human publication ── published model

TranslationEnvelope × N
  ├─ zero or more Claim objects
  ├─ policy model ID + semantic hash
  └─ translator identity
          │
          ▼
Claim alignment
  ├─ strict semantic equivalence
  ├─ one claim per translator per group
  ├─ confidence numerator/denominator
  └─ ambiguity and missing-claim reporting
          │
          ▼
Per-claim solver verification + independent evidence validation
```

The SQLite checkpoint repository mirrors the intended production aggregates: documents, source spans, policy models, policy versions, translation runs, and hash-chained audit events. PostgreSQL and object storage can replace SQLite without changing the DSL or solver trust boundary.
