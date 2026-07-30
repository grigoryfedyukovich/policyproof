# PolicyProof documentation map

PolicyProof documentation is organized by purpose. `docs/spec.md` is the
cumulative normative product specification through checkpoint 0.11.5. Checkpoint
addenda that previously lived as sibling files and the five accepted
architecture decision records are merged into that document. Historical
per-checkpoint reports and completed implementation plans were removed rather
than kept as an archive — `git log` is the record of that history if it is ever
needed.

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

- [Cumulative specification](spec.md) — product design, trust boundary, ADRs (§4A), and checkpoint lineages through 0.11.5 (§22–31)
- [Live LLM API integration](llm_api_integration.md) — OpenAI-compatible / Ollama structured-output transport
- [Skill Verification specification](skill_verification_spec.md) — skill packages, traces, rule kinds, corpus
- [Synthetic corpus specification](synthetic_corpus_spec.md) — local query/output corpus file contract
- [Compact external specification](external_spec.md) — shorter product-facing surface

## Guides

- [Local review workspace tutorial](local_review_workspace_tutorial.md): step-by-step operator walkthrough of `/review` and `/annotate` against a local server, including live-LLM configuration.

## Supporting analysis

- [PolicyProof vs. the ARc paper](policyproof_vs_arc_analysis.md): a claim-by-claim comparison against AWS's "A Neurosymbolic Approach to Natural Language Formalization and Verification," verified against both the paper text and the current codebase.

## Other

- [Changelog](../CHANGELOG.md)
