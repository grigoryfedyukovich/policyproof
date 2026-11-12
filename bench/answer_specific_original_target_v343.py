"""Original-target-first reading scheduler and layered revalidation (V3.4.3).

This additive successor keeps the closed V3.4.2 protocol byte-stable.  It always
reserves one proposal lane for the exact frozen canonical target, then schedules
scoped interpretation alternatives within an explicit proposal budget.  Extra
interpretations are preserved as unscheduled capacity-limited alternatives and
cannot suppress the original-target attempt.

The original lane is bound to the existing candidate-blind V3.3.3 source
applicability qualification.  Every binary lane receives the same layered
independent review: rule/route existence, applicability to the individual, and
successful/granted outcome are kept separate.  Code-owned source conditions,
interpretation missing facts, and candidate-raised uncertainties are assessed in
one inventory.  Unknowns are classified by whether they change the exact Boolean
answer, only procedure, only a later outcome, or neither.
"""

from __future__ import annotations

import copy
from typing import Any, Literal, cast

from pydantic import Field, model_validator

from bench import answer_specific_applicability_qualification_v333 as applicability
from bench import answer_specific_interpretation_v34 as interpretation
from bench import answer_specific_policy_qualification_v32 as answers
from bench import answer_specific_review as legacy
from bench import answer_specific_review_v3 as review
from bench.answer_specific_review import Record

PROTOCOL = "answer-specific-original-target-proposal-v3.4.3"
BUNDLE_FORMAT = "answer-specific-original-target-proposal-bundle-v3.4.3"
REVIEW_PROTOCOL = "answer-specific-layered-revalidation-v3.4.3"
REVIEW_FORMAT = "answer-specific-layered-revalidation-v3.4.3"
RESOLUTION_FORMAT = "answer-specific-original-target-resolution-v3.4.3"
ORIGINAL_LANE_ID = "original"
DEFAULT_MAX_PROPOSALS = 3
MAX_PROPOSALS = 9

PROPOSAL_PROMPT = """Answer only lane_literal_target using the complete policy, literal
question and scenario.  This is one lane in an original-target-first comparison.  If
lane_kind is original_target, answer the exact frozen canonical target even when contextual
interpretation preference is ambiguous.  If lane_kind is scoped_reading, answer only that
versioned reading.  Other plausible readings are metadata, not a reason to substitute a target.

Preserve modality, quantifier, time, scope and conditions.  Use the supplied candidate-blind
source_applicability_frame only to keep rule/route existence, present individual applicability,
and completed/granted outcome distinct; it is not an answer or semantic certificate.  An
unknown fact that changes only later procedure or a later outcome must not automatically defeat
a weaker route/permission proposition, while an unknown that changes this lane's exact Boolean
answer must remain uncertainty.  Return a source-cited YES, NO or abstain with grounds, decisive
ground indices, rationale and uncertainties.  Return exactly one LiteralAnswer schema-root JSON
object and no evaluator labels, references, scores or bookkeeping."""

REVIEW_PROMPT = """Independently revalidate the frozen binary candidate against the complete
policy, literal question/scenario and exact lane_literal_target.  Do not replace the answer,
choose another reading, use evaluator labels, or infer truth from contextual preference.

Keep three questions separate: (1) does the relevant rule/route exist, (2) does it apply to this
individual at the exact target layer, and (3) is a granted/successful outcome established.  The
request fixes claim_layer before review.  For conditional_route or rule_or_type, rule_existence
is the Boolean layer; for present_eligibility, individual_applicability is the Boolean layer;
for actual_outcome, successful_outcome is the Boolean layer.  The value at that exact layer must
match the frozen YES/NO candidate to retain it.

First assess target_layer: does the request's claim_layer faithfully represent the exact
proposition, including its individual/general scope and temporal conditions? The frame is
fallible, and scoped-reading layers are only derived from an answer-mode hint. In particular,
fact does not imply a general rule-existence claim. Mark target_layer defective or unresolved
and reject if the assigned layer weakens or changes this proposition. Do not substitute a
different layer or retain merely because a weaker rule exists.

Assess every code-owned fact in fact_catalog, including source-derived applicability conditions,
interpretation missing facts and candidate-added uncertainties.  Classify unresolved facts as
answer_changes, procedure_only, outcome_only, answer_invariant or unresolved.  An unknown
answer_changes fact blocks retention.  outcome_only also blocks an actual_outcome target, but
not a weaker route/eligibility target merely because later success is unknown.  A source-derived
fact cannot disappear merely because the candidate omitted it.  For a NO, address relevant
alternative bases within the stated scope.  Return exactly one LayeredAnswerRevalidation object.
"""

