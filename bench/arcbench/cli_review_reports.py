"""Materiality, trust, target-fidelity, and core-check report writing."""

from __future__ import annotations

import json
from pathlib import Path

from . import (
    answer_gates,
    cli_context,
    console,
    core_check,
    frontier_bundle,
    refine_apply,
    trust_reviews,
)


def write_review_reports(ctx: cli_context.RunContext) -> None:
    """Write the existing materiality, trust, fidelity, and core reports."""
    if ctx.policy_materiality_preview is not None and ctx.consume_bundle is not None:
        preview_force_abstain, preview_reasons = answer_gates._compute_force_abstain(
            finding_already_conclusive=ctx.finding_already_conclusive,
            formalization_uncertain=ctx.formalization_uncertain,
            scenario_unsupported=ctx.scenario_unsupported,
            question_unsupported=ctx.question_unsupported,
            sink_load_bearing=ctx.sink_load_bearing,
            audit_ok=ctx._audit_ok,
            question_matched=ctx.question_matched,
            is_bool_true=ctx.is_bool_true,
            has_ambiguity=ctx.has_ambiguity,
            primary_polarity_abstain=ctx.primary_polarity_abstain,
            narrow_permission_abstain=ctx.narrow_permission_abstain,
            policy_unsupported=bool(ctx.policy_unsupported_fragments),
            policy_unsupported_query_overlap=bool(ctx.policy_materiality_preview["remaining_matches"]),
            scenario_structural_issue=bool(ctx.scenario_structural_reasons),
            question_structural_issue=bool(ctx.question_structural_reasons),
            fragmentation_abstain=ctx.fragmentation_abstain,
        )
        preview_verdict, _preview_color, preview_word = answer_gates._verdict_from_primary_finding(
            finding_value=answer_gates._finding_value(ctx.result.finding),
            force_abstain=preview_force_abstain,
            sink_load_bearing=ctx.sink_load_bearing,
        )
        console.field(
            "Policy materiality dry-run",
            f"ignored={len(ctx.policy_materiality_preview['ignored_unrelated'])}; "
            f"remaining={len(ctx.policy_materiality_preview['remaining_matches'])}; "
            f"missing_rule={len(ctx.policy_materiality_preview['representable_missing_rule'])}; "
            f"gate_released={str(ctx.policy_materiality_preview['gate_released']).lower()}; "
            f"preview_verdict={preview_word}",
        )
        materiality_preview_report = {
            "schema_version": "0.1",
            "proposal_id": ctx.proposal_id,
            "base_phase_sha256": {
                phase: frontier_bundle._sha256_file(Path(ctx.consume_bundle) / filename)
                for phase, filename in (
                    ("car", "formalize_car.json"),
                    ("scenario", "scenario.json"),
                    ("question", "question.json"),
                )
            },
            "review_sha256": frontier_bundle._sha256_file(Path(ctx.consume_bundle) / f"{core_check.POLICY_MATERIALITY_PHASE}.json"),
            "candidate_sha256": frontier_bundle._sha256_text(json.dumps(
                refine_apply._canonical_json_value(ctx.policy_materiality_candidates),
                ensure_ascii=False, sort_keys=True, separators=(",", ":"),
            )),
            "candidates": ctx.policy_materiality_candidates,
            "validated_decisions": ctx.policy_materiality_decisions,
            "ignored_unrelated": ctx.policy_materiality_preview["ignored_unrelated"],
            "remaining_matches": ctx.policy_materiality_preview["remaining_matches"],
            "representable_missing_rule": ctx.policy_materiality_preview["representable_missing_rule"],
            "gate_released": bool(ctx.policy_materiality_preview["gate_released"]),
            "old_verdict": answer_gates._verdict_from_primary_finding(
                finding_value=answer_gates._finding_value(ctx.result.finding),
                force_abstain=ctx.force_abstain,
                sink_load_bearing=ctx.sink_load_bearing,
            )[2],
            "preview_verdict": preview_word,
            "preview_tier": preview_verdict,
            "remaining_gate_reasons": preview_reasons,
        }
        (Path(ctx.consume_bundle) / "policy_materiality_preview.json").write_text(
            json.dumps(materiality_preview_report, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print(
            "  Policy-materiality result was dry-run only; live unsupported policy "
            "diagnostics and answer gate remain unchanged."
        )


    if (
        ctx.proof_trust_preview is not None
        and ctx.policy_materiality_preview is not None
        and ctx.consume_bundle is not None
    ):
        release_allowed = bool(
            ctx.policy_materiality_preview.get("gate_released")
            and ctx.proof_trust_preview.get("trusted")
        )
        combined_force_abstain, combined_reasons = answer_gates._compute_force_abstain(
            finding_already_conclusive=ctx.finding_already_conclusive,
            formalization_uncertain=ctx.formalization_uncertain,
            scenario_unsupported=ctx.scenario_unsupported,
            question_unsupported=ctx.question_unsupported,
            sink_load_bearing=ctx.sink_load_bearing,
            audit_ok=ctx._audit_ok,
            question_matched=ctx.question_matched,
            is_bool_true=ctx.is_bool_true,
            has_ambiguity=ctx.has_ambiguity,
            primary_polarity_abstain=ctx.primary_polarity_abstain,
            narrow_permission_abstain=ctx.narrow_permission_abstain,
            policy_unsupported=bool(ctx.policy_unsupported_fragments),
            policy_unsupported_query_overlap=(
                False if release_allowed else bool(ctx.policy_unsupported_query_matches)
            ),
            scenario_structural_issue=bool(ctx.scenario_structural_reasons),
            question_structural_issue=bool(ctx.question_structural_reasons),
            fragmentation_abstain=ctx.fragmentation_abstain,
        )
        combined_tier, _combined_color, combined_word = answer_gates._verdict_from_primary_finding(
            finding_value=answer_gates._finding_value(ctx.result.finding),
            force_abstain=combined_force_abstain,
            sink_load_bearing=ctx.sink_load_bearing,
        )
        console.field(
            "Materiality + proof-trust dry-run",
            f"trusted={str(bool(ctx.proof_trust_preview['trusted'])).lower()}; "
            f"release_allowed={str(release_allowed).lower()}; "
            f"preview_verdict={combined_word}",
        )
        proof_report = {
            "schema_version": "0.1",
            "proposal_id": ctx.proposal_id,
            "base_phase_sha256": {
                phase: frontier_bundle._sha256_file(Path(ctx.consume_bundle) / filename)
                for phase, filename in (
                    ("car", "formalize_car.json"),
                    ("scenario", "scenario.json"),
                    ("question", "question.json"),
                )
            },
            "materiality_review_sha256": frontier_bundle._sha256_file(
                Path(ctx.consume_bundle) / f"{core_check.POLICY_MATERIALITY_PHASE}.json"
            ),
            "proof_trust_review_sha256": frontier_bundle._sha256_file(
                Path(ctx.consume_bundle) / f"{core_check.PROOF_TRUST_PHASE}.json"
            ),
            "review_input": ctx.proof_trust_review_input,
            "validated_review": ctx.proof_trust_review,
            "trust_preview": ctx.proof_trust_preview,
            "materiality_gate_released": bool(ctx.policy_materiality_preview.get("gate_released")),
            "release_allowed": release_allowed,
            "preview_verdict": combined_word,
            "preview_tier": combined_tier,
            "remaining_gate_reasons": combined_reasons,
        }
        (Path(ctx.consume_bundle) / "proof_trust_preview.json").write_text(
            json.dumps(proof_report, ensure_ascii=False, indent=2), encoding="utf-8",
        )
        print(
            "  Step-22 proof-trust result was dry-run only; live policy-overlap gate remains unchanged."
        )

    if (
        ctx.target_fidelity_review is not None
        and ctx.proof_provenance is not None
        and ctx.policy_materiality_preview is not None
        and ctx.consume_bundle is not None
    ):
        step23_preview = trust_reviews.build_step23_release_preview(
            materiality_gate_released=bool(ctx.policy_materiality_preview.get("gate_released")),
            provenance=ctx.proof_provenance,
            target_review=ctx.target_fidelity_review,
        )
        step23_force_abstain, step23_reasons = answer_gates._compute_force_abstain(
            finding_already_conclusive=ctx.finding_already_conclusive,
            formalization_uncertain=ctx.formalization_uncertain,
            scenario_unsupported=ctx.scenario_unsupported,
            question_unsupported=ctx.question_unsupported,
            sink_load_bearing=ctx.sink_load_bearing,
            audit_ok=ctx._audit_ok,
            question_matched=ctx.question_matched,
            is_bool_true=ctx.is_bool_true,
            has_ambiguity=ctx.has_ambiguity,
            primary_polarity_abstain=ctx.primary_polarity_abstain,
            narrow_permission_abstain=ctx.narrow_permission_abstain,
            policy_unsupported=bool(ctx.policy_unsupported_fragments),
            policy_unsupported_query_overlap=(
                False if step23_preview["release_allowed"]
                else bool(ctx.policy_unsupported_query_matches)
            ),
            scenario_structural_issue=bool(ctx.scenario_structural_reasons),
            question_structural_issue=bool(ctx.question_structural_reasons),
            fragmentation_abstain=ctx.fragmentation_abstain,
        )
        step23_tier, _step23_color, step23_word = answer_gates._verdict_from_primary_finding(
            finding_value=answer_gates._finding_value(ctx.result.finding),
            force_abstain=step23_force_abstain,
            sink_load_bearing=ctx.sink_load_bearing,
        )
        console.field(
            "Materiality + Step-23 trust dry-run",
            f"provenance_trusted={str(step23_preview['provenance_trusted']).lower()}; "
            f"target={step23_preview['target_verdict']}; "
            f"release_allowed={str(step23_preview['release_allowed']).lower()}; "
            f"preview_verdict={step23_word}",
        )
        target_report = {
            "schema_version": "0.1",
            "proposal_id": ctx.proposal_id,
            "base_phase_sha256": {
                phase: frontier_bundle._sha256_file(Path(ctx.consume_bundle) / filename)
                for phase, filename in (
                    ("car", "formalize_car.json"),
                    ("scenario", "scenario.json"),
                    ("question", "question.json"),
                )
            },
            "materiality_review_sha256": frontier_bundle._sha256_file(
                Path(ctx.consume_bundle) / f"{core_check.POLICY_MATERIALITY_PHASE}.json"
            ),
            "target_fidelity_review_sha256": frontier_bundle._sha256_file(
                Path(ctx.consume_bundle) / f"{core_check.TARGET_FIDELITY_PHASE}.json"
            ),
            "review_input": ctx.target_fidelity_review_input,
            "validated_review": ctx.target_fidelity_review,
            "proof_provenance": ctx.proof_provenance,
            "materiality_gate_released": bool(ctx.policy_materiality_preview.get("gate_released")),
            "release_allowed": bool(step23_preview["release_allowed"]),
            "preview_verdict": step23_word,
            "preview_tier": step23_tier,
            "remaining_gate_reasons": step23_reasons,
        }
        (Path(ctx.consume_bundle) / "target_fidelity_preview.json").write_text(
            json.dumps(target_report, ensure_ascii=False, indent=2), encoding="utf-8",
        )
        print(
            "  Step-23 target-fidelity/provenance result was dry-run only; "
            "live policy-overlap gate remains unchanged."
        )

    if (
        ctx.proof_provenance is not None
        and ctx.target_structure is not None
        and ctx.core_semantic_status is not None
        and ctx.policy_materiality_preview is not None
        and ctx.consume_bundle is not None
    ):
        step24_preview = trust_reviews.build_step23_release_preview(
            materiality_gate_released=bool(ctx.policy_materiality_preview.get("gate_released")),
            provenance=ctx.proof_provenance,
            target_structural_trusted=bool(ctx.target_structure.get("trusted")),
            core_semantic_trusted=bool(ctx.core_semantic_status.get("trusted")),
        )
        step24_force_abstain, step24_reasons = answer_gates._compute_force_abstain(
            finding_already_conclusive=ctx.finding_already_conclusive,
            formalization_uncertain=ctx.formalization_uncertain,
            scenario_unsupported=ctx.scenario_unsupported,
            question_unsupported=ctx.question_unsupported,
            sink_load_bearing=ctx.sink_load_bearing,
            audit_ok=ctx._audit_ok, question_matched=ctx.question_matched, is_bool_true=ctx.is_bool_true,
            has_ambiguity=ctx.has_ambiguity, primary_polarity_abstain=ctx.primary_polarity_abstain,
            narrow_permission_abstain=ctx.narrow_permission_abstain,
            policy_unsupported=bool(ctx.policy_unsupported_fragments),
            policy_unsupported_query_overlap=(
                False if step24_preview["release_allowed"] else bool(ctx.policy_unsupported_query_matches)
            ),
            scenario_structural_issue=bool(ctx.scenario_structural_reasons),
            question_structural_issue=bool(ctx.question_structural_reasons),
            fragmentation_abstain=ctx.fragmentation_abstain,
        )
        step24_tier, _step24_color, step24_word = answer_gates._verdict_from_primary_finding(
            finding_value=answer_gates._finding_value(ctx.result.finding), force_abstain=step24_force_abstain,
            sink_load_bearing=ctx.sink_load_bearing,
        )
        console.field(
            "Materiality + consolidated trust dry-run",
            f"lineage={str(step24_preview['provenance_trusted']).lower()}; "
            f"target_structure={str(step24_preview['target_structural_trusted']).lower()}; "
            f"core_semantic={str(step24_preview['core_semantic_trusted']).lower()}; "
            f"release_allowed={str(step24_preview['release_allowed']).lower()}; "
            f"preview_verdict={step24_word}",
        )
        (Path(ctx.consume_bundle) / "consolidated_trust_preview.json").write_text(
            json.dumps({
                "schema_version": "0.1",
                "proposal_id": ctx.proposal_id,
                "materiality_gate_released": bool(ctx.policy_materiality_preview.get("gate_released")),
                "proof_provenance": ctx.proof_provenance,
                "target_structure": ctx.target_structure,
                "core_semantic": ctx.core_semantic_status,
                "release_allowed": bool(step24_preview["release_allowed"]),
                "preview_verdict": step24_word,
                "preview_tier": step24_tier,
                "remaining_gate_reasons": step24_reasons,
            }, ensure_ascii=False, indent=2), encoding="utf-8",
        )
        print(
            "  Consolidated trust result is dry-run only; no policy-overlap gate was changed."
        )
