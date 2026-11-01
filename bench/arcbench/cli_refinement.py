"""Refinement planning, isolated pack emission, and controller completion."""

from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Any

from . import (
    action_identity_review,
    answer_gates,
    bootstrap,
    cli_context,
    console,
    core_check,
    frontier_bundle,
    frontier_diagnostics,
    refine_bundle,
    state,
    trust_reviews,
    unmatched_question,
    workfiles,
)


def emit_refinement(ctx: cli_context.RunContext) -> None:
    """Route refinement emissions and record a terminal controller outcome."""
    phase2_refine_diagnostics = refine_bundle.collect_phase2_refinement_diagnostics(
        scenario_unsupported=ctx.scenario_unsupported,
        scenario_unsupported_relevant=bool(ctx.scenario_unsupported_relevant_matches),
        scenario_has_ambiguity=ctx.scenario_has_ambiguity,
        scenario_structural_reasons=ctx.scenario_structural_reasons,
        question_unsupported=ctx.question_unsupported,
        question_unsupported_relevant=bool(ctx.question_unsupported_relevant_matches),
        question_has_ambiguity=ctx.question_has_ambiguity,
        question_structural_reasons=ctx.question_structural_reasons,
        audit_ok=ctx._audit_ok,
        audit_reason=ctx._audit_reason,
        question_matched=ctx.question_matched,
        unmatched_question_actionable=bool(ctx.unmatched_question_candidate_ids),
        conclusion_is_false_placeholder=ctx.conclusion_is_false_placeholder,
    )
    # SAT-frontier scenario near-misses now have their own blocker-local review.
    # Keep the legacy generic refine_scenario fallback only if the richer review
    # could not construct a current candidate set.
    if ctx.sat_scenario_near_miss_diagnostics and not ctx.scenario_grounding_candidates:
        phase2_refine_diagnostics.setdefault("scenario", []).extend(
            ctx.sat_scenario_near_miss_diagnostics
        )
    with bootstrap.RefinementRuntime.emission_guard():
        if state._REFINE_BUNDLE_MODE and ctx.consume_bundle is not None:
            refine_bundle._store_pending_phase2_refinement(Path(ctx.consume_bundle), phase2_refine_diagnostics)
            scenario_grounding_pack: dict[str, Any] | None = None
            if ctx.scenario_grounding_candidates:
                try:
                    grounding_path = Path(ctx.consume_bundle) / f"{core_check.SCENARIO_GROUNDING_PHASE}.json"
                    if frontier_bundle._phase_filled(grounding_path):
                        console.field(
                            "Scenario grounding refine pack",
                            f"filled review retained; {len(ctx.scenario_grounding_candidates)} current candidate(s)",
                        )
                        print("  Filled refine_scenario_grounding.json was retained after dry-run.")
                    else:
                        scenario_grounding_pack = frontier_diagnostics.write_refine_scenario_grounding_bundle(
                            Path(ctx.consume_bundle),
                            scenario_text=ctx.scenario_text,
                            candidates=ctx.scenario_grounding_candidates,
                            proposal_id=ctx.proposal_id,
                        )
                        console.field(
                            "Scenario grounding refine pack",
                            f"{len(ctx.scenario_grounding_candidates)} candidate(s)",
                        )
                        print(f"  Refine-scenario-grounding zip: {scenario_grounding_pack['zip']}")
                        print(
                            "  Fill this explicit-fact review, then rerun --refine-bundle for "
                            "an in-memory premise dry-run. Do not apply it yet."
                        )
                except bootstrap.RefinementStopped:
                    raise
                except Exception as grounding_exc:  # noqa: BLE001
                    console.warn(
                        "Scenario-grounding refinement pack skipped "
                        f"({type(grounding_exc).__name__}: {grounding_exc})"
                    )
                    scenario_grounding_pack = None

            policy_materiality_pack: dict[str, Any] | None = None
            if ctx.policy_materiality_candidates:
                try:
                    materiality_path = Path(ctx.consume_bundle) / f"{core_check.POLICY_MATERIALITY_PHASE}.json"
                    if frontier_bundle._phase_filled(materiality_path):
                        console.field(
                            "Policy materiality refine pack",
                            f"filled review retained; {len(ctx.policy_materiality_candidates)} current candidate(s)",
                        )
                        print("  Filled refine_policy_materiality.json was retained after dry-run.")
                    else:
                        policy_materiality_pack = trust_reviews.write_refine_policy_materiality_bundle(
                            Path(ctx.consume_bundle),
                            candidates=ctx.policy_materiality_candidates,
                            proposal_id=ctx.proposal_id,
                        )
                        console.field(
                            "Policy materiality refine pack",
                            f"{len(ctx.policy_materiality_candidates)} candidate(s)",
                        )
                        print(f"  Refine-policy-materiality zip: {policy_materiality_pack['zip']}")
                        print(
                            "  Fill this query-local source materiality review, then rerun "
                            "--refine-bundle for a gate-only dry-run. Do not apply it yet."
                        )
                except bootstrap.RefinementStopped:
                    raise
                except Exception as materiality_exc:  # noqa: BLE001
                    console.warn(
                        "Policy-materiality refinement pack skipped "
                        f"({type(materiality_exc).__name__}: {materiality_exc})"
                    )
                    policy_materiality_pack = None


            proof_trust_pack: dict[str, Any] | None = None
            if (
                ctx.target_fidelity_review_input is None
                and
                ctx.proof_trust_review_input is not None
                and ctx.policy_materiality_preview is not None
                and ctx.policy_materiality_preview.get("gate_released")
                and ctx.proof_trust_review_input.get("core_rules")
            ):
                try:
                    trust_path = Path(ctx.consume_bundle) / f"{core_check.PROOF_TRUST_PHASE}.json"
                    if frontier_bundle._phase_filled(trust_path):
                        console.field(
                            "Proof trust refine pack",
                            f"filled review retained; {len(ctx.proof_trust_review_input.get('core_rules') or [])} core rule(s)",
                        )
                        print("  Filled refine_proof_trust.json was retained after dry-run.")
                    else:
                        proof_trust_pack = trust_reviews.write_refine_proof_trust_bundle(
                            Path(ctx.consume_bundle),
                            review_input=ctx.proof_trust_review_input,
                            proposal_id=ctx.proposal_id,
                        )
                        console.field(
                            "Proof trust refine pack",
                            f"1 target + {len(ctx.proof_trust_review_input.get('core_rules') or [])} core rule(s)",
                        )
                        print(f"  Refine-proof-trust zip: {proof_trust_pack['zip']}")
                        print(
                            "  Fill this target/core source-faithfulness review, then rerun "
                            "--refine-bundle for the combined materiality + trust dry-run. Do not apply it yet."
                        )
                except bootstrap.RefinementStopped:
                    raise
                except Exception as trust_exc:  # noqa: BLE001
                    console.warn(
                        "Proof-trust refinement pack skipped "
                        f"({type(trust_exc).__name__}: {trust_exc})"
                    )
                    proof_trust_pack = None

            target_fidelity_pack: dict[str, Any] | None = None
            # Step 24 retires the separate target-fidelity prompt. Target structural
            # cleanliness is checked deterministically upstream; stale Step-23 fills
            # are retired by the normal lifecycle below.
            if (
                core_check._LEGACY_STEP23_TARGET_FIDELITY_RUNTIME
                and ctx.target_fidelity_review_input is not None
                and ctx.policy_materiality_preview is not None
                and ctx.policy_materiality_preview.get("gate_released")
            ):
                try:
                    target_path = Path(ctx.consume_bundle) / f"{core_check.TARGET_FIDELITY_PHASE}.json"
                    if frontier_bundle._phase_filled(target_path):
                        console.field(
                            "Target fidelity refine pack",
                            "filled review retained; Step-23 target-only review is current",
                        )
                        print("  Filled refine_target_fidelity.json was retained after dry-run.")
                    else:
                        target_fidelity_pack = trust_reviews.write_refine_target_fidelity_bundle(
                            Path(ctx.consume_bundle),
                            review_input=ctx.target_fidelity_review_input,
                            proposal_id=ctx.proposal_id,
                        )
                        console.field("Target fidelity refine pack", "1 target")
                        print(f"  Refine-target-fidelity zip: {target_fidelity_pack['zip']}")
                        print(
                            "  Fill this question-to-target source-fidelity review, then rerun "
                            "--refine-bundle for the Step-23 materiality + provenance + target dry-run. "
                            "Do not apply it yet."
                        )
                except bootstrap.RefinementStopped:
                    raise
                except Exception as target_exc:  # noqa: BLE001
                    console.warn(
                        "Target-fidelity refinement pack skipped "
                        f"({type(target_exc).__name__}: {target_exc})"
                    )
                    target_fidelity_pack = None

            action_identity_pack: dict[str, Any] | None = None
            if core_check._LEGACY_ACTION_IDENTITY_RUNTIME and ctx.identity_review_candidates:
                try:
                    identity_path = Path(ctx.consume_bundle) / f"{core_check.ACTION_IDENTITY_PHASE}.json"
                    trigger_counts = Counter(row["trigger"] for row in ctx.identity_review_candidates)
                    if frontier_bundle._phase_filled(identity_path):
                        console.field(
                            "Action identity refine pack",
                            f"filled review retained; {len(ctx.identity_review_candidates)} current candidate(s); "
                            + ", ".join(f"{k}={v}" for k, v in sorted(trigger_counts.items())),
                        )
                        print("  Filled refine_action_identity.json was retained after dry-run.")
                    else:
                        action_identity_pack = action_identity_review.write_refine_action_identity_bundle(
                            Path(ctx.consume_bundle),
                            candidates=ctx.identity_review_candidates,
                            proposal_id=ctx.proposal_id,
                        )
                        console.field(
                            "Action identity refine pack",
                            f"{len(ctx.identity_review_candidates)} candidate(s); "
                            + ", ".join(f"{k}={v}" for k, v in sorted(trigger_counts.items())),
                        )
                        print(f"  Refine-action-identity zip: {action_identity_pack['zip']}")
                        print(
                            "  Fill this semantic review, then rerun --refine-bundle for an "
                            "in-memory dry-run. Do not apply it yet."
                        )
                except bootstrap.RefinementStopped:
                    raise
                except Exception as identity_exc:  # noqa: BLE001
                    console.warn(
                        "Action-identity refinement pack skipped "
                        f"({type(identity_exc).__name__}: {identity_exc})"
                    )
                    action_identity_pack = None
            # Compute the policy-only fallback up front. It is lower priority than
            # solver-localized supported rules, but if a higher-priority stage keeps
            # the atoms unchanged we persist these source units as the next stage.
            unsupported_policy_refine_matches: list[str] = []
            if ctx.policy_materiality_candidates:
                # Step 21 owns conclusive query-overlap cases first. Do not also send
                # the same source fragment through generic CAR repair before the
                # materiality review distinguishes unrelated text from a real missing rule.
                unsupported_policy_refine_matches = []
            elif ctx.policy_overlap_unresolved_matches:
                unsupported_policy_refine_matches = list(ctx.policy_overlap_unresolved_matches)
            elif not ctx.question_matched:
                unsupported_policy_refine_matches = unmatched_question.unsupported_fragments_relevant_to_unmatched_question(
                    ctx.policy_unsupported_fragments, ctx.question_text
                )

            # A constrained same-action classification is not safe to canonicalize
            # mechanically: one proposition carries a qualifier/subtype/temporal or
            # other scope restriction. Route it to a policy-local CAR repair before
            # generic SAT/unsupported-policy refinement so the qualifier can be made
            # explicit without broadening the action.
            identity_constraint_targets = refine_bundle.identify_action_identity_constraint_refine_targets(
                ctx.identity_review_decisions, ctx.identity_review_candidates
            )

            # A malformed multi-sink question is a question-local problem.  Do not
            # let the solver result from that weaker/stronger formula spuriously
            # blame CAR; preserve the existing initial JSONs and refine question only.
            from app.refinement.planner import (
                EmissionState, Fallback, Owner, PolicyRoute, RoutingEvidence,
                StopReason, plan_refinement,
            )
            skip_policy_refinement_for_question_shape = ctx.multi_sink_question_issue is not None
            terminal = StopReason.UNKNOWN_INFORMATION
            if not ctx.question_matched:
                terminal = StopReason.NO_TARGET
            elif answer_gates._finding_value(ctx.result.finding) == "IMPOSSIBLE_PREMISES":
                terminal = StopReason.INCONSISTENT
            elif answer_gates._finding_value(ctx.result.finding) in {"VALID", "INVALID"}:
                primary_verdict, _, _ = answer_gates._verdict_from_primary_finding(
                    finding_value=answer_gates._finding_value(ctx.result.finding), force_abstain=ctx.force_abstain,
                    sink_load_bearing=ctx.sink_load_bearing)
                terminal = StopReason.VERIFIED if primary_verdict in {"PASS", "FAIL"} else StopReason.SOURCE_REVIEW
            routing_evidence = RoutingEvidence(
                question_shape_invalid=skip_policy_refinement_for_question_shape,
                identity_targets=bool(identity_constraint_targets),
                fragmentation_targets=bool(ctx.fragmentation_abstain and ctx.fragment_rule_ids),
                sat_policy_targets=bool(ctx.actionable_sat_suspect_ids),
                core_check_enabled=not getattr(ctx.args, "no_core_check", False),
                unsupported_policy_targets=bool(unsupported_policy_refine_matches),
                phase2_owners=tuple(Owner(p) for p, ds in phase2_refine_diagnostics.items() if ds),
                terminal_reason=terminal,
            )
            routing_plan = plan_refinement(routing_evidence)
            if routing_plan.primary_policy == PolicyRoute.NONE:
                refine_car_pack = None
            elif routing_plan.primary_policy == PolicyRoute.IDENTITY:
                fc_payload = workfiles._read_json_maybe_fenced(Path(ctx.consume_bundle) / "formalize_car.json")
                refine_car_pack = refine_bundle.write_refine_bundle(
                    Path(ctx.consume_bundle),
                    existing_atoms_payload=fc_payload,
                    targets=identity_constraint_targets,
                    proposal_id=ctx.proposal_id,
                    policy_text=ctx.evidence_text,
                )
                print(
                    f"  Refine bundle: {len(identity_constraint_targets)} constrained "
                    "same-action target(s) require qualifier-preserving CAR repair"
                )
                for target in identity_constraint_targets:
                    print(f"    - {target.get('rule_id')}: {target.get('reason')}")
                print(f"  Refine zip:      {refine_car_pack['zip']}")
                print("  Fill:            refine_car.json (then --apply-refine-car)")
            elif routing_plan.primary_policy == PolicyRoute.FRAGMENTATION:
                frag_targets = refine_bundle.identify_fragmentation_refine_targets(
                    ctx.fragment_rule_ids, ctx.fragmentation_reasons
                )
                fc_payload = workfiles._read_json_maybe_fenced(Path(ctx.consume_bundle) / "formalize_car.json")
                refine_car_pack = refine_bundle.write_refine_bundle(
                    Path(ctx.consume_bundle),
                    existing_atoms_payload=fc_payload,
                    targets=frag_targets,
                    proposal_id=ctx.proposal_id,
                    policy_text=ctx.evidence_text,
                )
                print(
                    f"  Refine bundle: {len(frag_targets)} load-bearing fragmentation "
                    "target(s) flagged"
                )
                for target in frag_targets:
                    print(f"    - {target.get('rule_id')}: {target.get('reason')}")
                print(f"  Refine zip:      {refine_car_pack['zip']}")
                print("  Fill:            refine_car.json (then --apply-refine-car)")
            else:
                refine_car_pack = refine_bundle.maybe_write_refine_bundle(
                    ctx.consume_bundle,
                    proposal_id=ctx.proposal_id,
                    suspect_rule_ids=ctx.actionable_sat_suspect_ids,
                    suspect_rule_reasons=ctx.actionable_sat_suspect_reasons,
                    policy_text=ctx.evidence_text,
                )
            solver_refine_car_pack = refine_car_pack
            core_check_pack: dict[str, Any] | None = None
            if routing_plan.allow_core_check:
                # Never let the audit take the verdict down with it (e.g. a leak
                # check or IO failure): warn and carry on.
                try:
                    core_check_pack = core_check.maybe_write_core_check_bundle(
                        ctx.consume_bundle,
                        module=ctx.module,
                        verify_module=ctx.verify_module,
                        conclusion_expr=ctx.conclusion_expr,
                        name_map=ctx.name_map,
                        evidence_text=ctx.evidence_text,
                        proposal_id=ctx.proposal_id,
                        finding_value=answer_gates._finding_value(ctx.result.finding),
                        core_rule_ids=tuple(ctx.result.evidence.sufficient_rule_ids),
                        refine_car_written=refine_car_pack is not None,
                        source_candidates=ctx.outcome_candidates,
                        audit_all=bool(
                            getattr(ctx.args, "core_check_all", False)
                            or (ctx.policy_materiality_preview is not None
                                and ctx.policy_materiality_preview.get("gate_released"))
                        ),
                    )
                except bootstrap.RefinementStopped:
                    raise
                except Exception as core_exc:  # noqa: BLE001
                    console.warn(f"Core check skipped ({type(core_exc).__name__}: {core_exc})")

            # Third policy-local stage: retained unsupported source that is strongly
            # relevant to the unresolved query. A SAT-suspect refine_car or UNSAT
            # core audit gets first look; when one exists, preserve this target in
            # the manifest so a later refinement round can advance here if that higher-priority
            # review keeps the atoms unchanged. Otherwise emit it immediately.
            routing_plan = plan_refinement(routing_evidence, EmissionState(
                car_written=solver_refine_car_pack is not None, core_written=core_check_pack is not None,
            ))
            if routing_plan.policy_fallback != Fallback.NONE:
                if routing_plan.policy_fallback == Fallback.DEFER:
                    refine_bundle._store_pending_policy_refinement(
                        Path(ctx.consume_bundle), unsupported_policy_refine_matches
                    )
                    print(
                        "  Pending policy fallback: query-relevant unsupported source "
                        "is queued behind the solver-localized policy stage."
                    )
                else:
                    refine_car_pack = refine_bundle.maybe_write_refine_bundle(
                        ctx.consume_bundle,
                        proposal_id=ctx.proposal_id,
                        unsupported_fragment_texts=unsupported_policy_refine_matches,
                        policy_text=ctx.evidence_text,
                    )
                    refine_bundle._clear_pending_policy_refinement(Path(ctx.consume_bundle))
                    if refine_car_pack is not None:
                        print(
                            "  Refine policy fallback: retained unsupported policy text "
                            "was selected before any phase-local translator refinement."
                        )
            else:
                refine_bundle._clear_pending_policy_refinement(Path(ctx.consume_bundle))

            phase2_packs: dict[str, dict[str, Any]] = {}
            # Policy evidence has priority. Only when the verifier cannot localize
            # any policy rule do we directly revisit the translation phase(s) that
            # already reported a concrete problem. A known multi-sink question-shape
            # error is different: its solver formula is itself untrustworthy, so only
            # refine_question is actionable even if the scenario has other diagnostics.
            routing_plan = plan_refinement(routing_evidence, EmissionState(
                car_written=refine_car_pack is not None, core_written=core_check_pack is not None,
            ))
            phase2_diagnostics_to_emit = {
                owner.value: phase2_refine_diagnostics[owner.value]
                for owner in routing_plan.phase2_owners
            }
            if phase2_diagnostics_to_emit:
                for phase, ctx.diagnostics in phase2_diagnostics_to_emit.items():
                    try:
                        pack = refine_bundle.write_direct_phase2_refine_bundle(
                            Path(ctx.consume_bundle), phase=phase, diagnostics=ctx.diagnostics,
                            proposal_id=ctx.proposal_id,
                        )
                    except bootstrap.RefinementStopped:
                        raise
                    except Exception as phase_exc:  # noqa: BLE001
                        console.warn(
                            f"Direct refine_{phase} pack skipped "
                            f"({type(phase_exc).__name__}: {phase_exc})"
                        )
                        continue
                    phase2_packs[phase] = pack
                    print(
                        f"  Refine-{phase}: no policy rule target from Phase 3; "
                        f"writing a phase-local refinement pack ({len(ctx.diagnostics)} diagnostic(s))"
                    )
                    print(f"  Refine-{phase} zip:  {pack['zip']}")
                    print(f"  Fill:               refine_{phase}.json (then --apply-refine-all)")
                if phase2_packs:
                    refine_bundle._clear_pending_phase2_refinement(Path(ctx.consume_bundle))

            written = {
                phase
                for phase, pack in (
                    ("refine_car", refine_car_pack),
                    (core_check.CORE_CHECK_PHASE, core_check_pack),
                    (core_check.ACTION_IDENTITY_PHASE, action_identity_pack),
                    (core_check.SCENARIO_GROUNDING_PHASE, scenario_grounding_pack),
                    (core_check.POLICY_MATERIALITY_PHASE, policy_materiality_pack),
                    (core_check.PROOF_TRUST_PHASE, proof_trust_pack),
                    (core_check.TARGET_FIDELITY_PHASE, target_fidelity_pack),
                    ("refine_scenario", phase2_packs.get("scenario")),
                    ("refine_question", phase2_packs.get("question")),
                )
                if pack is not None
            }
            if ctx.identity_review_current:
                # A successfully validated dry-run review is still the current
                # generation. Keep it available for repeat diagnostics / later
                # application instead of retiring it as an unwritten stale fill.
                written.add(core_check.ACTION_IDENTITY_PHASE)
            if ctx.scenario_grounding_review_current:
                written.add(core_check.SCENARIO_GROUNDING_PHASE)
            if ctx.policy_materiality_review_current:
                written.add(core_check.POLICY_MATERIALITY_PHASE)
            if ctx.proof_trust_review_current:
                written.add(core_check.PROOF_TRUST_PHASE)
            if ctx.target_fidelity_review_current:
                written.add(core_check.TARGET_FIDELITY_PHASE)
            if not written:
                print(
                    "  Refinement routing: no actionable policy/materiality/proof-trust/action-identity/scenario-grounding/scenario/question evidence; "
                    "emitting no refinement pack."
                )
            core_check._retire_unwritten_refine_fills(Path(ctx.consume_bundle), written)
    if state._ACTIVE_REFINEMENT_RUNTIME is not None and state._REFINE_BUNDLE_MODE:
        if "routing_plan" in locals() and routing_plan.terminal_reason is not None:
            state._ACTIVE_REFINEMENT_RUNTIME.terminal(routing_plan.terminal_reason.value)