CheckStatus = Literal["supported", "defective", "unresolved"]
AlternativeBasisStatus = Literal["covered", "missing", "unresolved", "not_applicable"]
ReviewDecision = Literal["retain", "reject"]
FactStatus = Literal["established_true", "established_false", "unknown", "not_applicable"]
FactEffect = Literal[
    "answer_changes",
    "procedure_only",
    "outcome_only",
    "answer_invariant",
    "unresolved",
]
LayerValue = Literal["yes", "no", "undetermined", "not_required"]


class ReviewCheck(Record):
    status: CheckStatus
    reason: str = Field(min_length=1)
    evidence_ids: tuple[str, ...] = Field(min_length=1)


class FactAssessment(Record):
    status: FactStatus
    effect: FactEffect
    reason: str = Field(min_length=1)
    evidence_ids: tuple[str, ...] = Field(min_length=1)


class LayeredApplicabilityAssessment(Record):
    claim_layer: applicability.ClaimLayer
    rule_existence: LayerValue
    individual_applicability: LayerValue
    successful_outcome: LayerValue
    reason: str = Field(min_length=1)
    evidence_ids: tuple[str, ...] = Field(min_length=1)


class AlternativeBasisCheck(Record):
    status: AlternativeBasisStatus
    reason: str = Field(min_length=1)
    evidence_ids: tuple[str, ...] = Field(min_length=1)


class LayeredAnswerRevalidation(Record):
    decision: ReviewDecision
    target_layer: ReviewCheck
    decisive_rule: ReviewCheck
    reported_facts: ReviewCheck
    scope_interpretation: ReviewCheck
    applicability: LayeredApplicabilityAssessment
    fact_assessments: dict[str, FactAssessment]
    alternative_bases: AlternativeBasisCheck
    summary: str = Field(min_length=1)

    @model_validator(mode="after")
    def reject_vacuous_nonblocking_unknowns(self) -> LayeredAnswerRevalidation:
        for item in self.fact_assessments.values():
            if item.status == "not_applicable" and item.effect not in {
                "answer_invariant",
                "procedure_only",
                "outcome_only",
            }:
                raise ValueError("not-applicable fact cannot carry answer-changing materiality")
        return self


def _viable(row: dict[str, Any]) -> bool:
    return row["fit"] in {"preferred_contextual", "plausible_alternative"}


def _claim_layer_for_mode(mode: str) -> applicability.ClaimLayer:
    if mode == "route_exists":
        return "conditional_route"
    if mode in {"permission", "permission_to_apply", "obligation", "eligibility"}:
        return "present_eligibility"
    if mode in {"likely_outcome", "approved_outcome", "guaranteed_approval"}:
        return "actual_outcome"
    if mode in {"guidance", "fact"}:
        return "rule_or_type"
    raise ValueError("unsupported answer mode for applicability layer")


def _base_proposal_request(bundle: dict[str, Any]) -> dict[str, Any]:
    target_request = bundle["target_request"]
    return review.prepare_proposal(
        target_request["public"],
        source_snapshot_identity=target_request["source_snapshot_identity"],
    )


def _reading_visible(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "reading_id": row["reading_id"],
        "fit": row["fit"],
        "proposition": copy.deepcopy(row["proposition"]),
        "interpretation_reason": row["interpretation_reason"],
        "interpretation_evidence_ids": copy.deepcopy(row["interpretation_evidence_ids"]),
        "missing_facts": [
            {
                "fact_id": f"m{index:03d}",
                "description": item["description"],
                "origin": "interpretation_missing_fact",
                "evidence_ids": copy.deepcopy(item["evidence_ids"]),
            }
            for index, item in enumerate(row["missing_facts"])
        ],
    }


