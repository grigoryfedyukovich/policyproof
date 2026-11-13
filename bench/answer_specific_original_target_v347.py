"""Typed compound uncertainty correspondence for atomic exception review (V3.4.7).

V3.4.6/V3.4.6.1 remain replayable.  This successor replaces the ambiguous
candidate ``source_fact_id`` shortcut with an explicit mapping object for every
candidate-authored uncertainty.  A mapping may delegate exception materiality
only when it exactly matches one code-owned exception activation expression.
"""

from __future__ import annotations

import copy
from collections.abc import Callable
from typing import Any, Literal, cast

from pydantic import Field, model_validator

from bench import answer_specific_original_target_v346 as atomic
from bench import answer_specific_original_target_v3461 as previous
from bench import answer_specific_review as legacy
from bench.answer_specific_review import Record

PROTOCOL = previous.PROTOCOL
BUNDLE_FORMAT = previous.BUNDLE_FORMAT
ORIGINAL_LANE_ID = previous.ORIGINAL_LANE_ID
REVIEW_PROTOCOL = "answer-specific-compound-correspondence-revalidation-v3.4.7"
REVIEW_FORMAT = REVIEW_PROTOCOL
RESOLUTION_FORMAT = "answer-specific-original-target-resolution-v3.4.7"
MATERIALITY_POLICY = "typed-compound-correspondence-v1"

prepare_proposal_bundle = previous.prepare_proposal_bundle
verify_proposal_bundle = previous.verify_proposal_bundle
validate_proposal = previous.validate_proposal
verify_proposal_result = previous.verify_proposal_result
record_missing_proposal = previous.record_missing_proposal

REVIEW_PROMPT = (
    previous.REVIEW_PROMPT
    + """
Candidate uncertainty correspondence is separately typed in candidate_uncertainty_mappings.
Do not use source_fact_id/correspondence inside fact_assessments in this version. Preserve the
candidate uncertainty text and provenance exactly; mapping does not rewrite the candidate.
For every candidate_uncertainty return one mapping. Use unmapped when no source expression is
supported. For an atomic mapping name exactly one source fact and operator single. For a compound
mapping name every exact source predicate and operator all_of or any_of. A supported_complete
exception mapping must name one exception, contain exactly that exception's code-owned activation
predicates, use the same logical structure (V3.4.6 source activators are conjunctive/all_of), and
have no residual uncertainty. Cite both policy definition and question/scenario evidence supporting
the correspondence. Partial mappings, omitted or extra predicates, mixed exception IDs, AND/OR
substitution, ordinary/override substitution, and unexplained residuals do not inherit exception
materiality and remain blocking when answer-changing. Return exactly one
CompoundExceptionLiteralTruthRevalidation object.
"""
)

MappingKind = Literal["unmapped", "atomic", "compound"]
MappingOperator = Literal["none", "single", "all_of", "any_of"]
MappingStatus = Literal["supported_complete", "partial", "unsupported", "unresolved"]


