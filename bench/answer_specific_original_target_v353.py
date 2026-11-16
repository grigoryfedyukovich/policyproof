"""Review-contract presentation for uncertainty mappings (V3.5.3).

This opt-in successor to V3.5.2 changes only the model-visible review contract.
Native truth, materiality, source-identity and retain-or-abstain checks stay strict.
Earlier protocols and raw replies are never adapted or re-scored.
"""

from __future__ import annotations

import copy
from typing import Any, cast

from bench import answer_specific_original_target_v346 as atomic
from bench import answer_specific_original_target_v347 as compound
from bench import answer_specific_original_target_v349 as diagnostic
from bench import answer_specific_original_target_v350 as anchored
from bench import answer_specific_original_target_v351 as previous
from bench import answer_specific_review as legacy

PROTOCOL = previous.PROTOCOL
BUNDLE_FORMAT = previous.BUNDLE_FORMAT
ORIGINAL_LANE_ID = previous.ORIGINAL_LANE_ID
REVIEW_PROTOCOL = "answer-specific-uncertainty-contract-revalidation-v3.5.3"
REVIEW_FORMAT = REVIEW_PROTOCOL
RESOLUTION_FORMAT = "answer-specific-original-target-resolution-v3.5.3"
MATERIALITY_POLICY = "uncertainty-contract-presentation-v1"
prepare_proposal_bundle = previous.prepare_proposal_bundle
verify_proposal_bundle = previous.verify_proposal_bundle
validate_proposal = previous.validate_proposal
verify_proposal_result = previous.verify_proposal_result
record_missing_proposal = previous.record_missing_proposal
_proposal_request_for = anchored._proposal_request_for
ReviewerCodeOwnedNARevalidation = previous.ReviewerCodeOwnedNARevalidation
_check_raw_override_ownership = previous._check_raw_override_ownership
_canonicalize_reply = previous._canonicalize_reply
_validate_structural_semantics = previous._validate_structural_semantics

REVIEW_PROMPT = (
    previous.REVIEW_PROMPT
    + """
This version makes the existing uncertainty-mapping contract explicit. Preserve every still-
unreported candidate fact in fact_assessments and candidate_uncertainty_mappings, even when you
independently find that uncertainty answer-invariant. Never omit an uncertainty merely to obtain
retain. Labels such as answer_invariant or retain do not override native blockers.

Keep an atomic fact's truth status separate from the truth status of any expression containing it.
For example, if one conjunct is unknown and another conjunct is established false, the conjunction
is established false while the unknown conjunct remains unknown. Do not relabel the atomic fact
false. A supported_complete exception mapping claims equivalence to the WHOLE code-owned activation
expression, so the candidate assessment's status must equal that expression's aggregate status.

If an atomic candidate uncertainty corresponds only to one part of an inactive exception and no
supported whole-expression correspondence exists, use a truthful non-complete representation
(partial, unsupported/unmapped, or unresolved as appropriate). Preserve the atomic unknown, assess
every code-owned source activator independently, and assess the candidate's own materiality. Do not
force that atomic uncertainty to stand for the complete conjunction. Do not hide it because another
conjunct makes the exception inactive.

For status partial, residual_uncertainty is REQUIRED and must be a nonempty explanation of what is
still unreported or unmatched. A candidate uncertainty may span several ordinary prerequisites.
Keep each source prerequisite independently assessed, use a truthful non-complete mapping with the
residual explanation, assess the candidate independently, and, for a NO candidate, establish the
decisive negative branch and branch materiality through the existing fields. A partial ordinary
mapping inherits no exception materiality. Do not manufacture supported_complete ordinary compound
delegation merely because the unresolved prerequisites are answer-invariant under an independent
denial.

A supported_complete ordinary mapping remains only an exact atomic identity: mapping_kind atomic,
operator single, exactly one ordinary_prerequisite or other_substantive_condition source fact,
exception_id null, residual_uncertainty null, and policy plus context evidence. Candidate status AND
effect must match that one source fact. Such identity NEVER relaxes materiality. A supported_complete
exception mapping instead names exactly one exception and its exact full activation expression
(single or all_of), with no omissions, substitutions, or residual uncertainty. Only that existing
narrow exception rule may delegate materiality.

Keep literal-target truth, source/context citations, exact activation and override sets,
alternative-basis checks, and independent negative-branch witnesses mandatory. Missing activation
evidence is not predicate-specific falsehood. A requested permission or grant is not a granted one.
Return exactly the current response schema and preserve all code-owned target, scope, time, N/A and
source-role fields.
"""
)


