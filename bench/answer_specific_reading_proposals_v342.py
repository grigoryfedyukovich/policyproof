"""Reading-specific proposal and independent revalidation arm (V3.4.2).

This opt-in arm deliberately leaves the V3.4/V3.4.1 uniqueness gate unchanged.
Instead, it consumes an already frozen interpretation binding and prepares one
answer request for every viable reading (preferred or plausible alternative),
including readings the interpretation author marked source-unresolved.  Scope or
mode mismatches remain rejected and are never dispatched.

Binary reading answers receive a separate source-only revalidation request.  A
review can retain or reject the answer but cannot replace it.  Model abstentions,
invalid replies, missing reviews, and semantic review rejections remain distinct.
The resulting bundle exposes scoped reading answers while keeping whole-question
ambiguity and the original target visible.
"""

from __future__ import annotations

import copy
from typing import Any, Literal, cast

from pydantic import Field

from bench import answer_specific_interpretation_v34 as interpretation
from bench import answer_specific_policy_qualification_v32 as answers
from bench import answer_specific_review as legacy
from bench import answer_specific_review_v3 as review
from bench.answer_specific_review import Record

PROTOCOL = "answer-specific-reading-proposal-v3.4.2"
BUNDLE_FORMAT = "answer-specific-reading-proposal-bundle-v3.4.2"
REVIEW_PROTOCOL = "answer-specific-reading-revalidation-v3.4.2"
REVIEW_FORMAT = "answer-specific-reading-revalidation-v3.4.2"
RESOLUTION_FORMAT = "answer-specific-reading-resolution-v3.4.2"

PROPOSAL_PROMPT = """Answer only reading_literal_target using the complete policy, literal
question and scenario.  This request is one member of a reading-specific proposal arm.  The
question may have other plausible readings; their existence is metadata, not a reason to
abstain from this exact reading.  Do not substitute another reading and do not broaden or
weaken this reading's modality, quantifier, time, scope or conditions.

Return a source-cited YES, NO or abstain with grounds, decisive ground indices, rationale and
remaining uncertainties.  A prior source-resolvability judgment is intentionally not supplied:
resolve this reading from the source yourself.  Preserve genuine missing facts as uncertainty.
Source-rule citations must be policy text; observed-fact citations must be question/scenario;
inference may cite any supplied citation domain.  A permission or route claim is not completed
approval.  A negative claim applies only to the stated reading scope and must not silently
become a negative about every broader route or legal basis.  Return exactly one LiteralAnswer
schema-root JSON object and no interpretation, evaluator labels or bookkeeping."""

REVIEW_PROMPT = """Independently revalidate the frozen binary candidate against the complete
policy, literal question/scenario and exact reading_literal_target.  Do not replace the answer,
choose a different reading, use evaluator labels, or treat contextual preference or a prior
source-resolvability judgment as authority.  Return retain only if this exact YES/NO is supported.

Check the decisive rule, every reported fact used by the answer, the exact scope/modality and
any interpretation assumption, and every code-owned missing fact. IDs mNNN come from the
reading; IDs uNNN cover uncertainties newly raised by this candidate. Reassess each missing fact's
materiality for this exact reading.  For a NO, address relevant alternative bases within the
stated scope; do not generalize a failure under one provision into NO under every route.  For a
permission/route reading, confirm the candidate did not strengthen permission into completed
approval or outcome.  Unresolved or answer-changing material facts block retain; operational or
schema failures are not model abstentions.  Citations establish provenance, not semantic proof.
Return exactly one ReadingAnswerRevalidation schema-root JSON object."""