def _reading_ranking(frame: dict[str, Any], row: dict[str, Any]) -> dict[str, Any]:
    return {
        "preference_status": frame["preference_status"],
        "preference_reason": frame["preference_reason"],
        "preference_evidence_ids": copy.deepcopy(frame["preference_evidence_ids"]),
        "reading_fit": row["fit"],
        "preferred": row["fit"] == "preferred_contextual",
        "competing_viable_reading_ids": [
            item["reading_id"]
            for item in frame["readings"]
            if _viable(item) and item["reading_id"] != row["reading_id"]
        ],
    }


def _original_source_conditions(
    target_request: dict[str, Any], applicability_binding: dict[str, Any]
) -> list[dict[str, Any]]:
    question_ids = [
        row["citation_id"]
        for row in target_request["citation_catalog"]
        if row["source"] == "question"
    ]
    result = []
    for item in applicability_binding["frame"]["conditions"]:
        context = list(item["context_evidence_ids"])
        result.append(
            {
                "fact_id": item["uncertainty_id"],
                "description": item["description"],
                "origin": "source_applicability_condition",
                "condition_id": item["condition_id"],
                "evidence_ids": list(item["policy_evidence_ids"]) + (context or question_ids),
            }
        )
    return result


def _original_interpretation_facts(frame: dict[str, Any]) -> list[dict[str, Any]]:
    """Keep missing facts attached to exact-original interpretations, without verdicts."""
    return [
        {
            "fact_id": f"i_{row['reading_id']}_m{index:03d}",
            "description": item["description"],
            "origin": "interpretation_missing_fact",
            "reading_id": row["reading_id"],
            "evidence_ids": copy.deepcopy(item["evidence_ids"]),
        }
        for row in frame["readings"]
        if _viable(row) and row["matches_original_target"]
        for index, item in enumerate(row["missing_facts"])
    ]


