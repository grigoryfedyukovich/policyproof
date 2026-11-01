"""Translation assessment, semantic reviews, and answer gates."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any

from . import (
    action_identity_review,
    answer_gates,
    bench_errors,
    cli_context,
    console,
    constants,
    core_check,
    fragmentation,
    frontier_bundle,
    outcomes,
    question_match,
    refine_bundle,
    state,
    trust_reviews,
    workfiles,
)


def assess_translation(ctx: cli_context.RunContext) -> None:
    """Collect scoring inputs, robustness results, and translation blockers."""
            # else: inconclusive or contradictory even with the heuristic
            # rules added -- discard silently and keep the primary finding.
            # The heuristic pass must never be able to turn an abstain into
            # a "no", only ever into a clearly-labeled "yes".

    # ── Summary ───────────────────────────────────────────────────────────────
    print()
    print(console._c(constants.SEPARATOR, "90"))

    ctx.ground_truth = ""
    if ctx.answers and not ctx.item.get("not_answerable"):
        ctx.ground_truth = ctx.answers[min(ctx.args.answer_index, len(ctx.answers) - 1)][0].strip().lower()


    # The accepted theory has exactly the paper's four-way logical finding.
    # Robustness checks are normally diagnostic; the explicit fragmentation
    # 'abstain' mode is a strict answer/refinement gate for load-bearing ambiguity.
    ctx.primary_polarity_abstain = False
    ctx.narrow_permission_abstain = False
    ctx.finding_already_conclusive = ctx.result.finding in (ctx.Finding.VALID, ctx.Finding.INVALID)
    ctx.fragmentation_abstain = False
    ctx.fragment_rule_ids: tuple[str, ...] = ()
    ctx.robustness_diagnostics: dict[str, Any] = {}
    if ctx.args.necessity_diagnostic:
        try:
            necessity_ok, reasons = outcomes.discharge_necessary_guards_with_scenario(
                module=ctx.verify_module, premise_expr=ctx.premise_expr,
                conclusion_expr=ctx.conclusion_expr, group_instantiations=ctx.group_instantiations,
                verify_claim_fn=ctx.verify_claim, finding_cls=ctx.Finding, claim_cls=ctx.Claim,
                expr_cls=ctx.Expr, timeout_ms=ctx.args.solver_timeout_ms,
                smt_dump_session=ctx.smt_dump_session)
            ctx.robustness_diagnostics["necessity"] = {"passed": necessity_ok, "reasons": reasons}
        except Exception as error:
            ctx.robustness_diagnostics["necessity"] = {"error": str(error)}
    ctx.fragmentation_reasons: list[str] = []
    if ctx.args.fragmentation_gate != "off" and ctx.result.finding == ctx.Finding.VALID:
        try:
            fragmentation_ok, reasons, ids = fragmentation.check_fragmented_conjunction_sensitivity(
                verify_module=ctx.verify_module, groups=fragmentation.find_fragmented_sufficiency_groups(ctx.module),
                core_rule_ids=ctx.result.evidence.sufficient_rule_ids, expr_cls=ctx.Expr,
                finding_fn=lambda alternative: answer_gates._finding_value(ctx.read_free('verify_claim')(
                    claim=ctx.read_free('claim'), module=alternative, timeout_ms=ctx.read_free('args').solver_timeout_ms).finding))
            ctx.fragment_rule_ids = tuple(ids)
            ctx.fragmentation_reasons = list(reasons)
            ctx.robustness_diagnostics["fragmentation"] = {
                "passed": fragmentation_ok, "reasons": reasons, "rule_ids": list(ids)}
            if not fragmentation_ok and ctx.args.fragmentation_gate == "abstain":
                ctx.fragmentation_abstain = True
        except Exception as error:
            ctx.robustness_diagnostics["fragmentation"] = {"error": str(error)}
            if ctx.args.fragmentation_gate == "abstain":
                ctx.fragmentation_abstain = True
                ctx.fragmentation_reasons = [
                    f"fragmentation sensitivity check failed closed: {type(error).__name__}: {error}"
                ]
    if ctx.robustness_diagnostics:
        console.field("Extraction diagnostics", json.dumps(ctx.robustness_diagnostics))

    relevant_scenario_symbol_ids = outcomes.verification_relevant_symbol_ids(
        ctx.module, ctx.result, ctx.conclusion_expr
    )
    ctx.scenario_unsupported_relevant_matches = question_match._unsupported_fragments_overlapping_symbol_ids(
        getattr(ctx.premise_envelope, "unsupported_fragments", ()) or (),
        relevant_scenario_symbol_ids,
        name_map=ctx.name_map,
    )
    if ctx.scenario_unsupported_relevant_matches:
        console.field(
            "Verifier-relevant scenario leftovers",
            str(len(ctx.scenario_unsupported_relevant_matches)),
        )

    # Phase-2 ambiguity notes are advisory unless the translator explicitly
    # marks one as blocking.  Older fills often carry explanatory ambiguity
    # comments without a blocking flag; those must not veto a valid translation
    # or force an otherwise unnecessary refinement pack.
    ctx.scenario_has_ambiguity = refine_bundle._has_explicit_blocking_ambiguity(ctx.premise_envelope)
    ctx.question_has_ambiguity = refine_bundle._has_explicit_blocking_ambiguity(ctx.question_envelope)
    ctx.has_ambiguity = ctx.scenario_has_ambiguity or ctx.question_has_ambiguity


def collect_reviews(ctx: cli_context.RunContext) -> None:
    """Load current policy-materiality, proof-trust, and target reviews."""
    # Step 21: query-local unsupported-policy materiality. Restrict the first
    # experiment to cases where this gate is actually hiding a definite solver
    # answer; inconclusive SAT cases cannot become committed merely by releasing
    # the coverage gate and therefore are left for later policy repair.
    ctx.policy_materiality_candidates: list[dict[str, Any]] = []
    ctx.policy_materiality_decisions: list[dict[str, Any]] = []
    ctx.policy_materiality_preview: dict[str, Any] | None = None
    ctx.policy_materiality_review_current = False
    if (
        state._REFINE_BUNDLE_MODE
        and ctx.consume_bundle is not None
        and ctx.question_matched
        and ctx.finding_already_conclusive
        and ctx.policy_overlap_unresolved_matches
    ):
        ctx.policy_materiality_candidates = trust_reviews.policy_materiality_review_candidates(
            ctx.policy_unsupported_fragments,
            ctx.policy_overlap_unresolved_matches,
            policy_text=ctx.evidence_text,
            query_proposition=ctx.render_expr(ctx.conclusion_expr, name_map=ctx.name_map),
            conclusion_expr=ctx.conclusion_expr,
        )
        console.field("Policy materiality candidates", str(len(ctx.policy_materiality_candidates)))
        materiality_json = Path(ctx.consume_bundle) / f"{core_check.POLICY_MATERIALITY_PHASE}.json"
        materiality_preview_json = Path(ctx.consume_bundle) / "policy_materiality_preview.json"
        if ctx.policy_materiality_candidates and frontier_bundle._phase_filled(materiality_json):
            raw_materiality = workfiles._read_json_maybe_fenced(materiality_json)
            try:
                ctx.policy_materiality_decisions = trust_reviews._validate_policy_materiality_review(
                    raw_materiality, ctx.policy_materiality_candidates
                )
            except bench_errors.BenchConfigError as materiality_exc:
                # Candidate-set changes are ordinary lifecycle churn after CAR/question
                # updates. A stale historical review must not abort the item; archive
                # the generation and let the pack emitter below create a fresh one.
                msg = str(materiality_exc)
                freshness_error = (
                    "stale/unknown policy-materiality candidate_id" in msg
                    or "policy-materiality review omitted candidate(s)" in msg
                )
                if not freshness_error:
                    raise
                console.warn(
                    "Retiring stale policy-materiality review after candidate-set "
                    f"change ({msg.removeprefix('ERROR: ').strip()})"
                )
                action_identity_review._archive_policy_materiality_generation(
                    Path(ctx.consume_bundle), bucket="stale-policy-materiality"
                )
                ctx.policy_materiality_decisions = []
                ctx.policy_materiality_review_current = False
                if materiality_preview_json.exists():
                    materiality_preview_json.unlink()
            else:
                ctx.policy_materiality_review_current = True
                relation_counts = Counter(d["relation"] for d in ctx.policy_materiality_decisions)
                downgraded = [d for d in ctx.policy_materiality_decisions if d.get("validation_warning")]
                console.field(
                    "Policy materiality review",
                    "; ".join([
                        *(
                            f"{kind}={relation_counts.get(kind, 0)}"
                            for kind in ("affects_query", "unrelated", "representable_missing_rule", "uncertain")
                        ),
                        f"downgraded={len(downgraded)}",
                    ]),
                )
                for decision in downgraded:
                    console.warn(
                        "[POLICY_MATERIALITY_REVIEW_DOWNGRADE] "
                        f"{decision['candidate_id']}: {decision['validation_warning']}; "
                        "treating as uncertain."
                    )
                ctx.policy_materiality_preview = trust_reviews.build_policy_materiality_preview(
                    ctx.policy_overlap_unresolved_matches, ctx.policy_materiality_decisions
                )
        elif materiality_preview_json.exists() and not frontier_bundle._phase_filled(materiality_json):
            materiality_preview_json.unlink()


    # Step 22: proof trust / question-target fidelity.  Materiality answers only
    # whether unsupported source text is relevant; it cannot establish that the
    # definite proof hidden behind that gate is itself faithful.  Audit only the
    # cases where Step 21 would fully release the overlap gate.
    ctx.proof_trust_review_input: dict[str, Any] | None = None
    ctx.proof_trust_review: dict[str, Any] | None = None
    ctx.proof_trust_preview: dict[str, Any] | None = None
    ctx.proof_trust_review_current = False
    if (
        core_check._LEGACY_STEP22_PROOF_TRUST_RUNTIME
        and
        state._REFINE_BUNDLE_MODE
        and ctx.consume_bundle is not None
        and ctx.policy_materiality_preview is not None
        and ctx.policy_materiality_preview.get("gate_released")
    ):
        core_ids = tuple(getattr(getattr(ctx.result, "evidence", None), "sufficient_rule_ids", ()) or ())
        core_entries = trust_reviews._proof_trust_core_entries_from_bundle(
            Path(ctx.consume_bundle), module=ctx.module, core_rule_ids=core_ids, name_map=ctx.name_map,
        )
        ctx.proof_trust_review_input = trust_reviews.build_proof_trust_input(
            module=ctx.module,
            conclusion_expr=ctx.conclusion_expr,
            question_text=ctx.question_text,
            scenario_text=ctx.scenario_text,
            policy_text=ctx.evidence_text,
            question_kind=str(getattr(ctx.question_envelope, "question_kind", "") or ""),
            name_map=ctx.name_map,
            source_candidates=ctx.outcome_candidates,
            core_rule_ids=core_ids,
            lexical_relevance_ok=ctx.relevance_ok,
            lexical_irrelevant_sids=ctx.irrelevant_sids,
        )
        ctx.proof_trust_review_input["core_rules"] = core_entries
        ctx.proof_trust_review_input["deterministic_diagnostics"] = {
            "core_risk_reasons": core_check.core_check_risk_reasons(
                core_rules=core_entries,
                conclusion_expr=ctx.conclusion_expr,
                source_candidates=ctx.outcome_candidates,
            ),
            "lexical_relevance_ok": bool(ctx.relevance_ok),
            "lexically_irrelevant_symbol_ids": [str(x) for x in (ctx.irrelevant_sids or ())],
        }
        console.field(
            "Proof trust candidates",
            f"target=1; core_rules={len(core_entries)}; "
            f"risk_reasons={len(ctx.proof_trust_review_input['deterministic_diagnostics']['core_risk_reasons'])}",
        )
        trust_json = Path(ctx.consume_bundle) / f"{core_check.PROOF_TRUST_PHASE}.json"
        trust_preview_json = Path(ctx.consume_bundle) / "proof_trust_preview.json"
        if core_entries and frontier_bundle._phase_filled(trust_json):
            raw_trust = workfiles._read_json_maybe_fenced(trust_json)
            ctx.proof_trust_review = trust_reviews._validate_proof_trust_review(
                raw_trust, review_input=ctx.proof_trust_review_input,
            )
            ctx.proof_trust_preview = trust_reviews.build_proof_trust_preview(ctx.proof_trust_review)
            ctx.proof_trust_review_current = True
            console.field(
                "Proof trust review",
                f"target={ctx.proof_trust_preview['target_verdict']}; "
                f"core_faithful={ctx.proof_trust_preview['core_faithful']}; "
                f"core_unfaithful={ctx.proof_trust_preview['core_unfaithful']}; "
                f"core_uncertain={ctx.proof_trust_preview['core_uncertain']}; "
                f"downgraded={ctx.proof_trust_preview['downgraded']}; "
                f"trusted={str(ctx.proof_trust_preview['trusted']).lower()}",
            )
        elif trust_preview_json.exists() and not frontier_bundle._phase_filled(trust_json):
            trust_preview_json.unlink()

    # Step 24 consolidation: unsupported-source materiality is independent of
    # whether the hidden proof is trustworthy.  Trust now has three explicit
    # owners: compiler-native source lineage, deterministic target structure,
    # and the existing source-semantic core_check review.  Step-22 proof-trust
    # and Step-23 target-fidelity prompts are historical only and are no longer
    # emitted by current rounds.
    ctx.proof_provenance: dict[str, Any] | None = None
    ctx.target_structure: dict[str, Any] | None = None
    ctx.core_semantic_status: dict[str, Any] | None = None
    step24_core_ids: tuple[str, ...] = ()
    ctx.target_fidelity_review_input = None
    ctx.target_fidelity_review = None
    target_fidelity_preview = None  # noqa: F841 (original binding retained)
    ctx.target_fidelity_review_current = False
    if (
        state._REFINE_BUNDLE_MODE
        and ctx.consume_bundle is not None
        and ctx.policy_materiality_preview is not None
        and ctx.policy_materiality_preview.get("gate_released")
    ):
        step24_core_ids = tuple(
            getattr(getattr(ctx.result, "evidence", None), "sufficient_rule_ids", ()) or ()
        )
        step24_core_entries = trust_reviews._proof_trust_core_entries_from_bundle(
            Path(ctx.consume_bundle), module=ctx.module, core_rule_ids=step24_core_ids, name_map=ctx.name_map,
        )
        step24_rules_by_id = {rule.rule_id: rule for rule in getattr(ctx.module, "rules", ()) or ()}
        ctx.proof_provenance = trust_reviews.build_core_provenance_lineage(
            core_rules=step24_core_entries,
            rules_by_id=step24_rules_by_id,
            name_map=ctx.name_map,
            policy_text=ctx.evidence_text,
        )
        ctx.target_structure = trust_reviews.deterministic_target_structure_audit(
            module=ctx.module, conclusion_expr=ctx.conclusion_expr,
            source_candidates=ctx.outcome_candidates, name_map=ctx.name_map,
        )
        ctx.core_semantic_status = trust_reviews.core_semantic_faithfulness_from_bundle(
            Path(ctx.consume_bundle), required_rule_ids=step24_core_ids, policy_text=ctx.evidence_text,
        )
        console.field(
            "Proof provenance",
            f"core_rules={len(step24_core_entries)}; mapped={ctx.proof_provenance['mapped']}; "
            f"trusted_rules={ctx.proof_provenance['trusted_rules']}; failures={ctx.proof_provenance['failures']}; "
            f"trusted={str(ctx.proof_provenance['trusted']).lower()}",
        )
        console.field(
            "Target structure",
            f"trusted={str(ctx.target_structure['trusted']).lower()}; "
            f"reasons={len(ctx.target_structure['reasons'])}",
        )
        console.field(
            "Core semantic faithfulness",
            f"trusted={str(ctx.core_semantic_status['trusted']).lower()}; "
            f"reviewed={ctx.core_semantic_status['reviewed']}; "
            f"reason={ctx.core_semantic_status['reason'] or 'all current core rules faithful'}",
        )


def compute_gates(ctx: cli_context.RunContext) -> None:
    """Apply the configured answer gates and record their diagnostics."""
    # Effective gate inputs. With every gate flag at its default these equal the
    # raw values, i.e. prior behavior.
    _gate_finding_value = answer_gates._finding_value(ctx.result.finding)
    gate_question_unsupported = answer_gates._question_unsupported_gate(
        ctx.args.question_unsupported_gate,
        question_unsupported=ctx.question_unsupported,
        relevant_matches=ctx.question_unsupported_relevant_matches,
        finding_value=_gate_finding_value,
        conclusion_is_bool_literal=answer_gates._expression_op_value(ctx.conclusion_expr) == "bool",
    )
    gate_has_ambiguity = answer_gates._ambiguity_gate(
        ctx.args.ambiguity_gate,
        has_ambiguity=ctx.has_ambiguity,
        finding_already_conclusive=ctx.finding_already_conclusive,
    )
    if ctx.question_unsupported:
        console.field(
            "Question gate",
            f"mode={ctx.args.question_unsupported_gate}; "
            f"{'vetoes' if gate_question_unsupported else 'released'}",
        )
    # Legacy checks are computed and logged on every run (so one log set can
    # answer "what would they have caught") but only enforced with the flag.
    try:
        _legacy_flags = answer_gates._legacy_answer_gate_flags(
            conclusion=ctx.conclusion_expr,
            finding_value=_gate_finding_value,
            question_text=ctx.question_text,
            outcome_candidates=ctx.outcome_candidates,
            is_bool_true=ctx.is_bool_true,
        )
    except Exception as legacy_exc:
        # Logging-only unless --legacy-answer-gates is set; never let the probe
        # change or break an ordinary run, but never silently skip enforcement.
        if ctx.args.legacy_answer_gates:
            raise
        console.warn(f"legacy answer-gate probe failed ({type(legacy_exc).__name__}: {legacy_exc}); not logged")
        _legacy_flags = {"tautology": False, "polarity": False, "narrow_permission": False}
    ctx.primary_polarity_abstain = _legacy_flags["polarity"]
    ctx.narrow_permission_abstain = _legacy_flags["narrow_permission"]
    _ablated_gates = frozenset(ctx.args.ablate_gate)
    _all_fired: list[str] = []
    ctx.force_abstain, ctx.strict_translation_reasons = answer_gates._compute_force_abstain(
        finding_already_conclusive=ctx.finding_already_conclusive,
        formalization_uncertain=ctx.formalization_uncertain,
        scenario_unsupported=ctx.scenario_unsupported,
        question_unsupported=gate_question_unsupported,
        sink_load_bearing=ctx.sink_load_bearing,
        audit_ok=ctx._audit_ok,
        question_matched=ctx.question_matched,
        is_bool_true=ctx.is_bool_true,
        has_ambiguity=gate_has_ambiguity,
        primary_polarity_abstain=ctx.primary_polarity_abstain,
        narrow_permission_abstain=ctx.narrow_permission_abstain,
        policy_unsupported=bool(ctx.policy_unsupported_fragments),
        policy_unsupported_query_overlap=bool(ctx.policy_gate_matches),
        scenario_structural_issue=bool(ctx.scenario_structural_reasons),
        question_structural_issue=bool(ctx.question_structural_reasons),
        fragmentation_abstain=ctx.fragmentation_abstain,
        ablate=_ablated_gates,
        legacy_answer_gates=ctx.args.legacy_answer_gates,
        fired_out=_all_fired,
    )
    _hard_fired = [
        name for name, on in (
            ("sink_load_bearing", ctx.sink_load_bearing),
            ("audit", not ctx._audit_ok),
            ("question_matched", not ctx.question_matched),
        ) if on
    ]
    for _label, _value in answer_gates._gate_log_lines(
        fired=_all_fired,
        hard=_hard_fired,
        finding_value=_gate_finding_value,
        question_matched=ctx.question_matched,
        conclusion_kind=answer_gates._expression_op_value(ctx.conclusion_expr),
        legacy=_legacy_flags,
    ):
        console.field(_label, _value)
    ctx._gate_config_meta = answer_gates._gate_config_manifest(ctx.args)
    if ctx._gate_config_meta:
        console.warn(
            "DIAGNOSTIC gate configuration in effect ("
            + json.dumps(ctx._gate_config_meta, sort_keys=True)
            + "): this output is NOT an ordinary benchmark result."
        )