REVIEW_PROMPT += """
Cite policy for decisive_rule; question/scenario for reported_facts and scope_interpretation;
and both policy and question/scenario for each missing_fact_assessment. Non-not_applicable
alternative_bases needs policy, and non-not_applicable permission_outcome needs both policy and
question/scenario. Use real supplied citation IDs even for not_applicable rows. For a negative
candidate, alternative_bases cannot be not_applicable. For permission, permission_to_apply or
route_exists, permission_outcome cannot be not_applicable. A retain decision requires every
check to support retention, every missing fact to be answer-invariant, and required alternative
and permission checks to be covered/preserved. A reject decision must identify an actual defect."""

CheckStatus = Literal["supported", "defective", "unresolved"]
MissingEffect = Literal["answer_changes", "answer_invariant", "unresolved"]
AlternativeBasisStatus = Literal["covered", "missing", "unresolved", "not_applicable"]
PermissionOutcomeStatus = Literal["preserved", "strengthened", "unresolved", "not_applicable"]
ReviewDecision = Literal["retain", "reject"]


class ReviewCheck(Record):
    status: CheckStatus
    reason: str = Field(min_length=1)
    evidence_ids: tuple[str, ...] = Field(min_length=1)


class MissingFactAssessment(Record):
    effect: MissingEffect
    reason: str = Field(min_length=1)
    evidence_ids: tuple[str, ...] = Field(min_length=1)


class AlternativeBasisCheck(Record):
    status: AlternativeBasisStatus
    reason: str = Field(min_length=1)
    evidence_ids: tuple[str, ...] = Field(min_length=1)


class PermissionOutcomeCheck(Record):
    status: PermissionOutcomeStatus
    reason: str = Field(min_length=1)
    evidence_ids: tuple[str, ...] = Field(min_length=1)


class ReadingAnswerRevalidation(Record):
    decision: ReviewDecision
    decisive_rule: ReviewCheck
    reported_facts: ReviewCheck
    scope_interpretation: ReviewCheck
    missing_fact_assessments: dict[str, MissingFactAssessment]
    alternative_bases: AlternativeBasisCheck
    permission_outcome: PermissionOutcomeCheck
    summary: str = Field(min_length=1)


_PERMISSION_MODES = {
    "permission",
    "permission_to_apply",
    "route_exists",
}


def _viable(row: dict[str, Any]) -> bool:
    return row["fit"] in {"preferred_contextual", "plausible_alternative"}


def _reading(binding: dict[str, Any], reading_id: str) -> dict[str, Any]:
    for row in binding["frame"]["readings"]:
        if row["reading_id"] == reading_id:
            return cast(dict[str, Any], row)
    raise ValueError("reading is not present in the interpretation frame")


def _base_proposal_request(bundle: dict[str, Any]) -> dict[str, Any]:
    target_request = bundle["target_request"]
    return review.prepare_proposal(
        target_request["public"],
        source_snapshot_identity=target_request["source_snapshot_identity"],
    )


def _model_reading(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "reading_id": row["reading_id"],
        "fit": row["fit"],
        "proposition": copy.deepcopy(row["proposition"]),
        "interpretation_reason": row["interpretation_reason"],
        "interpretation_evidence_ids": copy.deepcopy(row["interpretation_evidence_ids"]),
        "missing_facts": [
            {
                "missing_fact_id": f"m{index:03d}",
                "description": item["description"],
                "evidence_ids": copy.deepcopy(item["evidence_ids"]),
            }
            for index, item in enumerate(row["missing_facts"])
        ],
    }


def _ranking_metadata(frame: dict[str, Any], row: dict[str, Any]) -> dict[str, Any]:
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


