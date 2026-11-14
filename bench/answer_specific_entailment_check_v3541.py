"""Additive V3.5.4.1: distinguish indicators from residual target-required facts.

V3.5.4 replies retain their original validator and outcomes. This profile does
not dispatch, invent observations, or relax independent V3.5.3 binary review.
"""

from __future__ import annotations

import copy
from typing import Annotated, Any, Literal

from pydantic import Field, StrictInt

from bench import answer_specific_entailment_check_v354 as previous
from bench import answer_specific_original_target_v353 as native
from bench import answer_specific_policy_qualification_v32 as answers
from bench import answer_specific_review as legacy
from bench.answer_specific_review import Record

PROTOCOL = "answer-specific-abstention-entailment-proposal-v3.5.4.1"
RESULT_FORMAT = "answer-specific-abstention-entailment-result-v3.5.4.1"
REUSE_MODE = previous.REUSE_MODE
GroundIndex = Annotated[StrictInt, Field(ge=0)]

PROMPT = (
    previous.PROMPT.replace("EntailmentCheckReply", "EntailmentCheckReplyV3541")
    + """
V3.5.4.1 contract: a missing indicator and an underlying target premise are different claims.
If a label/button is unnecessary but the underlying designation still needs evidence, classify
the indicator as absent_but_not_necessary, explain that in justification_ground_indices, and
record the remaining designation in residual_evidence_needs. Do not mark a missing premise as
derived just because the indicator is unnecessary. derivation_ground_indices establish a
derived proposition; justification_ground_indices explain a nonessential indicator.
Each residual need is a still-required unknown and must have a specific evidence_request.
Any residual need or necessary/unsettled selected fact requires abstain with explicit remaining
uncertainty. If supplied policy plus facts already settles the exact target, cite the derivation
instead of demanding an unneeded indicator. No residual need may be dropped to obtain a binary.
Return exactly the advertised discriminated schema; do not reuse the V3.5.4 reply contract.
"""
)


class ResidualEvidenceNeed(Record):
    need_id: str = Field(pattern=r"^n[0-9]{3}$")
    premise: str = Field(min_length=1)
    reason: str = Field(min_length=1)
    evidence_ids: tuple[str, ...] = Field(min_length=1)
    source_fact_ids: tuple[str, ...] = ()
    evidence_request: str = Field(min_length=1)


class Assessment(Record):
    uncertainty_id: str = Field(pattern=r"^u[0-9]{3}$")
    reason: str = Field(min_length=1)
    evidence_ids: tuple[str, ...] = Field(min_length=1)
    record_observation_ids: tuple[str, ...] = ()


class Derived(Assessment):
    status: Literal["derivable_from_supplied_evidence"]
    derivation_ground_indices: tuple[GroundIndex, ...] = Field(min_length=1)
    justification_ground_indices: tuple[()] = ()
    evidence_request: None = None


class NonessentialIndicator(Assessment):
    status: Literal["absent_but_not_necessary"]
    justification_ground_indices: tuple[GroundIndex, ...] = Field(min_length=1)
    derivation_ground_indices: tuple[()] = ()
    evidence_request: None = None


class NecessaryMissing(Assessment):
    status: Literal["absent_and_necessary", "unsettled_source_record_correspondence"]
    evidence_request: str = Field(min_length=1)
    derivation_ground_indices: tuple[()] = ()
    justification_ground_indices: tuple[()] = ()


FactAssessment = Annotated[
    Derived | NonessentialIndicator | NecessaryMissing, Field(discriminator="status")
]


class EntailmentCheckReplyV3541(Record):
    missing_fact_assessments: tuple[FactAssessment, ...] = Field(min_length=1)
    residual_evidence_needs: tuple[ResidualEvidenceNeed, ...] = ()
    proposal: answers.LiteralAnswer


