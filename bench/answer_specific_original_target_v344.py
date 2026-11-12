"""Literal-target truth revalidation separated from layer diagnostics (V3.4.4).

This additive successor keeps V3.4.3 proposal scheduling and proposal bytes
unchanged.  Only the independent review contract is versioned.  The reviewer
now gives a source-cited truth assessment for the exact lane proposition and a
separate diagnostic relation between that proposition and the selected
rule/applicability/outcome diagnostic.  Retention depends on literal-target
truth, not on equating the candidate with a diagnostic Boolean.
"""

from __future__ import annotations

import copy
from typing import Any, Literal, cast

from pydantic import Field, model_validator

from bench import answer_specific_original_target_v343 as previous
from bench import answer_specific_policy_qualification_v32 as answers
from bench import answer_specific_review as legacy
from bench.answer_specific_review import Record

PROTOCOL = previous.PROTOCOL
BUNDLE_FORMAT = previous.BUNDLE_FORMAT
REVIEW_PROTOCOL = "answer-specific-literal-truth-revalidation-v3.4.4"
REVIEW_FORMAT = "answer-specific-literal-truth-revalidation-v3.4.4"
RESOLUTION_FORMAT = "answer-specific-original-target-resolution-v3.4.4"
ORIGINAL_LANE_ID = previous.ORIGINAL_LANE_ID

prepare_proposal_bundle = previous.prepare_proposal_bundle
verify_proposal_bundle = previous.verify_proposal_bundle
validate_proposal = previous.validate_proposal
verify_proposal_result = previous.verify_proposal_result
record_missing_proposal = previous.record_missing_proposal

REVIEW_PROMPT = """Independently revalidate the frozen binary candidate against the complete
policy, literal question/scenario and exact lane_literal_target.  Do not replace the answer,
choose another reading, use evaluator labels, or infer truth from contextual preference.

First assess literal_target_truth: whether the exact proposition stated by lane_literal_target is
YES, NO or undetermined on the cited source and reported context.  This is the only Boolean that
is compared directly with the frozen candidate.  Separately record rule_existence,
individual_applicability and successful_outcome as diagnostics.  Those diagnostics explain the
reasoning but are not interchangeable with literal proposition truth.  State the relation between
the diagnostic selected by claim_layer and literal_target_truth as aligned, reversed,
not_equivalent or unresolved.  A continuity rule can exist while a differently polarised literal
target is NO; an existing route cannot by itself establish an individual future outcome.

Keep target_layer, decisive-rule, reported-fact, scope and fact-materiality checks.  Mark
 target_layer defective or unresolved and reject if the assigned layer weakens or changes the
literal proposition.  Assess every code-owned fact in fact_catalog.  Unknown answer_changes or
unresolved facts block retention; outcome_only uncertainty also blocks an actual_outcome target.
For a NO, address relevant alternative bases within the stated scope.  Return exactly one
LiteralTruthAnswerRevalidation object."""

CheckStatus = previous.CheckStatus
AlternativeBasisStatus = previous.AlternativeBasisStatus
ReviewDecision = previous.ReviewDecision
FactStatus = previous.FactStatus
FactEffect = previous.FactEffect
LayerValue = previous.LayerValue
LiteralTruthValue = Literal["yes", "no", "undetermined"]
DiagnosticRelation = Literal["aligned", "reversed", "not_equivalent", "unresolved"]

ReviewCheck = previous.ReviewCheck
FactAssessment = previous.FactAssessment
LayeredApplicabilityAssessment = previous.LayeredApplicabilityAssessment
AlternativeBasisCheck = previous.AlternativeBasisCheck


class LiteralTargetTruthAssessment(Record):
    value: LiteralTruthValue
    relation_to_selected_diagnostic: DiagnosticRelation
    reason: str = Field(min_length=1)
    evidence_ids: tuple[str, ...] = Field(min_length=1)


class LiteralTruthAnswerRevalidation(Record):
    decision: ReviewDecision
    literal_target_truth: LiteralTargetTruthAssessment
    target_layer: ReviewCheck
    decisive_rule: ReviewCheck
    reported_facts: ReviewCheck
    scope_interpretation: ReviewCheck
    applicability: LayeredApplicabilityAssessment
    fact_assessments: dict[str, FactAssessment]
    alternative_bases: AlternativeBasisCheck
    summary: str = Field(min_length=1)

    @model_validator(mode="after")
    def reject_vacuous_nonblocking_unknowns(self) -> LiteralTruthAnswerRevalidation:
        for item in self.fact_assessments.values():
            if item.status == "not_applicable" and item.effect not in {
                "answer_invariant",
                "procedure_only",
                "outcome_only",
            }:
                raise ValueError("not-applicable fact cannot carry answer-changing materiality")
        return self


