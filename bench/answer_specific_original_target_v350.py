"""Target-time/layer anchored answer generation and review (V3.5.0).

V3.4.9 remains byte-stable.  This cumulative successor binds the original lane
to a separately frozen target contract: claim layer is derived in code from the
literal target's answer mode, and temporal basis is explicitly classified as
attended/completed, cancelled scheduled, or unspecified before source
applicability authoring begins.
"""

from __future__ import annotations

import copy
from typing import Any, cast

from bench import answer_specific_applicability_qualification_v350 as anchored_applicability
from bench import answer_specific_interpretation_v34 as interpretation
from bench import answer_specific_original_target_v343 as scheduling
from bench import answer_specific_original_target_v346 as atomic
from bench import answer_specific_original_target_v349 as previous
from bench import answer_specific_policy_qualification_v32 as answers
from bench import answer_specific_review as legacy
from bench import answer_specific_review_v3 as review
from bench import answer_specific_target_contract_v350 as target_contract

PROTOCOL = previous.PROTOCOL
BUNDLE_FORMAT = "answer-specific-original-target-proposal-bundle-v3.5.0"
ORIGINAL_LANE_ID = previous.ORIGINAL_LANE_ID
REVIEW_PROTOCOL = "answer-specific-target-anchored-revalidation-v3.5.0"
REVIEW_FORMAT = REVIEW_PROTOCOL
RESOLUTION_FORMAT = "answer-specific-original-target-resolution-v3.5.0"
MATERIALITY_POLICY = "target-time-layer-anchor-v1"
DEFAULT_MAX_PROPOSALS = atomic.DEFAULT_MAX_PROPOSALS
MAX_PROPOSALS = atomic.MAX_PROPOSALS

PROPOSAL_PROMPT = (
    scheduling.PROPOSAL_PROMPT
    + """
For the original target lane, target_contract is code-owned. Preserve its exact
claim_layer and temporal_basis. Do not reinterpret unspecified temporal basis as
attended/completed or cancelled scheduled time, and do not swap the two explicit
bases. The target itself remains unchanged."""
)

REVIEW_PROMPT = (
    previous.REVIEW_PROMPT
    + """
The original target lane also carries a code-owned target_contract. Preserve the
exact claim_layer and temporal_basis. A temporal basis marked unspecified remains
unspecified; do not resolve it by silently selecting attended/completed hours or
cancelled scheduled hours. Review the frozen candidate against that exact target."""
)


def _original_source_conditions(
    target_request: dict[str, Any], applicability_binding: dict[str, Any]
) -> list[dict[str, Any]]:
    return atomic._atomic_original_source_conditions(target_request, applicability_binding)


def _proposal_request(
    *,
    target_request: dict[str, Any],
    bound_target: dict[str, Any],
    interpretation_request: dict[str, Any],
    interpretation_binding: dict[str, Any],
    lane_id: str,
    lane_kind: str,
    target: dict[str, Any],
    claim_layer: str,
    source_applicability_frame: dict[str, Any],
    source_facts: list[dict[str, Any]],
    ranking_metadata: dict[str, Any],
    reading_id: str | None,
    fit: str,
    target_anchor: dict[str, Any] | None,
) -> dict[str, Any]:
    return legacy._seal(
        {
            "protocol": PROTOCOL,
            "stage": "target_anchored_original_first_answer_generation",
            "prompt": PROPOSAL_PROMPT,
            "public": copy.deepcopy(target_request["public"]),
            "citation_catalog": copy.deepcopy(target_request["citation_catalog"]),
            "source_snapshot_identity": target_request["source_snapshot_identity"],
            "original_target_request_sha256": target_request["request_sha256"],
            "original_target_sha256": bound_target["target_sha256"],
            "interpretation_request_sha256": interpretation_request["request_sha256"],
            "interpretation_frame_sha256": interpretation_binding["frame_sha256"],
            "lane_id": lane_id,
            "lane_kind": lane_kind,
            "reading_id": reading_id,
            "fit": fit,
            "lane_literal_target": copy.deepcopy(target),
            "claim_layer": claim_layer,
            "target_contract": copy.deepcopy(target_anchor),
            "source_applicability_frame": copy.deepcopy(source_applicability_frame),
            "source_facts": copy.deepcopy(source_facts),
            "ranking_metadata": copy.deepcopy(ranking_metadata),
            "response_schema": answers.LiteralAnswer.model_json_schema(),
        }
    )


