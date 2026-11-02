# PolicyProof documentation map

## Current experiment and frozen baselines

[Signed question bindings](SIGNED_QUESTION_BINDINGS.md) describes 0.12.39:
explicit question/source signs, typed comparison operands, scope metadata and
SAT disagreement checks after executable projection. It reuses source programs
in an explicitly registered new method with at most one refinement. Performance
is unmeasured; the old completed 3/3 run and its 912 first replies are preserved.

[Shared source-program construction](SHARED_SOURCE_PROGRAM.md) describes the
saved 0.12.38 implementation. Its completed R3 yields 26 correct / 12 wrong,
38 answers on 106 unconditional cases. It improves connectivity but fails the
joint quality/coverage target against September (22 / 4 across 26 answers).
The new method targets the returned question-binding errors.

The [proof-clause review](PROOF_MEANING_REVIEW.md) experiment stopped after
refinement 2 with 12 correct / 4 wrong across 16 answers on 106 unconditional
questions. It lost 13 correct answers and withheld 8 wrong answers, with no gains.
All scored revisions only deleted rules. The current constructor replaces that
review method with connected source-program synthesis.

The following versioned descriptions retain their historical measurements and
next steps for their own saved releases. Use the current experiment above.

[Live-predicate grounding and stage statistics](GROUNDED_REFINEMENT.md) describes
0.12.34. Preserve each sealed check/refinement and report gains and regressions.
The first returned calibration is now measured: 25 correct / five wrong rather
than the recorded first check's 28 / four. The next pack grounds actual policy
inputs and permits explicit source-cited hypothesis revisions, without a new
mandatory pre-SAT approval stage. Its accuracy is not yet measured.


[Solver-first conversion and calibration](SOLVER_FIRST.md) describes the explicit
0.12.33 experiment: execute formulas first, retain semantic warnings, inspect
global/query-local SAT evidence and perform one combined refinement. Its
retrospective provisional comparison preserves all 22 old correct answers and
adds five correct answers, while removing one old FP and adding one FN. The
strict claim-first run below is paused; its pending packs are historical.


[Claim-first compilation](CLAIM_FIRST.md) describes the explicit 0.12.32 candidate:
freeze the question, independently check rejections, compile its governing source
scope and audit that scope against the full source. All submitted rules and
genuine governing gaps retain the existing kernel checks. See
[implementation validation](CLAIM_FIRST_VALIDATION.md). Model performance remains
unmeasured; use a separate experiment rather than resetting old recordings.

[Joint source repair agendas](BATCH_REFINEMENT.md) describes the paused 0.12.31 candidate:
collect source findings and all question-target demands before semantic repair,
audit every old gap and preserve exact replay lineage. Its model accuracy is
unmeasured. [The completed 0.12.30 measurement](DIRECT_POLICY_FINAL_MEASUREMENT.md)
records its failed coverage and the separate citation-only replay.

[Direct shared-policy merge candidate](DIRECT_POLICY_MERGE.md) describes the
historical 0.12.30 comparison, implementation and finite repair algorithm.
That run is complete and failed coverage. The September restoration is a frozen
comparator, and the 0.12.28 qualification checkpoint remains paused.

## Historical workflows

The versioned descriptions below apply to their own saved releases. Their old
next-step instructions are not prerequisites for the direct merge experiment.

[Explicit gap review and sealed review replay](EXPLICIT_GAP_REVIEW.md) explains
the 0.12.25 compatibility correction and early stop for unconditional source gaps.

[Bounded source-completeness review](CONSTRUCT_COMPLETENESS_REVIEW.md) is the
0.12.24 default for new standalone runs. It reviews successful proofs as well as
failed proposals, preserves frozen parents, and emits only current dependencies.
The first-pass measurement runner remains an explicit unreviewed baseline.

[Whole-construct binding compatibility and sealed phase replay](CONSTRUCT_BINDING_COMPATIBILITY.md)
describes the 0.12.23 continuation of the source-construct workflow without policy refills.

[Source construct coverage and observable facts](SOURCE_CONSTRUCT_CONTRACT.md)
defines the underlying source inventory and factual language used by both modes.
Historical source protocols remain explicit and frozen runs keep their exact source.