class CandidateUncertaintyMapping(Record):
    mapping_kind: MappingKind
    source_fact_ids: tuple[str, ...] = ()
    operator: MappingOperator = "none"
    exception_id: str | None = Field(default=None, pattern=r"^e[0-9]{3}$")
    status: MappingStatus
    residual_uncertainty: str | None = None
    reason: str = Field(min_length=1)
    evidence_ids: tuple[str, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def structural_shape(self) -> CandidateUncertaintyMapping:
        ids = self.source_fact_ids
        if len(ids) != len(set(ids)):
            raise ValueError("compound correspondence cannot repeat source facts")
        if self.mapping_kind == "unmapped":
            if ids or self.operator != "none" or self.exception_id is not None:
                raise ValueError("unmapped uncertainty cannot name a source expression")
            if self.status == "supported_complete":
                raise ValueError("unmapped uncertainty cannot be supported-complete")
        elif self.mapping_kind == "atomic":
            if len(ids) != 1 or self.operator != "single":
                raise ValueError("atomic mapping requires exactly one source fact and single")
        else:
            if len(ids) < 2 or self.operator not in {"all_of", "any_of"}:
                raise ValueError(
                    "compound mapping requires at least two facts and AND/OR structure"
                )
        if self.status == "supported_complete" and self.residual_uncertainty is not None:
            raise ValueError("complete correspondence cannot retain residual uncertainty")
        if self.status == "partial" and not self.residual_uncertainty:
            raise ValueError("partial correspondence must explain residual uncertainty")
        return self


class CompoundExceptionLiteralTruthRevalidation(atomic.AtomicExceptionLiteralTruthRevalidation):
    candidate_uncertainty_mappings: dict[str, CandidateUncertaintyMapping]


def _proposal_request_for(bundle: dict[str, Any], lane_id: str) -> dict[str, Any]:
    verify_proposal_bundle(bundle)
    try:
        return cast(dict[str, Any], bundle["requests"][lane_id])
    except KeyError as error:
        raise ValueError("lane is not scheduled for proposal generation") from error


def _review_facts(request: dict[str, Any], candidate: dict[str, Any]) -> list[dict[str, Any]]:
    return atomic._review_facts(request, candidate)


def _mapping_schema(
    facts: list[dict[str, Any]], catalog: list[dict[str, Any]], candidate: str, claim_layer: str
) -> dict[str, Any]:
    schema = atomic._review_schema(facts, catalog, candidate, claim_layer)
    generated = CompoundExceptionLiteralTruthRevalidation.model_json_schema()
    schema["$defs"]["CandidateUncertaintyMapping"] = generated["$defs"][
        "CandidateUncertaintyMapping"
    ]
    candidate_ids = [row["fact_id"] for row in facts if row["origin"] == "candidate_uncertainty"]
    source_ids = [
        row["fact_id"] for row in facts if row["origin"] == "source_applicability_condition"
    ]
    exception_ids = sorted(
        {row["source_exception_id"] for row in facts if row.get("source_exception_id") is not None}
    )
    all_ids = [row["citation_id"] for row in catalog]
    policy = [row["citation_id"] for row in catalog if row["source"] == "policy_text"]
    context = [row["citation_id"] for row in catalog if row["source"] in {"question", "scenario"}]
    mapping_def = schema["$defs"]["CandidateUncertaintyMapping"]
    mapping_def["properties"]["source_fact_ids"] = {
        "type": "array",
        "uniqueItems": True,
        "items": {"enum": source_ids} if source_ids else {},
    }
    mapping_def["properties"]["exception_id"] = {
        "anyOf": ([{"enum": exception_ids}] if exception_ids else []) + [{"type": "null"}]
    }
    mapping_def["properties"]["evidence_ids"] = {
        "type": "array",
        "minItems": 1,
        "items": {"enum": all_ids},
        "allOf": [
            {"contains": {"enum": policy}, "minContains": 1},
            {"contains": {"enum": context}, "minContains": 1},
        ],
    }
    schema["properties"]["candidate_uncertainty_mappings"] = {
        "type": "object",
        "properties": {
            fid: {"$ref": "#/$defs/CandidateUncertaintyMapping"} for fid in candidate_ids
        },
        "required": candidate_ids,
        "additionalProperties": False,
    }
    schema["required"] = list(schema.get("required", [])) + ["candidate_uncertainty_mappings"]
    # V3.4.7 replaces every legacy candidate/source shortcut with the typed map.
    for fid in [row["fact_id"] for row in facts]:
        schema["properties"]["fact_assessments"]["properties"][fid]["allOf"].append(
            {
                "properties": {
                    "source_fact_id": {"const": None},
                    "correspondence": {"const": None},
                }
            }
        )
    return schema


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
    facts = _review_facts(proposal_request, candidate)
    return legacy._seal(
        {
            "protocol": REVIEW_PROTOCOL,
            "stage": "compound_uncertainty_revalidation",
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
            "source_applicability_frame": copy.deepcopy(
                proposal_request["source_applicability_frame"]
            ),
            "fact_catalog": copy.deepcopy(facts),
            "frozen_candidate": copy.deepcopy(candidate),
            "response_schema": _mapping_schema(
                facts,
                proposal_request["citation_catalog"],
                candidate["answer"],
                proposal_request["claim_layer"],
            ),
        }
    )


def verify_review_request(bundle: dict[str, Any], request: dict[str, Any]) -> None:
    if not isinstance(request, dict) or request.get("protocol") != REVIEW_PROTOCOL:
        raise ValueError("not a V3.4.7 compound-correspondence request")
    if request.get("materiality_policy") != MATERIALITY_POLICY:
        raise ValueError("V3.4.7 materiality policy changed")
    lane_id = request.get("lane_id")
    if not isinstance(lane_id, str):
        raise ValueError("V3.4.7 review lacks lane identity")
    proposal_request = _proposal_request_for(bundle, lane_id)
    candidate = copy.deepcopy(request.get("frozen_candidate"))
    if not isinstance(candidate, dict) or candidate.get("answer") not in {"yes", "no"}:
        raise ValueError("V3.4.7 review carries malformed candidate")
    facts = _review_facts(proposal_request, candidate)
    expected = legacy._seal(
        {
            "protocol": REVIEW_PROTOCOL,
            "stage": "compound_uncertainty_revalidation",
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
            "source_applicability_frame": copy.deepcopy(
                proposal_request["source_applicability_frame"]
            ),
            "fact_catalog": copy.deepcopy(facts),
            "frozen_candidate": candidate,
            "response_schema": _mapping_schema(
                facts,
                proposal_request["citation_catalog"],
                candidate["answer"],
                proposal_request["claim_layer"],
            ),
        }
    )
    if expected != request:
        raise ValueError("V3.4.7 review request binding or reconstruction changed")


def _source_rows(request: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {
        row["fact_id"]: row
        for row in request["fact_catalog"]
        if row["origin"] == "source_applicability_condition"
    }


def _exception_activation_ids(request: dict[str, Any], exception_id: str) -> set[str]:
    return {
        row["fact_id"]
        for row in request["fact_catalog"]
        if row.get("source_exception_id") == exception_id
        and row.get("source_role") == "exception_activation"
    }


def _expression_status(
    mapping: CandidateUncertaintyMapping, facts: dict[str, atomic.TypedFactAssessment]
) -> str:
    statuses = [facts[fid].status for fid in mapping.source_fact_ids]
    if mapping.operator == "single":
        return statuses[0]
    if mapping.operator == "all_of":
        if any(status == "established_false" for status in statuses):
            return "established_false"
        if statuses and all(status == "established_true" for status in statuses):
            return "established_true"
        return "unknown"
    if mapping.operator == "any_of":
        if any(status == "established_true" for status in statuses):
            return "established_true"
        if statuses and all(status == "established_false" for status in statuses):
            return "established_false"
        return "unknown"
    return "unknown"


def _validate_mappings(
    request: dict[str, Any], reply: CompoundExceptionLiteralTruthRevalidation
) -> None:
    candidates = {
        row["fact_id"]
        for row in request["fact_catalog"]
        if row["origin"] == "candidate_uncertainty"
    }
    if set(reply.candidate_uncertainty_mappings) != candidates:
        raise ValueError(
            "candidate uncertainty mappings must cover exactly candidate uncertainties"
        )
    rows = _source_rows(request)
    for candidate_id, mapping in reply.candidate_uncertainty_mappings.items():
        item = reply.fact_assessments[candidate_id]
        if item.source_fact_id is not None or item.correspondence is not None:
            raise ValueError("V3.4.7 candidate mapping must not use legacy one-to-one fields")
        for source_id in mapping.source_fact_ids:
            if source_id not in rows:
                raise ValueError("compound mapping names a non-source fact")
        atomic._require_policy(request, mapping.evidence_ids, "compound correspondence")
        atomic._require_context(request, mapping.evidence_ids, "compound correspondence")
        if mapping.exception_id is not None:
            related = [rows[fid] for fid in mapping.source_fact_ids]
            if any(row.get("source_exception_id") != mapping.exception_id for row in related):
                raise ValueError("compound mapping mixes exception identities")
            if any(row.get("source_role") != "exception_activation" for row in related):
                raise ValueError(
                    "exception correspondence cannot substitute ordinary/override facts"
                )
        if mapping.status == "supported_complete":
            if mapping.exception_id is None:
                raise ValueError("complete exception correspondence requires exception identity")
            expected = _exception_activation_ids(request, mapping.exception_id)
            if set(mapping.source_fact_ids) != expected:
                raise ValueError("complete correspondence omits or adds activation predicates")
            expected_operator = "single" if len(expected) == 1 else "all_of"
            if mapping.operator != expected_operator:
                raise ValueError("complete correspondence changes activation AND/OR structure")
            derived = _expression_status(mapping, reply.fact_assessments)
            if item.status != derived:
                raise ValueError("complete correspondence disagrees with mapped expression status")


def _mapping_delegates(mapping: CandidateUncertaintyMapping) -> bool:
    return mapping.status == "supported_complete" and mapping.exception_id is not None


def _candidate_fact_blocks(
    claim_layer: str,
    candidate_id: str,
    item: atomic.TypedFactAssessment,
    mapping: CandidateUncertaintyMapping,
    exceptions: dict[str, atomic.ExceptionRuleAssessment],
    facts: dict[str, atomic.TypedFactAssessment],
) -> bool:
    if item.status != "unknown":
        return False
    if _mapping_delegates(mapping) and item.effect == "answer_changes":
        return any(
            atomic._fact_blocks(claim_layer, facts[fid], exceptions, facts)
            for fid in mapping.source_fact_ids
        )
    return atomic._fact_blocks(claim_layer, item, exceptions, facts)


def _semantic_blocked(
    request: dict[str, Any], reply: CompoundExceptionLiteralTruthRevalidation
) -> bool:
    candidate = request["frozen_candidate"]["answer"]
    blockers = [
        reply.target_layer.status != "supported",
        reply.decisive_rule.status != "supported",
        reply.reported_facts.status != "supported",
        reply.scope_interpretation.status != "supported",
        reply.literal_target_truth.value != candidate,
        any(atomic._exception_structure_blocks(x) for x in reply.exception_assessments.values()),
    ]
    for fact_id, item in reply.fact_assessments.items():
        if fact_id in reply.candidate_uncertainty_mappings:
            blockers.append(
                _candidate_fact_blocks(
                    request["claim_layer"],
                    fact_id,
                    item,
                    reply.candidate_uncertainty_mappings[fact_id],
                    reply.exception_assessments,
                    reply.fact_assessments,
                )
            )
        else:
            blockers.append(
                atomic._fact_blocks(
                    request["claim_layer"],
                    item,
                    reply.exception_assessments,
                    reply.fact_assessments,
                )
            )
    if candidate == "no":
        if reply.alternative_bases.status == "not_applicable":
            raise ValueError("negative review must address relevant alternative bases")
        blockers.append(reply.alternative_bases.status != "covered")
    elif reply.alternative_bases.status not in {"covered", "not_applicable"}:
        blockers.append(True)
    return any(blockers)


def _validate_review_semantics(
    request: dict[str, Any], reply: CompoundExceptionLiteralTruthRevalidation
) -> None:
    # Parent performs source/exception/citation/literal-target checks.  Use a
    # temporary reject decision so its decision gate does not pre-empt the new
    # compound mapping semantics; all substantive structural checks still run.
    parent_payload = reply.model_dump(mode="json")
    parent_payload.pop("candidate_uncertainty_mappings")
    parent_payload["decision"] = "reject"
    parent_reply = atomic.AtomicExceptionLiteralTruthRevalidation.model_validate(parent_payload)
    try:
        atomic._validate_review_semantics(request, parent_reply)
    except ValueError as error:
        if str(error) != "reject needs at least one answer-material review finding":
            # A parent retain/reject conflict is expected to differ only where
            # compound correspondence legitimately delegates materiality.
            if not str(error).startswith("retain conflicts"):
                raise
    _validate_mappings(request, reply)
    blocked = _semantic_blocked(request, reply)
    if reply.decision == "retain" and blocked:
        raise ValueError("retain conflicts with compound correspondence materiality findings")
    if reply.decision == "reject" and not blocked:
        raise ValueError("reject needs at least one answer-material review finding")


def validate_review(
    bundle: dict[str, Any], request: dict[str, Any], raw_bytes: bytes
) -> dict[str, Any]:
    verify_review_request(bundle, request)
    base = {
        "format": REVIEW_FORMAT,
        "request_sha256": request["request_sha256"],
        "proposal_request_sha256": request["proposal_request_sha256"],
        "proposal_raw_sha256": request["proposal_raw_sha256"],
        "lane_id": request["lane_id"],
        "raw_sha256": legacy._bytes_digest(raw_bytes) if isinstance(raw_bytes, bytes) else None,
        "raw_hex": raw_bytes.hex() if isinstance(raw_bytes, bytes) else None,
    }
    try:
        value = legacy._strict_json_object(raw_bytes, "V3.4.7 compound review response")
        reply = CompoundExceptionLiteralTruthRevalidation.model_validate(value)
        _validate_review_semantics(request, reply)
    except (TypeError, ValueError) as error:
        return {
            **base,
            "status": "invalid",
            "operational_reason": "v347_revalidation_invalid",
            "error": str(error),
        }
    released = request["frozen_candidate"]["answer"] if reply.decision == "retain" else "abstain"
    return {
        **base,
        "status": "valid",
        "operational_reason": None,
        "review": reply.model_dump(mode="json"),
        "review_disposition": reply.decision,
        "released_answer": released,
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
        raise ValueError("V3.4.7 review result is invalid or foreign")
    try:
        rebuilt = validate_review(bundle, request, bytes.fromhex(result["raw_hex"]))
    except (TypeError, ValueError) as error:
        raise ValueError("V3.4.7 review result bytes are invalid") from error
    if rebuilt != result:
        raise ValueError("V3.4.7 review result changed")


def _resolve_lanes_core(
    bundle: dict[str, Any],
    proposal_results: dict[str, dict[str, Any]],
    review_results: dict[str, tuple[dict[str, Any], dict[str, Any]]],
    *,
    prepare_review: Callable[[dict[str, Any], dict[str, Any]], dict[str, Any]],
    verify_review: Callable[[dict[str, Any], dict[str, Any], dict[str, Any]], None],
    resolution_format: str,
    review_protocol: str,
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
            if review_results[lane_id][0] != prepare_review(bundle, proposal):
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
            verify_review(bundle, review_request, review_result)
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
        len([row for row in frame["readings"] if atomic.scheduling._viable(row)]) > 1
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
            "format": resolution_format,
            "review_protocol": review_protocol,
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
            "original_target_preserved": True,
            "same_target_repair": False,
        }
    )


def resolve_lanes(
    bundle: dict[str, Any],
    proposal_results: dict[str, dict[str, Any]],
    review_results: dict[str, tuple[dict[str, Any], dict[str, Any]]],
) -> dict[str, Any]:
    return _resolve_lanes_core(
        bundle,
        proposal_results,
        review_results,
        prepare_review=prepare_review_request,
        verify_review=verify_review_result,
        resolution_format=RESOLUTION_FORMAT,
        review_protocol=REVIEW_PROTOCOL,
    )