def prepare_proposal_bundle(
    target_request: dict[str, Any],
    bound_target: dict[str, Any],
    interpretation_request: dict[str, Any],
    interpretation_binding: dict[str, Any],
    anchor_request: dict[str, Any],
    anchor_binding: dict[str, Any],
    applicability_request: dict[str, Any],
    applicability_binding: dict[str, Any],
    *,
    max_proposals: int = DEFAULT_MAX_PROPOSALS,
) -> dict[str, Any]:
    if not isinstance(max_proposals, int) or isinstance(max_proposals, bool):
        raise ValueError("proposal budget must be an integer")
    if not 1 <= max_proposals <= MAX_PROPOSALS:
        raise ValueError(f"proposal budget must be between 1 and {MAX_PROPOSALS}")
    interpretation.verify_interpretation_binding(
        target_request, bound_target, interpretation_request, interpretation_binding
    )
    target_contract.verify_target_contract_binding(
        target_request, bound_target, anchor_request, anchor_binding
    )
    anchored_applicability.verify_applicability_binding(
        target_request,
        bound_target,
        anchor_request,
        anchor_binding,
        applicability_request,
        applicability_binding,
    )

    anchor = anchor_binding["anchor"]
    frame = interpretation_binding["frame"]
    original_frame = applicability_binding["frame"]
    if original_frame["claim_layer"] != anchor["claim_layer"]:
        raise ValueError("source frame changed the code-owned target claim layer")
    if original_frame["temporal_basis"] != anchor["temporal_basis"]:
        raise ValueError("source frame changed the frozen target temporal basis")

    original_request = _proposal_request(
        target_request=target_request,
        bound_target=bound_target,
        interpretation_request=interpretation_request,
        interpretation_binding=interpretation_binding,
        lane_id=ORIGINAL_LANE_ID,
        lane_kind="original_target",
        target=bound_target["target"],
        claim_layer=anchor["claim_layer"],
        target_anchor=anchor,
        source_applicability_frame=original_frame,
        source_facts=_original_source_conditions(target_request, applicability_binding)
        + scheduling._original_interpretation_facts(frame),
        ranking_metadata={
            "preference_status": frame["preference_status"],
            "preferred_reading_id": frame["preferred_reading_id"],
            "canonical_target_reserved": True,
        },
        reading_id=None,
        fit="original_target",
    )

    viable = [row for row in frame["readings"] if scheduling._viable(row)]
    covered_by_original = [row for row in viable if row["matches_original_target"]]
    alternatives = [row for row in viable if not row["matches_original_target"]]
    alternatives.sort(key=lambda row: (row["fit"] != "preferred_contextual", row["reading_id"]))
    scheduled = alternatives[: max_proposals - 1]
    unscheduled = alternatives[max_proposals - 1 :]

    requests: dict[str, dict[str, Any]] = {ORIGINAL_LANE_ID: original_request}
    for row in scheduled:
        visible = scheduling._reading_visible(row)
        claim_layer = scheduling._claim_layer_for_mode(row["proposition"]["answer_mode"])
        derived_frame = {
            "format": "answer-specific-reading-applicability-frame-v3.5.0",
            "claim_layer": claim_layer,
            "derivation": "answer_mode",
            "answer_mode": row["proposition"]["answer_mode"],
            "conditions": [],
            "exceptions": [],
        }
        requests[row["reading_id"]] = _proposal_request(
            target_request=target_request,
            bound_target=bound_target,
            interpretation_request=interpretation_request,
            interpretation_binding=interpretation_binding,
            lane_id=row["reading_id"],
            lane_kind="scoped_reading",
            target=row["proposition"],
            claim_layer=claim_layer,
            target_anchor=None,
            source_applicability_frame=derived_frame,
            source_facts=visible["missing_facts"],
            ranking_metadata=scheduling._reading_ranking(frame, row),
            reading_id=row["reading_id"],
            fit=row["fit"],
        )

    body = {
        "format": BUNDLE_FORMAT,
        "target_request": copy.deepcopy(target_request),
        "bound_target": copy.deepcopy(bound_target),
        "interpretation_request": copy.deepcopy(interpretation_request),
        "interpretation_binding": copy.deepcopy(interpretation_binding),
        "target_contract_request": copy.deepcopy(anchor_request),
        "target_contract_binding": copy.deepcopy(anchor_binding),
        "applicability_request": copy.deepcopy(applicability_request),
        "applicability_binding": copy.deepcopy(applicability_binding),
        "max_proposals": max_proposals,
        "requests": requests,
        "scheduled_lane_ids": list(requests),
        "scheduled_reading_ids": [row["reading_id"] for row in scheduled],
        "covered_by_original_target": [
            {
                "reading_id": row["reading_id"],
                "fit": row["fit"],
                "proposition": copy.deepcopy(row["proposition"]),
                "reason": "exact_original_target_already_reserved",
            }
            for row in covered_by_original
        ],
        "unscheduled_readings": [
            {**scheduling._reading_visible(row), "reason": "proposal_budget_exhausted"}
            for row in unscheduled
        ],
        "rejected_readings": [
            scheduling._reading_visible(row)
            for row in frame["readings"]
            if row["fit"] == "scope_mode_mismatch"
        ],
        "source_author_support_status": {
            row["reading_id"]: row["support_status"] for row in viable
        },
        "original_target_lane_reserved": True,
        "interpretation_overflow_is_case_fatal": False,
        "generation_requires_unique_preference": False,
        "generation_requires_source_definite": False,
        "atomic_source_conditions": True,
        "target_time_layer_anchored": True,
        "original_target_preserved": True,
        "same_target_repair": False,
    }
    return legacy._seal(body)