def _proposal_request(
    target_request: dict[str, Any],
    bound_target: dict[str, Any],
    interpretation_request: dict[str, Any],
    interpretation_binding: dict[str, Any],
    row: dict[str, Any],
) -> dict[str, Any]:
    visible = _model_reading(row)
    return legacy._seal(
        {
            "protocol": PROTOCOL,
            "stage": "reading_specific_answer_generation",
            "prompt": PROPOSAL_PROMPT,
            "public": copy.deepcopy(target_request["public"]),
            "citation_catalog": copy.deepcopy(target_request["citation_catalog"]),
            "source_snapshot_identity": target_request["source_snapshot_identity"],
            "original_target_request_sha256": target_request["request_sha256"],
            "original_target_sha256": bound_target["target_sha256"],
            "interpretation_request_sha256": interpretation_request["request_sha256"],
            "interpretation_frame_sha256": interpretation_binding["frame_sha256"],
            "reading_id": row["reading_id"],
            "reading_literal_target": copy.deepcopy(row["proposition"]),
            "reading_missing_facts": visible["missing_facts"],
            "ranking_metadata": _ranking_metadata(interpretation_binding["frame"], row),
            "response_schema": answers.LiteralAnswer.model_json_schema(),
        }
    )


def prepare_proposal_bundle(
    target_request: dict[str, Any],
    bound_target: dict[str, Any],
    interpretation_request: dict[str, Any],
    interpretation_binding: dict[str, Any],
) -> dict[str, Any]:
    """Prepare one independent answer request for every viable reading.

    The interpretation author's support_status is preserved only in the sealed bundle and is
    intentionally omitted from model requests; it cannot veto generation or prime the answer.
    """

    interpretation.verify_interpretation_binding(
        target_request, bound_target, interpretation_request, interpretation_binding
    )
    frame = interpretation_binding["frame"]
    requests = {
        row["reading_id"]: _proposal_request(
            target_request,
            bound_target,
            interpretation_request,
            interpretation_binding,
            row,
        )
        for row in frame["readings"]
        if _viable(row)
    }
    body = {
        "format": BUNDLE_FORMAT,
        "target_request": copy.deepcopy(target_request),
        "bound_target": copy.deepcopy(bound_target),
        "interpretation_request": copy.deepcopy(interpretation_request),
        "interpretation_binding": copy.deepcopy(interpretation_binding),
        "ranking_metadata": {
            "preference_status": frame["preference_status"],
            "preference_reason": frame["preference_reason"],
            "preference_evidence_ids": copy.deepcopy(frame["preference_evidence_ids"]),
            "preferred_reading_id": frame["preferred_reading_id"],
        },
        "source_author_support_status": {
            row["reading_id"]: row["support_status"] for row in frame["readings"] if _viable(row)
        },
        "requests": requests,
        "rejected_readings": [
            _model_reading(row) for row in frame["readings"] if row["fit"] == "scope_mode_mismatch"
        ],
        "generation_requires_unique_preference": False,
        "generation_requires_source_definite": False,
        "original_target_preserved": True,
        "same_target_repair": False,
    }
    return legacy._seal(body)


def verify_proposal_bundle(bundle: dict[str, Any]) -> None:
    try:
        if not isinstance(bundle, dict) or bundle.get("format") != BUNDLE_FORMAT:
            raise ValueError("foreign reading-specific proposal bundle")
        rebuilt = prepare_proposal_bundle(
            bundle["target_request"],
            bundle["bound_target"],
            bundle["interpretation_request"],
            bundle["interpretation_binding"],
        )
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError("reading-specific proposal bundle is incomplete or foreign") from error
    if rebuilt != bundle:
        raise ValueError("reading-specific proposal bundle changed")


def _proposal_request_for(bundle: dict[str, Any], reading_id: str) -> dict[str, Any]:
    verify_proposal_bundle(bundle)
    try:
        return cast(dict[str, Any], bundle["requests"][reading_id])
    except KeyError as error:
        raise ValueError("reading has no viable proposal request") from error


