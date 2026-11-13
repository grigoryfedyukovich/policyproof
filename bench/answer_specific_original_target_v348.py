"""Branch-specific materiality for decisive negative routes (V3.4.8).

This cumulative successor keeps V3.4.7 compound correspondence and adds a
narrow negative-answer rule: an unknown ordinary positive-route prerequisite
may be answer-invariant when a separate, source-grounded denial route is already
established and survives both counterfactual values of that ordinary fact.
"""

from __future__ import annotations

import copy
from typing import Any, Literal, cast

from pydantic import Field, model_validator

from bench import answer_specific_original_target_v346 as atomic
from bench import answer_specific_original_target_v347 as previous
from bench import answer_specific_review as legacy
from bench.answer_specific_review import Record

PROTOCOL = previous.PROTOCOL
BUNDLE_FORMAT = previous.BUNDLE_FORMAT
ORIGINAL_LANE_ID = previous.ORIGINAL_LANE_ID
REVIEW_PROTOCOL = "answer-specific-branch-materiality-revalidation-v3.4.8"
REVIEW_FORMAT = REVIEW_PROTOCOL
RESOLUTION_FORMAT = "answer-specific-original-target-resolution-v3.4.8"
MATERIALITY_POLICY = "decisive-negative-branch-v1"

prepare_proposal_bundle = previous.prepare_proposal_bundle
verify_proposal_bundle = previous.verify_proposal_bundle
validate_proposal = previous.validate_proposal
verify_proposal_result = previous.verify_proposal_result
record_missing_proposal = previous.record_missing_proposal

REVIEW_PROMPT = (
    previous.REVIEW_PROMPT
    + """
For a NO candidate, separately assess one decisive_negative_branch. It must identify the exact
source-grounded denial route rather than treating missing positive-route prerequisites as denial.
Use exception_denial only when every code-owned activation predicate is established true by
predicate-specific evidence and every applicable override predicate is established false; otherwise
the branch is unresolved/defective and cannot relax materiality. Use direct_denial only for an
independently stated denial rule that does not depend on an exception activation expression.
Alternative entitlement bases must still be covered.

For every code-owned ordinary_prerequisite, return branch_materiality. When that ordinary fact is
unknown, ask the counterfactual question twice while holding the cited decisive route fixed: if the
ordinary fact were true, could the exact literal NO change; and if it were false, could it change?
Only no_still_holds/no_still_holds makes that ordinary fact branch-invariant. Do not apply this to
unknown exception activators/overrides, other substantive conditions, candidate uncertainties,
ambiguous claimed periods, or unresolved alternative bases. Do not infer NO from silence or from an
unestablished prerequisite. Return exactly one BranchMaterialityLiteralTruthRevalidation object.
"""
)

BranchRouteKind = Literal["exception_denial", "direct_denial"]
BranchStatus = Literal["supported", "defective", "unresolved"]
CounterfactualResult = Literal["no_still_holds", "could_change", "unresolved", "not_applicable"]