def verify_proposal_bundle(bundle: dict[str, Any]) -> None:
    try:
        if not isinstance(bundle, dict) or bundle.get("format") != BUNDLE_FORMAT:
            raise ValueError("foreign V3.5.0 proposal bundle")
        rebuilt = prepare_proposal_bundle(
            bundle["target_request"],
            bundle["bound_target"],
            bundle["interpretation_request"],
            bundle["interpretation_binding"],
            bundle["target_contract_request"],
            bundle["target_contract_binding"],
            bundle["applicability_request"],
            bundle["applicability_binding"],
            max_proposals=bundle["max_proposals"],
        )
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError("V3.5.0 proposal bundle is incomplete or foreign") from error
    if rebuilt != bundle:
        raise ValueError("V3.5.0 proposal bundle changed")


def _proposal_request_for(bundle: dict[str, Any], lane_id: str) -> dict[str, Any]:
    verify_proposal_bundle(bundle)
    try:
        return cast(dict[str, Any], bundle["requests"][lane_id])
    except KeyError as error:
        raise ValueError("lane is not scheduled for proposal generation") from error


def validate_proposal(bundle: dict[str, Any], lane_id: str, raw_bytes: bytes) -> dict[str, Any]:
    request = _proposal_request_for(bundle, lane_id)
    base = {
        "request_sha256": request["request_sha256"],
        "lane_id": lane_id,
        "raw_sha256": legacy._bytes_digest(raw_bytes) if isinstance(raw_bytes, bytes) else None,
        "raw_hex": raw_bytes.hex() if isinstance(raw_bytes, bytes) else None,
        "selected_target_sha256": legacy.digest(request["lane_literal_target"]),
    }
    try:
        value = legacy._strict_json_object(raw_bytes, "V3.5.0 lane answer response")
        authored = answers.LiteralAnswer.model_validate(value)
        target = copy.deepcopy(request["lane_literal_target"])
        target["evidence_ids"] = target.pop("question_evidence_ids")
        target.pop("context_evidence_ids")
        parsed = review.AnswerProposalV3.model_validate(
            {**authored.model_dump(mode="json"), "interpretation": target}
        )
        review._validate_proposal_semantics(scheduling._base_proposal_request(bundle), parsed)
    except (KeyError, TypeError, ValueError) as error:
        return {
            **base,
            "status": "invalid",
            "operational_reason": "v350_proposal_invalid",
            "error": str(error),
        }
    return {
        **base,
        "status": "valid",
        "operational_reason": None,
        "wire_answer": authored.model_dump(mode="json"),
        "native_parent": {
            "status": "valid",
            "operational_reason": None,
            "request_sha256": scheduling._base_proposal_request(bundle)["request_sha256"],
            "citation_catalog_sha256": scheduling._base_proposal_request(bundle)[
                "citation_catalog_sha256"
            ],
            "raw_sha256": base["raw_sha256"],
            "proposal": review._bound_semantic(parsed),
        },
        "selected_target_derived_in_code": True,
        "target_contract_sha256": bundle["target_contract_binding"]["anchor_sha256"]
        if lane_id == ORIGINAL_LANE_ID
        else None,
        "semantic_truth_verified": False,
        "publication_authority": "none",
    }