def _response_schema(request: dict[str, Any]) -> dict[str, Any]:
    schema: dict[str, Any] = EntailmentCheckReplyV3541.model_json_schema()
    selected = [r["uncertainty_id"] for r in request["selected_missing_facts"]]
    observations = [r["observation_id"] for r in request["typed_record_observations"]]
    sources = [r["fact_id"] for r in request["native_qualification"]["source_facts"]]
    citations = [r["citation_id"] for r in request["citation_catalog"]]
    for name in ("Derived", "NonessentialIndicator", "NecessaryMissing", "ResidualEvidenceNeed"):
        props = schema["$defs"][name]["properties"]
        props["evidence_ids"]["items"] = {"enum": citations}
        if "uncertainty_id" in props:
            props["uncertainty_id"]["enum"] = selected
            props["record_observation_ids"].update(items={"enum": observations}, uniqueItems=True)
        else:
            props["source_fact_ids"].update(
                items={"enum": sources} if sources else False, uniqueItems=True
            )
        for field in ("derivation_ground_indices", "justification_ground_indices"):
            if field in props:
                props[field]["uniqueItems"] = True
    assessments = schema["properties"]["missing_fact_assessments"]
    assessments.update(minItems=len(selected), maxItems=len(selected))
    assessments["allOf"] = [
        {
            "contains": {
                "properties": {"uncertainty_id": {"const": uid}},
                "required": ["uncertainty_id"],
            }
        }
        for uid in selected
    ]
    unresolved = ["absent_and_necessary", "unsettled_source_record_correspondence"]
    schema["allOf"] = [
        {
            "if": {"properties": {"proposal": {"properties": {"answer": {"enum": ["yes", "no"]}}}}},
            "then": {
                "properties": {
                    "residual_evidence_needs": {"maxItems": 0},
                    "missing_fact_assessments": {
                        "items": {"properties": {"status": {"not": {"enum": unresolved}}}}
                    },
                }
            },
            "else": {
                "anyOf": [
                    {
                        "properties": {"residual_evidence_needs": {"minItems": 1}},
                        "required": ["residual_evidence_needs"],
                    },
                    {
                        "properties": {
                            "missing_fact_assessments": {
                                "contains": {"properties": {"status": {"enum": unresolved}}}
                            }
                        }
                    },
                ],
                "properties": {
                    "proposal": {
                        "properties": {"uncertainties": {"minItems": 1}},
                        "required": ["uncertainties"],
                    }
                },
            },
        }
    ]
    return schema


def prepare_request(
    bundle: dict[str, Any],
    lane_id: str,
    frozen_abstention_result: dict[str, Any],
    assessment_basis: dict[str, Any] | previous.AssessmentBasis,
    record_observations: list[dict[str, Any] | previous.TypedRecordObservation]
    | tuple[dict[str, Any] | previous.TypedRecordObservation, ...],
    *,
    selected_uncertainty_ids: tuple[str, ...] | None = None,
    proposition_guardrails: tuple[str, ...] = previous.DEFAULT_GUARDRAILS,
) -> dict[str, Any]:
    original = previous.prepare_request(
        bundle,
        lane_id,
        frozen_abstention_result,
        assessment_basis,
        record_observations,
        selected_uncertainty_ids=selected_uncertainty_ids,
        proposition_guardrails=proposition_guardrails,
    )
    return legacy._seal(
        {
            **{k: v for k, v in original.items() if k != "request_sha256"},
            "protocol": PROTOCOL,
            "prompt": PROMPT,
            "response_schema": _response_schema(original),
        }
    )


def verify_request(bundle: dict[str, Any], parent: dict[str, Any], request: dict[str, Any]) -> None:
    if request.get("protocol") != PROTOCOL:
        raise ValueError("not a V3.5.4.1 request")
    try:
        expected = prepare_request(
            bundle,
            request["lane_id"],
            parent,
            request["assessment_basis"],
            request["typed_record_observations"],
            selected_uncertainty_ids=tuple(
                row["uncertainty_id"] for row in request["selected_missing_facts"]
            ),
            proposition_guardrails=tuple(request["proposition_guardrails"]),
        )
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError("incomplete or foreign V3.5.4.1 request") from error
    if request != expected:
        raise ValueError("V3.5.4.1 request binding changed")


