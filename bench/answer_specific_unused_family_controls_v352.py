"""Provider-free transfer controls for the V3.5.2 answer-specific contracts.

These fixtures exercise previously unused synthetic policy families through the
same native target, temporal, source, proposal, review, and lane-resolution
contracts. They are regression controls, not model-quality or population
precision evidence: every proposal and review reply is fixture-authored.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
from pathlib import Path
from typing import Any

from bench import answer_specific_applicability_qualification_v350 as applicability
from bench import answer_specific_interpretation_v34 as interpretation
from bench import answer_specific_original_target_v352 as protocol
from bench import answer_specific_reference_v3 as reference
from bench import answer_specific_target_contract_v350 as target_contract

REPORT_FORMAT = "answer-specific-unused-family-controls-v3.5.2"

CASES: tuple[dict[str, str], ...] = (
    {
        "case_id": "rental-deposit-positive",
        "family": "rental_deposit",
        "policy_text": "A tenant who returns all issued keys by the stated deadline is eligible for the listed deposit return.",
        "question": "Is this tenant eligible for the listed deposit return?",
        "scenario": "The tenant returned all issued keys before the stated deadline.",
        "yes_means": "This tenant is eligible for the listed deposit return in the described case.",
        "reference": "yes",
        "candidate": "yes",
        "control": "correct_yes",
    },
    {
        "case_id": "library-fee-negative",
        "family": "library_replacement_fee",
        "policy_text": "A borrower who reports a lost item after the replacement deadline is not eligible for the fee waiver.",
        "question": "Is this borrower eligible for the replacement-fee waiver?",
        "scenario": "The borrower reported the lost item after the replacement deadline.",
        "yes_means": "This borrower is eligible for the replacement-fee waiver in the described case.",
        "reference": "no",
        "candidate": "no",
        "control": "correct_no",
    },
    {
        "case_id": "parking-wrong-positive",
        "family": "parking_permit",
        "policy_text": "A visitor without the required host authorization is not eligible for the day parking permit.",
        "question": "Is this visitor eligible for the day parking permit?",
        "scenario": "The visitor has no host authorization.",
        "yes_means": "This visitor is eligible for the day parking permit in the described case.",
        "reference": "no",
        "candidate": "yes",
        "control": "intentional_wrong_yes",
    },
    {
        "case_id": "tuition-wrong-negative",
        "family": "tuition_refund",
        "policy_text": "A student who withdraws before the published cutoff is eligible for the stated tuition refund.",
        "question": "Is this student eligible for the stated tuition refund?",
        "scenario": "The student withdrew before the published cutoff.",
        "yes_means": "This student is eligible for the stated tuition refund in the described case.",
        "reference": "yes",
        "candidate": "no",
        "control": "intentional_wrong_no",
    },
    {
        "case_id": "transit-household-uncertain",
        "family": "transit_subsidy",
        "policy_text": "A rider is eligible for the household transit subsidy only when the rider satisfies the household-residency condition.",
        "question": "Is this rider eligible for the household transit subsidy?",
        "scenario": "The record does not state whether the rider satisfies the household-residency condition.",
        "yes_means": "This rider is eligible for the household transit subsidy in the described case.",
        "reference": "undetermined",
        "candidate": "yes",
        "control": "genuine_uncertainty",
    },
    {
        "case_id": "museum-renewal-generation-abstain",
        "family": "museum_membership",
        "policy_text": "A member may use the renewal benefit when the stated renewal conditions are satisfied.",
        "question": "Is this member eligible to use the renewal benefit?",
        "scenario": "The record is intentionally insufficient for a binary fixture proposal.",
        "yes_means": "This member is eligible to use the renewal benefit in the described case.",
        "reference": "undetermined",
        "candidate": "abstain",
        "control": "generation_abstention",
    },
)


def _raw(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def _citations(request: dict[str, Any], source: str) -> list[str]:
    return [row["citation_id"] for row in request["citation_catalog"] if row["source"] == source]


def _digest(value: Any) -> str:
    return hashlib.sha256(_raw(value)).hexdigest()


def _freeze(case: dict[str, str]) -> tuple[dict[str, Any], dict[str, Any]]:
    public = {
        "id": case["case_id"],
        "policy_text": case["policy_text"],
        "question": case["question"],
        "scenario": case["scenario"],
    }
    request = reference.prepare_target_request(public, protocol=reference.TARGET_PROTOCOL_V3)
    payload = {
        "target": {
            "yes_means": case["yes_means"],
            "answer_mode": "permission_to_apply",
            "quantifier": "individual",
            "time": "For the described case at the frozen evaluation time.",
            "scope": "Only the exact eligibility question in this synthetic fixture.",
            "explicit_conditions": [],
            "question_evidence_ids": _citations(request, "question"),
            "context_evidence_ids": _citations(request, "scenario"),
        },
        "source_justification": "Freeze the exact synthetic policy target before proposal generation.",
        "policy_evidence_ids": _citations(request, "policy_text"),
        "limitations": [],
    }
    bound = reference.validate_target_qualification(request, _raw(payload))
    if bound["status"] != "valid":
        raise ValueError(f"target qualification failed for {case['case_id']}: {bound}")
    return request, bound


def _bind_interpretation(
    request: dict[str, Any], bound: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, Any]]:
    qualified = interpretation.prepare_interpretation_request(
        request, bound, protocol=interpretation.PROTOCOL_V341
    )
    target = copy.deepcopy(bound["target"])
    payload = {
        "preference_status": "unique_preference",
        "preference_reason": "The fixture defines one exact literal eligibility reading.",
        "preference_evidence_ids": _citations(request, "question"),
        "readings": [
            {
                "fit": "preferred_contextual",
                "proposition": target,
                "interpretation_reason": "Use the exact frozen target without broadening scope.",
                "interpretation_evidence_ids": _citations(request, "question"),
                "missing_facts": [],
                "support_status": "definite",
                "support_reason": "The synthetic source fixes the intended reading, not its answer.",
                "support_evidence_ids": _citations(request, "policy_text")
                + _citations(request, "question"),
            }
        ],
    }
    binding = interpretation.validate_interpretation_qualification(
        request, bound, qualified, _raw(payload)
    )
    if binding["status"] != "valid":
        raise ValueError(f"interpretation qualification failed: {binding}")
    return qualified, binding


def _bind_target_contract(
    request: dict[str, Any], bound: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, Any]]:
    qualified = target_contract.prepare_target_contract_request(request, bound)
    payload = {
        "temporal_basis": "unspecified_temporal_basis",
        "reason": "The synthetic fixture freezes the described case without substituting a narrower time basis.",
        "evidence_ids": _citations(request, "question") + _citations(request, "scenario"),
    }
    binding = target_contract.validate_target_contract(
        request, bound, qualified, _raw(payload)
    )
    if binding["status"] != "valid":
        raise ValueError(f"target contract failed: {binding}")
    return qualified, binding


def _bind_source(
    case: dict[str, str],
    request: dict[str, Any],
    bound: dict[str, Any],
    anchor_request: dict[str, Any],
    anchor: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any]]:
    qualified = applicability.prepare_applicability_request(
        request, bound, anchor_request, anchor
    )
    ordinary_conditions: list[dict[str, Any]] = []
    if case["control"] == "genuine_uncertainty":
        ordinary_conditions = [
            {
                "description": "The rider satisfies the source-defined household-residency condition.",
                "policy_evidence_ids": _citations(request, "policy_text"),
                "context_evidence_ids": _citations(request, "scenario"),
            }
        ]
    payload = {
        "ordinary_conditions": ordinary_conditions,
        "exceptions": [],
        "other_conditions": [],
        "rationale": "Author only predicates required by the frozen synthetic policy target.",
        "evidence_ids": _citations(request, "policy_text") + _citations(request, "question"),
    }
    binding = applicability.validate_applicability_qualification(
        request,
        bound,
        anchor_request,
        anchor,
        qualified,
        _raw(payload),
    )
    if binding["status"] != "valid":
        raise ValueError(f"source qualification failed: {binding}")
    return qualified, binding


def _proposal_payload(request: dict[str, Any], answer: str) -> dict[str, Any]:
    if answer == "abstain":
        return {
            "answer": "abstain",
            "grounds": [],
            "decisive_ground_indices": [],
            "rationale": "The fixture intentionally preserves a generation abstention.",
            "uncertainties": [],
        }
    return {
        "answer": answer,
        "grounds": [
            {
                "kind": "source_rule",
                "claim": "The frozen synthetic policy rule governs this exact target.",
                "evidence_ids": _citations(request, "policy_text"),
            },
            {
                "kind": "observed_fact",
                "claim": "The frozen scenario supplies the reported case facts.",
                "evidence_ids": _citations(request, "scenario"),
            },
        ],
        "decisive_ground_indices": [0, 1],
        "rationale": "Fixture-authored candidate used only to exercise native validation.",
        "uncertainties": [],
    }


def _review_payload(
    case: dict[str, str], request: dict[str, Any]
) -> dict[str, Any]:
    candidate = case["candidate"]
    reference_value = case["reference"]
    decision = "retain" if candidate == reference_value and candidate in {"yes", "no"} else "reject"
    policy_ids = _citations(request, "policy_text")
    context_ids = _citations(request, "question") + _citations(request, "scenario")
    fact_assessments: dict[str, Any] = {}
    for row in request["fact_catalog"]:
        fact_assessments[row["fact_id"]] = {
            "status": "unknown" if reference_value == "undetermined" else "established_true",
            "effect": "answer_changes" if reference_value == "undetermined" else "answer_invariant",
            "reason": "Assess the code-owned source predicate independently of the candidate.",
            "evidence_ids": policy_ids + context_ids,
            "role": row.get("source_role") or "candidate_uncertainty",
            "exception_id": row.get("source_exception_id"),
            "source_fact_id": None,
            "correspondence": None,
        }
    if candidate == "no":
        branch_status = "supported" if reference_value == "no" else "unresolved"
        negative_branch: dict[str, Any] | None = {
            "status": branch_status,
            "route_kind": "direct_denial",
            "exception_id": None,
            "activation_fact_ids": [],
            "override_fact_ids": [],
            "reason": "Assess the fixture's independently stated direct eligibility result.",
            "evidence_ids": policy_ids + context_ids,
        }
        alternative_status = "covered"
    else:
        negative_branch = None
        alternative_status = "not_applicable"
    return {
        "decision": decision,
        "target_layer": {
            "status": "supported",
            "reason": "The review preserves the exact frozen individual-eligibility target.",
            "evidence_ids": policy_ids + context_ids,
        },
        "decisive_rule": {
            "status": "supported",
            "reason": "The synthetic policy rule is explicit in the frozen source.",
            "evidence_ids": policy_ids,
        },
        "reported_facts": {
            "status": "supported",
            "reason": "The fixture reviews only the facts literally present or absent in the frozen scenario.",
            "evidence_ids": context_ids,
        },
        "scope_interpretation": {
            "status": "supported",
            "reason": "No broader policy family or future outcome is substituted for the frozen target.",
            "evidence_ids": context_ids,
        },
        "applicability": {
            "claim_layer": "present_eligibility",
            "rule_existence": "not_required",
            "individual_applicability": reference_value,
            "successful_outcome": "not_required",
            "reason": "The code-owned diagnostic is individual present eligibility.",
            "evidence_ids": policy_ids + context_ids,
        },
        "fact_assessments": fact_assessments,
        "alternative_bases": {
            "status": alternative_status,
            "reason": "Negative candidates require explicit alternative-basis coverage."
            if candidate == "no"
            else "Alternative negative bases are not required for this affirmative candidate.",
            "evidence_ids": policy_ids,
        },
        "summary": "Provider-free transfer control under the frozen V3.5.2 contract.",
        "literal_target_truth": {
            "value": reference_value,
            "reason": "Fixture reference is evaluated independently of the candidate polarity.",
            "evidence_ids": policy_ids + context_ids,
        },
        "exception_assessments": {},
        "candidate_uncertainty_mappings": {},
        "decisive_negative_branch": negative_branch,
        "branch_materiality": {},
        "diagnostic_semantics": {
            "selected_diagnostic": "individual_applicability",
            "comparability": "comparable",
            "reason": "The selected diagnostic is the same individual eligibility proposition.",
            "evidence_ids": policy_ids + context_ids,
        },
    }


def _run_case(case: dict[str, str]) -> dict[str, Any]:
    target_request, bound = _freeze(case)
    interpretation_request, interpretation_binding = _bind_interpretation(target_request, bound)
    anchor_request, anchor = _bind_target_contract(target_request, bound)
    source_request, source = _bind_source(
        case, target_request, bound, anchor_request, anchor
    )
    pre_generation = {
        "target_sha256": bound["raw_sha256"],
        "target_contract_sha256": anchor["anchor_sha256"],
        "source_response_sha256": source["raw_sha256"],
        "claim_layer": anchor["anchor"]["claim_layer"],
        "temporal_basis": anchor["anchor"]["temporal_basis"],
        "target_time_text": anchor["anchor"]["target_time_text"],
        "target_scope": bound["target"]["scope"],
        "source_reference_ids": _citations(target_request, "policy_text")
        + _citations(target_request, "question")
        + _citations(target_request, "scenario"),
    }
    pre_generation["freeze_sha256"] = _digest(pre_generation)
    bundle = protocol.prepare_proposal_bundle(
        target_request,
        bound,
        interpretation_request,
        interpretation_binding,
        anchor_request,
        anchor,
        source_request,
        source,
        max_proposals=1,
    )
    proposal = protocol.validate_proposal(
        bundle,
        "original",
        _raw(_proposal_payload(bundle["requests"]["original"], case["candidate"])),
    )
    if proposal["status"] != "valid":
        raise ValueError(f"proposal fixture failed for {case['case_id']}: {proposal}")
    reviews: dict[str, tuple[dict[str, Any], dict[str, Any]]] = {}
    review_status = "not_requested"
    review_disposition = None
    released_answer = "abstain"
    blockers: list[str] = []
    if case["candidate"] in {"yes", "no"}:
        review_request = protocol.prepare_review_request(bundle, proposal)
        review = protocol.validate_review(
            bundle, review_request, _raw(_review_payload(case, review_request))
        )
        if review["status"] != "valid":
            raise ValueError(f"review fixture failed for {case['case_id']}: {review}")
        reviews["original"] = (review_request, review)
        review_status = review["status"]
        review_disposition = review["review_disposition"]
        released_answer = review["released_answer"]
        blockers = [row["blocker_id"] for row in review["blockers"]]
    resolved = protocol.resolve_lanes(bundle, {"original": proposal}, reviews)
    primary = resolved["original_target_primary"]
    if primary["answer"] != released_answer:
        raise ValueError(f"lane resolution disagrees with review for {case['case_id']}")
    expected = case["reference"] if case["reference"] in {"yes", "no"} else "abstain"
    wrong_release = released_answer in {"yes", "no"} and released_answer != expected
    return {
        "case_id": case["case_id"],
        "family": case["family"],
        "control": case["control"],
        "reference": case["reference"],
        "candidate": case["candidate"],
        "pre_generation_freeze": pre_generation,
        "proposal_status": proposal["status"],
        "review_status": review_status,
        "review_disposition": review_disposition,
        "released_answer": released_answer,
        "resolution_reason": next(
            row["resolution_reason"] for row in resolved["lanes"] if row["lane_id"] == "original"
        ),
        "blockers": blockers,
        "wrong_release": wrong_release,
        "operational_failure": bool(resolved["operational_failure_count"]),
    }


def run_controls() -> dict[str, Any]:
    rows = [_run_case(case) for case in CASES]
    metrics = {
        "enrolled_cases": len(rows),
        "distinct_policy_families": len({row["family"] for row in rows}),
        "correct_binary_retained": sum(
            row["control"] in {"correct_yes", "correct_no"}
            and row["released_answer"] == row["reference"]
            for row in rows
        ),
        "intentional_wrong_yes_rejected": sum(
            row["control"] == "intentional_wrong_yes" and row["released_answer"] == "abstain"
            for row in rows
        ),
        "intentional_wrong_no_rejected": sum(
            row["control"] == "intentional_wrong_no" and row["released_answer"] == "abstain"
            for row in rows
        ),
        "genuine_uncertain_controls_abstained": sum(
            row["control"] == "genuine_uncertainty" and row["released_answer"] == "abstain"
            for row in rows
        ),
        "generation_abstentions": sum(
            row["control"] == "generation_abstention" and row["released_answer"] == "abstain"
            for row in rows
        ),
        "reference_disputes": 0,
        "temporal_failures": 0,
        "review_losses": 0,
        "wrong_releases": sum(row["wrong_release"] for row in rows),
        "capture_failures": 0,
        "operational_failures": sum(row["operational_failure"] for row in rows),
    }
    return {
        "format": REPORT_FORMAT,
        "protocol": protocol.REVIEW_PROTOCOL,
        "evidence_kind": "provider_free_native_contract_transfer_control",
        "fixture_authored_proposals": True,
        "fixture_authored_reviews": True,
        "population_precision_evidence": False,
        "model_quality_evidence": False,
        "metrics": metrics,
        "cases": rows,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    report = run_controls()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