def record_missing_proposal(bundle: dict[str, Any], lane_id: str) -> dict[str, Any]:
    request = _proposal_request_for(bundle, lane_id)
    return {
        "request_sha256": request["request_sha256"],
        "lane_id": lane_id,
        "raw_sha256": None,
        "raw_hex": None,
        "selected_target_sha256": legacy.digest(request["lane_literal_target"]),
        "status": "missing",
        "operational_reason": "v350_proposal_missing",
    }


def verify_proposal_result(bundle: dict[str, Any], lane_id: str, result: dict[str, Any]) -> None:
    request = _proposal_request_for(bundle, lane_id)
    if isinstance(result, dict) and result.get("status") == "missing":
        if result != record_missing_proposal(bundle, lane_id):
            raise ValueError("missing V3.5.0 proposal result changed")
        return
    if (
        not isinstance(result, dict)
        or result.get("lane_id") != lane_id
        or result.get("request_sha256") != request["request_sha256"]
        or not isinstance(result.get("raw_hex"), str)
    ):
        raise ValueError("V3.5.0 proposal result is invalid or foreign")
    try:
        rebuilt = validate_proposal(bundle, lane_id, bytes.fromhex(result["raw_hex"]))
    except (TypeError, ValueError) as error:
        raise ValueError("V3.5.0 proposal result bytes are invalid") from error
    if rebuilt != result:
        raise ValueError("V3.5.0 proposal result changed")


def prepare_review_request(
    bundle: dict[str, Any], proposal_result: dict[str, Any]
) -> dict[str, Any]:
    lane_id = cast(str, proposal_result.get("lane_id"))
    verify_proposal_result(bundle, lane_id, proposal_result)
    if proposal_result["status"] != "valid":
        raise ValueError("invalid proposal cannot be independently revalidated")
    candidate = proposal_result["wire_answer"]
    if candidate["answer"] not in {"yes", "no"}:
        raise ValueError("model abstention does not receive binary revalidation")
    proposal_request = _proposal_request_for(bundle, lane_id)
    facts = atomic._review_facts(proposal_request, candidate)
    return legacy._seal(
        {
            "protocol": REVIEW_PROTOCOL,
            "stage": "target_anchored_clear_diagnostics_revalidation",
            "materiality_policy": MATERIALITY_POLICY,
            "prompt": REVIEW_PROMPT,
            "public": copy.deepcopy(proposal_request["public"]),
            "citation_catalog": copy.deepcopy(proposal_request["citation_catalog"]),
            "source_snapshot_identity": proposal_request["source_snapshot_identity"],
            "proposal_request_sha256": proposal_request["request_sha256"],
            "proposal_raw_sha256": proposal_result["raw_sha256"],
            "candidate_sha256": legacy.digest(candidate),
            "lane_id": lane_id,
            "lane_kind": proposal_request["lane_kind"],
            "reading_id": proposal_request["reading_id"],
            "lane_literal_target": copy.deepcopy(proposal_request["lane_literal_target"]),
            "claim_layer": proposal_request["claim_layer"],
            "target_contract": copy.deepcopy(proposal_request["target_contract"]),
            "source_applicability_frame": copy.deepcopy(
                proposal_request["source_applicability_frame"]
            ),
            "fact_catalog": copy.deepcopy(facts),
            "frozen_candidate": copy.deepcopy(candidate),
            "response_schema": previous._review_schema(
                facts,
                proposal_request["citation_catalog"],
                candidate["answer"],
                proposal_request["claim_layer"],
            ),
        }
    )