def _proposal_request_for(bundle: dict[str, Any], lane_id: str) -> dict[str, Any]:
    previous.verify_proposal_bundle(bundle)
    try:
        return cast(dict[str, Any], bundle["requests"][lane_id])
    except KeyError as error:
        raise ValueError("lane is not scheduled for proposal generation") from error


def _review_facts(request: dict[str, Any], candidate: dict[str, Any]) -> list[dict[str, Any]]:
    return previous._review_facts(request, candidate)


def _review_schema(
    fact_ids: list[str], catalog: list[dict[str, Any]], candidate: str, claim_layer: str
) -> dict[str, Any]:
    schema: dict[str, Any] = LiteralTruthAnswerRevalidation.model_json_schema()
    schema["properties"]["fact_assessments"] = {
        "type": "object",
        "properties": {item: {"$ref": "#/$defs/FactAssessment"} for item in fact_ids},
        "required": fact_ids,
        "additionalProperties": False,
    }
    all_ids = [item["citation_id"] for item in catalog]
    policy = [item["citation_id"] for item in catalog if item["source"] == "policy_text"]
    context = [
        item["citation_id"] for item in catalog if item["source"] in {"question", "scenario"}
    ]

    def evidence(*groups: list[str]) -> dict[str, Any]:
        return {
            "type": "array",
            "minItems": 1,
            "items": {"enum": all_ids},
            "allOf": [{"contains": {"enum": group}, "minContains": 1} for group in groups],
        }

    schema["properties"]["literal_target_truth"] = {
        "allOf": [
            {"$ref": "#/$defs/LiteralTargetTruthAssessment"},
            {"properties": {"evidence_ids": evidence(policy, context)}},
        ]
    }
    for field, groups in (
        ("target_layer", [policy, context]),
        ("decisive_rule", [policy]),
        ("reported_facts", [context]),
        ("scope_interpretation", [context]),
    ):
        schema["properties"][field] = {
            "allOf": [
                {"$ref": "#/$defs/ReviewCheck"},
                {"properties": {"evidence_ids": evidence(*groups)}},
            ]
        }
    schema["$defs"]["LayeredApplicabilityAssessment"]["properties"]["claim_layer"] = {
        "const": claim_layer
    }
    selected = {
        "conditional_route": "rule_existence",
        "rule_or_type": "rule_existence",
        "present_eligibility": "individual_applicability",
        "actual_outcome": "successful_outcome",
    }[claim_layer]
    schema["$defs"]["LayeredApplicabilityAssessment"]["properties"][selected] = {
        "enum": ["yes", "no", "undetermined"]
    }
    schema["$defs"]["LayeredApplicabilityAssessment"]["properties"]["evidence_ids"] = evidence(
        policy, context
    )
    schema["$defs"]["FactAssessment"]["properties"]["evidence_ids"] = evidence(policy, context)
    schema["$defs"]["AlternativeBasisCheck"]["properties"]["evidence_ids"] = evidence()
    schema["$defs"]["AlternativeBasisCheck"]["allOf"] = [
        {
            "if": {"properties": {"status": {"not": {"const": "not_applicable"}}}},
            "then": {"properties": {"evidence_ids": evidence(policy)}},
        }
    ]
    if candidate == "no":
        statuses = schema["$defs"]["AlternativeBasisCheck"]["properties"]["status"]["enum"]
        schema["$defs"]["AlternativeBasisCheck"]["properties"]["status"]["enum"] = [
            status for status in statuses if status != "not_applicable"
        ]
    return schema


def prepare_review_request(
    bundle: dict[str, Any], proposal_result: dict[str, Any]
) -> dict[str, Any]:
    lane_id = cast(str, proposal_result.get("lane_id"))
    previous.verify_proposal_result(bundle, lane_id, proposal_result)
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
            "stage": "literal_target_truth_revalidation",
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
            "response_schema": _review_schema(
                [item["fact_id"] for item in facts],
                proposal_request["citation_catalog"],
                candidate["answer"],
                proposal_request["claim_layer"],
            ),
        }
    )


