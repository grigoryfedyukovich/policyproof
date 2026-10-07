# PolicyProof documentation map

## Start here

1. [README](../README.md) — installation and canonical bench entry point
2. [System reference](system_reference.md) — retained scientific kernel and bench path
3. [Bench spec](../bench/BENCH_SPEC.md) — one-item harness design and phase contracts
4. [Bench tutorial](../bench/BENCH_TUTORIAL.md) — running live and replayed experiments

## Specifications

- [Rule encoding semantics](rule_encoding_semantics.md) — formal `Expr`/`Rule` → Z3 compilation, decision procedure, suspect-rule and guard-discharge definitions
- [Appendix A CAR schema replacement](appendix_a_car_schema.md) — drop-in paper schema text matching the executable `AtomListEnvelope` contract
- [Refine mode](refine_mode.md) — pack formats and query-guided refinement mechanics
- [Verifier-first refinement](VERIFIER_FIRST_REFINEMENT.md) — current control flow: verify provisional typed claims first, then localize policy/phase-2 refinement from solver evidence and translation diagnostics

- [B0+ structural protections](b0plus.md) — typed actors, guarded conjunctions, attached exceptions, clause provenance, and the scope-swallow guard, with fixture results and remaining operator steps
- [B0+ design plan](b0plus_design.md) — the 2026-10-07 architecture note this work implements
- [B0 Sep-15 decision drivers](b0plus_sep15_decision_drivers.md) — item-level audit of what actually produced the historical 30/3/4/0 result

- [Experiment history](experiment_history.md) — chronological progressive-refinement experiments and measured benchmark effects
- [Scenario / antecedent grounding](scenario_grounding_direction_results_and_next_steps.md) — Steps 19–20 design, results, and downstream roadmap
- [Query-local policy materiality](query_local_policy_materiality.md) — Step 21 design, measured dry-run results, and Step-22 proof-trust roadmap
- [Proof trust / target fidelity](proof_trust_target_fidelity.md) — Step 22 source-backed acceptance layer for materiality-released conclusive proofs

- [PolicyProof vs ARc](policyproof_vs_arc_analysis.md) — correspondence to the Automated Reasoning checks paper, scoped to the retained kernel and benchmark

## Scope of this documentation set

PolicyProof 0.12 is documented as a terminal research harness plus scientific kernel.
The active path is `bench/arc_bench.py`; replay mode is the canonical no-network acceptance path.
Retired web/server, tenancy, database, authentication, review/annotation, and skill-verification surfaces are not part of the active architecture and are not documented here.

The middle-path transition audit that informed the 0.12 deletion sequence is an external
working document, not a repository documentation artifact.

- `proof_provenance_target_fidelity_step23.md` — Step-23 deterministic proof lineage and target-only fidelity dry-run design.

- [Step 24 consolidation and held-out protocol](step24_consolidation_and_heldout_protocol.md) — source-native proof lineage, upstream action-scope fixes, restored core semantic checking, and the pre-registered evaluation plan before any release command.
- [Step 24 operator cleanup and next-fill packs](operator_cleanup_and_next_packs.md)
- [Global results, roadmap, and audit checkpoint (2026-10-06)](policyproof_global_results_roadmap_audit_2026-10-06.md) — exact measured/dry-run/adaptive results, roadmap alignment, resolved `dev-236` grounding no-op, and remaining final-evaluation work.
- [2026-10-06 raw audit evidence](audit_evidence/2026-10-06/README.md) — final CAR-application/no-op logs, zero-frontier traversal, and the terminal `dev-236` grounding review.
