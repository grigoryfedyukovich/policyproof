"""Code-owned empty-override bookkeeping (V3.5.1).

This cumulative successor keeps the V3.5.0 target anchor and changes only the
independent review response contract.  If the code-owned source frame contains
no override predicates for an exception, the reviewer must omit override fields.
Native code derives the not-applicable override state and policy provenance.
Real override predicates keep the strict V3.4.9 evidence requirements.
"""

from __future__ import annotations

import copy
from typing import Any, cast

from pydantic import Field, model_validator

from bench import answer_specific_original_target_v346 as atomic
from bench import answer_specific_original_target_v349 as diagnostic
from bench import answer_specific_original_target_v350 as previous
from bench import answer_specific_review as legacy
from bench.answer_specific_review import Record

PROTOCOL = previous.PROTOCOL
BUNDLE_FORMAT = previous.BUNDLE_FORMAT
ORIGINAL_LANE_ID = previous.ORIGINAL_LANE_ID
REVIEW_PROTOCOL = "answer-specific-code-owned-na-revalidation-v3.5.1"
REVIEW_FORMAT = REVIEW_PROTOCOL
RESOLUTION_FORMAT = "answer-specific-original-target-resolution-v3.5.1"
MATERIALITY_POLICY = "code-owned-empty-override-v1"

prepare_proposal_bundle = previous.prepare_proposal_bundle
verify_proposal_bundle = previous.verify_proposal_bundle
validate_proposal = previous.validate_proposal
verify_proposal_result = previous.verify_proposal_result
record_missing_proposal = previous.record_missing_proposal

REVIEW_PROMPT = (
    previous.REVIEW_PROMPT
    + """
For exception assessments, override bookkeeping is code-owned when the source frame
contains zero override predicates. In that case OMIT override_fact_ids, override_status,
override_reason and override_evidence_ids entirely; native code derives an exact
not_applicable state. Do not invent a question/scenario citation for a nonexistent
override assessment. If real override predicates exist, assess them normally and retain
all ordinary source/context evidence requirements."""
)


class ReviewerExceptionRuleAssessment(Record):
    activation_fact_ids: tuple[str, ...] = Field(min_length=1)
    override_fact_ids: tuple[str, ...] | None = None
    default_rule: atomic.ReviewCheck
    exception_rule: atomic.ReviewCheck
    activation_evidence: dict[str, atomic.PredicateActivationEvidence]
    override_status: atomic.ExceptionOverrideStatus | None = None
    override_reason: str | None = None
    override_evidence_ids: tuple[str, ...] | None = None

    @model_validator(mode="after")
    def coherent_authored_override(self) -> ReviewerExceptionRuleAssessment:
        fields = (self.override_status, self.override_reason, self.override_evidence_ids)
        if self.override_fact_ids is None:
            if any(item is not None for item in fields):
                raise ValueError("empty-override bookkeeping is code-owned and must be omitted")
        else:
            if not self.override_fact_ids:
                raise ValueError("reviewer override facts must be nonempty when authored")
            if any(item is None for item in fields):
                raise ValueError("real override predicates require complete reviewer assessment")
            if self.override_status == "not_applicable":
                raise ValueError("real override predicates cannot use not_applicable")
            if not self.override_reason:
                raise ValueError("real override assessment requires a reason")
            if not self.override_evidence_ids:
                raise ValueError("real override assessment requires evidence")
        return self


class ReviewerCodeOwnedNARevalidation(diagnostic.ClearDiagnosticLiteralTruthRevalidation):
    exception_assessments: dict[str, ReviewerExceptionRuleAssessment]


def _source_exception(request: dict[str, Any], exception_id: str) -> dict[str, Any]:
    for item in request["source_applicability_frame"].get("exceptions", []):
        if item.get("exception_id") == exception_id:
            return cast(dict[str, Any], item)
    raise ValueError("review exception is absent from the code-owned source frame")


def _override_ids(request: dict[str, Any], exception_id: str) -> list[str]:
    return [
        row["fact_id"]
        for row in request["fact_catalog"]
        if row.get("source_exception_id") == exception_id
        and row.get("source_role") == "exception_override"
    ]