def verify_review_request(bundle: dict[str, Any], request: dict[str, Any]) -> None:
    if not isinstance(request, dict) or request.get("protocol") != REVIEW_PROTOCOL:
        raise ValueError("not a V3.5.0 target-anchored review request")
    if request.get("materiality_policy") != MATERIALITY_POLICY:
        raise ValueError("V3.5.0 materiality policy changed")
    lane_id = request.get("lane_id")
    if not isinstance(lane_id, str):
        raise ValueError("V3.5.0 review lacks lane identity")
    proposal_request = _proposal_request_for(bundle, lane_id)
    candidate = copy.deepcopy(request.get("frozen_candidate"))
    if not isinstance(candidate, dict) or candidate.get("answer") not in {"yes", "no"}:
        raise ValueError("V3.5.0 review carries malformed candidate")
    facts = atomic._review_facts(proposal_request, candidate)
    expected = legacy._seal(
        {
            "protocol": REVIEW_PROTOCOL,
            "stage": "target_anchored_clear_diagnostics_revalidation",
            "materiality_policy": MATERIALITY_POLICY,
            "prompt": REVIEW_PROMPT,
            "public": copy.deepcopy(proposal_request["public"]),
            "citation_catalog": copy.deepcopy(proposal_request["citation_catalog"]),
            "source_snapshot_identity": proposal_request["source_snapshot_identity"],
            "proposal_request_sha256": proposal_request["request_sha256"],
            "proposal_raw_sha256": request["proposal_raw_sha256"],
            "candidate_sha256": legacy.digest(candidate),
            "lane_id": lane_id,
            "lane_kind": proposal_request["lane_kind"],
            "reading_id": proposal_request["reading_id"],
            "lane_literal_target": copy.deepcopy(proposal_request["lane_literal_target"]),
            "claim_layer": proposal_request["claim_layer"],
            "target_contract": copy.deepcopy(proposal_request["target_contract"]),
            "source_applicability_frame": copy.deepcopy(
                proposal_request["source_applicability_frame"]
            ),
            "fact_catalog": copy.deepcopy(facts),
            "frozen_candidate": candidate,
            "response_schema": previous._review_schema(
                facts,
                proposal_request["citation_catalog"],
                candidate["answer"],
                proposal_request["claim_layer"],
            ),
        }
    )
    if expected != request:
        raise ValueError("V3.5.0 review request binding or reconstruction changed")
    if lane_id == ORIGINAL_LANE_ID:
        contract = request["target_contract"]
        if not isinstance(contract, dict):
            raise ValueError("original lane lost its target contract")
        if contract["claim_layer"] != request["claim_layer"]:
            raise ValueError("original lane claim layer differs from target contract")
        if contract["target_time_text"] != request["lane_literal_target"]["time"]:
            raise ValueError("original lane time text differs from target contract")


def _base_review_result(request: dict[str, Any], raw_bytes: bytes) -> dict[str, Any]:
    return {
        "format": REVIEW_FORMAT,
        "request_sha256": request["request_sha256"],
        "proposal_request_sha256": request["proposal_request_sha256"],
        "proposal_raw_sha256": request["proposal_raw_sha256"],
        "lane_id": request["lane_id"],
        "raw_sha256": legacy._bytes_digest(raw_bytes) if isinstance(raw_bytes, bytes) else None,
        "raw_hex": raw_bytes.hex() if isinstance(raw_bytes, bytes) else None,
    }


