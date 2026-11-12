"""Run the frozen offline V3.4.1 vs V3.4.2 contract comparison.

This runner exercises request construction, first-response validation, independent
binary revalidation, resolution and scoring.  The bundled responses are explicit
offline contract fixtures, not fresh model calls; results must retain that label.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

from bench import answer_specific_interpretation_v34 as old
from bench import answer_specific_reading_comparison_v342 as scoring
from bench import answer_specific_reading_proposals_v342 as new
from bench import answer_specific_reference_v3 as reference


def canonical(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def file_sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def citations(request: dict[str, Any], source: str) -> list[str]:
    return [row["citation_id"] for row in request["citation_catalog"] if row["source"] == source]


def freeze_target(
    public: dict[str, Any], target_spec: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, Any]]:
    request = reference.prepare_target_request(public, protocol=reference.TARGET_PROTOCOL_V3)
    payload = {
        "target": {
            **target_spec,
            "question_evidence_ids": citations(request, "question"),
            "context_evidence_ids": citations(request, "scenario"),
        },
        "source_justification": "Frozen comparison target before reading-specific treatment.",
        "policy_evidence_ids": citations(request, "policy_text"),
        "limitations": [],
    }
    bound = reference.validate_target_qualification(request, canonical(payload))
    if bound["status"] != "valid":
        raise ValueError(bound)
    return request, bound


def interpretation_payload(request: dict[str, Any], case: dict[str, Any]) -> dict[str, Any]:
    rows = []
    for spec in case["readings"]:
        missing = []
        for item in spec["missing_facts"]:
            missing.append(
                {
                    "description": item["description"],
                    "effect": item["effect"],
                    "reason": "The policy makes this fact relevant to the exact reading and the scenario does not settle it.",
                    "evidence_ids": citations(request, "policy_text")
                    + citations(request, "scenario"),
                }
            )
        rows.append(
            {
                "fit": spec["fit"],
                "proposition": {
                    "yes_means": spec["yes_means"],
                    "answer_mode": spec["answer_mode"],
                    "quantifier": "individual",
                    "time": "For the described situation.",
                    "scope": spec["scope"],
                    "explicit_conditions": [],
                    "question_evidence_ids": citations(request, "question"),
                    "context_evidence_ids": citations(request, "scenario"),
                },
                "interpretation_reason": "The frozen source-selected comparison manifest identifies this as a distinct reading.",
                "interpretation_evidence_ids": citations(request, "question"),
                "missing_facts": missing,
                "support_status": spec["support_status"],
                "support_reason": "Frozen source-selected resolvability metadata for the comparison input.",
                "support_evidence_ids": citations(request, "policy_text")
                + citations(request, "question"),
            }
        )
    return {
        "preference_status": case["preference_status"],
        "preference_reason": case["preference_reason"],
        "preference_evidence_ids": citations(request, "question"),
        "readings": rows,
    }


def answer_payload(request: dict[str, Any], answer: str) -> dict[str, Any]:
    if answer == "abstain":
        return {
            "answer": "abstain",
            "grounds": [],
            "decisive_ground_indices": [],
            "rationale": "The exact reading remains unresolved from the supplied source.",
            "uncertainties": [],
        }
    policy = citations(request, "policy_text")
    context = citations(request, "scenario") or citations(request, "question")
    return {
        "answer": answer,
        "grounds": [
            {
                "kind": "source_rule",
                "claim": "The cited policy rule governs the exact scoped reading.",
                "evidence_ids": policy,
            },
            {
                "kind": "observed_fact",
                "claim": "The cited case text supplies the relevant reported fact.",
                "evidence_ids": context,
            },
        ],
        "decisive_ground_indices": [0, 1],
        "rationale": "The cited rule and reported fact determine the scoped fixture answer.",
        "uncertainties": [],
    }


def review_payload(request: dict[str, Any], decision: str) -> dict[str, Any]:
    policy = citations(request, "policy_text")
    question = citations(request, "question")
    context = question + citations(request, "scenario")
    candidate = request["frozen_candidate"]["answer"]
    mode = request["reading_literal_target"]["answer_mode"]
    return {
        "decision": decision,
        "decisive_rule": {
            "status": "supported",
            "reason": "The decisive source rule supports the exact scoped fixture answer.",
            "evidence_ids": policy,
        },
        "reported_facts": {
            "status": "supported",
            "reason": "The answer relies only on reported case facts.",
            "evidence_ids": context,
        },
        "scope_interpretation": {
            "status": "supported",
            "reason": "The candidate stays within the exact reading scope and modality.",
            "evidence_ids": question,
        },
        "missing_fact_assessments": {
            item["missing_fact_id"]: {
                "effect": "answer_invariant",
                "reason": "For this retained fixture answer, this recorded unknown does not change the exact scoped result.",
                "evidence_ids": policy + context,
            }
            for item in request["reading_missing_facts"]
        },
        "alternative_bases": {
            "status": "covered" if candidate == "no" else "not_applicable",
            "reason": "Relevant alternative bases within the stated negative scope were checked."
            if candidate == "no"
            else "Not required for this affirmative fixture answer.",
            "evidence_ids": policy,
        },
        "permission_outcome": {
            "status": "preserved"
            if mode in {"permission", "permission_to_apply", "route_exists"}
            else "not_applicable",
            "reason": "Permission remains distinct from completed approval."
            if mode in {"permission", "permission_to_apply", "route_exists"}
            else "The reading is not a permission/outcome claim.",
            "evidence_ids": policy + question,
        },
        "summary": "Independent offline contract-fixture review of the frozen candidate.",
    }


def run(manifest_path: Path, fixtures_path: Path) -> dict[str, Any]:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    fixtures = json.loads(fixtures_path.read_text(encoding="utf-8"))
    if fixtures.get("evidence_kind") != "offline_contract_fixture_not_live_model":
        raise ValueError("this runner accepts offline contract fixtures only")
    manifest_sha = file_sha(manifest_path)
    if fixtures["manifest_sha256"] != manifest_sha:
        raise ValueError("fixture responses are not bound to the frozen manifest")
    rows = []
    details = []
    baseline_calls = treatment_proposal_calls = treatment_review_calls = 0
    for case in manifest["cases"]:
        case_id = case["case_id"]
        plan = fixtures["cases"][case_id]
        target_request, bound_target = freeze_target(case["public"], case["original_target"])
        interp_request = old.prepare_interpretation_request(
            target_request, bound_target, protocol=old.PROTOCOL_V341
        )
        interp_binding = old.validate_interpretation_qualification(
            target_request,
            bound_target,
            interp_request,
            canonical(interpretation_payload(target_request, case)),
        )
        if interp_binding["status"] != "valid":
            raise ValueError({case_id: interp_binding})

        old_bundle = old.prepare_answer_bundle(
            target_request, bound_target, interp_request, interp_binding
        )
        if old_bundle["request"] is None:
            baseline_answer = "abstain"
            baseline_status = "interpretation_abstention"
            if plan["baseline_answer"] is not None:
                raise ValueError("baseline fixture supplied a call despite the frozen no-call gate")
        else:
            baseline_calls += 1
            if plan["baseline_answer"] not in {"yes", "no", "abstain"}:
                raise ValueError("missing baseline fixture response")
            baseline = old.validate_answer(
                old_bundle,
                canonical(answer_payload(old_bundle["request"], plan["baseline_answer"])),
            )
            if baseline["status"] != "valid":
                raise ValueError({case_id: baseline})
            baseline_answer = baseline["wire_answer"]["answer"]
            baseline_status = "binary" if baseline_answer in {"yes", "no"} else "model_abstention"

        bundle = new.prepare_proposal_bundle(
            target_request, bound_target, interp_request, interp_binding
        )
        if set(plan["treatment"]) != set(bundle["requests"]):
            raise ValueError("fixture treatment reading set differs from frozen viable readings")
        proposals = {}
        reviews = {}
        for reading_id in bundle["requests"]:
            treatment_proposal_calls += 1
            reading_plan = plan["treatment"][reading_id]
            proposal = new.validate_proposal(
                bundle,
                reading_id,
                canonical(answer_payload(bundle["requests"][reading_id], reading_plan["answer"])),
            )
            proposals[reading_id] = proposal
            if proposal["status"] != "valid":
                raise ValueError({case_id: proposal})
            if proposal["wire_answer"]["answer"] in {"yes", "no"}:
                treatment_review_calls += 1
                if reading_plan["review"] not in {"retain", "reject"}:
                    raise ValueError("binary treatment fixture needs an independent review")
                review_request = new.prepare_review_request(bundle, proposal)
                review_result = new.validate_review(
                    bundle,
                    review_request,
                    canonical(review_payload(review_request, reading_plan["review"])),
                )
                if review_result["status"] != "valid":
                    raise ValueError({case_id: review_result})
                reviews[reading_id] = (review_request, review_result)
            elif reading_plan["review"] is not None:
                raise ValueError("abstaining treatment fixture cannot have a binary review")

        resolution = new.resolve_readings(bundle, proposals, reviews)
        row = {
            "case_id": case_id,
            "reference": case["reference"],
            "baseline_answer": baseline_answer,
            "baseline_status": baseline_status,
            "treatment_status": resolution["empirical_primary"]["status"],
            "treatment_answer": resolution["empirical_primary"]["answer"],
            "validated_binary_reading_count": resolution["validated_binary_reading_count"],
            "scope_changed_primary": resolution["empirical_primary"]["scope_changed"],
            "operational_failure": resolution["operational_failure_count"] > 0,
        }
        rows.append(row)
        details.append(
            {
                "case_id": case_id,
                "category": case["category"],
                "reference": case["reference"],
                "old_gate_disposition": interp_binding["frame"]["disposition"],
                "old_gate_reason": interp_binding["frame"]["abstention_reason"],
                "baseline_answer": baseline_answer,
                "treatment_empirical_primary": resolution["empirical_primary"],
                "whole_question_disposition": resolution["whole_question_disposition"],
                "ambiguity_visible": resolution["ambiguity_visible"],
                "reading_results": resolution["readings"],
            }
        )

    score = scoring.score_rows(rows)
    response_counts = {
        "baseline_candidates": baseline_calls,
        "treatment_proposals": treatment_proposal_calls,
        "treatment_reviews": treatment_review_calls,
        "treatment_total": treatment_proposal_calls + treatment_review_calls,
    }
    budget = manifest["call_budget"]
    if baseline_calls > budget["baseline_max_candidate_calls"]:
        raise ValueError("baseline call budget exceeded")
    if treatment_proposal_calls > budget["treatment_max_proposal_calls"]:
        raise ValueError("treatment proposal budget exceeded")
    if treatment_review_calls > budget["treatment_max_independent_review_calls"]:
        raise ValueError("treatment review budget exceeded")
    if response_counts["treatment_total"] > budget["treatment_max_calls"]:
        raise ValueError("treatment total call budget exceeded")
    return {
        "format": "answer-specific-reading-v3.4.2-bounded-comparison-result-v1",
        "evidence_kind": fixtures["evidence_kind"],
        "manifest_sha256": manifest_sha,
        "fixture_responses_sha256": file_sha(fixtures_path),
        "score": score,
        "fixture_response_counts": response_counts,
        "actual_model_calls": 0,
        "rows": rows,
        "details": details,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--fixtures", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    result = run(args.manifest, args.fixtures)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(result["score"], sort_keys=True))
    print(json.dumps(result["fixture_response_counts"], sort_keys=True))


if __name__ == "__main__":
    main()
