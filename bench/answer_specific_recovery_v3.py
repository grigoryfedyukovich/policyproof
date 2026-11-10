"""Bounded recovery for valid first-pass abstentions in answer-specific V3.

The branch adds at most one scoped candidate call and, only for a binary candidate,
one independent V3 validation call. It never retries or rewrites the frozen first
pass. Recovery may only add a categorical answer after validation of that exact
claim; otherwise the original abstention remains visible.
"""

from __future__ import annotations

import copy
from typing import Any, Literal

from pydantic import Field

from bench import answer_specific_review as legacy
from bench import answer_specific_review_v3 as review
from bench.answer_specific_review import Record

RECOVERY_PROTOCOL = "answer-specific-abstention-recovery-v1"
VALIDATION_BUNDLE_FORMAT = "answer-specific-recovery-validation-bundle-v1"
RECOVERY_PROMPT = """Reconsider this exact valid first-pass abstention using the complete policy,
literal question and literal scenario. Seek a categorical answer only if the source supports
the same literal claim without assuming missing facts. Preserve answer mode, quantifier,
time, scope and conditions already resolved by the first pass. If the first pass left the
mode unresolved, any explicit condition used to scope a categorical answer must be stated
in the literal question and cited there. Do not turn route existence or permission to apply
into actual eligibility, likely success, approved outcome or guaranteed approval. Preserve
remaining uncertainty. If support remains insufficient, abstain. Return exactly one
schema-root RecoveryResponseV1 JSON object."""

QualificationKind = Literal[
    "literal_question_condition",
    "source_scope_caveat",
    "source_limitation",
]


class RecoveryQualification(Record):
    kind: QualificationKind
    text: str = Field(min_length=1)
    evidence_ids: tuple[str, ...] = Field(min_length=1)


class RecoveryResponseV1(Record):
    candidate: review.AnswerProposalV3
    qualifications: tuple[RecoveryQualification, ...] = ()


def _seal(body: dict[str, Any]) -> dict[str, Any]:
    value = copy.deepcopy(body)
    value["sha256"] = legacy.digest(body)
    return value


def prepare_recovery_request(
    proposal_request: dict[str, Any], initial_result: dict[str, Any]
) -> dict[str, Any]:
    """Prepare the single candidate-recovery call for a valid frozen abstention."""

    review.verify_proposal_request(proposal_request)
    review.verify_proposal_binding(proposal_request, initial_result)
    if initial_result.get("status") != "valid":
        raise ValueError("recovery requires a valid first-pass proposal")
    initial = initial_result["proposal"]
    if initial["answer"] != "abstain":
        raise ValueError("recovery is only available for a first-pass abstention")
    body = {
        "protocol": RECOVERY_PROTOCOL,
        "stage": "abstention_recovery_candidate",
        "prompt": RECOVERY_PROMPT,
        "public": copy.deepcopy(proposal_request["public"]),
        "semantic_target": copy.deepcopy(proposal_request["semantic_target"]),
        "source_snapshot_identity": proposal_request["source_snapshot_identity"],
        "proposal_request_sha256": proposal_request["request_sha256"],
        "proposal_raw_sha256": initial_result["raw_sha256"],
        "citation_catalog": copy.deepcopy(proposal_request["citation_catalog"]),
        "citation_catalog_sha256": proposal_request["citation_catalog_sha256"],
        "target_input_binding": copy.deepcopy(proposal_request["target_input_binding"]),
        "frozen_initial_abstention": copy.deepcopy(initial),
        "initial_claim_frame": review._claim_frame(initial),
        "recovery_contract": {
            "candidate_calls": 1,
            "validation_calls_if_binary": 1,
            "maximum_additional_calls": 2,
            "retries": 0,
        },
        "response_schema": RecoveryResponseV1.model_json_schema(),
    }
    return legacy._seal(body)