class DecisiveNegativeBranch(Record):
    status: BranchStatus
    route_kind: BranchRouteKind
    exception_id: str | None = Field(default=None, pattern=r"^e[0-9]{3}$")
    activation_fact_ids: tuple[str, ...] = ()
    override_fact_ids: tuple[str, ...] = ()
    reason: str = Field(min_length=1)
    evidence_ids: tuple[str, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def route_shape(self) -> DecisiveNegativeBranch:
        if len(self.activation_fact_ids) != len(set(self.activation_fact_ids)):
            raise ValueError("negative branch repeats activation facts")
        if len(self.override_fact_ids) != len(set(self.override_fact_ids)):
            raise ValueError("negative branch repeats override facts")
        if self.route_kind == "direct_denial":
            if self.exception_id is not None or self.activation_fact_ids or self.override_fact_ids:
                raise ValueError("direct denial cannot borrow exception predicates")
        elif self.exception_id is None:
            raise ValueError("exception denial requires exception identity")
        return self


class BranchFactMateriality(Record):
    if_true: CounterfactualResult
    if_false: CounterfactualResult
    reason: str = Field(min_length=1)
    evidence_ids: tuple[str, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def symmetric_not_applicable(self) -> BranchFactMateriality:
        if (self.if_true == "not_applicable") != (self.if_false == "not_applicable"):
            raise ValueError("branch materiality cannot be half not-applicable")
        return self


class BranchMaterialityLiteralTruthRevalidation(previous.CompoundExceptionLiteralTruthRevalidation):
    decisive_negative_branch: DecisiveNegativeBranch | None = None
    branch_materiality: dict[str, BranchFactMateriality]


def _review_schema(
    facts: list[dict[str, Any]], catalog: list[dict[str, Any]], candidate: str, claim_layer: str
) -> dict[str, Any]:
    schema = previous._mapping_schema(facts, catalog, candidate, claim_layer)
    generated = BranchMaterialityLiteralTruthRevalidation.model_json_schema()
    schema["$defs"]["DecisiveNegativeBranch"] = generated["$defs"]["DecisiveNegativeBranch"]
    schema["$defs"]["BranchFactMateriality"] = generated["$defs"]["BranchFactMateriality"]
    ordinary_ids = [
        row["fact_id"]
        for row in facts
        if row.get("origin") == "source_applicability_condition"
        and row.get("source_role") == "ordinary_prerequisite"
    ]
    all_ids = [row["citation_id"] for row in catalog]
    policy = [row["citation_id"] for row in catalog if row["source"] == "policy_text"]
    context = [row["citation_id"] for row in catalog if row["source"] in {"question", "scenario"}]
    evidence = {
        "type": "array",
        "minItems": 1,
        "items": {"enum": all_ids},
        "allOf": [
            {"contains": {"enum": policy}, "minContains": 1},
            {"contains": {"enum": context}, "minContains": 1},
        ],
    }
    schema["$defs"]["DecisiveNegativeBranch"]["properties"]["evidence_ids"] = evidence
    schema["$defs"]["BranchFactMateriality"]["properties"]["evidence_ids"] = evidence
    branch_props = schema["$defs"]["DecisiveNegativeBranch"]["properties"]
    for field, role in (
        ("activation_fact_ids", "exception_activation"),
        ("override_fact_ids", "exception_override"),
    ):
        ids = [row["fact_id"] for row in facts if row.get("source_role") == role]
        branch_props[field] = {
            "type": "array",
            "uniqueItems": True,
            "items": {"enum": ids} if ids else {},
            **({"maxItems": 0} if not ids else {}),
        }
    exception_ids = sorted(
        {row["source_exception_id"] for row in facts if row.get("source_exception_id")}
    )
    branch_props["exception_id"] = {
        "anyOf": ([{"enum": exception_ids}] if exception_ids else []) + [{"type": "null"}]
    }
    if candidate == "no":
        schema["properties"]["decisive_negative_branch"] = {
            "$ref": "#/$defs/DecisiveNegativeBranch"
        }
        schema["properties"]["branch_materiality"] = {
            "type": "object",
            "properties": {fid: {"$ref": "#/$defs/BranchFactMateriality"} for fid in ordinary_ids},
            "required": ordinary_ids,
            "additionalProperties": False,
        }
    else:
        schema["properties"]["decisive_negative_branch"] = {"const": None}
        schema["properties"]["branch_materiality"] = {
            "type": "object",
            "maxProperties": 0,
            "additionalProperties": False,
        }
    schema["required"] = list(schema.get("required", [])) + [
        "decisive_negative_branch",
        "branch_materiality",
    ]
    return schema


def _proposal_request_for(bundle: dict[str, Any], lane_id: str) -> dict[str, Any]:
    return previous._proposal_request_for(bundle, lane_id)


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
    facts = previous._review_facts(proposal_request, candidate)
    return legacy._seal(
        {
            "protocol": REVIEW_PROTOCOL,
            "stage": "branch_materiality_revalidation",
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
        raise ValueError("not a V3.4.8 branch-materiality request")
    if request.get("materiality_policy") != MATERIALITY_POLICY:
        raise ValueError("V3.4.8 materiality policy changed")
    lane_id = request.get("lane_id")
    if not isinstance(lane_id, str):
        raise ValueError("V3.4.8 review lacks lane identity")
    proposal_request = _proposal_request_for(bundle, lane_id)
    candidate = copy.deepcopy(request.get("frozen_candidate"))
    if not isinstance(candidate, dict) or candidate.get("answer") not in {"yes", "no"}:
        raise ValueError("V3.4.8 review carries malformed candidate")
    facts = previous._review_facts(proposal_request, candidate)
    expected = legacy._seal(
        {
            "protocol": REVIEW_PROTOCOL,
            "stage": "branch_materiality_revalidation",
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
            "response_schema": _review_schema(
                facts,
                proposal_request["citation_catalog"],
                candidate["answer"],
                proposal_request["claim_layer"],
            ),
        }
    )
    if expected != request:
        raise ValueError("V3.4.8 review request binding or reconstruction changed")


def _ordinary_ids(request: dict[str, Any]) -> set[str]:
    return {
        row["fact_id"]
        for row in request["fact_catalog"]
        if row.get("origin") == "source_applicability_condition"
        and row.get("source_role") == "ordinary_prerequisite"
    }


def _branch_established(
    request: dict[str, Any], reply: BranchMaterialityLiteralTruthRevalidation
) -> bool:
    branch = reply.decisive_negative_branch
    if branch is None or branch.status != "supported":
        return False
    atomic._require_policy(request, branch.evidence_ids, "decisive negative branch")
    atomic._require_context(request, branch.evidence_ids, "decisive negative branch")
    if reply.decisive_rule.status != "supported" or reply.literal_target_truth.value != "no":
        return False
    if branch.route_kind == "direct_denial":
        return True
    assert branch.exception_id is not None
    profile = reply.exception_assessments.get(branch.exception_id)
    if profile is None or atomic._exception_structure_blocks(profile):
        return False
    if set(branch.activation_fact_ids) != set(profile.activation_fact_ids):
        raise ValueError("negative branch activation differs from code-owned exception route")
    if set(branch.override_fact_ids) != set(profile.override_fact_ids):
        raise ValueError("negative branch overrides differ from code-owned exception route")
    for fact_id in branch.activation_fact_ids:
        if reply.fact_assessments[fact_id].status != "established_true":
            return False
        if profile.activation_evidence[fact_id].status != "predicate_specific_true":
            return False
    for fact_id in branch.override_fact_ids:
        if reply.fact_assessments[fact_id].status != "established_false":
            return False
    if branch.override_fact_ids and profile.override_status != "reported_false":
        return False
    return True


def _branch_invariant(
    request: dict[str, Any], reply: BranchMaterialityLiteralTruthRevalidation, fact_id: str
) -> bool:
    item = reply.branch_materiality[fact_id]
    atomic._require_policy(request, item.evidence_ids, "branch materiality")
    atomic._require_context(request, item.evidence_ids, "branch materiality")
    return item.if_true == "no_still_holds" and item.if_false == "no_still_holds"


def _validate_branch_fields(
    request: dict[str, Any], reply: BranchMaterialityLiteralTruthRevalidation
) -> None:
    candidate = request["frozen_candidate"]["answer"]
    ordinary = _ordinary_ids(request)
    if candidate == "yes":
        if reply.decisive_negative_branch is not None or reply.branch_materiality:
            raise ValueError("YES review cannot claim a decisive negative branch")
        return
    if reply.decisive_negative_branch is None:
        raise ValueError("NO review requires a decisive negative branch assessment")
    atomic._require_policy(
        request, reply.decisive_negative_branch.evidence_ids, "negative branch assessment"
    )
    atomic._require_context(
        request, reply.decisive_negative_branch.evidence_ids, "negative branch assessment"
    )
    if set(reply.branch_materiality) != ordinary:
        raise ValueError("branch materiality must cover exactly code-owned ordinary prerequisites")
    for fact_id, assessment in reply.branch_materiality.items():
        atomic._require_policy(request, assessment.evidence_ids, "branch materiality")
        atomic._require_context(request, assessment.evidence_ids, "branch materiality")
        fact = reply.fact_assessments[fact_id]
        if fact.status != "unknown" and (
            assessment.if_true != "not_applicable" or assessment.if_false != "not_applicable"
        ):
            raise ValueError("established ordinary fact must be branch-materiality not-applicable")
        if fact.status == "unknown" and (
            assessment.if_true == "not_applicable" or assessment.if_false == "not_applicable"
        ):
            raise ValueError("unknown ordinary fact requires both counterfactual branches")


def _fact_blocks(
    request: dict[str, Any],
    reply: BranchMaterialityLiteralTruthRevalidation,
    fact_id: str,
) -> bool:
    item = reply.fact_assessments[fact_id]
    if fact_id in reply.candidate_uncertainty_mappings:
        return previous._candidate_fact_blocks(
            request["claim_layer"],
            fact_id,
            item,
            reply.candidate_uncertainty_mappings[fact_id],
            reply.exception_assessments,
            reply.fact_assessments,
        )
    if (
        request["frozen_candidate"]["answer"] == "no"
        and fact_id in _ordinary_ids(request)
        and item.status == "unknown"
    ):
        # An explicit counterfactual finding takes precedence over a generic
        # effect label. An invariant label cannot bypass a could-change branch.
        if not _branch_invariant(request, reply, fact_id):
            return True
        if _branch_established(request, reply) and reply.alternative_bases.status == "covered":
            return False
    return atomic._fact_blocks(
        request["claim_layer"], item, reply.exception_assessments, reply.fact_assessments
    )


def _semantic_blocked(
    request: dict[str, Any], reply: BranchMaterialityLiteralTruthRevalidation
) -> bool:
    candidate = request["frozen_candidate"]["answer"]
    blockers = [
        reply.target_layer.status != "supported",
        reply.decisive_rule.status != "supported",
        reply.reported_facts.status != "supported",
        reply.scope_interpretation.status != "supported",
        reply.literal_target_truth.value != candidate,
        any(atomic._exception_structure_blocks(x) for x in reply.exception_assessments.values()),
        any(_fact_blocks(request, reply, fid) for fid in reply.fact_assessments),
    ]
    if candidate == "no":
        if reply.alternative_bases.status == "not_applicable":
            raise ValueError("negative review must address relevant alternative bases")
        blockers.extend(
            [
                reply.alternative_bases.status != "covered",
                not _branch_established(request, reply),
            ]
        )
    elif reply.alternative_bases.status not in {"covered", "not_applicable"}:
        blockers.append(True)
    return any(blockers)


def _validate_review_semantics(
    request: dict[str, Any], reply: BranchMaterialityLiteralTruthRevalidation
) -> None:
    parent_payload = reply.model_dump(mode="json")
    parent_payload.pop("decisive_negative_branch")
    parent_payload.pop("branch_materiality")
    parent_payload["decision"] = "reject"
    parent_reply = previous.CompoundExceptionLiteralTruthRevalidation.model_validate(parent_payload)
    try:
        previous._validate_review_semantics(request, parent_reply)
    except ValueError as error:
        if str(error) != "reject needs at least one answer-material review finding":
            if not str(error).startswith("retain conflicts"):
                raise
    _validate_branch_fields(request, reply)
    blocked = _semantic_blocked(request, reply)
    if reply.decision == "retain" and blocked:
        raise ValueError("retain conflicts with branch-specific materiality findings")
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
        value = legacy._strict_json_object(raw_bytes, "V3.4.8 branch-materiality response")
        reply = BranchMaterialityLiteralTruthRevalidation.model_validate(value)
        _validate_review_semantics(request, reply)
    except (TypeError, ValueError) as error:
        return {
            **base,
            "status": "invalid",
            "operational_reason": "v348_revalidation_invalid",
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
        raise ValueError("V3.4.8 review result is invalid or foreign")
    try:
        rebuilt = validate_review(bundle, request, bytes.fromhex(result["raw_hex"]))
    except (TypeError, ValueError) as error:
        raise ValueError("V3.4.8 review result bytes are invalid") from error
    if rebuilt != result:
        raise ValueError("V3.4.8 review result changed")


def resolve_lanes(
    bundle: dict[str, Any],
    proposal_results: dict[str, dict[str, Any]],
    review_results: dict[str, tuple[dict[str, Any], dict[str, Any]]],
) -> dict[str, Any]:
    return previous._resolve_lanes_core(
        bundle,
        proposal_results,
        review_results,
        prepare_review=prepare_review_request,
        verify_review=verify_review_result,
        resolution_format=RESOLUTION_FORMAT,
        review_protocol=REVIEW_PROTOCOL,
    )