def _review_schema(
    facts: list[dict[str, Any]], catalog: list[dict[str, Any]], candidate: str, claim_layer: str
) -> dict[str, Any]:
    schema = diagnostic._review_schema(facts, catalog, candidate, claim_layer)
    generated = ReviewerCodeOwnedNARevalidation.model_json_schema()
    schema["$defs"]["ExceptionRuleAssessment"] = generated["$defs"][
        "ReviewerExceptionRuleAssessment"
    ]
    all_ids = [row["citation_id"] for row in catalog]
    policy = [row["citation_id"] for row in catalog if row["source"] == "policy_text"]
    context = [row["citation_id"] for row in catalog if row["source"] in {"question", "scenario"}]

    def evidence(*groups: list[str]) -> dict[str, Any]:
        return {
            "type": "array",
            "minItems": 1,
            "items": {"enum": all_ids},
            "allOf": [{"contains": {"enum": group}, "minContains": 1} for group in groups],
        }

    for exception_id, wrapper in schema["properties"]["exception_assessments"][
        "properties"
    ].items():
        override_ids = [
            row["fact_id"]
            for row in facts
            if row.get("source_exception_id") == exception_id
            and row.get("source_role") == "exception_override"
        ]
        constraints = wrapper.setdefault("allOf", [])[-1].setdefault("properties", {})
        if override_ids:
            constraints["override_fact_ids"] = {
                "type": "array",
                "minItems": len(override_ids),
                "maxItems": len(override_ids),
                "items": {"enum": override_ids},
                "allOf": [
                    {"contains": {"const": fact_id}, "minContains": 1, "maxContains": 1}
                    for fact_id in override_ids
                ],
            }
            constraints["override_status"] = {
                "enum": [
                    "reported_true",
                    "reported_false",
                    "unreported",
                    "genuinely_ambiguous",
                ]
            }
            constraints["override_evidence_ids"] = evidence(policy, context)
            required = wrapper["allOf"][0].setdefault("required", [])
            for field in (
                "override_fact_ids",
                "override_status",
                "override_reason",
                "override_evidence_ids",
            ):
                if field not in required:
                    required.append(field)
        else:
            for field in (
                "override_fact_ids",
                "override_status",
                "override_reason",
                "override_evidence_ids",
            ):
                constraints[field] = False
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
    proposal_request = previous._proposal_request_for(bundle, lane_id)
    facts = atomic._review_facts(proposal_request, candidate)
    return legacy._seal(
        {
            "protocol": REVIEW_PROTOCOL,
            "stage": "code_owned_na_clear_diagnostics_revalidation",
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
        raise ValueError("not a V3.5.1 code-owned-N/A review request")
    if request.get("materiality_policy") != MATERIALITY_POLICY:
        raise ValueError("V3.5.1 materiality policy changed")
    lane_id = request.get("lane_id")
    if not isinstance(lane_id, str):
        raise ValueError("V3.5.1 review lacks lane identity")
    proposal_request = previous._proposal_request_for(bundle, lane_id)
    candidate = copy.deepcopy(request.get("frozen_candidate"))
    if not isinstance(candidate, dict) or candidate.get("answer") not in {"yes", "no"}:
        raise ValueError("V3.5.1 review carries malformed candidate")
    facts = atomic._review_facts(proposal_request, candidate)
    expected = legacy._seal(
        {
            "protocol": REVIEW_PROTOCOL,
            "stage": "code_owned_na_clear_diagnostics_revalidation",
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
        raise ValueError("V3.5.1 review request binding or reconstruction changed")
    if lane_id == ORIGINAL_LANE_ID:
        contract = request["target_contract"]
        if not isinstance(contract, dict):
            raise ValueError("original lane lost its target contract")
        if contract["claim_layer"] != request["claim_layer"]:
            raise ValueError("original lane claim layer differs from target contract")
        if contract["target_time_text"] != request["lane_literal_target"]["time"]:
            raise ValueError("original lane time text differs from target contract")


def _check_raw_override_ownership(request: dict[str, Any], value: dict[str, Any]) -> None:
    exception_values = value.get("exception_assessments")
    if not isinstance(exception_values, dict):
        return
    fields = {
        "override_fact_ids",
        "override_status",
        "override_reason",
        "override_evidence_ids",
    }
    for exception_id, item in exception_values.items():
        if _override_ids(request, exception_id):
            continue
        if isinstance(item, dict) and fields & set(item):
            raise ValueError(
                f"{exception_id} has no code-owned override predicates; N/A override fields must be omitted"
            )


def _canonicalize_reply(
    request: dict[str, Any], raw_reply: ReviewerCodeOwnedNARevalidation
) -> tuple[diagnostic.ClearDiagnosticLiteralTruthRevalidation, list[str]]:
    payload = raw_reply.model_dump(mode="json", exclude_none=True)
    derived_ids: list[str] = []
    canonical_exceptions: dict[str, Any] = {}
    for exception_id, authored in raw_reply.exception_assessments.items():
        override_ids = _override_ids(request, exception_id)
        item = authored.model_dump(mode="json", exclude_none=True)
        if override_ids:
            if set(item.get("override_fact_ids", [])) != set(override_ids):
                raise ValueError(
                    "exception override links differ from code-owned atomic predicates"
                )
        else:
            source = _source_exception(request, exception_id)
            policy_ids = list(source.get("policy_evidence_ids", []))
            if not policy_ids:
                raise ValueError("code-owned no-override exception lacks policy provenance")
            item.update(
                {
                    "override_fact_ids": [],
                    "override_status": "not_applicable",
                    "override_reason": "No override predicates exist in the code-owned source frame.",
                    "override_evidence_ids": policy_ids,
                }
            )
            derived_ids.append(exception_id)
        canonical_exceptions[exception_id] = item
    payload["exception_assessments"] = canonical_exceptions
    return diagnostic.ClearDiagnosticLiteralTruthRevalidation.model_validate(payload), derived_ids


def _validate_structural_semantics(
    request: dict[str, Any], reply: diagnostic.ClearDiagnosticLiteralTruthRevalidation
) -> None:
    # Preserve the earlier substantive checks directly. Empty overrides require
    # only their code-owned source provenance; no artificial citation is added.
    if set(reply.fact_assessments) != {row["fact_id"] for row in request["fact_catalog"]}:
        raise ValueError("fact review must cover exactly the code-owned fact catalog")
    if reply.diagnostic_semantics.selected_diagnostic != diagnostic._selected_field(
        request["claim_layer"]
    ):
        raise ValueError("review changed the code-selected diagnostic field")
    for label, item, policy, context in (
        ("literal-target truth", reply.literal_target_truth, True, True),
        ("diagnostic semantics", reply.diagnostic_semantics, True, True),
        ("target-layer check", reply.target_layer, True, True),
        ("decisive rule check", reply.decisive_rule, True, False),
        ("reported facts check", reply.reported_facts, False, True),
        ("scope check", reply.scope_interpretation, False, True),
        ("applicability check", reply.applicability, True, True),
    ):
        if policy:
            atomic._require_policy(request, item.evidence_ids, label)
        if context:
            atomic._require_context(request, item.evidence_ids, label)
    atomic._sources(request, reply.alternative_bases.evidence_ids)
    if reply.alternative_bases.status != "not_applicable":
        atomic._require_policy(
            request, reply.alternative_bases.evidence_ids, "alternative-basis check"
        )
    if (
        request["frozen_candidate"]["answer"] == "no"
        and reply.alternative_bases.status == "not_applicable"
    ):
        raise ValueError("negative review must address relevant alternative bases")
    for item in reply.fact_assessments.values():
        atomic._require_policy(request, item.evidence_ids, "fact assessment")
        atomic._require_context(request, item.evidence_ids, "fact assessment")
    for exception_id, profile in reply.exception_assessments.items():
        atomic._require_policy(request, profile.default_rule.evidence_ids, "ordinary/default rule")
        atomic._require_policy(request, profile.exception_rule.evidence_ids, "exception rule")
        for evidence in profile.activation_evidence.values():
            atomic._require_context(
                request, evidence.evidence_ids, "exception activation predicate"
            )
        atomic._require_policy(request, profile.override_evidence_ids, "exception override")
        if _override_ids(request, exception_id):
            atomic._require_context(request, profile.override_evidence_ids, "exception override")
    if reply.applicability.claim_layer != request["claim_layer"]:
        raise ValueError("review changed the code-owned applicability claim layer")
    parent = diagnostic._as_parent(reply)
    atomic.literal_previous._validate_diagnostic_relation(
        parent.literal_target_truth,
        atomic.literal_previous._selected_diagnostic_value(parent.applicability),
    )
    atomic._validate_fact_roles(request, parent)
    for exception_id, profile in reply.exception_assessments.items():
        override_ids = _override_ids(request, exception_id)
        if override_ids:
            continue
        source = _source_exception(request, exception_id)
        expected_policy = set(source.get("policy_evidence_ids", []))
        if profile.override_fact_ids:
            raise ValueError("code-owned no-override exception cannot name override facts")
        if profile.override_status != "not_applicable":
            raise ValueError("code-owned no-override exception must derive not_applicable")
        if set(profile.override_evidence_ids) != expected_policy:
            raise ValueError("code-owned no-override provenance differs from source inventory")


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
        value = legacy._strict_json_object(raw_bytes, "V3.5.1 code-owned-N/A response")
        _check_raw_override_ownership(request, value)
        raw_reply = ReviewerCodeOwnedNARevalidation.model_validate(value)
        reply, derived_ids = _canonicalize_reply(request, raw_reply)
    except (TypeError, ValueError) as error:
        return {
            **base,
            "status": "invalid",
            "operational_reason": "v351_schema_invalid",
            "error": str(error),
            "blockers": [diagnostic._blocker("schema.response", "schema_error", str(error))],
        }
    try:
        _validate_structural_semantics(request, reply)
        diagnostic.previous.previous._validate_mappings(request, reply)
        diagnostic.previous._validate_branch_fields(request, reply)
    except (TypeError, ValueError) as error:
        return {
            **base,
            "status": "invalid",
            "operational_reason": "v351_contract_invalid",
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
            "operational_reason": "v351_gate_inconsistency",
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
            "operational_reason": "v351_gate_inconsistency",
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
        raise ValueError("V3.5.1 review result is invalid or foreign")
    try:
        rebuilt = validate_review(bundle, request, bytes.fromhex(result["raw_hex"]))
    except (TypeError, ValueError) as error:
        raise ValueError("V3.5.1 review result bytes are invalid") from error
    if rebuilt != result:
        raise ValueError("V3.5.1 review result changed")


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
        len([row for row in frame["readings"] if previous.scheduling._viable(row)]) > 1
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