def verify_recovery_request(request: dict[str, Any]) -> None:
    if not isinstance(request, dict) or request.get("protocol") != RECOVERY_PROTOCOL:
        raise ValueError("not an answer-specific abstention-recovery request")
    try:
        proposal_request = review.prepare_proposal(
            request["public"],
            semantic_target=request["semantic_target"],
            source_snapshot_identity=request["source_snapshot_identity"],
        )
        if proposal_request["request_sha256"] != request["proposal_request_sha256"]:
            raise ValueError("initial proposal request identity changed")
        raw_semantic = copy.deepcopy(request["frozen_initial_abstention"])
        raw_semantic["grounds"] = [
            {key: value for key, value in item.items() if key != "component_id"}
            for item in raw_semantic["grounds"]
        ]
        raw_semantic["uncertainties"] = [
            {key: value for key, value in item.items() if key != "uncertainty_id"}
            for item in raw_semantic["uncertainties"]
        ]
        parsed = review.AnswerProposalV3.model_validate(raw_semantic)
        review._validate_proposal_semantics(proposal_request, parsed)
        initial = {
            "status": "valid",
            "request_sha256": request["proposal_request_sha256"],
            "citation_catalog_sha256": request["citation_catalog_sha256"],
            "raw_sha256": request["proposal_raw_sha256"],
            "proposal": review._bound_semantic(parsed),
        }
        rebuilt = prepare_recovery_request(proposal_request, initial)
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError("recovery request is incomplete or foreign") from error
    if rebuilt != request:
        raise ValueError("recovery request binding or reconstruction changed")


def _question_citations(request: dict[str, Any]) -> set[str]:
    return {
        item["citation_id"] for item in request["citation_catalog"] if item["source"] == "question"
    }


def _validate_recovery_semantics(request: dict[str, Any], response: RecoveryResponseV1) -> None:
    candidate = response.candidate
    proposal_request = review.prepare_proposal(
        request["public"],
        semantic_target=request["semantic_target"],
        source_snapshot_identity=request["source_snapshot_identity"],
    )
    review._validate_proposal_semantics(proposal_request, candidate)
    catalog = legacy._citation_map(request)
    question_ids = _question_citations(request)
    for qualification in response.qualifications:
        legacy._check_evidence(catalog, qualification.evidence_ids)
        if (
            qualification.kind == "literal_question_condition"
            and not set(qualification.evidence_ids) <= question_ids
        ):
            raise ValueError("literal-question condition must be cited to the question")

    if candidate.answer not in {"yes", "no"}:
        return
    if not (set(candidate.interpretation.evidence_ids) & question_ids):
        raise ValueError("binary recovery must cite the literal question in its interpretation")

    initial = request["frozen_initial_abstention"]
    initial_frame = review.ClaimFrame.model_validate(request["initial_claim_frame"])
    candidate_frame = review.ClaimFrame.model_validate(
        review._claim_frame(review._bound_semantic(candidate))
    )
    if initial_frame.answer_mode != "unresolved" and candidate_frame != initial_frame:
        raise ValueError("binary recovery changes a claim frame already resolved by the first pass")
    if (
        initial_frame.answer_mode != "unresolved"
        and candidate.interpretation.yes_means != initial["interpretation"]["yes_means"]
    ):
        raise ValueError("binary recovery changes the resolved literal YES proposition")

    condition_qualifications = {
        item.text for item in response.qualifications if item.kind == "literal_question_condition"
    }
    initial_conditions = set(initial["interpretation"].get("explicit_conditions", []))
    new_conditions = set(candidate.interpretation.explicit_conditions) - initial_conditions
    if not new_conditions <= condition_qualifications:
        raise ValueError("new recovery condition is not explicitly bound to the literal question")


def validate_recovery_candidate(request: dict[str, Any], raw_bytes: bytes) -> dict[str, Any]:
    verify_recovery_request(request)
    raw_sha256 = legacy._bytes_digest(raw_bytes) if isinstance(raw_bytes, bytes) else None
    base = {
        "request_sha256": request["request_sha256"],
        "proposal_request_sha256": request["proposal_request_sha256"],
        "proposal_raw_sha256": request["proposal_raw_sha256"],
        "raw_sha256": raw_sha256,
    }
    try:
        value = legacy._strict_json_object(raw_bytes, "recovery response")
        response = RecoveryResponseV1.model_validate(value)
        _validate_recovery_semantics(request, response)
    except (TypeError, ValueError) as error:
        return {
            **base,
            "status": "invalid",
            "operational_reason": "recovery_candidate_invalid",
            "error": str(error),
        }
    candidate = review._bound_semantic(response.candidate)
    return {
        **base,
        "status": "valid",
        "operational_reason": None,
        "candidate": candidate,
        "qualifications": [item.model_dump(mode="json") for item in response.qualifications],
    }


def _candidate_proposal_view(
    recovery_request: dict[str, Any], candidate_result: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, Any]]:
    proposal_request = review.prepare_proposal(
        recovery_request["public"],
        semantic_target=recovery_request["semantic_target"],
        source_snapshot_identity=recovery_request["source_snapshot_identity"],
    )
    bound = {
        "status": "valid",
        "request_sha256": proposal_request["request_sha256"],
        "citation_catalog_sha256": proposal_request["citation_catalog_sha256"],
        "raw_sha256": candidate_result["raw_sha256"],
        "proposal": copy.deepcopy(candidate_result["candidate"]),
    }
    return proposal_request, bound