def validate_review(
    bundle: dict[str, Any], request: dict[str, Any], raw_bytes: bytes
) -> dict[str, Any]:
    verify_review_request(bundle, request)
    base = _base_review_result(request, raw_bytes)
    try:
        value = legacy._strict_json_object(raw_bytes, "V3.5.0 target-anchored review response")
        reply = previous.ClearDiagnosticLiteralTruthRevalidation.model_validate(value)
    except (TypeError, ValueError) as error:
        return {
            **base,
            "status": "invalid",
            "operational_reason": "v350_schema_invalid",
            "error": str(error),
            "blockers": [previous._blocker("schema.response", "schema_error", str(error))],
        }
    try:
        previous._validate_structural_semantics(request, reply)
        previous.previous.previous._validate_mappings(request, reply)
        previous.previous._validate_branch_fields(request, reply)
    except (TypeError, ValueError) as error:
        return {
            **base,
            "status": "invalid",
            "operational_reason": "v350_contract_invalid",
            "error": str(error),
            "blockers": [previous._blocker("contract.semantic", "contract_error", str(error))],
        }
    blockers = previous._collect_blockers(request, reply)
    relation = previous._mechanical_relation(reply)
    diagnostics = {
        "selected_diagnostic": reply.diagnostic_semantics.selected_diagnostic,
        "semantic_comparability": reply.diagnostic_semantics.comparability,
        "mechanical_value_relation": relation,
        "selected_diagnostic_value": previous._selected_value(reply),
        "literal_target_truth": reply.literal_target_truth.value,
        "target_temporal_basis": request.get("target_contract", {}).get("temporal_basis")
        if request["lane_id"] == ORIGINAL_LANE_ID
        else None,
    }
    if reply.decision == "retain" and blockers:
        return {
            **base,
            "status": "invalid",
            "operational_reason": "v350_gate_inconsistency",
            "error": "retain conflicts with structured native blockers",
            "diagnostics": diagnostics,
            "blockers": blockers
            + [
                previous._blocker(
                    "decision.retain_conflict",
                    "gate_inconsistency",
                    "Reviewer requested retain while native blockers remain.",
                )
            ],
        }
    if reply.decision == "reject" and not blockers:
        return {
            **base,
            "status": "invalid",
            "operational_reason": "v350_gate_inconsistency",
            "error": "reject has no structured native blocker",
            "diagnostics": diagnostics,
            "blockers": [
                previous._blocker(
                    "decision.reject_without_blocker",
                    "gate_inconsistency",
                    "Reviewer requested reject without a native blocker.",
                )
            ],
        }
    released = request["frozen_candidate"]["answer"] if reply.decision == "retain" else "abstain"
    return {
        **base,
        "status": "valid",
        "operational_reason": None,
        "review": reply.model_dump(mode="json"),
        "review_disposition": reply.decision,
        "released_answer": released,
        "diagnostics": diagnostics,
        "blockers": blockers,
        "replacement_answer_allowed": False,
        "semantic_truth_verified": False,
        "publication_authority": "none",
    }


def verify_review_result(
    bundle: dict[str, Any], request: dict[str, Any], result: dict[str, Any]
) -> None:
    verify_review_request(bundle, request)
    if (
        not isinstance(result, dict)
        or result.get("lane_id") != request["lane_id"]
        or result.get("request_sha256") != request["request_sha256"]
        or not isinstance(result.get("raw_hex"), str)
    ):
        raise ValueError("V3.5.0 review result is invalid or foreign")
    try:
        rebuilt = validate_review(bundle, request, bytes.fromhex(result["raw_hex"]))
    except (TypeError, ValueError) as error:
        raise ValueError("V3.5.0 review result bytes are invalid") from error
    if rebuilt != result:
        raise ValueError("V3.5.0 review result changed")


