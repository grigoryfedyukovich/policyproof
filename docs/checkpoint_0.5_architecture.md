# Checkpoint 0.5 architecture

## Components

```text
Source API
  -> format-bounded extractor
  -> NormalizedDocument
  -> StructuredDocument
       |- SectionNode
       |- TableBlock / TableCell
       |- CrossReference
       `- ExtractionGap
  -> SQLite document_structures

Policy build
  -> span jobs
  -> atomic lease / heartbeat
  -> PolicyBuildWorker
  -> PolicyUnitFormalizationService
  -> deterministic intake
  -> composition

Draft version
  |- review decisions
  |- policy test suites and runs
  |- source coverage
  |- lint and typechecking
  `- publication readiness
       -> transactional publication

Recorded translator outputs
  -> structured intake
  -> canonical claim-set fingerprints
  -> repeated-run certification report
```

## Trust boundaries

- Extracted PDF text is untrusted input and cannot directly create DSL rules.
- A worker lease grants temporary processing ownership, not authority to accept a proposal.
- Provider output is accepted only through the closed policy-unit schema and deterministic diagnostics.
- Human review decisions are separate append-only records and do not mutate the policy AST.
- A stored test suite does not confer validity until run against its exact version.
- Readiness reports are advisory snapshots; publication repeats required checks.
- Certification measures translation behavior but cannot prove that gold claims or policy models are correct.

## Failure isolation

- Empty PDF pages become extraction gaps.
- Unresolved references remain visible.
- Provider failures retry only within a bounded attempt budget.
- Exhausted jobs enter dead letter and fail the build rather than disappearing.
- Review rejection affects only its target and version.
- A failing mandatory suite blocks publication without changing the draft.
- Malformed replay outputs lower parse and semantic-match rates rather than crashing the report.