def validate_proposal(bundle: dict[str, Any], reading_id: str, raw_bytes: bytes) -> dict[str, Any]:
    """Validate one first-response reading proposal without applying source-support gates."""

    request = _proposal_request_for(bundle, reading_id)
    base = {
        "request_sha256": request["request_sha256"],
        "reading_id": reading_id,
        "raw_sha256": legacy._bytes_digest(raw_bytes) if isinstance(raw_bytes, bytes) else None,
        "raw_hex": raw_bytes.hex() if isinstance(raw_bytes, bytes) else None,
        "selected_target_sha256": legacy.digest(request["reading_literal_target"]),
    }
    try:
        value = legacy._strict_json_object(raw_bytes, "reading-specific answer response")
        authored = answers.LiteralAnswer.model_validate(value)
        target = copy.deepcopy(request["reading_literal_target"])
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
            "operational_reason": "reading_proposal_invalid",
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
        "source_author_support_status_seen": False,
        "semantic_truth_verified": False,
        "publication_authority": "none",
    }


def record_missing_proposal(bundle: dict[str, Any], reading_id: str) -> dict[str, Any]:
    """Represent an absent first response without inventing empty response bytes."""
    request = _proposal_request_for(bundle, reading_id)
    return {
        "request_sha256": request["request_sha256"],
        "reading_id": reading_id,
        "raw_sha256": None,
        "raw_hex": None,
        "selected_target_sha256": legacy.digest(request["reading_literal_target"]),
        "status": "missing",
        "operational_reason": "reading_proposal_missing",
    }


def verify_proposal_result(bundle: dict[str, Any], reading_id: str, result: dict[str, Any]) -> None:
    request = _proposal_request_for(bundle, reading_id)
    if isinstance(result, dict) and result.get("status") == "missing":
        if result != record_missing_proposal(bundle, reading_id):
            raise ValueError("missing proposal result changed")
        return
    if (
        not isinstance(result, dict)
        or result.get("reading_id") != reading_id
        or result.get("request_sha256") != request["request_sha256"]
        or not isinstance(result.get("raw_hex"), str)
    ):
        raise ValueError("reading proposal result is invalid or foreign")
    try:
        rebuilt = validate_proposal(bundle, reading_id, bytes.fromhex(result["raw_hex"]))
    except (TypeError, ValueError) as error:
        raise ValueError("reading proposal result bytes are invalid") from error
    if rebuilt != result:
        raise ValueError("reading proposal result changed")