def verify_review_request(bundle: dict[str, Any], request: dict[str, Any]) -> None:
    if not isinstance(request, dict) or request.get("protocol") != REVIEW_PROTOCOL:
        raise ValueError("not a V3.4.4 literal-truth revalidation request")
    lane_id = request.get("lane_id")
    if not isinstance(lane_id, str):
        raise ValueError("V3.4.4 review lacks a lane identity")
    proposal_request = _proposal_request_for(bundle, lane_id)
    try:
        authored = answers.LiteralAnswer.model_validate(request.get("frozen_candidate"))
    except (TypeError, ValueError) as error:
        raise ValueError("frozen candidate is malformed") from error
    if authored.answer not in {"yes", "no"}:
        raise ValueError("binary revalidation request carries a nonbinary candidate")
    candidate = authored.model_dump(mode="json")
    facts = _review_facts(proposal_request, candidate)
    expected = legacy._seal(
        {
            "protocol": REVIEW_PROTOCOL,
            "stage": "literal_target_truth_revalidation",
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
            "response_schema": _review_schema(
                [item["fact_id"] for item in facts],
                proposal_request["citation_catalog"],
                authored.answer,
                proposal_request["claim_layer"],
            ),
        }
    )
    if expected != request:
        raise ValueError("V3.4.4 review request binding or reconstruction changed")


def _sources(request: dict[str, Any], ids: tuple[str, ...]) -> set[str]:
    catalog = legacy._citation_map(request)
    legacy._check_evidence(catalog, ids)
    return {catalog[item]["source"] for item in ids}


def _require_policy(request: dict[str, Any], ids: tuple[str, ...], field: str) -> None:
    if "policy_text" not in _sources(request, ids):
        raise ValueError(field + " requires policy evidence")


def _require_context(request: dict[str, Any], ids: tuple[str, ...], field: str) -> None:
    if not _sources(request, ids) & {"question", "scenario"}:
        raise ValueError(field + " requires question/scenario evidence")


def _selected_diagnostic_value(reply: LayeredApplicabilityAssessment) -> LayerValue:
    if reply.claim_layer in {"conditional_route", "rule_or_type"}:
        return reply.rule_existence
    if reply.claim_layer == "present_eligibility":
        return reply.individual_applicability
    if reply.claim_layer == "actual_outcome":
        return reply.successful_outcome
    raise ValueError("unknown applicability claim layer")


def _validate_diagnostic_relation(
    truth: LiteralTargetTruthAssessment, diagnostic: LayerValue
) -> None:
    relation = truth.relation_to_selected_diagnostic
    if diagnostic == "not_required":
        raise ValueError("selected claim-layer diagnostic cannot be not_required")
    if relation in {"aligned", "reversed"}:
        if diagnostic not in {"yes", "no"} or truth.value not in {"yes", "no"}:
            raise ValueError("aligned/reversed diagnostic relation requires two binary values")
        same = diagnostic == truth.value
        if relation == "aligned" and not same:
            raise ValueError("aligned diagnostic relation contradicts recorded values")
        if relation == "reversed" and same:
            raise ValueError("reversed diagnostic relation contradicts recorded values")
    elif relation == "not_equivalent":
        if diagnostic == "not_required":
            raise ValueError("not-equivalent relation requires an actual selected diagnostic")
    elif relation != "unresolved":
        raise ValueError("unknown diagnostic relation")


def _fact_blocks(claim_layer: str, item: FactAssessment) -> bool:
    return previous._fact_blocks(claim_layer, item)


