# PolicyProof documentation map

PolicyProof documentation is organized by purpose. `docs/spec.md` is the cumulative normative product specification -- current through checkpoint 0.8 in its own numbered sections, with pointers to the sibling specifications below for everything since. This map was pruned to the current specification and forward-looking material; historical per-checkpoint reports and completed implementation plans have been removed rather than kept as an archive -- `git log` is the record of that history if it's ever needed.

## Start here

- [Repository-local agent skills](agent_skills.md): reusable checkpoint, review, packaging, and history workflows.
- [System reference](system_reference.md): components, data flow, trust boundaries, verdict semantics, storage, and deployment modes.
- [Completion assessment](completion_assessment.md): current maturity, what "complete" means, and evidence still required.
- [Roadmap to 1.0](roadmap_to_1.0.md): remaining engineering and validation work, ordered by release risk.
- [Test strategy](test_strategy.md): test layers, corpus governance, integration matrix, and release gates.
- [Traceability matrix](traceability_matrix.md): requirement-to-implementation-to-test mapping.
- [Security and trust model](security_and_trust_model.md): assets, attackers, controls, residual risks, and verification obligations.
- [Release checklist](release_checklist.md): reproducible pre-release and production-readiness checklist.
- [API inventory](api_inventory.md): endpoint groups, authorization classes, and lifecycle workflows.

## Normative specifications

`spec.md` is the entry point. Everything below it either fills a gap `spec.md` never covered (0.5) or extends it for a checkpoint whose addendum was never merged back in (0.6 onward) -- see `spec.md`'s own header and closing sections for exactly which.

- [Cumulative specification](spec.md)
- [Checkpoint 0.5 structured authoring and publication](policyproof_spec_0.5.0.md)
- [Checkpoint 0.6 operations and multi-tenancy](spec_0.6.0.md)
- [Checkpoint 0.7 pilot benchmark](spec_0.7.0.md)
- [Checkpoint 0.8 benchmark governance](spec_0.8.0.md)
- [Checkpoint 0.9 human evaluation and release governance](spec_0.9.0.md)
- [Checkpoint 0.10 enterprise specification](spec_0.10.0.md)
- [Live LLM API integration](llm_api_integration.md)
- [Skill Verification specification](skill_verification_spec.md)
- [Synthetic corpus specification](synthetic_corpus_spec.md)
- [Compact external specification](external_spec.md)

## Guides

- [Local review workspace tutorial](local_review_workspace_tutorial.md): step-by-step operator walkthrough of `/review` and `/annotate` against a local server, including live-LLM configuration.

## Supporting analysis

- [PolicyProof vs. the ARc paper](policyproof_vs_arc_analysis.md): a claim-by-claim comparison against AWS's "A Neurosymbolic Approach to Natural Language Formalization and Verification," verified against both the paper text and the current codebase.

## Architecture decisions

- [ADR-001: LLM output is a proposal, never solver authority](adr/001-llm-proposal-boundary.md)
- [ADR-002: Canonical typed AST is the normative DSL](adr/002-canonical-typed-ast.md)
- [ADR-003: Conservative verdict precedence](adr/003-conservative-verdicts.md)
- [ADR-004: Published policy versions are immutable](adr/004-immutable-policy-versions.md)
- [ADR-005: Synthetic evidence is segregated from empirical claims](adr/005-evidence-segregation.md)

## Other

- [Changelog](../CHANGELOG.md)