def _review_schema(
    missing_fact_ids: list[str], catalog: list[dict[str, Any]], answer: str, mode: str
) -> dict[str, Any]:
    schema: dict[str, Any] = ReadingAnswerRevalidation.model_json_schema()
    schema["properties"]["missing_fact_assessments"] = {
        "type": "object",
        "properties": {
            item: {"$ref": "#/$defs/MissingFactAssessment"} for item in missing_fact_ids
        },
        "required": missing_fact_ids,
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

    for field, group in (
        ("decisive_rule", policy),
        ("reported_facts", context),
        ("scope_interpretation", context),
    ):
        schema["properties"][field] = {
            "allOf": [
                {"$ref": "#/$defs/ReviewCheck"},
                {"properties": {"evidence_ids": evidence(group)}},
            ]
        }
    schema["$defs"]["MissingFactAssessment"]["properties"]["evidence_ids"] = evidence(
        policy, context
    )
    for name, definition, groups in (
        ("alternative_bases", "AlternativeBasisCheck", [policy]),
        ("permission_outcome", "PermissionOutcomeCheck", [policy, context]),
    ):
        schema["$defs"][definition]["properties"]["evidence_ids"] = evidence()
        schema["$defs"][definition]["allOf"] = [
            {
                "if": {"properties": {"status": {"not": {"const": "not_applicable"}}}},
                "then": {"properties": {"evidence_ids": evidence(*groups)}},
            }
        ]
        if (name == "alternative_bases" and answer == "no") or (
            name == "permission_outcome" and mode in _PERMISSION_MODES
        ):
            statuses = schema["$defs"][definition]["properties"]["status"]["enum"]
            schema["$defs"][definition]["properties"]["status"]["enum"] = [
                s for s in statuses if s != "not_applicable"
            ]
    return schema


def _review_missing_facts(
    proposal_request: dict[str, Any], candidate: dict[str, Any]
) -> list[dict[str, Any]]:
    source_facts: list[dict[str, Any]] = copy.deepcopy(proposal_request["reading_missing_facts"])
    return source_facts + [
        {
            "missing_fact_id": f"u{index:03d}",
            "description": item["description"],
            "evidence_ids": copy.deepcopy(item["evidence_ids"]),
            "origin": "candidate_uncertainty",
            "affected_ground_indices": copy.deepcopy(item["affected_ground_indices"]),
        }
        for index, item in enumerate(candidate["uncertainties"])
    ]


def prepare_review_request(
    bundle: dict[str, Any], proposal_result: dict[str, Any]
) -> dict[str, Any]:
    """Prepare an independent review request for one valid binary proposal."""

    reading_id = cast(str, proposal_result.get("reading_id"))
    verify_proposal_result(bundle, reading_id, proposal_result)
    if proposal_result["status"] != "valid":
        raise ValueError("invalid proposal cannot be independently revalidated")
    answer = proposal_result["wire_answer"]["answer"]
    if answer not in {"yes", "no"}:
        raise ValueError("model abstention does not receive a binary revalidation call")
    request = _proposal_request_for(bundle, reading_id)
    missing = _review_missing_facts(request, proposal_result["wire_answer"])
    missing_ids = [item["missing_fact_id"] for item in missing]
    return legacy._seal(
        {
            "protocol": REVIEW_PROTOCOL,
            "stage": "reading_specific_answer_revalidation",
            "prompt": REVIEW_PROMPT,
            "public": copy.deepcopy(request["public"]),
            "citation_catalog": copy.deepcopy(request["citation_catalog"]),
            "source_snapshot_identity": request["source_snapshot_identity"],
            "proposal_request_sha256": request["request_sha256"],
            "proposal_raw_sha256": proposal_result["raw_sha256"],
            "candidate_sha256": legacy.digest(proposal_result["wire_answer"]),
            "reading_id": reading_id,
            "reading_literal_target": copy.deepcopy(request["reading_literal_target"]),
            "reading_missing_facts": copy.deepcopy(missing),
            "frozen_candidate": copy.deepcopy(proposal_result["wire_answer"]),
            "response_schema": _review_schema(
                missing_ids,
                request["citation_catalog"],
                answer,
                request["reading_literal_target"]["answer_mode"],
            ),
        }
    )


def verify_review_request(bundle: dict[str, Any], request: dict[str, Any]) -> None:
    if not isinstance(request, dict) or request.get("protocol") != REVIEW_PROTOCOL:
        raise ValueError("not a V3.4.2 reading revalidation request")
    reading_id = request.get("reading_id")
    if not isinstance(reading_id, str):
        raise ValueError("reading revalidation request lacks a reading identity")
    # Requests intentionally do not carry raw proposal bytes. Reconstruct the
    # expected request from the frozen visible candidate and proposal hashes instead.
    proposal_request = _proposal_request_for(bundle, reading_id)
    candidate = request.get("frozen_candidate")
    try:
        authored = answers.LiteralAnswer.model_validate(candidate)
    except (TypeError, ValueError) as error:
        raise ValueError("frozen candidate is malformed") from error
    if authored.answer not in {"yes", "no"}:
        raise ValueError("binary revalidation request carries a nonbinary candidate")
    if request.get("candidate_sha256") != legacy.digest(authored.model_dump(mode="json")):
        raise ValueError("frozen candidate identity changed")
    if request.get("proposal_request_sha256") != proposal_request["request_sha256"]:
        raise ValueError("review request belongs to another proposal request")
    if legacy.digest(request.get("reading_literal_target")) != legacy.digest(
        proposal_request["reading_literal_target"]
    ):
        raise ValueError("review target changed")
    missing = _review_missing_facts(proposal_request, authored.model_dump(mode="json"))
    expected = legacy._seal(
        {
            "protocol": REVIEW_PROTOCOL,
            "stage": "reading_specific_answer_revalidation",
            "prompt": REVIEW_PROMPT,
            "public": copy.deepcopy(proposal_request["public"]),
            "citation_catalog": copy.deepcopy(proposal_request["citation_catalog"]),
            "source_snapshot_identity": proposal_request["source_snapshot_identity"],
            "proposal_request_sha256": proposal_request["request_sha256"],
            "proposal_raw_sha256": request["proposal_raw_sha256"],
            "candidate_sha256": legacy.digest(authored.model_dump(mode="json")),
            "reading_id": reading_id,
            "reading_literal_target": copy.deepcopy(proposal_request["reading_literal_target"]),
            "reading_missing_facts": copy.deepcopy(missing),
            "frozen_candidate": authored.model_dump(mode="json"),
            "response_schema": _review_schema(
                [item["missing_fact_id"] for item in missing],
                proposal_request["citation_catalog"],
                authored.answer,
                proposal_request["reading_literal_target"]["answer_mode"],
            ),
        }
    )
    if expected != request:
        raise ValueError("reading revalidation request binding or reconstruction changed")


def _sources(request: dict[str, Any], ids: tuple[str, ...]) -> set[str]:
    catalog = legacy._citation_map(request)
    legacy._check_evidence(catalog, ids)
    return {catalog[item]["source"] for item in ids}


def _require_policy(request: dict[str, Any], ids: tuple[str, ...], field: str) -> None:
    if "policy_text" not in _sources(request, ids):
        raise ValueError(field + " requires policy evidence")


def _require_context(request: dict[str, Any], ids: tuple[str, ...], field: str) -> None:
    sources = _sources(request, ids)
    if not sources & {"question", "scenario"}:
        raise ValueError(field + " requires question/scenario evidence")


def _validate_review_semantics(request: dict[str, Any], reply: ReadingAnswerRevalidation) -> None:
    missing_ids = [item["missing_fact_id"] for item in request["reading_missing_facts"]]
    if set(reply.missing_fact_assessments) != set(missing_ids):
        raise ValueError("missing-fact review must cover exactly the code-owned missing facts")

    _require_policy(request, reply.decisive_rule.evidence_ids, "decisive rule check")
    _require_context(request, reply.reported_facts.evidence_ids, "reported facts check")
    _require_context(request, reply.scope_interpretation.evidence_ids, "scope check")
    _sources(request, reply.alternative_bases.evidence_ids)
    _sources(request, reply.permission_outcome.evidence_ids)
    for item in reply.missing_fact_assessments.values():
        _require_policy(request, item.evidence_ids, "missing-fact assessment")
        _require_context(request, item.evidence_ids, "missing-fact assessment")
    if reply.alternative_bases.status != "not_applicable":
        _require_policy(request, reply.alternative_bases.evidence_ids, "alternative-basis check")
    if reply.permission_outcome.status != "not_applicable":
        _require_policy(request, reply.permission_outcome.evidence_ids, "permission/outcome check")
        _require_context(request, reply.permission_outcome.evidence_ids, "permission/outcome check")

    candidate = request["frozen_candidate"]["answer"]
    mode = request["reading_literal_target"]["answer_mode"]
    blockers = [
        reply.decisive_rule.status != "supported",
        reply.reported_facts.status != "supported",
        reply.scope_interpretation.status != "supported",
        any(item.effect != "answer_invariant" for item in reply.missing_fact_assessments.values()),
    ]
    if candidate == "no":
        if reply.alternative_bases.status == "not_applicable":
            raise ValueError("negative review must address relevant alternative bases within scope")
        blockers.append(reply.alternative_bases.status != "covered")
    elif reply.alternative_bases.status not in {"covered", "not_applicable"}:
        blockers.append(True)

    if mode in _PERMISSION_MODES:
        if reply.permission_outcome.status == "not_applicable":
            raise ValueError("permission/route review must check outcome strengthening")
        blockers.append(reply.permission_outcome.status != "preserved")
    elif reply.permission_outcome.status not in {"preserved", "not_applicable"}:
        blockers.append(True)

    blocked = any(blockers)
    if reply.decision == "retain" and blocked:
        raise ValueError(
            "retain conflicts with a defective, unresolved, or material review finding"
        )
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
        "reading_id": request["reading_id"],
        "raw_sha256": legacy._bytes_digest(raw_bytes) if isinstance(raw_bytes, bytes) else None,
        "raw_hex": raw_bytes.hex() if isinstance(raw_bytes, bytes) else None,
    }
    try:
        value = legacy._strict_json_object(raw_bytes, "reading-specific revalidation response")
        reply = ReadingAnswerRevalidation.model_validate(value)
        _validate_review_semantics(request, reply)
    except (TypeError, ValueError) as error:
        return {
            **base,
            "status": "invalid",
            "operational_reason": "reading_revalidation_invalid",
            "error": str(error),
        }
    answer = request["frozen_candidate"]["answer"] if reply.decision == "retain" else "abstain"
    return {
        **base,
        "status": "valid",
        "operational_reason": None,
        "review": reply.model_dump(mode="json"),
        "review_disposition": reply.decision,
        "released_answer": answer,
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
        or result.get("reading_id") != request["reading_id"]
        or result.get("request_sha256") != request["request_sha256"]
        or not isinstance(result.get("raw_hex"), str)
    ):
        raise ValueError("reading review result is invalid or foreign")
    try:
        rebuilt = validate_review(bundle, request, bytes.fromhex(result["raw_hex"]))
    except (TypeError, ValueError) as error:
        raise ValueError("reading review result bytes are invalid") from error
    if rebuilt != result:
        raise ValueError("reading review result changed")