def _review_schema(
    facts: list[dict[str, Any]], catalog: list[dict[str, Any]], candidate: str, claim_layer: str
) -> dict[str, Any]:
    schema = previous._review_schema(facts, catalog, candidate, claim_layer)
    ordinary = [
        r["fact_id"]
        for r in facts
        if r.get("origin") == "source_applicability_condition"
        and r.get("source_exception_id") is None
        and r.get("source_role") in {"ordinary_prerequisite", "other_substantive_condition"}
    ]
    alternatives = []
    if ordinary:
        alternatives.append(
            {
                "properties": {
                    "mapping_kind": {"const": "atomic"},
                    "operator": {"const": "single"},
                    "exception_id": {"type": "null"},
                    "source_fact_ids": {
                        "type": "array",
                        "minItems": 1,
                        "maxItems": 1,
                        "items": {"enum": ordinary},
                    },
                },
                "required": ["mapping_kind", "operator", "source_fact_ids"],
            }
        )
    exception_ids = sorted(
        {r["source_exception_id"] for r in facts if r.get("source_exception_id") is not None}
    )
    for eid in exception_ids:
        ids = [
            r["fact_id"]
            for r in facts
            if r.get("source_exception_id") == eid
            and r.get("source_role") == "exception_activation"
        ]
        alternatives.append(
            {
                "properties": {
                    "exception_id": {"const": eid},
                    "mapping_kind": {"const": "atomic" if len(ids) == 1 else "compound"},
                    "operator": {"const": "single" if len(ids) == 1 else "all_of"},
                    "source_fact_ids": {
                        "type": "array",
                        "minItems": len(ids),
                        "maxItems": len(ids),
                        "uniqueItems": True,
                        "items": {"enum": ids},
                        "allOf": [{"contains": {"const": fid}} for fid in ids],
                    },
                },
                "required": ["exception_id", "mapping_kind", "operator", "source_fact_ids"],
            }
        )
    mapping = schema["$defs"]["CandidateUncertaintyMapping"]
    # Mirror the inherited wire model's shape validator even for non-complete
    # mappings. Defaults remain valid for an unmapped expression only.
    mapping["oneOf"] = [
        {
            "properties": {
                "mapping_kind": {"const": "unmapped"},
                "source_fact_ids": {"maxItems": 0},
                "operator": {"const": "none"},
                "exception_id": {"type": "null"},
                "status": {"enum": ["partial", "unsupported", "unresolved"]},
            },
        },
        {
            "properties": {
                "mapping_kind": {"const": "atomic"},
                "source_fact_ids": {"minItems": 1, "maxItems": 1},
                "operator": {"const": "single"},
            },
            "required": ["source_fact_ids", "operator"],
        },
        {
            "properties": {
                "mapping_kind": {"const": "compound"},
                "source_fact_ids": {"minItems": 2},
                "operator": {"enum": ["all_of", "any_of"]},
            },
            "required": ["source_fact_ids", "operator"],
        },
    ]
    mapping.setdefault("allOf", []).extend(
        [
            {
                "if": {
                    "properties": {"status": {"const": "supported_complete"}},
                    "required": ["status"],
                },
                "then": {
                    "allOf": [
                        {"oneOf": alternatives} if alternatives else False,
                        {"properties": {"residual_uncertainty": {"type": "null"}}},
                    ]
                },
            },
            {
                "if": {
                    "properties": {"status": {"const": "partial"}},
                    "required": ["status"],
                },
                "then": {
                    "properties": {"residual_uncertainty": {"type": "string", "minLength": 1}},
                    "required": ["residual_uncertainty"],
                },
            },
        ]
    )
    return schema


