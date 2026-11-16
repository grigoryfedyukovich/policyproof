"""Predicate-specific caveat materiality review layered on V3.5.3.

This opt-in review keeps the V3.5.3 retain-or-abstain mechanics unchanged.  It
adds one semantic contract: a source notice can be treated as a substantive
condition only when the reviewer supplies predicate-specific, source-and-context
cited justification tied to the exact code-owned predicate.  Contextual notes
cannot manufacture prerequisites, explicit scope restrictions with unknown
applicability remain blocking through the existing native fact gate, and an
unresolved source role remains an explicit unresolved fact.
"""

from __future__ import annotations

import copy
from typing import Any, Final, Literal, cast

from pydantic import Field, model_validator

from bench import answer_specific_original_target_v353 as v353
from bench import answer_specific_review as legacy
from bench import answer_specific_source_caveat_v1 as source_caveat
from bench.answer_specific_review import Record

REVIEW_PROTOCOL: Final = "answer-specific-predicate-caveat-revalidation-v1"
REVIEW_FORMAT: Final = REVIEW_PROTOCOL
MATERIALITY_POLICY: Final = "predicate-specific-caveat-materiality-v1"

CaveatRole = Literal[
    "explicit_prerequisite",
    "explicit_exception",
    "explicit_scope_restriction",
    "contextual_procedural_note",
    "unresolved_source_role",
]
InvarianceBasis = Literal[
    "predicate_nonapplicability",
    "independent_decisive_branch",
    "scope_nonapplicability",
]

GUIDANCE: Final = """
Predicate-specific caveat contract: classify every sealed source_caveat notice in
source_caveat_assessments.  The compiler_role is only a structural slot and does
not prove materiality.  Use explicit_prerequisite, explicit_exception, or
explicit_scope_restriction only when predicate_id exactly equals the notice's
code_owned_predicate_id and predicate_link_evidence_ids cite both the source
notice and the question/scenario bearing on that exact predicate.  Otherwise use
contextual_procedural_note or unresolved_source_role.
For either of those two roles, set predicate_id to null and
predicate_link_evidence_ids to an empty array. The notice identity is already
the source_caveat_assessments key; do not repeat its predicate as a substantive link.

A contextual/procedural warning may not manufacture an answer-changing or
unresolved prerequisite. An unknown explicit scope restriction remains answer-material
or unresolved, except for a code-owned ordinary prerequisite that is invariant under
an independently established NO exception-denial route. For that narrow case retain
the scope role and unknown truth, give independent_decisive_branch invariance evidence,
and show no_still_holds under BOTH values in that fact's branch_materiality. Every
activator of the selected exception must be established true and every real override
established false; the unknown cannot be an activator or override of that route.
This exception does not apply to YES, direct denial, other source-role slots, or an
unresolved route. Do not relabel a fact merely to retain a candidate.
unresolved_source_role must remain an unknown fact with
unresolved effect.  Whenever an unknown fact is claimed answer_invariant, provide
one positive invariance_basis plus policy-and-context invariance evidence.
Absence of a contrary rule, absence of a counterexample, or silence is not a
positive invariance basis.  Keep all V3.5.3 literal-truth, atomic uncertainty,
branch, alternative-basis, target-scope and retain-or-abstain requirements
unchanged.  Do not infer the expected answer from this presentation.
"""


class CaveatRoleAssessment(Record):
    role: CaveatRole
    predicate_id: str | None = None
    predicate_link_evidence_ids: tuple[str, ...] = ()
    role_evidence_ids: tuple[str, ...] = Field(min_length=1)
    invariance_basis: InvarianceBasis | None = None
    invariance_evidence_ids: tuple[str, ...] = ()
    reason: str = Field(min_length=1)

    @model_validator(mode="after")
    def shape_matches_role(self) -> CaveatRoleAssessment:
        substantive = self.role in {
            "explicit_prerequisite",
            "explicit_exception",
            "explicit_scope_restriction",
        }
        if substantive and (self.predicate_id is None or not self.predicate_link_evidence_ids):
            raise ValueError("substantive caveat role requires an exact predicate link")
        if not substantive and (self.predicate_id is not None or self.predicate_link_evidence_ids):
            raise ValueError("non-substantive/unresolved caveat role cannot claim a predicate link")
        if (self.invariance_basis is None) != (not self.invariance_evidence_ids):
            raise ValueError("invariance basis and evidence must be supplied together")
        return self


class PredicateSpecificCaveatRevalidation(v353.ReviewerCodeOwnedNARevalidation):
    """Strict model-authored wire representation."""

    source_caveat_assessments: dict[str, CaveatRoleAssessment]