def _proposal_request(
    *,
    target_request: dict[str, Any],
    bound_target: dict[str, Any],
    interpretation_request: dict[str, Any],
    interpretation_binding: dict[str, Any],
    lane_id: str,
    lane_kind: Literal["original_target", "scoped_reading"],
    target: dict[str, Any],
    claim_layer: applicability.ClaimLayer,
    source_applicability_frame: dict[str, Any],
    source_facts: list[dict[str, Any]],
    ranking_metadata: dict[str, Any],
    reading_id: str | None,
    fit: str,
) -> dict[str, Any]:
    return legacy._seal(
        {
            "protocol": PROTOCOL,
            "stage": "original_target_first_answer_generation",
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
    applicability_request: dict[str, Any],
    applicability_binding: dict[str, Any],
    *,
    max_proposals: int = DEFAULT_MAX_PROPOSALS,
) -> dict[str, Any]:
    """Reserve the exact original target, then schedule scoped alternatives.

    ``max_proposals`` is a proposal-lane budget, not an interpretation-count gate.
    The complete interpretation frame remains frozen even when some alternatives
    are unscheduled.  Therefore one extra reading cannot discard the whole case.
    """

    if not isinstance(max_proposals, int) or isinstance(max_proposals, bool):
        raise ValueError("proposal budget must be an integer")
    if not 1 <= max_proposals <= MAX_PROPOSALS:
        raise ValueError(f"proposal budget must be between 1 and {MAX_PROPOSALS}")
    interpretation.verify_interpretation_binding(
        target_request, bound_target, interpretation_request, interpretation_binding
    )
    applicability.verify_applicability_binding(
        target_request, bound_target, applicability_request, applicability_binding
    )

    frame = interpretation_binding["frame"]
    original_frame = applicability_binding["frame"]
    original_request = _proposal_request(
        target_request=target_request,
        bound_target=bound_target,
        interpretation_request=interpretation_request,
        interpretation_binding=interpretation_binding,
        lane_id=ORIGINAL_LANE_ID,
        lane_kind="original_target",
        target=bound_target["target"],
        claim_layer=original_frame["claim_layer"],
        source_applicability_frame=original_frame,
        source_facts=_original_source_conditions(target_request, applicability_binding)
        + _original_interpretation_facts(frame),
        ranking_metadata={
            "preference_status": frame["preference_status"],
            "preferred_reading_id": frame["preferred_reading_id"],
            "canonical_target_reserved": True,
        },
        reading_id=None,
        fit="original_target",
    )

    viable = [row for row in frame["readings"] if _viable(row)]
    covered_by_original = [row for row in viable if row["matches_original_target"]]
    alternatives = [row for row in viable if not row["matches_original_target"]]
    alternatives.sort(key=lambda row: (row["fit"] != "preferred_contextual", row["reading_id"]))
    scheduled = alternatives[: max_proposals - 1]
    unscheduled = alternatives[max_proposals - 1 :]

    requests: dict[str, dict[str, Any]] = {ORIGINAL_LANE_ID: original_request}
    for row in scheduled:
        visible = _reading_visible(row)
        claim_layer = _claim_layer_for_mode(row["proposition"]["answer_mode"])
        derived_frame = {
            "format": "answer-specific-reading-applicability-frame-v3.4.3",
            "claim_layer": claim_layer,
            "derivation": "answer_mode",
            "answer_mode": row["proposition"]["answer_mode"],
            "conditions": [],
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
            source_applicability_frame=derived_frame,
            source_facts=visible["missing_facts"],
            ranking_metadata=_reading_ranking(frame, row),
            reading_id=row["reading_id"],
            fit=row["fit"],
        )

    body = {
        "format": BUNDLE_FORMAT,
        "target_request": copy.deepcopy(target_request),
        "bound_target": copy.deepcopy(bound_target),
        "interpretation_request": copy.deepcopy(interpretation_request),
        "interpretation_binding": copy.deepcopy(interpretation_binding),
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
            {
                **_reading_visible(row),
                "reason": "proposal_budget_exhausted",
            }
            for row in unscheduled
        ],
        "rejected_readings": [
            _reading_visible(row)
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
        "original_target_preserved": True,
        "same_target_repair": False,
    }
    return legacy._seal(body)


def verify_proposal_bundle(bundle: dict[str, Any]) -> None:
    try:
        if not isinstance(bundle, dict) or bundle.get("format") != BUNDLE_FORMAT:
            raise ValueError("foreign V3.4.3 proposal bundle")
        rebuilt = prepare_proposal_bundle(
            bundle["target_request"],
            bundle["bound_target"],
            bundle["interpretation_request"],
            bundle["interpretation_binding"],
            bundle["applicability_request"],
            bundle["applicability_binding"],
            max_proposals=bundle["max_proposals"],
        )
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError("V3.4.3 proposal bundle is incomplete or foreign") from error
    if rebuilt != bundle:
        raise ValueError("V3.4.3 proposal bundle changed")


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
        value = legacy._strict_json_object(raw_bytes, "V3.4.3 lane answer response")
        authored = answers.LiteralAnswer.model_validate(value)
        target = copy.deepcopy(request["lane_literal_target"])
        target["evidence_ids"] = target.pop("question_evidence_ids")
        target.pop("context_evidence_ids")
        parsed = review.AnswerProposalV3.model_validate(
            {**authored.model_dump(mode="json"), "interpretation": target}
        )
        review._validate_proposal_semantics(_base_proposal_request(bundle), parsed)
    except (KeyError, TypeError, ValueError) as error:
        return {
            **base,
            "status": "invalid",
            "operational_reason": "v343_proposal_invalid",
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
            "request_sha256": _base_proposal_request(bundle)["request_sha256"],
            "citation_catalog_sha256": _base_proposal_request(bundle)["citation_catalog_sha256"],
            "raw_sha256": base["raw_sha256"],
            "proposal": review._bound_semantic(parsed),
        },
        "selected_target_derived_in_code": True,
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
        "operational_reason": "v343_proposal_missing",
    }


def verify_proposal_result(bundle: dict[str, Any], lane_id: str, result: dict[str, Any]) -> None:
    request = _proposal_request_for(bundle, lane_id)
    if isinstance(result, dict) and result.get("status") == "missing":
        if result != record_missing_proposal(bundle, lane_id):
            raise ValueError("missing V3.4.3 proposal result changed")
        return
    if (
        not isinstance(result, dict)
        or result.get("lane_id") != lane_id
        or result.get("request_sha256") != request["request_sha256"]
        or not isinstance(result.get("raw_hex"), str)
    ):
        raise ValueError("V3.4.3 proposal result is invalid or foreign")
    try:
        rebuilt = validate_proposal(bundle, lane_id, bytes.fromhex(result["raw_hex"]))
    except (TypeError, ValueError) as error:
        raise ValueError("V3.4.3 proposal result bytes are invalid") from error
    if rebuilt != result:
        raise ValueError("V3.4.3 proposal result changed")