def _validate_mappings(
    request: dict[str, Any], reply: diagnostic.ClearDiagnosticLiteralTruthRevalidation
) -> None:
    candidates = {
        r["fact_id"] for r in request["fact_catalog"] if r["origin"] == "candidate_uncertainty"
    }
    if set(reply.candidate_uncertainty_mappings) != candidates:
        raise ValueError(
            "candidate uncertainty mappings must cover exactly candidate uncertainties"
        )
    rows = compound._source_rows(request)
    for candidate_id, mapping in reply.candidate_uncertainty_mappings.items():
        item = reply.fact_assessments[candidate_id]
        if item.source_fact_id is not None or item.correspondence is not None:
            raise ValueError("typed mapping must not use legacy correspondence fields")
        if any(fid not in rows for fid in mapping.source_fact_ids):
            raise ValueError("mapping names a non-source fact")
        atomic._require_policy(request, mapping.evidence_ids, "source correspondence")
        atomic._require_context(request, mapping.evidence_ids, "source correspondence")
        if mapping.exception_id is not None:
            related = [rows[fid] for fid in mapping.source_fact_ids]
            if any(r.get("source_exception_id") != mapping.exception_id for r in related):
                raise ValueError("mapping mixes exception identities")
            if any(r.get("source_role") != "exception_activation" for r in related):
                raise ValueError(
                    "exception correspondence cannot substitute ordinary/override facts"
                )
        if mapping.status != "supported_complete":
            continue
        if mapping.exception_id is None:
            if (
                mapping.mapping_kind != "atomic"
                or mapping.operator != "single"
                or len(mapping.source_fact_ids) != 1
            ):
                raise ValueError("ordinary identity requires exactly one atomic source fact")
            row = rows[mapping.source_fact_ids[0]]
            if row.get("source_exception_id") is not None or row.get("source_role") not in {
                "ordinary_prerequisite",
                "other_substantive_condition",
            }:
                raise ValueError("ordinary identity cannot borrow exception activation/override")
            source = reply.fact_assessments[row["fact_id"]]
            if item.status != source.status or item.effect != source.effect:
                raise ValueError("ordinary identity has inconsistent status/materiality")
        else:
            expected = compound._exception_activation_ids(request, mapping.exception_id)
            if set(mapping.source_fact_ids) != expected:
                raise ValueError("complete correspondence omits or adds activation predicates")
            if mapping.operator != ("single" if len(expected) == 1 else "all_of"):
                raise ValueError("complete correspondence changes activation AND/OR structure")
            if item.status != compound._expression_status(mapping, reply.fact_assessments):
                raise ValueError("complete correspondence disagrees with mapped expression status")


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
            "stage": "uncertainty_contract_revalidation",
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
            "response_schema": _review_schema(
                facts,
                proposal_request["citation_catalog"],
                candidate["answer"],
                proposal_request["claim_layer"],
            ),
        }
    )


def verify_review_request(bundle: dict[str, Any], request: dict[str, Any]) -> None:
    if not isinstance(request, dict) or request.get("protocol") != REVIEW_PROTOCOL:
        raise ValueError("not a V3.5.3 uncertainty-contract review request")
    if request.get("materiality_policy") != MATERIALITY_POLICY:
        raise ValueError("V3.5.3 materiality policy changed")
    lane_id = request.get("lane_id")
    if not isinstance(lane_id, str):
        raise ValueError("V3.5.3 review lacks lane identity")
    proposal_request = _proposal_request_for(bundle, lane_id)
    candidate = copy.deepcopy(request.get("frozen_candidate"))
    if not isinstance(candidate, dict) or candidate.get("answer") not in {"yes", "no"}:
        raise ValueError("V3.5.3 review carries malformed candidate")
    facts = atomic._review_facts(proposal_request, candidate)
    expected = legacy._seal(
        {
            "protocol": REVIEW_PROTOCOL,
            "stage": "uncertainty_contract_revalidation",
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
            "response_schema": _review_schema(
                facts,
                proposal_request["citation_catalog"],
                candidate["answer"],
                proposal_request["claim_layer"],
            ),
        }
    )
    if expected != request:
        raise ValueError("V3.5.3 review request binding or reconstruction changed")
    if lane_id == ORIGINAL_LANE_ID:
        contract = request["target_contract"]
        if not isinstance(contract, dict):
            raise ValueError("original lane lost its target contract")
        if contract["claim_layer"] != request["claim_layer"]:
            raise ValueError("original lane claim layer differs from target contract")
        if contract["target_time_text"] != request["lane_literal_target"]["time"]:
            raise ValueError("original lane time text differs from target contract")