class CanonicalPredicateSpecificCaveatReview(
    v353.diagnostic.ClearDiagnosticLiteralTruthRevalidation
):
    """Native canonical representation after code-owned fields are derived."""

    source_caveat_assessments: dict[str, CaveatRoleAssessment]


def _evidence_schema(ids: list[str], *required_groups: list[str]) -> dict[str, Any]:
    schema: dict[str, Any] = {
        "type": "array",
        "minItems": 1,
        "uniqueItems": True,
        "items": {"enum": ids},
    }
    if required_groups:
        schema["allOf"] = [
            {"contains": {"enum": group}, "minContains": 1} for group in required_groups
        ]
    return schema


def _review_schema(base_request: dict[str, Any], presentation: dict[str, Any]) -> dict[str, Any]:
    schema = cast(dict[str, Any], copy.deepcopy(base_request["response_schema"]))
    generated = PredicateSpecificCaveatRevalidation.model_json_schema()
    schema["$defs"]["CaveatRoleAssessment"] = generated["$defs"]["CaveatRoleAssessment"]
    all_ids = [row["citation_id"] for row in base_request["citation_catalog"]]
    policy = [
        row["citation_id"]
        for row in base_request["citation_catalog"]
        if row["source"] == "policy_text"
    ]
    role_schema = copy.deepcopy(schema["$defs"]["CaveatRoleAssessment"])
    role_schema["properties"]["role_evidence_ids"] = _evidence_schema(all_ids, policy)
    role_schema["properties"]["predicate_link_evidence_ids"] = {
        "type": "array",
        "uniqueItems": True,
        "items": {"enum": all_ids},
    }
    role_schema["properties"]["invariance_evidence_ids"] = {
        "type": "array",
        "uniqueItems": True,
        "items": {"enum": all_ids},
    }
    schema["$defs"]["CaveatRoleAssessment"] = role_schema

    properties: dict[str, Any] = {}
    for notice in presentation["notices"]:
        substantive = ["explicit_prerequisite", "explicit_exception", "explicit_scope_restriction"]
        properties[notice["notice_id"]] = {
            "allOf": [
                {"$ref": "#/$defs/CaveatRoleAssessment"},
                {
                    "if": {"properties": {"role": {"enum": substantive}}, "required": ["role"]},
                    "then": {
                        "properties": {
                            "predicate_id": {"const": notice["code_owned_predicate_id"]},
                            "predicate_link_evidence_ids": _evidence_schema(
                                all_ids,
                                list(notice["policy_evidence_ids"]),
                                list(notice["context_evidence_ids"]),
                            ),
                        },
                        "required": ["predicate_id", "predicate_link_evidence_ids"],
                    },
                    "else": {
                        "properties": {
                            "predicate_id": {"type": "null"},
                            "predicate_link_evidence_ids": {"type": "array", "maxItems": 0},
                        },
                    },
                },
            ]
        }
    schema["properties"]["source_caveat_assessments"] = {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }
    required = list(schema.get("required", []))
    if "source_caveat_assessments" not in required:
        required.append("source_caveat_assessments")
    schema["required"] = required
    return schema


def _wrap(base_request: dict[str, Any]) -> dict[str, Any]:
    presentation = source_caveat.prepare_presentation(base_request)
    return legacy._seal(
        {
            **{
                key: copy.deepcopy(value)
                for key, value in base_request.items()
                if key
                not in {
                    "request_sha256",
                    "protocol",
                    "stage",
                    "materiality_policy",
                    "prompt",
                    "response_schema",
                }
            },
            "protocol": REVIEW_PROTOCOL,
            "stage": "predicate_specific_caveat_revalidation",
            "materiality_policy": MATERIALITY_POLICY,
            "base_v353_request_sha256": base_request["request_sha256"],
            "source_caveat_profile": source_caveat.PROFILE,
            "source_caveat_presentation": presentation,
            "prompt": base_request["prompt"] + GUIDANCE,
            "response_schema": _review_schema(base_request, presentation),
        }
    )


def prepare_review_request(
    bundle: dict[str, Any], proposal_result: dict[str, Any]
) -> dict[str, Any]:
    """Prepare the opt-in review without changing the default V3.5.3 request."""

    return _wrap(v353.prepare_review_request(bundle, proposal_result))