def _review_facts(request: dict[str, Any], candidate: dict[str, Any]) -> list[dict[str, Any]]:
    facts: list[dict[str, Any]] = copy.deepcopy(request["source_facts"])
    facts.extend(
        {
            "fact_id": f"u{index:03d}",
            "description": item["description"],
            "origin": "candidate_uncertainty",
            "evidence_ids": copy.deepcopy(item["evidence_ids"]),
            "affected_ground_indices": copy.deepcopy(item["affected_ground_indices"]),
        }
        for index, item in enumerate(candidate["uncertainties"])
    )
    ids = [item["fact_id"] for item in facts]
    if len(ids) != len(set(ids)):
        raise ValueError("review fact identities collide")
    return facts


def _review_schema(
    fact_ids: list[str], catalog: list[dict[str, Any]], candidate: str, claim_layer: str
) -> dict[str, Any]:
    schema: dict[str, Any] = LayeredAnswerRevalidation.model_json_schema()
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
            "stage": "layered_answer_revalidation",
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
        raise ValueError("not a V3.4.3 layered revalidation request")
    lane_id = request.get("lane_id")
    if not isinstance(lane_id, str):
        raise ValueError("V3.4.3 review lacks a lane identity")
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
            "stage": "layered_answer_revalidation",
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
        raise ValueError("V3.4.3 review request binding or reconstruction changed")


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


def _exact_layer_value(reply: LayeredApplicabilityAssessment) -> LayerValue:
    if reply.claim_layer in {"conditional_route", "rule_or_type"}:
        return reply.rule_existence
    if reply.claim_layer == "present_eligibility":
        return reply.individual_applicability
    if reply.claim_layer == "actual_outcome":
        return reply.successful_outcome
    raise ValueError("unknown applicability claim layer")


def _fact_blocks(claim_layer: str, item: FactAssessment) -> bool:
    if item.status != "unknown":
        return False
    if item.effect in {"answer_changes", "unresolved"}:
        return True
    if item.effect == "outcome_only" and claim_layer == "actual_outcome":
        return True
    return False


def _validate_review_semantics(request: dict[str, Any], reply: LayeredAnswerRevalidation) -> None:
    fact_ids = [item["fact_id"] for item in request["fact_catalog"]]
    if set(reply.fact_assessments) != set(fact_ids):
        raise ValueError("fact review must cover exactly the code-owned fact catalog")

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
    candidate = request["frozen_candidate"]["answer"]
    exact = _exact_layer_value(reply.applicability)
    blockers = [
        reply.target_layer.status != "supported",
        reply.decisive_rule.status != "supported",
        reply.reported_facts.status != "supported",
        reply.scope_interpretation.status != "supported",
        exact != candidate,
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
        raise ValueError("retain conflicts with exact-layer or answer-material review findings")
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
        value = legacy._strict_json_object(raw_bytes, "V3.4.3 layered review response")
        reply = LayeredAnswerRevalidation.model_validate(value)
        _validate_review_semantics(request, reply)
    except (TypeError, ValueError) as error:
        return {
            **base,
            "status": "invalid",
            "operational_reason": "v343_revalidation_invalid",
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
        raise ValueError("V3.4.3 review result is invalid or foreign")
    try:
        rebuilt = validate_review(bundle, request, bytes.fromhex(result["raw_hex"]))
    except (TypeError, ValueError) as error:
        raise ValueError("V3.4.3 review result bytes are invalid") from error
    if rebuilt != result:
        raise ValueError("V3.4.3 review result changed")


def resolve_lanes(
    bundle: dict[str, Any],
    proposal_results: dict[str, dict[str, Any]],
    review_results: dict[str, tuple[dict[str, Any], dict[str, Any]]],
) -> dict[str, Any]:
    """Resolve scheduled lanes without treating unscheduled alternatives as failures."""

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
        len([row for row in full_frame["readings"] if _viable(row)]) > 1
        or full_frame["preference_status"] != "unique_preference"
    )
    if primary["status"] == "binary":
        whole = "original_target_resolved"
    elif binary_scoped:
        whole = "scoped_answers_with_original_unresolved"
    else:
        whole = "unresolved"

    body = {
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
