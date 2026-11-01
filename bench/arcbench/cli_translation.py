"""Scenario and question translation with their original acceptance gates."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from . import (
    answer_gates,
    bench_errors,
    cli_context,
    console,
    core_check,
    deferred,
    deontic_axioms,
    frontier_bundle,
    question_match,
    refine_bundle,
    scoring,
    state,
    strict,
    translate,
    unmatched_question,
)


def encode_scenario(ctx: cli_context.RunContext) -> None:
    """Translate scenario facts and preserve structural diagnostics."""
    # Target entailment:
    #   Rules  ∧  Scenario  ⊨  Answer(Question)
    # Gold answer is never shown to any LLM stage.

    # ── PHASE 2a — Encode scenario → Premise ─────────────────────────────────
    console.header("PHASE 2a — Encode scenario → Premise")

    ctx.scenario_text = ctx.item["scenario"]
    ctx.question_text = ctx.item["question"]

    print()
    print("  Target check:  Rules ∧ Scenario ⊨ Answer(Question)")
    print()
    print("  Scenario:")
    console.wrap_print(ctx.scenario_text)
    print()
    print("  Encoding scenario …")

    ctx.translator_id = "arc_bench_t0"
    try:
        ctx.premise_envelope = translate._raw_translate_scenario(
            raw_client=ctx.raw_client,
            model=ctx.model_label,
            timeout=ctx.timeout_value,
            scenario_text=ctx.scenario_text,
            module=ctx.module,
            translator_id=ctx.translator_id,
            run_dir=ctx.run_dir,
            call_counter=ctx.call_counter,
            replay_dir=ctx.replay_dir,
        )
    except (ctx.ValidationError, TimeoutError, OSError, ConnectionError, ValueError, json.JSONDecodeError, bench_errors.OfflineSecondarySkip) as exc:
        gt = ""
        if ctx.answers and not ctx.item.get("not_answerable"):
            gt = ctx.answers[min(ctx.args.answer_index, len(ctx.answers) - 1)][0].strip().lower()
        deferred._emit_deferred_and_exit(
            ctx.args.item,
            f"Scenario encoding failed: {exc}",
            gt,
            formalize_mode=ctx.args.formalize_mode, model_label=ctx.model_label,
        )

    ctx.scenario_unsupported = bool(ctx.premise_envelope.unsupported_fragments)
    for uf in ctx.premise_envelope.unsupported_fragments:
        console.warn(f"Unsupported: {uf.get('text', '')} — {uf.get('reason', '')}")

    # soundness-fix-plan.md Issue 1b: symbol_ids _finalize_premise_envelope
    # flagged as asserted-but-ungrounded even after a targeted repair pass.
    # Checked again once we know whether the final verdict would be a PASS
    # (below) -- only downgrades if the fact turns out to actually be
    # load-bearing for the entailment, not just present.
    ctx.unwarranted_sink_symbols = list(getattr(ctx.premise_envelope, "unwarranted_sink_symbols", []))

    ctx.premise_expr = ctx.premise_envelope.premise

    if ctx.witness_premise_facts:
        from app.dsl.ast import Expr, ExprOp  # noqa: PLC0415
        ctx.Expr = Expr

        witness_exprs = [ctx.Expr.model_validate(f) for f in ctx.witness_premise_facts]
        # Flatten into the existing top-level AND rather than nesting one
        # more level -- purely cosmetic (render_expr/Z3 don't care either
        # way), keeps the printed Premise field from growing a redundant
        # AND(AND(...), ...) wrapper every time this runs.
        if ctx.premise_expr.op == ExprOp.AND:
            ctx.premise_expr = ctx.Expr(op=ExprOp.AND, args=(*ctx.premise_expr.args, *witness_exprs))
        else:
            ctx.premise_expr = ctx.Expr(op=ExprOp.AND, args=(ctx.premise_expr, *witness_exprs))
        console.ok(f"premise encoded ({len(ctx.witness_premise_facts)} Skolem witness fact(s) folded in "
           "from \"some\" premises in the evidence -- see PHASE 1)")
    else:
        console.ok("premise encoded")
    console.field("Premise", ctx.render_expr(ctx.premise_expr, name_map=ctx.name_map))

    ctx.group_instantiations: tuple[Any, ...] = ()
    ctx.scenario_structural_reasons: list[str] = []
    if ctx.premise_envelope.group_instantiations:
        from pydantic import ValidationError  # noqa: PLC0415
        ctx.ValidationError = ValidationError
        valid_group_instantiations: list[Any] = []
        for index, raw_group in enumerate(ctx.premise_envelope.group_instantiations):
            try:
                valid_group_instantiations.append(ctx.GroupInstantiation.model_validate(raw_group))
            except ctx.ValidationError as exc:
                reason = (
                    f"group_instantiations[{index}] failed schema validation; omitted from the "
                    "provisional verifier claim: " + "; ".join(
                        f"{' → '.join(str(x) for x in e['loc'])}: {e['msg']}"
                        for e in exc.errors()
                    )
                )
                ctx.scenario_structural_reasons.append(reason)
                console.warn(reason)
        ctx.group_instantiations = tuple(valid_group_instantiations)
        for gi in ctx.group_instantiations:
            if gi.members:
                detail = f"{len(gi.members)} member(s): " + ", ".join(
                    m.member_id for m in gi.members
                )
            else:
                detail = "0 members (explicit empty group)"
            console.field(f"Group '{gi.group_id}'", detail)
        if ctx.scenario_structural_reasons:
            console.warn(
                "Verifier-first mode: continuing to Phase 3 with the valid subset of "
                "scenario group instantiations. The final answer will remain DEFERRED; "
                "the solver result is diagnostic for refinement."
            )


def encode_question(ctx: cli_context.RunContext) -> None:
    """Translate and audit the question, then build the verifier claim."""
    # ── PHASE 2b — Encode question → Conclusion ──────────────────────────────
    console.header("PHASE 2b — Encode question → Conclusion")

    print()
    print("  Question:")
    console.wrap_print(ctx.question_text)
    print()
    print("  Encoding question …")

    try:
        ctx.question_envelope = translate._raw_encode_question(
            raw_client=ctx.raw_client,
            model=ctx.model_label,
            timeout=ctx.timeout_value,
            question_text=ctx.question_text,
            module=ctx.module,
            outcome_candidates=ctx.outcome_candidates,
            translator_id=ctx.translator_id,
            run_dir=ctx.run_dir,
            call_counter=ctx.call_counter,
            replay_dir=ctx.replay_dir,
            unsupported_fragments=ctx.policy_unsupported_fragments,
        )
    except (ctx.ValidationError, TimeoutError, OSError, ConnectionError, ValueError, json.JSONDecodeError, bench_errors.OfflineSecondarySkip) as exc:
        gt = ""
        if ctx.answers and not ctx.item.get("not_answerable"):
            gt = ctx.answers[min(ctx.args.answer_index, len(ctx.answers) - 1)][0].strip().lower()
        deferred._emit_deferred_and_exit(
            ctx.args.item,
            f"Question encoding failed: {exc}",
            gt,
            formalize_mode=ctx.args.formalize_mode, model_label=ctx.model_label,
        )

    ctx.question_unsupported = bool(ctx.question_envelope.unsupported_fragments)
    for uf in ctx.question_envelope.unsupported_fragments:
        console.warn(f"Unsupported: {uf.get('text', '')} — {uf.get('reason', '')}")

    ctx.conclusion_expr = ctx.question_envelope.conclusion
    ctx.question_unsupported_relevant_matches = question_match._unsupported_fragments_overlapping_symbol_ids(
        getattr(ctx.question_envelope, "unsupported_fragments", ()) or (),
        answer_gates._conclusion_symbol_ids(ctx.conclusion_expr),
        name_map=ctx.name_map,
    )
    if ctx.question_unsupported and not ctx.question_unsupported_relevant_matches:
        console.field(
            "Question leftovers",
            "unsupported text is not query-target relevant (refinement-routing signal; whether it "
            f"vetoes the answer is decided by --question-unsupported-gate={ctx.args.question_unsupported_gate})",
        )
    console.ok("conclusion encoded")
    # Independent of the LLM ``question_semantic_audit`` that already ran
    # inside ``_raw_encode_question``. This is the missing deterministic
    # half of the semantic gate: no LLM, fail-closed, must pass before Z3.
    ctx._audit_ok, ctx._audit_reason = strict._deterministic_semantic_audit(
        ctx.question_text, ctx.conclusion_expr, ctx.outcome_candidates, ctx.module,
        unsupported_fragments=ctx.policy_unsupported_fragments,
    )
    console.field("Deterministic semantic audit", ctx._audit_reason)
    if not ctx._audit_ok:
        console.warn(
            "Question→conclusion mapping is not provably supported by the deterministic "
            f"audit ({ctx._audit_reason}). Verifier-first mode still runs Phase 3 on the "
            "typed candidate; the final answer remains DEFERRED and the solver evidence "
            "is used only to localize refinement."
        )
    console.field("Question kind", getattr(ctx.question_envelope, "question_kind", "?"))
    console.field("Matched", str(getattr(ctx.question_envelope, "matched", True)))
    console.field("Conclusion", ctx.render_expr(ctx.conclusion_expr, name_map=ctx.name_map))

    ctx.policy_unsupported_query_matches = question_match.unsupported_fragments_overlapping_query(
        ctx.policy_unsupported_fragments, ctx.question_text, ctx.conclusion_expr, name_map=ctx.name_map
    )
    from app.translation.policy_overlap import classify_policy_overlap

    policy_overlap_audit = classify_policy_overlap(
        ctx.policy_unsupported_query_matches, policy_text=ctx.evidence_text,
        target_actions={
            str(sid): question_match._expand_overlap_aliases({anchor}) if anchor else set()
            for sid in answer_gates._conclusion_symbol_ids(ctx.conclusion_expr)
            for anchor in [question_match._deontic_action_anchor(str(sid), ctx.name_map.get(str(sid)))]
        },
    )
    ctx.policy_overlap_unresolved_matches = policy_overlap_audit["blocking_fragments"]
    if ctx.args.policy_overlap_gate == "lexical":
        ctx.policy_gate_matches = list(ctx.policy_overlap_unresolved_matches)
    else:
        # Explicit experimental ablation; the default always keeps unresolved
        # classifications blocking, irrespective of the CAR explanation.
        ctx.policy_gate_matches = answer_gates._policy_overlap_defeater_filter(
            ctx.policy_overlap_unresolved_matches, ctx.evidence_text,
        )
    console.field(
        "Policy overlap source audit",
        f"algorithm={policy_overlap_audit['algorithm']}; "
        f"lexical={len(ctx.policy_unsupported_query_matches)}; "
        f"nonblocking={len(policy_overlap_audit['nonblocking_fragments'])}; "
        f"unresolved={len(ctx.policy_overlap_unresolved_matches)}",
    )
    if ctx.consume_bundle is not None:
        (Path(ctx.consume_bundle) / "policy_overlap_audit.json").write_text(
            json.dumps(policy_overlap_audit, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
    if ctx.policy_unsupported_query_matches:
        rule_local = answer_gates._rule_local_overlap_audit(
            ctx.policy_unsupported_query_matches, ctx.module, ctx.conclusion_expr, ctx.evidence_text,
        )
        console.field(
            "Rule-local overlap audit",
            "candidates=" + str(len(rule_local["candidate_rules"]))
            + " verified_quotes=" + str(sum(1 for r in rule_local["candidate_rules"] if r["quote_verified"]))
            + " unresolved=" + str(len(rule_local["unresolved_fragments"]))
            + " release_certified=false",
        )
        if ctx.policy_gate_matches:
            console.warn(
                "Unresolved unsupported policy text overlaps the queried action; "
                "otherwise conclusive findings remain blocked. Fragment(s): "
                + " | ".join(ctx.policy_gate_matches[:3])
            )
    if ctx.consume_bundle is not None and ctx.consume_manifest:
        ctx.consume_manifest["car_extraction"] = {
            **state._CAR_EXTRACTION_STATS,
            "policy_unsupported_fragment_count": len(ctx.policy_unsupported_fragments),
            "policy_unsupported_query_overlap_count": len(ctx.policy_unsupported_query_matches),
            "policy_overlap_blocking_count": len(ctx.policy_overlap_unresolved_matches),
            "policy_overlap_audit_algorithm": policy_overlap_audit["algorithm"],
        }
        frontier_bundle._save_manifest(Path(ctx.consume_bundle), ctx.consume_manifest)

    # Guard: a forall/exists conclusion referencing a group_id that was never
    # declared in this module (see _undeclared_group_reference).
    ctx.question_structural_reasons: list[str] = []
    ctx.multi_sink_question_issue = answer_gates._multi_sink_question_conclusion_issue(
        ctx.conclusion_expr, ctx.outcome_candidates
    )
    if ctx.multi_sink_question_issue is not None:
        ctx.question_structural_reasons.append(ctx.multi_sink_question_issue)
        console.warn(
            ctx.multi_sink_question_issue
            + "; the existing question.json is retained, Phase 3 may run for "
              "diagnostics, but the verdict will DEFER and refinement will target "
              "the question translation rather than CAR."
        )
    undeclared_gid = scoring._undeclared_group_reference(ctx.conclusion_expr, ctx.module)
    if undeclared_gid is not None:
        reason = (
            f"question conclusion references undeclared group {undeclared_gid!r} "
            "(forall/exists over a group_id absent from policy_vocabulary.groups)"
        )
        ctx.question_structural_reasons.append(reason)
        console.warn(
            reason + "; verifier-first mode still calls Phase 3. The verifier may return "
            "POLICY_MODEL_INVALID, which is itself a refinement diagnostic."
        )

    # Explicit matched Boolean constants are valid paper queries.
    # Lexical relevance is advisory; translation completeness is separate.
    ctx.is_bool_true = deontic_axioms._is_tautology_true(ctx.conclusion_expr)
    ctx.question_matched = bool(getattr(ctx.question_envelope, "matched", True))
    ctx.relevance_ok, ctx.irrelevant_sids = question_match.conclusion_relevant_to_question(
        ctx.question_text, ctx.conclusion_expr, name_map=ctx.name_map,
    )
    if ctx.question_matched and not ctx.is_bool_true and not ctx.relevance_ok:
        # NOTE: intentionally advisory only -- do NOT set question_matched
        # here. conclusion_relevant_to_question is a lexical token-overlap
        # heuristic and can false-reject genuine paraphrases whenever the
        # compiled symbol and question use different vocabulary. Surface it as a
        # warning so a human reviewing the trace can see the candidate
        # sinks looked topically unrelated, without silently overriding
        # a verdict the heuristic isn't reliable enough to override.
        console.warn(
            "Conclusion symbols share no content tokens with the question "
            f"(irrelevant: {', '.join(ctx.irrelevant_sids)}). This is often a "
            "genuine mismatch (Phase 2b ORed an unrelated outcome "
            "candidate in) but can also be a false alarm from this "
            "heuristic's limited vocabulary — verdict is NOT overridden; "
            "review the conclusion above."
        )
    # A conclusion that cannot be connected to the question's terminology is
    # not a sufficiently auditable target.  The prior runner left this as an
    # advisory heuristic after tuning it on development examples; the strict
    # benchmark policy chooses abstention rather than a potentially unrelated
    # yes/no commitment.
    ctx.conclusion_is_false_placeholder = (
        not ctx.question_matched and deontic_axioms._is_literal_bool(ctx.conclusion_expr, False)
    )
    ctx.unmatched_question_candidate_ids: list[str] = []
    if not ctx.question_matched:
        ctx.unmatched_question_candidate_ids = unmatched_question.plausible_outcome_candidates_for_unmatched_question(
            ctx.question_text, ctx.outcome_candidates, name_map=ctx.name_map
        )
        detail = (
            "Question translator returned matched=false"
            + (" with the protocol bool-false placeholder" if ctx.conclusion_is_false_placeholder else "")
            + f" (tautology_true={ctx.is_bool_true}, lexically_relevant={ctx.relevance_ok})."
        )
        console.warn(
            detail + " Target resolution will skip placeholders and retain meaningful candidates. "
            "This cannot authorize a committed answer; solver evidence is diagnostic only."
        )
        if ctx.unmatched_question_candidate_ids:
            console.field(
                "Unmatched candidate evidence",
                ", ".join(ctx.unmatched_question_candidate_ids),
            )
        else:
            console.field(
                "Unmatched candidate evidence",
                "none — question-local refinement requires another positive translation signal",
            )

    from app.translation.targets import TargetStatus, resolve_target  # noqa: F401 (original lazy import retained)
    ctx.target_resolution = resolve_target(
        conclusion=ctx.conclusion_expr, matched=ctx.question_matched,
        question_kind=getattr(ctx.question_envelope, "question_kind", "OTHER"), audit_ok=ctx._audit_ok,
    )
    console.field("Target status", ctx.target_resolution.status.value)
    target_record = ctx.target_resolution.model_dump(mode="json")
    if ctx.consume_bundle is not None:
        current_manifest = frontier_bundle._load_manifest(Path(ctx.consume_bundle))
        current_manifest["target_resolution"] = target_record
        frontier_bundle._save_manifest(Path(ctx.consume_bundle), current_manifest)
    if ctx.run_dir is not None:
        (ctx.run_dir / "target_resolution.json").write_text(json.dumps(target_record, indent=2) + "\n")
    if not ctx.target_resolution.verifier_eligible:
        console.field("Verifier status", "NOT_REACHED")
        console.field("Gate reasons", "question_matched")
        # Resolve the review owner before returning: an absent CAR sink cannot
        # be repaired by repeatedly asking the question translator to select it.
        written = set()
        if ctx.consume_bundle is not None and state._REFINE_BUNDLE_MODE:
            written = refine_bundle.refine_unmatched_target(
                Path(ctx.consume_bundle), proposal_id=ctx.proposal_id,
                target_status=ctx.target_resolution.status,
                policy_text=ctx.evidence_text, policy_fragments=ctx.policy_unsupported_fragments,
                question_text=ctx.question_text, candidate_ids=ctx.unmatched_question_candidate_ids,
                blocking_ambiguity=refine_bundle._has_explicit_blocking_ambiguity(ctx.question_envelope),
            )
            console.field("Unmatched refinement owner", ",".join(sorted(written)) or "none")
            core_check._retire_unwritten_refine_fills(Path(ctx.consume_bundle), written)
        gt = ""
        if ctx.answers and not ctx.item.get("not_answerable"):
            gt = ctx.answers[min(ctx.args.answer_index, len(ctx.answers) - 1)][0].strip().lower()
        deferred._emit_deferred_and_exit(
            ctx.args.item, "Question target unresolved: " + ctx.target_resolution.reason, gt,
            formalize_mode=ctx.args.formalize_mode, model_label=ctx.model_label,
            target_status=ctx.target_resolution.status.value,
        )

    ctx.claim = ctx.Claim(
        claim_id    = "c-001",
        premise     = ctx.premise_expr,
        conclusion  = ctx.conclusion_expr,
        source_text = f"Q: {ctx.question_text}\nS: {ctx.scenario_text}",
        group_instantiations = ctx.group_instantiations,
    )

    print()
    console.ok("claim = Rules ∧ Premise ⊨ Conclusion")
    console.field("Claim", ctx.claim.claim_id)