def _base_request_from_wrapped(bundle: dict[str, Any], request: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(request, dict) or request.get("protocol") != REVIEW_PROTOCOL:
        raise ValueError("not a predicate-specific caveat review request")
    candidate = request.get("frozen_candidate")
    if not isinstance(candidate, dict) or candidate.get("answer") not in {"yes", "no"}:
        raise ValueError("predicate-specific caveat review carries malformed candidate")
    base = legacy._seal(
        {
            **{
                key: copy.deepcopy(value)
                for key, value in request.items()
                if key
                not in {
                    "request_sha256",
                    "protocol",
                    "stage",
                    "materiality_policy",
                    "base_v353_request_sha256",
                    "source_caveat_profile",
                    "source_caveat_presentation",
                    "prompt",
                    "response_schema",
                }
            },
            "protocol": v353.REVIEW_PROTOCOL,
            "stage": "uncertainty_contract_revalidation",
            "materiality_policy": v353.MATERIALITY_POLICY,
            "prompt": v353.REVIEW_PROMPT,
            "response_schema": v353._review_schema(
                request["fact_catalog"],
                request["citation_catalog"],
                candidate["answer"],
                request["claim_layer"],
            ),
        }
    )
    v353.verify_review_request(bundle, base)
    if request.get("base_v353_request_sha256") != base["request_sha256"]:
        raise ValueError("predicate-specific caveat review changed its V3.5.3 parent")
    return base


def verify_review_request(bundle: dict[str, Any], request: dict[str, Any]) -> None:
    base = _base_request_from_wrapped(bundle, request)
    if request.get("materiality_policy") != MATERIALITY_POLICY:
        raise ValueError("predicate-specific caveat materiality policy changed")
    if request.get("source_caveat_profile") != source_caveat.PROFILE:
        raise ValueError("predicate-specific caveat source profile changed")
    source_caveat.verify_presentation(request["source_caveat_presentation"], base)
    expected = _wrap(base)
    if expected != request:
        raise ValueError("predicate-specific caveat review binding changed")


def _citation_sources(request: dict[str, Any]) -> dict[str, str]:
    return {str(row["citation_id"]): str(row["source"]) for row in request["citation_catalog"]}


def _require_known_evidence(
    request: dict[str, Any], evidence_ids: tuple[str, ...], label: str
) -> None:
    known = _citation_sources(request)
    if not evidence_ids or any(value not in known for value in evidence_ids):
        raise ValueError(label + " cites unknown or empty evidence")


def _require_policy_context(
    request: dict[str, Any], evidence_ids: tuple[str, ...], label: str
) -> None:
    _require_known_evidence(request, evidence_ids, label)
    sources = _citation_sources(request)
    if not any(sources[value] == "policy_text" for value in evidence_ids):
        raise ValueError(label + " requires policy evidence")
    if not any(sources[value] in {"question", "scenario"} for value in evidence_ids):
        raise ValueError(label + " requires question/scenario evidence")


def _independent_scope_denial(
    request: dict[str, Any],
    reply: v353.diagnostic.ClearDiagnosticLiteralTruthRevalidation,
    notice: dict[str, Any],
    assessment: CaveatRoleAssessment,
) -> bool:
    """Recognize the existing native NO witness, only for an ordinary scope fact.

    Structural semantics and branch fields have already been validated. All native
    blockers still run afterward; this only avoids adding a contradictory caveat gate.
    """
    fact_id = notice["notice_id"]
    branch = reply.decisive_negative_branch
    counterfactual = reply.branch_materiality.get(fact_id)
    if (
        request["frozen_candidate"]["answer"] != "no"
        or notice["compiler_role"] != "ordinary_prerequisite"
        or notice["source_exception_id"] is not None
        or reply.fact_assessments[fact_id].effect != "answer_invariant"
        or assessment.invariance_basis != "independent_decisive_branch"
        or branch is None
        or branch.route_kind != "exception_denial"
        or fact_id in {*branch.activation_fact_ids, *branch.override_fact_ids}
        or counterfactual is None
        or reply.alternative_bases.status != "covered"
    ):
        return False
    return v353.diagnostic.previous._branch_invariant(
        request, reply, fact_id
    ) and v353.diagnostic.previous._branch_established(request, reply)


def _validate_caveat_semantics(
    request: dict[str, Any],
    reply: PredicateSpecificCaveatRevalidation,
    base_reply: v353.diagnostic.ClearDiagnosticLiteralTruthRevalidation,
) -> None:
    notices = {row["notice_id"]: row for row in request["source_caveat_presentation"]["notices"]}
    if set(reply.source_caveat_assessments) != set(notices):
        raise ValueError("source caveat assessments must cover exactly the sealed notices")
    for fact_id, assessment in reply.source_caveat_assessments.items():
        notice = notices[fact_id]
        fact = base_reply.fact_assessments[fact_id]
        _require_known_evidence(request, assessment.role_evidence_ids, "source caveat role")
        if not any(
            value in set(notice["policy_evidence_ids"]) for value in assessment.role_evidence_ids
        ):
            raise ValueError("source caveat role lacks notice-specific source evidence")

        substantive = assessment.role in {
            "explicit_prerequisite",
            "explicit_exception",
            "explicit_scope_restriction",
        }
        if substantive:
            if assessment.predicate_id != notice["code_owned_predicate_id"]:
                raise ValueError("substantive caveat changed the exact questioned predicate")
            _require_policy_context(
                request,
                assessment.predicate_link_evidence_ids,
                "predicate-specific caveat link",
            )
            if not set(assessment.predicate_link_evidence_ids) & set(notice["policy_evidence_ids"]):
                raise ValueError("predicate-specific caveat link lacks notice source evidence")
            if not set(assessment.predicate_link_evidence_ids) & set(
                notice["context_evidence_ids"]
            ):
                raise ValueError("predicate-specific caveat link lacks predicate context evidence")
        elif assessment.predicate_id is not None or assessment.predicate_link_evidence_ids:
            raise ValueError("non-substantive caveat cannot carry a predicate-specific link")

        if assessment.role == "contextual_procedural_note" and fact.effect in {
            "answer_changes",
            "unresolved",
        }:
            raise ValueError(
                "contextual/procedural notice cannot manufacture a substantive condition"
            )

        if assessment.role == "explicit_scope_restriction" and fact.status == "unknown":
            if fact.effect not in {"answer_changes", "unresolved"}:
                if not _independent_scope_denial(request, base_reply, notice, assessment):
                    raise ValueError(
                        "unknown explicit scope restriction must remain answer-material"
                    )

        if assessment.role == "unresolved_source_role":
            if fact.status != "unknown" or fact.effect != "unresolved":
                raise ValueError("unresolved source role must remain unknown and unresolved")

        if fact.status == "unknown" and fact.effect == "answer_invariant":
            if assessment.invariance_basis is None:
                raise ValueError("unknown answer-invariant fact needs a positive invariance basis")
            _require_policy_context(
                request,
                assessment.invariance_evidence_ids,
                "answer-invariance justification",
            )
        elif assessment.invariance_basis is not None or assessment.invariance_evidence_ids:
            raise ValueError(
                "invariance justification is only valid for unknown answer-invariant facts"
            )


def _base_result(request: dict[str, Any], raw_bytes: bytes) -> dict[str, Any]:
    return {
        "format": REVIEW_FORMAT,
        "request_sha256": request["request_sha256"],
        "base_v353_request_sha256": request["base_v353_request_sha256"],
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
    base_request = _base_request_from_wrapped(bundle, request)
    base = _base_result(request, raw_bytes)
    try:
        value = legacy._strict_json_object(raw_bytes, "predicate-specific caveat response")
        v353._check_raw_override_ownership(base_request, value)
        reply = PredicateSpecificCaveatRevalidation.model_validate(value)
        base_value = reply.model_dump(mode="json", exclude={"source_caveat_assessments"})
        raw_base_reply = v353.ReviewerCodeOwnedNARevalidation.model_validate(base_value)
        base_reply, derived_ids = v353._canonicalize_reply(base_request, raw_base_reply)
    except (TypeError, ValueError) as error:
        return {
            **base,
            "status": "invalid",
            "operational_reason": "caveat_schema_invalid",
            "error": str(error),
            "blockers": [v353.diagnostic._blocker("schema.response", "schema_error", str(error))],
        }
    try:
        v353._validate_structural_semantics(base_request, base_reply)
        v353._validate_mappings(base_request, base_reply)
        v353.diagnostic.previous._validate_branch_fields(base_request, base_reply)
        _validate_caveat_semantics(request, reply, base_reply)
    except (TypeError, ValueError) as error:
        return {
            **base,
            "status": "invalid",
            "operational_reason": "caveat_contract_invalid",
            "error": str(error),
            "blockers": [v353.diagnostic._blocker("contract.caveat", "contract_error", str(error))],
        }

    blockers = v353.diagnostic._collect_blockers(base_request, base_reply)
    relation = v353.diagnostic._mechanical_relation(base_reply)
    diagnostics = {
        "selected_diagnostic": base_reply.diagnostic_semantics.selected_diagnostic,
        "semantic_comparability": base_reply.diagnostic_semantics.comparability,
        "mechanical_value_relation": relation,
        "selected_diagnostic_value": v353.diagnostic._selected_value(base_reply),
        "literal_target_truth": base_reply.literal_target_truth.value,
        "target_temporal_basis": request.get("target_contract", {}).get("temporal_basis")
        if request["lane_id"] == v353.ORIGINAL_LANE_ID
        else None,
        "code_owned_not_applicable_overrides": derived_ids,
        "source_caveat_profile": source_caveat.PROFILE,
    }
    if base_reply.decision == "retain" and blockers:
        return {
            **base,
            "status": "invalid",
            "operational_reason": "caveat_gate_inconsistency",
            "error": "retain conflicts with unchanged V3.5.3 native blockers",
            "diagnostics": diagnostics,
            "blockers": blockers
            + [
                v353.diagnostic._blocker(
                    "decision.retain_conflict",
                    "gate_inconsistency",
                    "Reviewer requested retain while native blockers remain.",
                )
            ],
        }
    if base_reply.decision == "reject" and not blockers:
        return {
            **base,
            "status": "invalid",
            "operational_reason": "caveat_gate_inconsistency",
            "error": "reject has no unchanged V3.5.3 native blocker",
            "diagnostics": diagnostics,
            "blockers": [
                v353.diagnostic._blocker(
                    "decision.reject_without_blocker",
                    "gate_inconsistency",
                    "Reviewer requested reject without a native blocker.",
                )
            ],
        }

    released = (
        request["frozen_candidate"]["answer"] if base_reply.decision == "retain" else "abstain"
    )
    canonical_review = base_reply.model_dump(mode="json")
    canonical_review["source_caveat_assessments"] = {
        key: value.model_dump(mode="json") for key, value in reply.source_caveat_assessments.items()
    }
    return {
        **base,
        "status": "valid",
        "operational_reason": None,
        "review": CanonicalPredicateSpecificCaveatReview.model_validate(
            canonical_review
        ).model_dump(mode="json"),
        "review_disposition": base_reply.decision,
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
        raise ValueError("predicate-specific caveat review result is invalid or foreign")
    try:
        rebuilt = validate_review(bundle, request, bytes.fromhex(result["raw_hex"]))
    except (TypeError, ValueError) as error:
        raise ValueError("predicate-specific caveat review result bytes are invalid") from error
    if rebuilt != result:
        raise ValueError("predicate-specific caveat review result changed")


def resolve_lanes(
    bundle: dict[str, Any],
    proposal_results: dict[str, dict[str, Any]],
    review_results: dict[str, tuple[dict[str, Any], dict[str, Any]]],
) -> dict[str, Any]:
    """Resolve lanes exactly as V3.5.3, replaying this opt-in review contract."""

    v353.verify_proposal_bundle(bundle)
    expected = list(bundle["requests"])
    if set(proposal_results) != set(expected):
        raise ValueError("proposal results must cover exactly the scheduled lanes")
    if set(review_results) - set(expected):
        raise ValueError("review result contains an unscheduled lane")
    rows: list[dict[str, Any]] = []
    for lane_id in expected:
        proposal = proposal_results[lane_id]
        v353.verify_proposal_result(bundle, lane_id, proposal)
        candidate = (
            proposal.get("wire_answer", {}).get("answer") if proposal["status"] == "valid" else None
        )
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
            if review_request != prepare_review_request(bundle, proposal):
                raise ValueError("review does not belong to the exact proposal response")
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
        request = bundle["requests"][lane_id]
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

    original = next(row for row in rows if row["lane_id"] == v353.ORIGINAL_LANE_ID)
    if original["resolved_answer"] in {"yes", "no"}:
        primary = {
            "answer": original["resolved_answer"],
            "status": "binary",
            "lane_id": v353.ORIGINAL_LANE_ID,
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
            "lane_id": v353.ORIGINAL_LANE_ID,
            "scope": original["proposition"]["scope"],
            "matches_original_target": True,
            "scope_changed": False,
            "reason": "exact_original_target_not_independently_retained",
        }
    scoped = [row for row in rows if row["lane_kind"] == "scoped_reading"]
    binary_scoped = [row for row in scoped if row["resolved_answer"] in {"yes", "no"}]
    frame = bundle["interpretation_binding"]["frame"]
    ambiguity_visible = (
        len([row for row in frame["readings"] if v353.anchored.scheduling._viable(row)]) > 1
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
            "format": "answer-specific-original-target-resolution-predicate-caveat-v1",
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