def resolve_lanes(
    bundle: dict[str, Any],
    proposal_results: dict[str, dict[str, Any]],
    review_results: dict[str, tuple[dict[str, Any], dict[str, Any]]],
) -> dict[str, Any]:
    verify_proposal_bundle(bundle)
    expected = list(bundle["requests"])
    if set(proposal_results) != set(expected):
        raise ValueError("proposal results must cover exactly the scheduled lanes")
    if set(review_results) - set(expected):
        raise ValueError("review result contains an unscheduled lane")
    rows: list[dict[str, Any]] = []
    for lane_id in expected:
        request = bundle["requests"][lane_id]
        proposal = proposal_results[lane_id]
        verify_proposal_result(bundle, lane_id, proposal)
        candidate = (
            proposal.get("wire_answer", {}).get("answer") if proposal["status"] == "valid" else None
        )
        if lane_id in review_results:
            if candidate not in {"yes", "no"}:
                raise ValueError("review supplied for a nonbinary or invalid proposal")
            if review_results[lane_id][0] != prepare_review_request(bundle, proposal):
                raise ValueError("review does not belong to the exact proposal response")
        resolved = "abstain"
        review_state = "not_requested"
        operational_failure = False
        if proposal["status"] != "valid":
            reason = "proposal_operational_failure"
            operational_failure = True
        elif candidate == "abstain":
            reason = "model_abstention"
        elif lane_id not in review_results:
            reason = "review_operational_failure"
            review_state = "missing"
            operational_failure = True
        else:
            review_request, review_result = review_results[lane_id]
            verify_review_result(bundle, review_request, review_result)
            review_state = review_result["status"]
            if review_result["status"] != "valid":
                reason = "review_operational_failure"
                operational_failure = True
            elif review_result["review_disposition"] == "reject":
                reason = "independent_review_rejected"
                review_state = "rejected"
            else:
                resolved = cast(str, candidate)
                reason = "independent_review_retained"
                review_state = "retained"
        rows.append(
            {
                "lane_id": lane_id,
                "lane_kind": request["lane_kind"],
                "reading_id": request["reading_id"],
                "fit": request["fit"],
                "proposition": copy.deepcopy(request["lane_literal_target"]),
                "matches_original_target": request["lane_kind"] == "original_target",
                "claim_layer": request["claim_layer"],
                "temporal_basis": request.get("target_contract", {}).get("temporal_basis")
                if request["lane_kind"] == "original_target"
                else None,
                "proposal_status": proposal["status"],
                "candidate_answer": candidate,
                "review_state": review_state,
                "resolved_answer": resolved,
                "resolution_reason": reason,
                "operational_failure": operational_failure,
            }
        )
    original = next(row for row in rows if row["lane_id"] == ORIGINAL_LANE_ID)
    if original["resolved_answer"] in {"yes", "no"}:
        primary = {
            "answer": original["resolved_answer"],
            "status": "binary",
            "lane_id": ORIGINAL_LANE_ID,
            "scope": original["proposition"]["scope"],
            "matches_original_target": True,
            "scope_changed": False,
            "reason": "exact_original_target_independently_retained",
        }
    else:
        primary = {
            "answer": None if original["operational_failure"] else "abstain",
            "status": "operational_failure"
            if original["operational_failure"]
            else "model_abstention"
            if original["resolution_reason"] == "model_abstention"
            else "review_rejected",
            "lane_id": ORIGINAL_LANE_ID,
            "scope": original["proposition"]["scope"],
            "matches_original_target": True,
            "scope_changed": False,
            "reason": "exact_original_target_not_independently_retained",
        }
    scoped = [row for row in rows if row["lane_kind"] == "scoped_reading"]
    binary_scoped = [row for row in scoped if row["resolved_answer"] in {"yes", "no"}]
    full_frame = bundle["interpretation_binding"]["frame"]
    ambiguity_visible = (
        len([row for row in full_frame["readings"] if scheduling._viable(row)]) > 1
        or full_frame["preference_status"] != "unique_preference"
    )
    whole = (
        "original_target_resolved"
        if primary["status"] == "binary"
        else "scoped_answers_with_original_unresolved"
        if binary_scoped
        else "unresolved"
    )
    return legacy._seal(
        {
            "format": RESOLUTION_FORMAT,
            "proposal_bundle_sha256": bundle["request_sha256"],
            "lanes": rows,
            "resolved_scoped_readings": [
                {
                    "reading_id": row["reading_id"],
                    "answer": row["resolved_answer"],
                    "scope": row["proposition"]["scope"],
                }
                for row in binary_scoped
            ],
            "covered_by_original_target": copy.deepcopy(bundle["covered_by_original_target"]),
            "unscheduled_readings": copy.deepcopy(bundle["unscheduled_readings"]),
            "rejected_readings": copy.deepcopy(bundle["rejected_readings"]),
            "original_target_primary": primary,
            "empirical_primary": copy.deepcopy(primary),
            "validated_binary_lane_count": sum(
                row["resolved_answer"] in {"yes", "no"} for row in rows
            ),
            "validated_binary_scoped_count": len(binary_scoped),
            "scheduled_lane_count": len(rows),
            "capacity_limited_reading_count": len(bundle["unscheduled_readings"]),
            "operational_failure_count": sum(row["operational_failure"] for row in rows),
            "interpretation_ambiguity_visible": ambiguity_visible,
            "whole_question_disposition": whole,
            "target_time_layer_anchored": True,
            "original_target_preserved": True,
            "same_target_repair": False,
        }
    )