[Typed routes](ROUTED_DECISIONS.md) and [conditional first-pass measurement](CONDITIONAL_MEASUREMENT.md)
are the current source-first workflow. [Bound declaration compatibility and code
replay](ROUTE_CONTRACT_REPLAY.md) explains 0.12.21, preserving frozen first-pass
errors while reusing unchanged requests in a separate implementation replay.
Keep evaluation material outside generation and report conditional outcomes separately.

[Governing-block filling and measured acceptance](BLOCK_FILLING.md) records the
historical 0.12.9 CAR procedure. Its 285-item generations remain historical;
schema/fixture passes alone do not justify a new model accuracy claim.

[Translation repair](TRANSLATION_REPAIR.md) and [0.12.8 validation](source_alignment/VALIDATION.md)
cover the current CAR contract, source alignment and continuation of the 285-item run.

[Bounded refinement controller](refinement_controller/CONTROLLER.md) and
[three-stage implementation/validation](refinement_controller/STAGE_3.md)
describe the installed 0.12.4 workflow.

1. [Generality and architecture audit](GENERALITY_ARCHITECTURE_AUDIT.md) — findings, cleanup and next decisions.
2. [Rebuild runbook](REBUILD_AND_REFINE.md) — one current operator procedure.
3. [Refinement algorithm](VERIFIER_FIRST_REFINEMENT.md) — current routing versus proposed bounded scheduling.
4. [System reference](system_reference.md) and [README](../README.md) — kernel and installation.
5. [CAR schema](appendix_a_car_schema.md), [rule semantics](rule_encoding_semantics.md), [refinement formats](refine_mode.md), [bench spec](../bench/BENCH_SPEC.md), [bench tutorial](../bench/BENCH_TUTORIAL.md).

The current runbook supersedes next-step instructions embedded in older experiment reports. There is no requirement to replay the historical chain before using PolicyProof.

## History and design

- [Experiment history](experiment_history.md), [October 6 checkpoint](policyproof_global_results_roadmap_audit_2026-10-06.md), and [raw evidence](audit_evidence/2026-10-06/README.md).
- [B0+ design](b0plus_design.md), [implementation](b0plus.md), [historical decision drivers](b0plus_sep15_decision_drivers.md), [older local runbook](b0plus_local_run.md).
- [Grounding](scenario_grounding_direction_results_and_next_steps.md), [identity](action_identity_refinement_and_sat_models.md), [materiality](query_local_policy_materiality.md), [proof trust](proof_trust_target_fidelity.md), [Step 23](proof_provenance_target_fidelity_step23.md), [Step 24](step24_consolidation_and_heldout_protocol.md).
- [ARc comparison](policyproof_vs_arc_analysis.md).

These files record designs and results at their dates. They are not all active acceptance rules. Step-22/23 extra reviews and the legacy action-identity runtime are disabled.

## Archived diagnostics

Step 3D–3S runbooks and `bench/b0plus_step3*.py` retain the research trail. Reusable diagnostics can later migrate behind stable APIs. The historical composer and fixed-instance branch experiment live in `research/b0plus/`; backend code must never import that package.

Two supplied evidence bundles are self-contained:

- [Verified six-report replay](step3r_verified_bundle.md): `bash scripts/run_step3r_verified.sh`.
- [Frozen branch challenge](step3s_branch_challenge.md): `bash scripts/run_step3s_branch_challenge.sh`.

Other historical runbooks require their explicitly named external inputs and are separate from the normal rebuild workflow. Review completion, quote integrity and Boolean replay do not certify source completeness or release an ordinary answer.

- [Source-preserving front-end pilot (0.12.5)](FRONTEND_PILOT.md) — citation review, independent tasks and paired measurement.

- [Source-bound policy overlap (0.12.12)](policy_overlap_source_scope.md)

- [Unmatched target repair ownership (0.12.13)](unmatched_target_refinement.md)

- [Fresh first-pass formula generation](FRESH_GENERATION.md): public-only initial translation and separate stage measurement.

- [Semantic reconstruction](SEMANTIC_RECONSTRUCTION.md): source-only proof challenges and connected query repair.