def _validate_review_semantics(
    request: dict[str, Any], reply: LiteralTruthAnswerRevalidation
) -> None:
    fact_ids = [item["fact_id"] for item in request["fact_catalog"]]
    if set(reply.fact_assessments) != set(fact_ids):
        raise ValueError("fact review must cover exactly the code-owned fact catalog")

    _require_policy(request, reply.literal_target_truth.evidence_ids, "literal-target truth")
    _require_context(request, reply.literal_target_truth.evidence_ids, "literal-target truth")
    _require_policy(request, reply.decisive_rule.evidence_ids, "decisive rule check")
    _require_policy(request, reply.target_layer.evidence_ids, "target-layer check")
    _require_context(request, reply.target_layer.evidence_ids, "target-layer check")
    _require_context(request, reply.reported_facts.evidence_ids, "reported facts check")
    _require_context(request, reply.scope_interpretation.evidence_ids, "scope check")
    _require_policy(request, reply.applicability.evidence_ids, "applicability check")
    _require_context(request, reply.applicability.evidence_ids, "applicability check")
    _sources(request, reply.alternative_bases.evidence_ids)
    for item in reply.fact_assessments.values():
        _require_policy(request, item.evidence_ids, "fact assessment")
        _require_context(request, item.evidence_ids, "fact assessment")
    if reply.alternative_bases.status != "not_applicable":
        _require_policy(request, reply.alternative_bases.evidence_ids, "alternative-basis check")

    if reply.applicability.claim_layer != request["claim_layer"]:
        raise ValueError("review changed the code-owned applicability claim layer")
    diagnostic = _selected_diagnostic_value(reply.applicability)
    _validate_diagnostic_relation(reply.literal_target_truth, diagnostic)

    candidate = request["frozen_candidate"]["answer"]
    blockers = [
        reply.target_layer.status != "supported",
        reply.decisive_rule.status != "supported",
        reply.reported_facts.status != "supported",
        reply.scope_interpretation.status != "supported",
        reply.literal_target_truth.value != candidate,
        any(_fact_blocks(request["claim_layer"], item) for item in reply.fact_assessments.values()),
    ]

    if candidate == "no":
        if reply.alternative_bases.status == "not_applicable":
            raise ValueError("negative review must address relevant alternative bases")
        blockers.append(reply.alternative_bases.status != "covered")
    elif reply.alternative_bases.status not in {"covered", "not_applicable"}:
        blockers.append(True)

    blocked = any(blockers)
    if reply.decision == "retain" and blocked:
        raise ValueError("retain conflicts with literal-target truth or material review findings")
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
        value = legacy._strict_json_object(raw_bytes, "V3.4.4 literal-truth review response")
        reply = LiteralTruthAnswerRevalidation.model_validate(value)
        _validate_review_semantics(request, reply)
    except (TypeError, ValueError) as error:
        return {
            **base,
            "status": "invalid",
            "operational_reason": "v344_revalidation_invalid",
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
        raise ValueError("V3.4.4 review result is invalid or foreign")
    try:
        rebuilt = validate_review(bundle, request, bytes.fromhex(result["raw_hex"]))
    except (TypeError, ValueError) as error:
        raise ValueError("V3.4.4 review result bytes are invalid") from error
    if rebuilt != result:
        raise ValueError("V3.4.4 review result changed")


def _resolve_lanes_with_review_api(
    bundle: dict[str, Any],
    proposal_results: dict[str, dict[str, Any]],
    review_results: dict[str, tuple[dict[str, Any], dict[str, Any]]],
    *,
    prepare_review: Any,
    verify_review: Any,
    resolution_format: str,
) -> dict[str, Any]:
    previous.verify_proposal_bundle(bundle)
    expected = list(bundle["requests"])
    if set(proposal_results) != set(expected):
        raise ValueError("proposal results must cover exactly the scheduled lanes")
    if set(review_results) - set(expected):
        raise ValueError("review result contains an unscheduled lane")

    rows: list[dict[str, Any]] = []
    for lane_id in expected:
        request = bundle["requests"][lane_id]
        proposal = proposal_results[lane_id]
        previous.verify_proposal_result(bundle, lane_id, proposal)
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
            "status": (
                "operational_failure"
                if original["operational_failure"]
                else "model_abstention"
                if original["resolution_reason"] == "model_abstention"
                else "review_rejected"
            ),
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
        len([row for row in full_frame["readings"] if previous._viable(row)]) > 1
        or full_frame["preference_status"] != "unique_preference"
    )
    if primary["status"] == "binary":
        whole = "original_target_resolved"
    elif binary_scoped:
        whole = "scoped_answers_with_original_unresolved"
    else:
        whole = "unresolved"

    body = {
        "format": resolution_format,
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
        "validated_binary_lane_count": sum(row["resolved_answer"] in {"yes", "no"} for row in rows),
        "validated_binary_scoped_count": len(binary_scoped),
        "scheduled_lane_count": len(rows),
        "capacity_limited_reading_count": len(bundle["unscheduled_readings"]),
        "operational_failure_count": sum(row["operational_failure"] for row in rows),
        "interpretation_ambiguity_visible": ambiguity_visible,
        "whole_question_disposition": whole,
        "original_target_preserved": True,
        "same_target_repair": False,
    }
    return legacy._seal(body)


def resolve_lanes(
    bundle: dict[str, Any],
    proposal_results: dict[str, dict[str, Any]],
    review_results: dict[str, tuple[dict[str, Any], dict[str, Any]]],
) -> dict[str, Any]:
    return _resolve_lanes_with_review_api(
        bundle,
        proposal_results,
        review_results,
        prepare_review=prepare_review_request,
        verify_review=verify_review_result,
        resolution_format=RESOLUTION_FORMAT,
    )
