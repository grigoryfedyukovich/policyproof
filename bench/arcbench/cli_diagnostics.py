"""Optional frontier, action-identity, and scenario-grounding diagnostics."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any

from . import (
    action_identity,
    action_identity_review,
    answer_gates,
    cli_context,
    console,
    core_check,
    deontic_axioms,
    frontier_bundle,
    frontier_diagnostics,
    refine_apply,
    state,
    workfiles,
)


def inspect_frontier(ctx: cli_context.RunContext) -> None:
    """Collect the optional frontier and grounding review diagnostics."""
    # ── Progressive-frontier diagnostics (no verdict/refinement effect) ───────
    ctx.scenario_grounding_candidates: list[dict[str, Any]] = []
    scenario_grounding_decisions: list[dict[str, Any]] = []
    scenario_grounding_preview_report: dict[str, Any] | None = None
    ctx.scenario_grounding_review_current = False

    # These frontier analyses intentionally run only in --refine-bundle mode.
    # They never inspect gold answers/evidence and never change a verdict. The
    # stricter action-identity candidate subset may emit an isolated review pack;
    # the older SAT/premise/action-neighbor diagnostics remain logging-only.
    if state._REFINE_BUNDLE_MODE:
        matched_for_diag = bool(getattr(ctx.question_envelope, "matched", True))
        if matched_for_diag and ctx.result.finding == ctx.Finding.SATISFIABLE_BUT_NOT_ENTAILED:
            blocker_diag = frontier_diagnostics.sat_antecedent_blocker_diagnostics(
                ctx.module,
                ctx.premise_expr,
                ctx.scenario_text,
                ctx.conclusion_expr,
                name_map=ctx.name_map,
            )
            counts = blocker_diag["counts"]
            console.field(
                "Diagnostic SAT blockers",
                "target_rules={target_rule_count}; satisfied={satisfied}; "
                "contradicted={contradicted}; open_input={open_input}; "
                "scenario_near_miss={scenario_near_miss}; "
                "policy_derived={policy_derived}; complex={complex}".format(
                    target_rule_count=blocker_diag["target_rule_count"], **counts
                ),
            )
            for row in blocker_diag["rules"]:
                blockers = [
                    f"{dep['symbol_id']}:{dep['kind']}"
                    for dep in row["dependencies"]
                    if dep["kind"] != "satisfied"
                ]
                if blockers or row["complex_terms"]:
                    print(
                        f"    SAT blocker rule {row['rule_id']}: "
                        + (", ".join(blockers) if blockers else "")
                        + (f"; complex_terms={row['complex_terms']}" if row["complex_terms"] else "")
                    )

            ctx.scenario_grounding_candidates = frontier_diagnostics.scenario_grounding_review_candidates(
                blocker_diag, ctx.scenario_text, name_map=ctx.name_map,
            )
            console.field("Scenario grounding candidates", str(len(ctx.scenario_grounding_candidates)))
            for candidate in ctx.scenario_grounding_candidates:
                print(
                    "    SCENARIO_GROUNDING_CANDIDATE "
                    f"id={candidate['candidate_id']} symbol={candidate['symbol_id']} "
                    f"desired={int(bool(candidate['desired']))} "
                    f"rules={','.join(candidate['rule_ids']) or '?'} "
                    f"evidence_sentences={len(candidate['evidence_sentences'])}"
                )

            if ctx.consume_bundle is not None:
                grounding_json = Path(ctx.consume_bundle) / f"{core_check.SCENARIO_GROUNDING_PHASE}.json"
                grounding_preview_json = Path(ctx.consume_bundle) / "scenario_grounding_preview.json"
                if ctx.scenario_grounding_candidates and frontier_bundle._phase_filled(grounding_json):
                    raw_grounding = workfiles._read_json_maybe_fenced(grounding_json)
                    scenario_grounding_decisions = frontier_diagnostics._validate_scenario_grounding_review(
                        raw_grounding,
                        ctx.scenario_grounding_candidates,
                        scenario_text=ctx.scenario_text,
                    )
                    ctx.scenario_grounding_review_current = True
                    grounding_counts = Counter(
                        d["relation"] for d in scenario_grounding_decisions
                    )
                    grounding_downgraded = [
                        d for d in scenario_grounding_decisions if d.get("validation_warning")
                    ]
                    console.field(
                        "Scenario grounding review",
                        "; ".join([
                            *(
                                f"{kind}={grounding_counts.get(kind, 0)}"
                                for kind in ("entailed", "contradicted", "not_stated", "uncertain")
                            ),
                            f"downgraded={len(grounding_downgraded)}",
                        ]),
                    )
                    for decision in grounding_downgraded:
                        console.warn(
                            "[SCENARIO_GROUNDING_REVIEW_DOWNGRADE] "
                            f"{decision['candidate_id']}: {decision['validation_warning']}; "
                            "treating as uncertain."
                        )
                    grounding_preview = frontier_diagnostics.build_scenario_grounding_preview(
                        ctx.premise_expr, scenario_grounding_decisions, expr_cls=ctx.Expr,
                    )
                    grounding_preview_result = ctx.result
                    if grounding_preview["changed"]:
                        grounding_claim = ctx.claim.model_copy(
                            update={"premise": grounding_preview["premise"]}
                        )
                        grounding_preview_result = ctx.verify_claim(
                            claim=grounding_claim,
                            module=ctx.verify_module,
                            timeout_ms=ctx.args.solver_timeout_ms,
                            smt_dump_session=None,
                        )
                    old_grounding_finding = answer_gates._finding_value(ctx.result.finding)
                    new_grounding_finding = answer_gates._finding_value(grounding_preview_result.finding)
                    grounding_transition = f"{old_grounding_finding}->{new_grounding_finding}"
                    console.field(
                        "Scenario grounding dry-run",
                        f"added_literals={len(grounding_preview['added'])}; "
                        f"conflicts={len(grounding_preview['conflicts'])}; "
                        f"transition={grounding_transition}",
                    )
                    base_phase_hashes = {
                        phase: frontier_bundle._sha256_file(Path(ctx.consume_bundle) / filename)
                        for phase, filename in (
                            ("car", "formalize_car.json"),
                            ("scenario", "scenario.json"),
                            ("question", "question.json"),
                        )
                    }
                    scenario_grounding_preview_report = {
                        "schema_version": "0.2",
                        "proposal_id": ctx.proposal_id,
                        "scenario_text_sha256": frontier_bundle._sha256_text(ctx.scenario_text),
                        "base_phase_sha256": base_phase_hashes,
                        "review_sha256": frontier_bundle._sha256_file(grounding_json),
                        "candidate_sha256": frontier_bundle._sha256_text(json.dumps(
                            refine_apply._canonical_json_value(ctx.scenario_grounding_candidates),
                            ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                        )),
                        "candidates": ctx.scenario_grounding_candidates,
                        "validated_decisions": scenario_grounding_decisions,
                        "review_counts": {
                            kind: int(grounding_counts.get(kind, 0))
                            for kind in ("entailed", "contradicted", "not_stated", "uncertain")
                        },
                        "added_literals": grounding_preview["added"],
                        "conflicts": grounding_preview["conflicts"],
                        "old_finding": old_grounding_finding,
                        "preview_finding": new_grounding_finding,
                        "transition": grounding_transition,
                        "committed": False,
                    }
                    grounding_preview_json.write_text(
                        json.dumps(scenario_grounding_preview_report, ensure_ascii=False, indent=2),
                        encoding="utf-8",
                    )
                    print(
                        "  Scenario-grounding result was dry-run only; live scenario.json "
                        "and premise remain unchanged."
                    )
                elif grounding_preview_json.exists() and not frontier_bundle._phase_filled(grounding_json):
                    grounding_preview_json.unlink()

        if matched_for_diag and ctx.result.finding in (ctx.Finding.VALID, ctx.Finding.INVALID):
            premise_diag = frontier_diagnostics.premise_core_grounding_diagnostics(
                claim=ctx.claim,
                premise_expr=ctx.premise_expr,
                scenario_text=ctx.scenario_text,
                module=ctx.module,
                verify_module=ctx.verify_module,
                verify_claim_fn=ctx.verify_claim,
                original_finding=ctx.result.finding,
                expr_cls=ctx.Expr,
                timeout_ms=ctx.args.solver_timeout_ms,
            )
            console.field(
                "Diagnostic premise core",
                f"load_bearing={premise_diag['load_bearing']}; "
                f"weak_grounding={premise_diag['load_bearing_weak_grounding']}; "
                f"terms_checked={len(premise_diag['terms'])}",
            )
            for term in premise_diag["terms"]:
                if term["load_bearing"]:
                    grounding = "grounded" if term["grounded"] else "WEAK_GROUNDING"
                    print(
                        "    Premise-core term "
                        f"#{term['index']} [{grounding}] "
                        f"symbols={','.join(term['symbols']) or '<complex/no-ref>'}; "
                        f"without={term['finding_without']}"
                    )

        if matched_for_diag:
            neighbor_rows = action_identity.action_neighbor_diagnostics(ctx.module, ctx.conclusion_expr)
            console.field("Diagnostic action neighbors", str(len(neighbor_rows)))
            for row in neighbor_rows:
                console.warn(
                    "[ACTION_NEIGHBOR] queried "
                    f"{row['query_symbol']} ({row['query_action_id'] or 'no-action-id'}) "
                    f"has restriction-like neighbor {row['neighbor_symbol']} "
                    f"({row['neighbor_action_id'] or 'no-action-id'}) via {row['rule_id']} "
                    f"relation={row['relation'] or '?'} modality={row['modality'] or '?'} "
                    f"lexical_coverage={row['coverage']:.3f}. Diagnostic only; no rewrite."
                )

        identity_candidates = action_identity.action_identity_refinement_candidates(
            ctx.module,
            ctx.conclusion_expr,
            finding_value=answer_gates._finding_value(ctx.result.finding),
            policy_text=ctx.evidence_text,
        ) if matched_for_diag else []
        if identity_candidates:
            identity_candidates = action_identity.annotate_action_identity_effect_relevance(
                identity_candidates,
                claim=ctx.claim,
                verify_module=ctx.verify_module,
                verify_claim_fn=ctx.verify_claim,
                expr_cls=ctx.Expr,
                timeout_ms=ctx.args.solver_timeout_ms,
            )
        console.field("Action identity candidates", str(len(identity_candidates)))
        ctx.identity_review_candidates = action_identity.select_action_identity_review_candidates(identity_candidates)
        if identity_candidates:
            raw_trigger_counts = Counter(row["trigger"] for row in identity_candidates)
            review_trigger_counts = Counter(row["trigger"] for row in ctx.identity_review_candidates)
            console.field(
                "Action identity review candidates",
                f"{len(ctx.identity_review_candidates)}/{len(identity_candidates)}; "
                + ", ".join(
                    f"{kind}={review_trigger_counts.get(kind, 0)}/{raw_trigger_counts.get(kind, 0)}"
                    for kind in ("alternate_sink", "detached_restriction")
                ),
            )
        for row in identity_candidates:
            gap = "?" if row["source_gap"] is None else str(row["source_gap"])
            print(
                "    ACTION_IDENTITY_CANDIDATE "
                f"trigger={row['trigger']} query={row['query_symbol']} "
                f"neighbor={row['neighbor_symbol']} shared={row['shared_tokens']} "
                f"coverage={row['coverage']:.3f} predicate_match={int(row['predicate_match'])} "
                f"source_gap={gap} neighbor_entailment={row.get('neighbor_entailment_finding', '?')} "
                f"effect_relevant={int(bool(row.get('effect_relevant')))}"
            )

        # Chunk 2: when the isolated semantic review has been filled, validate
        # it against *this exact current candidate set* and preview the resulting
        # unified theory entirely in memory.  No live CAR/scenario/question or
        # action metadata is changed here.
        ctx.identity_review_decisions: list[dict[str, Any]] = []
        identity_preview_report: dict[str, Any] | None = None
        ctx.identity_review_current = False
        if ctx.consume_bundle is not None and not core_check._LEGACY_ACTION_IDENTITY_RUNTIME:
            identity_bundle = Path(ctx.consume_bundle)
            identity_json = identity_bundle / f"{core_check.ACTION_IDENTITY_PHASE}.json"
            identity_prompt = identity_bundle / f"{core_check.ACTION_IDENTITY_PHASE}.prompt.txt"
            identity_preview = identity_bundle / "action_identity_preview.json"
            identity_zip = frontier_bundle._isolated_zip_path(identity_bundle, core_check.ACTION_IDENTITY_PHASE)
            if any(path.exists() for path in (identity_json, identity_prompt, identity_preview, identity_zip)):
                console.warn(
                    "Retiring top-level action-identity artifacts: Step 24 no longer "
                    "consumes action-identity reviews."
                )
                action_identity_review._archive_action_identity_generation(
                    identity_bundle, bucket="retired-action-identity-step24"
                )
        if ctx.consume_bundle is not None and core_check._LEGACY_ACTION_IDENTITY_RUNTIME:
            identity_json = Path(ctx.consume_bundle) / f"{core_check.ACTION_IDENTITY_PHASE}.json"
            preview_json = Path(ctx.consume_bundle) / "action_identity_preview.json"
            if frontier_bundle._phase_filled(identity_json):
                identity_review_raw = workfiles._read_json_maybe_fenced(identity_json)
                if not isinstance(identity_review_raw, dict) or identity_review_raw.get("schema_version") != "0.2":
                    legacy_version = (
                        identity_review_raw.get("schema_version")
                        if isinstance(identity_review_raw, dict) else "unknown"
                    )
                    print(
                        "  Retiring legacy refine_action_identity review "
                        f"(schema_version={legacy_version!r}); generating a fresh v0.2 semantic pack."
                    )
                    action_identity_review._archive_legacy_action_identity_review(Path(ctx.consume_bundle))
                else:
                    ctx.identity_review_decisions = action_identity_review._validate_action_identity_review(
                        identity_review_raw, ctx.identity_review_candidates
                    )
                    ctx.identity_review_current = True
                    relation_counts = Counter(d["relation"] for d in ctx.identity_review_decisions)
                    downgraded = [d for d in ctx.identity_review_decisions if d.get("validation_warning")]
                    console.field(
                        "Action identity review",
                        "; ".join(
                            [
                                *(
                                    f"{kind}={relation_counts.get(kind, 0)}"
                                    for kind in (
                                        "equivalent_proposition", "same_action_family",
                                        "same_action_constrained", "distinct_action", "uncertain",
                                    )
                                ),
                                f"downgraded={len(downgraded)}",
                            ]
                        ),
                    )
                    for decision in downgraded:
                        console.warn(
                            "[ACTION_IDENTITY_REVIEW_DOWNGRADE] "
                            f"{decision['query_symbol']} vs {decision['neighbor_symbol']}: "
                            f"{decision['validation_warning']}; treating as uncertain."
                        )
                    candidate_by_pair = {
                        (str(c.get("query_symbol") or ""), str(c.get("neighbor_symbol") or "")): c
                        for c in ctx.identity_review_candidates
                    }
                    effect_decisions = [
                        d for d in ctx.identity_review_decisions
                        if (candidate_by_pair.get((d["query_symbol"], d["neighbor_symbol"])) or {}).get("effect_relevant")
                    ]
                    effect_filtered = len(ctx.identity_review_decisions) - len(effect_decisions)
                    console.field(
                        "Action identity effect gate",
                        f"eligible={len(effect_decisions)}; filtered={effect_filtered}",
                    )
                    identity_preview = action_identity_review.build_action_identity_preview(
                        ctx.module, ctx.premise_expr, ctx.conclusion_expr, effect_decisions
                    )
                    preview_result = ctx.result
                    preview_axiom_ids: list[str] = []
                    if identity_preview["changed"]:
                        preview_verify_module, preview_axiom_ids = deontic_axioms.with_deontic_axioms(
                            identity_preview["module"], rule_cls=ctx.Rule, expr_cls=ctx.Expr
                        )
                        preview_claim = ctx.claim.model_copy(update={
                            "premise": identity_preview["premise"],
                            "conclusion": identity_preview["conclusion"],
                        })
                        preview_result = ctx.verify_claim(
                            claim=preview_claim,
                            module=preview_verify_module,
                            timeout_ms=ctx.args.solver_timeout_ms,
                            smt_dump_session=None,
                        )
                    old_finding = answer_gates._finding_value(ctx.result.finding)
                    new_finding = answer_gates._finding_value(preview_result.finding)
                    transition = f"{old_finding}->{new_finding}"
                    console.field(
                        "Action identity dry-run",
                        f"equivalent_pairs={identity_preview['equivalent_pairs']}; "
                        f"family_pairs={identity_preview['family_pairs']}; "
                        f"constrained_pairs={len(identity_preview['constrained_pairs'])}; "
                        f"components={len(identity_preview['components'])}; "
                        f"ref_rewrites={len(identity_preview['ref_mapping'])}; "
                        f"rule_expr_rewrites={identity_preview['rewritten_refs']}; "
                        f"transition={transition}",
                    )
                    identity_preview_report = {
                        "schema_version": "0.2",
                        "review_counts": {
                            kind: int(relation_counts.get(kind, 0))
                            for kind in (
                                "equivalent_proposition", "same_action_family",
                                "same_action_constrained", "distinct_action", "uncertain",
                            )
                        },
                        "equivalent_pairs": [
                            {
                                "query_symbol": d["query_symbol"],
                                "neighbor_symbol": d["neighbor_symbol"],
                                "canonical": d["canonical"],
                            }
                            for d in ctx.identity_review_decisions
                            if d["relation"] == "equivalent_proposition"
                        ],
                        "family_pairs": [
                            {
                                "query_symbol": d["query_symbol"],
                                "neighbor_symbol": d["neighbor_symbol"],
                                "canonical": d["canonical"],
                            }
                            for d in ctx.identity_review_decisions
                            if d["relation"] == "same_action_family"
                        ],
                        "constrained_pairs": [
                            {
                                "query_symbol": d["query_symbol"],
                                "neighbor_symbol": d["neighbor_symbol"],
                                "canonical": d["canonical"],
                                "constraint_summary": d["constraint_summary"],
                            }
                            for d in ctx.identity_review_decisions
                            if d["relation"] == "same_action_constrained"
                        ],
                        "components": identity_preview["components"],
                        "reference_mapping": identity_preview["ref_mapping"],
                        "old_finding": old_finding,
                        "preview_finding": new_finding,
                        "transition": transition,
                        "preview_deontic_axioms": list(preview_axiom_ids),
                        "effect_gate": {
                            "eligible_decisions": len(effect_decisions),
                            "filtered_decisions": effect_filtered,
                        },
                        "committed": False,
                    }
                    preview_json.write_text(
                        json.dumps(identity_preview_report, ensure_ascii=False, indent=2),
                        encoding="utf-8",
                    )
                    print(
                        "  Action-identity result was dry-run only; live policy and Phase-2 "
                        "JSONs remain unchanged."
                    )
            elif preview_json.exists():
                # A preview is derived from a particular filled review. Do not
                # leave a stale preview around after the fill has been cleared.
                preview_json.unlink()
    else:
        identity_candidates = []
        ctx.identity_review_candidates = []
        ctx.identity_review_decisions = []
        identity_preview_report = None
        ctx.identity_review_current = False
