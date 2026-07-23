# PolicyProof documentation map

PolicyProof documentation is organized by purpose. `docs/spec.md` is the cumulative normative product specification. Checkpoint specifications refine it without weakening earlier safety requirements.

## Start here

- [Repository-local agent skills](agent_skills.md): reusable checkpoint, review, packaging, and history workflows.
- [Skill Verification specification](skill_verification_spec.md): formal rule, trace, verdict, security, and acceptance contracts.
- [Skill Verification implementation plan](skill_verification_implementation_plan.md): explicit SV-0 through SV-7 delivery plan before empirical studies.
- [System reference](system_reference.md): components, data flow, trust boundaries, verdict semantics, storage, and deployment modes.
- [Completion assessment](completion_assessment.md): current maturity, what “complete” means, and evidence still required.
- [Roadmap to 1.0](roadmap_to_1.0.md): remaining engineering and validation work, ordered by release risk.
- [Test strategy](test_strategy.md): test layers, corpus governance, integration matrix, and release gates.
- [Traceability matrix](traceability_matrix.md): requirement-to-implementation-to-test mapping.
- [Security and trust model](security_and_trust_model.md): assets, attackers, controls, residual risks, and verification obligations.
- [Release checklist](release_checklist.md): reproducible pre-release and production-readiness checklist.
- [API inventory](api_inventory.md): endpoint groups, authorization classes, and lifecycle workflows.

## Normative specifications

- [Checkpoint 0.11.5 report](checkpoint_0.11.5_report.md)
- [Checkpoint 0.11.5 migration notes](checkpoint_0.11.5_migration_notes.md)
- [Checkpoint 0.11.4 report](checkpoint_0.11.4_report.md)
- [Checkpoint 0.11.0 report](checkpoint_0.11.0_report.md)
- [Live LLM API integration](llm_api_integration.md)
- [Checkpoint 0.11.1 report](checkpoint_0.11.1_report.md)
- [Checkpoint 0.11.3 report](checkpoint_0.11.3_report.md)
- [Checkpoint 0.11.2 report](checkpoint_0.11.2_report.md)
- [Checkpoint 0.10.3 report](checkpoint_0.10.3_report.md)
- [Cumulative specification](spec.md)
- [Compact external specification](external_spec.md)
- [Checkpoint 0.10.2 report](checkpoint_0.10.2_report.md)
- [Checkpoint 0.10.2 review remediation](checkpoint_0.10.2_review_remediation.md)
- [Checkpoint 0.10 enterprise specification](spec_0.10.0.md)
- [Checkpoint 0.9 human evaluation and release governance](spec_0.9.0.md)
- [Checkpoint 0.8 benchmark governance](spec_0.8.0.md)
- [Checkpoint 0.7 pilot benchmark](spec_0.7.0.md)
- [Checkpoint 0.6 operations and multi-tenancy](spec_0.6.0.md)
- [Synthetic corpus specification](synthetic_corpus_spec.md)

## Operations and architecture

- [Checkpoint 0.10 architecture](checkpoint_0.10_architecture.md)
- [Checkpoint 0.10 operations](checkpoint_0.10_operations.md)
- [Implementation status](implementation_status.md)
- [Changelog](../CHANGELOG.md)

## Architecture decisions

- [ADR-001: LLM output is a proposal, never solver authority](adr/001-llm-proposal-boundary.md)
- [ADR-002: Canonical typed AST is the normative DSL](adr/002-canonical-typed-ast.md)
- [ADR-003: Conservative verdict precedence](adr/003-conservative-verdicts.md)
- [ADR-004: Published policy versions are immutable](adr/004-immutable-policy-versions.md)
- [ADR-005: Synthetic evidence is segregated from empirical claims](adr/005-evidence-segregation.md)