def prepare_validation_bundle(
    recovery_request: dict[str, Any], candidate_result: dict[str, Any]
) -> dict[str, Any]:
    """Prepare the one independent validation call for an exact binary candidate."""

    verify_recovery_request(recovery_request)
    if candidate_result.get("status") != "valid":
        raise ValueError("validation requires a valid recovery candidate")
    if candidate_result.get("request_sha256") != recovery_request["request_sha256"]:
        raise ValueError("recovery candidate belongs to a different request")
    candidate = candidate_result["candidate"]
    if candidate["answer"] not in {"yes", "no"}:
        raise ValueError("an abstaining recovery candidate needs no validation call")
    proposal_request, bound = _candidate_proposal_view(recovery_request, candidate_result)
    challenge = review.prepare_challenge(proposal_request, bound)
    body = {
        "format": VALIDATION_BUNDLE_FORMAT,
        "recovery_request_sha256": recovery_request["request_sha256"],
        "recovery_raw_sha256": candidate_result["raw_sha256"],
        "candidate_answer": candidate["answer"],
        "challenge_request": challenge,
        "maximum_validation_calls": 1,
        "retries": 0,
    }
    return _seal(body)


def verify_validation_bundle(
    recovery_request: dict[str, Any], candidate_result: dict[str, Any], bundle: dict[str, Any]
) -> None:
    if not isinstance(bundle, dict) or bundle.get("format") != VALIDATION_BUNDLE_FORMAT:
        raise ValueError("not an answer-specific recovery validation bundle")
    try:
        rebuilt = prepare_validation_bundle(recovery_request, candidate_result)
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError("recovery validation bundle is incomplete or foreign") from error
    if rebuilt != bundle:
        raise ValueError("recovery validation bundle binding changed")


def validate_recovery_review(
    recovery_request: dict[str, Any],
    candidate_result: dict[str, Any],
    bundle: dict[str, Any],
    raw_bytes: bytes,
) -> dict[str, Any]:
    verify_validation_bundle(recovery_request, candidate_result, bundle)
    return review.validate_challenge(bundle["challenge_request"], raw_bytes)


def reduce_recovery(
    initial_result: dict[str, Any],
    candidate_result: dict[str, Any] | None,
    validation_result: dict[str, Any] | None,
) -> dict[str, Any]:
    """Combine the frozen abstention, one candidate, and at most one validation."""

    if (
        initial_result.get("status") != "valid"
        or initial_result.get("proposal", {}).get("answer") != "abstain"
    ):
        raise ValueError("recovery reducer requires the original valid abstention")
    candidate_answer = None
    final_answer = "abstain"
    reason = "recovery_missing"
    validation_decision = None
    if candidate_result is None:
        reason = "recovery_missing"
    elif candidate_result.get("status") != "valid":
        reason = "recovery_candidate_invalid"
    elif candidate_result.get("proposal_request_sha256") != initial_result.get(
        "request_sha256"
    ) or candidate_result.get("proposal_raw_sha256") != initial_result.get("raw_sha256"):
        reason = "recovery_parent_mismatch"
    else:
        candidate_answer = candidate_result["candidate"]["answer"]
        if candidate_answer == "abstain":
            reason = "recovery_still_abstain"
        elif validation_result is None:
            reason = "recovery_validation_missing"
        elif validation_result.get("status") != "valid":
            reason = "recovery_validation_invalid"
        else:
            proposal_view = {
                "status": "valid",
                "request_sha256": candidate_result["proposal_request_sha256"],
                "raw_sha256": candidate_result["raw_sha256"],
                "proposal": candidate_result["candidate"],
            }
            validation_decision = review.reduce_answer(proposal_view, validation_result)
            if validation_decision["empirical_answer"] in {"yes", "no"}:
                final_answer = validation_decision["empirical_answer"]
                reason = "recovered"
            else:
                reason = "recovery_not_validated"
    return {
        "initial_answer": "abstain",
        "candidate_answer": candidate_answer,
        "final_answer": final_answer,
        "recovered": final_answer in {"yes", "no"},
        "primary_reason": reason,
        "denominator_preserved": True,
        "initial_first_pass_preserved": True,
        "maximum_additional_calls": 2,
        "retries": 0,
        "validation_decision": validation_decision,
    }