def resolve_readings(
    bundle: dict[str, Any],
    proposal_results: dict[str, dict[str, Any]],
    review_results: dict[str, tuple[dict[str, Any], dict[str, Any]]],
) -> dict[str, Any]:
    """Resolve every viable reading while preserving ambiguity and operational failures."""

    verify_proposal_bundle(bundle)
    expected_ids = list(bundle["requests"])
    if set(proposal_results) != set(expected_ids):
        raise ValueError("proposal result set must cover exactly all viable readings")
    extra_reviews = set(review_results) - set(expected_ids)
    if extra_reviews:
        raise ValueError("review result contains an unknown reading")

    rows: list[dict[str, Any]] = []
    for reading_id in expected_ids:
        row = _reading(bundle["interpretation_binding"], reading_id)
        proposal = proposal_results[reading_id]
        verify_proposal_result(bundle, reading_id, proposal)
        candidate = None
        if proposal["status"] == "valid":
            candidate = proposal["wire_answer"]["answer"]
        if reading_id in review_results:
            if candidate not in {"yes", "no"}:
                raise ValueError("review supplied for a nonbinary or invalid proposal")
            if review_results[reading_id][0] != prepare_review_request(bundle, proposal):
                raise ValueError("review does not belong to the exact proposal response")
        resolution_reason: str
        resolved = "abstain"
        review_state = "not_requested"
        operational_failure = False
        if proposal["status"] != "valid":
            resolution_reason = "proposal_operational_failure"
            operational_failure = True
        elif candidate == "abstain":
            resolution_reason = "model_abstention"
        elif reading_id not in review_results:
            resolution_reason = "review_operational_failure"
            review_state = "missing"
            operational_failure = True
        else:
            review_request, review_result = review_results[reading_id]
            verify_review_result(bundle, review_request, review_result)
            review_state = review_result["status"]
            if review_result["status"] != "valid":
                resolution_reason = "review_operational_failure"
                operational_failure = True
            elif review_result["review_disposition"] == "reject":
                resolution_reason = "independent_review_rejected"
                review_state = "rejected"
            else:
                resolved = cast(str, candidate)
                resolution_reason = "independent_review_retained"
                review_state = "retained"
        rows.append(
            {
                "reading_id": reading_id,
                "fit": row["fit"],
                "proposition": copy.deepcopy(row["proposition"]),
                "matches_original_target": row["matches_original_target"],
                "source_author_support_status": bundle["source_author_support_status"][reading_id],
                "proposal_status": proposal["status"],
                "candidate_answer": candidate,
                "review_state": review_state,
                "resolved_answer": resolved,
                "resolution_reason": resolution_reason,
                "operational_failure": operational_failure,
            }
        )

    preferred_id: str | None = bundle["ranking_metadata"]["preferred_reading_id"]
    primary = next((row for row in rows if row["reading_id"] == preferred_id), None)
    if primary is not None and primary["resolved_answer"] in {"yes", "no"}:
        empirical_primary = {
            "answer": primary["resolved_answer"],
            "status": "binary",
            "reading_id": primary["reading_id"],
            "scope": primary["proposition"]["scope"],
            "matches_original_target": primary["matches_original_target"],
            "scope_changed": not primary["matches_original_target"],
            "reason": "contextually_preferred_reading_independently_retained",
        }
    else:
        empirical_primary = {
            "answer": None if primary is not None and primary["operational_failure"] else "abstain",
            "status": (
                "interpretation_abstention"
                if primary is None
                else "operational_failure"
                if primary["operational_failure"]
                else "model_abstention"
                if primary["resolution_reason"] == "model_abstention"
                else "review_rejected"
            ),
            "reading_id": preferred_id,
            "scope": None if primary is None else primary["proposition"]["scope"],
            "matches_original_target": False
            if primary is None
            else primary["matches_original_target"],
            "scope_changed": False if primary is None else not primary["matches_original_target"],
            "reason": (
                "no_contextually_preferred_reading"
                if primary is None
                else "preferred_reading_not_independently_retained"
            ),
        }

    binary_rows = [row for row in rows if row["resolved_answer"] in {"yes", "no"}]
    unresolved_rows = [row for row in rows if row["resolved_answer"] == "abstain"]
    ambiguity_visible = (
        len(rows) > 1 or bundle["ranking_metadata"]["preference_status"] != "unique_preference"
    )
    if binary_rows and ambiguity_visible:
        whole_question = "scoped_answers_with_ambiguity"
    elif len(binary_rows) == 1 and binary_rows[0]["matches_original_target"]:
        whole_question = "original_target_resolved"
    elif binary_rows:
        whole_question = "scoped_answer_only"
    else:
        whole_question = "unresolved"

    body = {
        "format": RESOLUTION_FORMAT,
        "proposal_bundle_sha256": bundle["request_sha256"],
        "ranking_metadata": copy.deepcopy(bundle["ranking_metadata"]),
        "readings": rows,
        "rejected_readings": copy.deepcopy(bundle["rejected_readings"]),
        "validated_binary_reading_count": len(binary_rows),
        "viable_reading_count": len(rows),
        "resolved_readings": [
            {
                "reading_id": row["reading_id"],
                "fit": row["fit"],
                "answer": row["resolved_answer"],
                "scope": row["proposition"]["scope"],
            }
            for row in binary_rows
        ],
        "unresolved_alternatives": [
            {
                "reading_id": row["reading_id"],
                "fit": row["fit"],
                "scope": row["proposition"]["scope"],
                "reason": row["resolution_reason"],
            }
            for row in unresolved_rows
        ],
        "ambiguity_visible": ambiguity_visible,
        "whole_question_disposition": whole_question,
        "empirical_primary": empirical_primary,
        "operational_failure_count": sum(row["operational_failure"] for row in rows),
        "original_target_preserved": True,
        "same_target_repair": False,
    }
    return legacy._seal(body)