def _semantics(request: dict[str, Any], reply: EntailmentCheckReplyV3541) -> None:
    expected = {row["uncertainty_id"] for row in request["selected_missing_facts"]}
    actual = [row.uncertainty_id for row in reply.missing_fact_assessments]
    if len(actual) != len(set(actual)) or set(actual) != expected:
        raise ValueError("assess exactly the selected frozen missing facts")
    observations = {row["observation_id"] for row in request["typed_record_observations"]}
    source_facts = {row["fact_id"] for row in request["native_qualification"]["source_facts"]}
    grounds = reply.proposal.grounds
    unresolved = False
    for assessment in reply.missing_fact_assessments:
        previous._check_evidence(request, assessment.evidence_ids)
        if len(set(assessment.record_observation_ids)) != len(assessment.record_observation_ids):
            raise ValueError("duplicate observation link")
        if not set(assessment.record_observation_ids) <= observations:
            raise ValueError("foreign record observation")
        indices = assessment.derivation_ground_indices or assessment.justification_ground_indices
        if len(set(indices)) != len(indices) or any(i < 0 or i >= len(grounds) for i in indices):
            raise ValueError("invalid reasoning ground indices")
        linked = [grounds[i] for i in indices]
        if isinstance(assessment, Derived):
            if not any(g.kind == "inference" for g in linked):
                raise ValueError("derived proposition must be an inference, not a new observation")
        if linked and not any(set(g.evidence_ids) & set(assessment.evidence_ids) for g in linked):
            raise ValueError("reasoning grounds must be citation-linked")
        unresolved |= isinstance(assessment, NecessaryMissing)
    need_ids = [need.need_id for need in reply.residual_evidence_needs]
    if len(need_ids) != len(set(need_ids)):
        raise ValueError("duplicate residual need")
    for need in reply.residual_evidence_needs:
        previous._check_evidence(request, need.evidence_ids)
        if len(set(need.source_fact_ids)) != len(need.source_fact_ids):
            raise ValueError("duplicate residual source fact")
        if not set(need.source_fact_ids) <= source_facts:
            raise ValueError("foreign residual source fact")
    unresolved |= bool(reply.residual_evidence_needs)
    if reply.proposal.answer in {"yes", "no"} and unresolved:
        raise ValueError("binary cannot bypass an unresolved required premise")
    if reply.proposal.answer == "abstain":
        if not unresolved or not reply.proposal.uncertainties:
            raise ValueError("abstention needs explicit unresolved premises and uncertainty")


def validate_reply(
    bundle: dict[str, Any], parent: dict[str, Any], request: dict[str, Any], raw_bytes: bytes
) -> dict[str, Any]:
    verify_request(bundle, parent, request)
    base = {
        "format": RESULT_FORMAT,
        "request_sha256": request["request_sha256"],
        "lane_id": request["lane_id"],
        "raw_sha256": legacy._bytes_digest(raw_bytes) if isinstance(raw_bytes, bytes) else None,
        "raw_hex": raw_bytes.hex() if isinstance(raw_bytes, bytes) else None,
        "original_abstention_raw_sha256": parent["raw_sha256"],
        "released_answer": "abstain",
        "publication_authority": "none",
    }
    try:
        obj = legacy._strict_json_object(raw_bytes, "V3.5.4.1 reply")
        reply = EntailmentCheckReplyV3541.model_validate(obj)
        _semantics(request, reply)
        proposed = native.validate_proposal(
            bundle, request["lane_id"], previous._canonical(obj["proposal"])
        )
        if proposed["status"] != "valid":
            raise ValueError("nested proposal failed unchanged native validation")
    except (TypeError, ValueError, UnicodeError) as error:
        return {**base, "status": "invalid", "error": str(error), "review_eligible": False}
    return {
        **base,
        "status": "valid",
        "reply": {**reply.model_dump(mode="json"), "proposal": copy.deepcopy(obj["proposal"])},
        "proposal_result": proposed,
        "native_proposal_raw_sha256": proposed["raw_sha256"],
        "proposed_answer": proposed["wire_answer"]["answer"],
        "review_eligible": proposed["wire_answer"]["answer"] in {"yes", "no"},
        "original_abstention_preserved": True,
        "historical_score_modified": False,
    }


def verify_result(
    bundle: dict[str, Any], parent: dict[str, Any], request: dict[str, Any], result: dict[str, Any]
) -> None:
    verify_request(bundle, parent, request)
    try:
        if result.get("format") != RESULT_FORMAT:
            raise ValueError("foreign result format")
        expected = validate_reply(bundle, parent, request, bytes.fromhex(result["raw_hex"]))
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError("invalid or foreign V3.5.4.1 result") from error
    if result != expected:
        raise ValueError("V3.5.4.1 result changed")


def prepare_independent_review(
    bundle: dict[str, Any], parent: dict[str, Any], request: dict[str, Any], result: dict[str, Any]
) -> dict[str, Any]:
    verify_result(bundle, parent, request, result)
    if result["status"] != "valid" or not result["review_eligible"]:
        raise ValueError("only valid binary offers receive independent review")
    return native.prepare_review_request(bundle, result["proposal_result"])