def _base_result(request: dict[str, Any], raw_bytes: bytes) -> dict[str, Any]:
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
    base = _base_result(request, raw_bytes)
    try:
        value = legacy._strict_json_object(raw_bytes, "V3.5.3 uncertainty-contract response")
        _check_raw_override_ownership(request, value)
        raw_reply = ReviewerCodeOwnedNARevalidation.model_validate(value)
        reply, derived_ids = _canonicalize_reply(request, raw_reply)
    except (TypeError, ValueError) as error:
        return {
            **base,
            "status": "invalid",
            "operational_reason": "v353_schema_invalid",
            "error": str(error),
            "blockers": [diagnostic._blocker("schema.response", "schema_error", str(error))],
        }
    try:
        _validate_structural_semantics(request, reply)
        _validate_mappings(request, reply)
        diagnostic.previous._validate_branch_fields(request, reply)
    except (TypeError, ValueError) as error:
        return {
            **base,
            "status": "invalid",
            "operational_reason": "v353_contract_invalid",
            "error": str(error),
            "blockers": [diagnostic._blocker("contract.semantic", "contract_error", str(error))],
        }
    blockers = diagnostic._collect_blockers(request, reply)
    relation = diagnostic._mechanical_relation(reply)
    diagnostics = {
        "selected_diagnostic": reply.diagnostic_semantics.selected_diagnostic,
        "semantic_comparability": reply.diagnostic_semantics.comparability,
        "mechanical_value_relation": relation,
        "selected_diagnostic_value": diagnostic._selected_value(reply),
        "literal_target_truth": reply.literal_target_truth.value,
        "target_temporal_basis": request.get("target_contract", {}).get("temporal_basis")
        if request["lane_id"] == ORIGINAL_LANE_ID
        else None,
        "code_owned_not_applicable_overrides": derived_ids,
    }
    if reply.decision == "retain" and blockers:
        return {
            **base,
            "status": "invalid",
            "operational_reason": "v353_gate_inconsistency",
            "error": "retain conflicts with structured native blockers",
            "diagnostics": diagnostics,
            "blockers": blockers
            + [
                diagnostic._blocker(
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
            "operational_reason": "v353_gate_inconsistency",
            "error": "reject has no structured native blocker",
            "diagnostics": diagnostics,
            "blockers": [
                diagnostic._blocker(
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
        raise ValueError("V3.5.3 review result is invalid or foreign")
    try:
        rebuilt = validate_review(bundle, request, bytes.fromhex(result["raw_hex"]))
    except (TypeError, ValueError) as error:
        raise ValueError("V3.5.3 review result bytes are invalid") from error
    if rebuilt != result:
        raise ValueError("V3.5.3 review result changed")


def resolve_lanes(
    bundle: dict[str, Any],
    proposal_results: dict[str, dict[str, Any]],
    review_results: dict[str, tuple[dict[str, Any], dict[str, Any]]],
) -> dict[str, Any]:
    # Reuse the V3.5.0 lane resolver shape but bind reviews to this protocol.
    verify_proposal_bundle(bundle)
    expected = list(bundle["requests"])
    if set(proposal_results) != set(expected):
        raise ValueError("proposal results must cover exactly the scheduled lanes")
    if set(review_results) - set(expected):
        raise ValueError("review result contains an unscheduled lane")
    # The V3.5.0 resolver is intentionally not called because it would replay
    # review bytes under the old response contract.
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
    frame = bundle["interpretation_binding"]["frame"]
    ambiguity_visible = (
        len([row for row in frame["readings"] if anchored.scheduling._viable(row)]) > 1
        or frame["preference_status"] != "unique_preference"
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
            "code_owned_empty_override_metadata": True,
            "original_target_preserved": True,
            "same_target_repair": False,
        }
    )
