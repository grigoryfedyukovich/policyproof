"""Defeasible exception/default materiality review (V3.4.5).

This is a separately versioned review arm over the unchanged V3.4.3 proposal
bundle and the V3.4.4 literal-truth contract.  V3.4.4 remains the strict
uncertainty semantics.  V3.4.5 permits one narrow relaxation: an unknown fact
that is independently typed as an exception activation may be nonblocking when
source-cited default and exception rules are both supported and the activating
category is merely unreported, rather than genuinely ambiguous.
"""

from __future__ import annotations

import copy
from typing import Any, Literal, cast

from pydantic import Field, model_validator

from bench import answer_specific_original_target_v343 as scheduling
from bench import answer_specific_original_target_v344 as previous
from bench import answer_specific_policy_qualification_v32 as answers
from bench import answer_specific_review as legacy
from bench.answer_specific_review import Record

PROTOCOL = previous.PROTOCOL
BUNDLE_FORMAT = previous.BUNDLE_FORMAT
REVIEW_PROTOCOL = "answer-specific-defeasible-exception-revalidation-v3.4.5"
REVIEW_FORMAT = "answer-specific-defeasible-exception-revalidation-v3.4.5"
RESOLUTION_FORMAT = "answer-specific-original-target-resolution-v3.4.5"
ORIGINAL_LANE_ID = previous.ORIGINAL_LANE_ID
MATERIALITY_POLICY = "defeasible-exception-v1"

prepare_proposal_bundle = previous.prepare_proposal_bundle
verify_proposal_bundle = previous.verify_proposal_bundle
validate_proposal = previous.validate_proposal
verify_proposal_result = previous.verify_proposal_result
record_missing_proposal = previous.record_missing_proposal

REVIEW_PROMPT = """Independently revalidate the frozen binary candidate against the complete
policy, literal question/scenario and exact lane_literal_target.  Keep literal_target_truth
separate from rule_existence, individual_applicability and successful_outcome exactly as in
V3.4.4.  The unchanged candidate may be retained only when literal_target_truth matches it and
all other scope/layer/materiality checks permit retention.

This arm additionally types source-side conditions.  Distinguish an ordinary prerequisite from
an exception activation, an override/carry-back from an exception, and other substantive facts.
For every identified exception, cite (a) the ordinary/default rule, (b) the source rule defining
the exception, (c) the reported facts that activate or fail to activate it, and (d) any override
facts.  Do not treat silence about every imaginable exception as substantive uncertainty.
An activation may be unreported_possible only when the reported context supplies no positive or
conflicting activation fact; genuine ambiguity must be labelled genuinely_ambiguous.

The defeasible relaxation is narrow: an unknown answer-changing fact may be nonblocking only when
it is an exception_activation linked to a supported default rule and supported exception rule and
its activation_status is unreported_possible.  Unknown ordinary prerequisites, genuinely
ambiguous exception membership, candidate-raised uncertainty and unknown exception overrides
remain blocking under the same strict semantics.  Reported activated exceptions and overrides
remain explicit diagnostics; literal_target_truth still decides the candidate polarity.  Return
exactly one DefeasibleLiteralTruthAnswerRevalidation object."""

REVIEW_PROMPT += """
Candidate uncertainties always retain role candidate_uncertainty. If one repeats the exact
same fact as an existing source_applicability_condition, you may record source_fact_id and a
source-and-context-cited correspondence check. Only a supported exact-fact correspondence with
matching unknown status and answer_changes effect can share that source exception's narrowly
permitted nonblocking treatment. Unrelated uncertainty, unresolved correspondence, prerequisites
and overrides remain blocking. Do not use a link to broaden the exception or erase uncertainty.
unreported_possible requires every activation fact to be unknown, with no established positive
or negative activation fact. Positive partial evidence requires genuine-ambiguity assessment.
"""

FactRole = Literal[
    "ordinary_prerequisite",
    "exception_activation",
    "exception_override",
    "other_substantive_condition",
    "interpretation_missing_fact",
    "candidate_uncertainty",
]
ExceptionActivationStatus = Literal[
    "reported_true",
    "reported_false",
    "unreported_possible",
    "genuinely_ambiguous",
]
ExceptionOverrideStatus = Literal[
    "reported_true",
    "reported_false",
    "unreported",
    "genuinely_ambiguous",
    "not_applicable",
]

ReviewCheck = previous.ReviewCheck
LayeredApplicabilityAssessment = previous.LayeredApplicabilityAssessment
AlternativeBasisCheck = previous.AlternativeBasisCheck
LiteralTargetTruthAssessment = previous.LiteralTargetTruthAssessment


class TypedFactAssessment(previous.FactAssessment):
    role: FactRole
    exception_id: str | None = Field(default=None, pattern=r"^e[0-9]{3}$")
    source_fact_id: str | None = None
    correspondence: ReviewCheck | None = None

    @model_validator(mode="after")
    def exception_identity_matches_role(self) -> TypedFactAssessment:
        exceptional = self.role in {"exception_activation", "exception_override"}
        if exceptional != (self.exception_id is not None):
            raise ValueError("exception activation/override roles require exactly one exception_id")
        if (self.source_fact_id is None) != (self.correspondence is None):
            raise ValueError("source fact links require a correspondence check")
        if self.source_fact_id is not None and self.role != "candidate_uncertainty":
            raise ValueError("only candidate uncertainties may link to source facts")
        return self


class ExceptionRuleAssessment(Record):
    activation_fact_ids: tuple[str, ...] = Field(min_length=1)
    override_fact_ids: tuple[str, ...] = ()
    default_rule: ReviewCheck
    exception_rule: ReviewCheck
    activation_status: ExceptionActivationStatus
    activation_reason: str = Field(min_length=1)
    activation_evidence_ids: tuple[str, ...] = Field(min_length=1)
    override_status: ExceptionOverrideStatus
    override_reason: str = Field(min_length=1)
    override_evidence_ids: tuple[str, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def unique_fact_links(self) -> ExceptionRuleAssessment:
        if len(set(self.activation_fact_ids)) != len(self.activation_fact_ids):
            raise ValueError("duplicate exception activation fact")
        if len(set(self.override_fact_ids)) != len(self.override_fact_ids):
            raise ValueError("duplicate exception override fact")
        if set(self.activation_fact_ids) & set(self.override_fact_ids):
            raise ValueError("one fact cannot be both exception activation and override")
        if self.override_status == "not_applicable" and self.override_fact_ids:
            raise ValueError("not-applicable override cannot name override facts")
        if self.override_status != "not_applicable" and not self.override_fact_ids:
            raise ValueError("material override status requires override facts")
        return self


class DefeasibleLiteralTruthAnswerRevalidation(Record):
    decision: previous.ReviewDecision
    literal_target_truth: LiteralTargetTruthAssessment
    target_layer: ReviewCheck
    decisive_rule: ReviewCheck
    reported_facts: ReviewCheck
    scope_interpretation: ReviewCheck
    applicability: LayeredApplicabilityAssessment
    fact_assessments: dict[str, TypedFactAssessment]
    exception_assessments: dict[str, ExceptionRuleAssessment]
    alternative_bases: AlternativeBasisCheck
    summary: str = Field(min_length=1)

    @model_validator(mode="after")
    def reject_vacuous_nonblocking_unknowns(self) -> DefeasibleLiteralTruthAnswerRevalidation:
        for item in self.fact_assessments.values():
            if item.status == "not_applicable" and item.effect not in {
                "answer_invariant",
                "procedure_only",
                "outcome_only",
            }:
                raise ValueError("not-applicable fact cannot carry answer-changing materiality")
        return self


def _proposal_request_for(bundle: dict[str, Any], lane_id: str) -> dict[str, Any]:
    scheduling.verify_proposal_bundle(bundle)
    try:
        return cast(dict[str, Any], bundle["requests"][lane_id])
    except KeyError as error:
        raise ValueError("lane is not scheduled for proposal generation") from error


def _review_facts(request: dict[str, Any], candidate: dict[str, Any]) -> list[dict[str, Any]]:
    return scheduling._review_facts(request, candidate)


def _review_schema(
    facts: list[dict[str, Any]], catalog: list[dict[str, Any]], candidate: str, claim_layer: str
) -> dict[str, Any]:
    fact_ids = [item["fact_id"] for item in facts]
    schema: dict[str, Any] = DefeasibleLiteralTruthAnswerRevalidation.model_json_schema()
    schema["properties"]["fact_assessments"] = {
        "type": "object",
        "properties": {item: {"$ref": "#/$defs/TypedFactAssessment"} for item in fact_ids},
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
    schema["$defs"]["TypedFactAssessment"]["properties"]["evidence_ids"] = evidence(policy, context)
    schema["$defs"]["TypedFactAssessment"]["properties"]["source_fact_id"] = {
        "enum": [None]
        + [item["fact_id"] for item in facts if item["origin"] == "source_applicability_condition"]
    }
    schema["$defs"]["TypedFactAssessment"]["properties"]["correspondence"] = {
        "anyOf": [
            {"type": "null"},
            {
                "allOf": [
                    {"$ref": "#/$defs/ReviewCheck"},
                    {"properties": {"evidence_ids": evidence(policy, context)}},
                ]
            },
        ]
    }
    schema["$defs"]["ExceptionRuleAssessment"]["properties"]["activation_evidence_ids"] = evidence(
        context
    )
    schema["$defs"]["ExceptionRuleAssessment"]["properties"]["override_evidence_ids"] = evidence(
        policy, context
    )
    for field in ("default_rule", "exception_rule"):
        schema["$defs"]["ExceptionRuleAssessment"]["properties"][field] = {
            "allOf": [
                {"$ref": "#/$defs/ReviewCheck"},
                {"properties": {"evidence_ids": evidence(policy)}},
            ]
        }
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
    scheduling.verify_proposal_result(bundle, lane_id, proposal_result)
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
            "stage": "defeasible_exception_revalidation",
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
        raise ValueError("not a V3.4.5 defeasible-exception revalidation request")
    if request.get("materiality_policy") != MATERIALITY_POLICY:
        raise ValueError("V3.4.5 materiality policy changed")
    lane_id = request.get("lane_id")
    if not isinstance(lane_id, str):
        raise ValueError("V3.4.5 review lacks a lane identity")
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
            "stage": "defeasible_exception_revalidation",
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
                authored.answer,
                proposal_request["claim_layer"],
            ),
        }
    )
    if expected != request:
        raise ValueError("V3.4.5 review request binding or reconstruction changed")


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


def _fact_origin_map(request: dict[str, Any]) -> dict[str, str]:
    return {item["fact_id"]: item["origin"] for item in request["fact_catalog"]}


def _validate_fact_roles(
    request: dict[str, Any], reply: DefeasibleLiteralTruthAnswerRevalidation
) -> None:
    origins = _fact_origin_map(request)
    for fact_id, item in reply.fact_assessments.items():
        origin = origins[fact_id]
        if origin == "candidate_uncertainty" and item.role != "candidate_uncertainty":
            raise ValueError("candidate uncertainty cannot be retyped as a source exception")
        if item.source_fact_id is not None:
            if (
                origin != "candidate_uncertainty"
                or origins.get(item.source_fact_id) != "source_applicability_condition"
            ):
                raise ValueError(
                    "candidate correspondence must link directly to a source condition"
                )
            assert item.correspondence is not None
            _require_policy(request, item.correspondence.evidence_ids, "fact correspondence")
            _require_context(request, item.correspondence.evidence_ids, "fact correspondence")
            source = reply.fact_assessments[item.source_fact_id]
            if item.correspondence.status == "supported" and (
                item.status != source.status or item.effect != source.effect
            ):
                raise ValueError(
                    "supported fact correspondence has inconsistent status/materiality"
                )
        if origin == "interpretation_missing_fact" and item.role == "candidate_uncertainty":
            raise ValueError(
                "interpretation missing fact cannot be retyped as candidate uncertainty"
            )
        if origin == "source_applicability_condition" and item.role in {
            "candidate_uncertainty",
            "interpretation_missing_fact",
        }:
            raise ValueError("source applicability condition received a foreign fact role")

    referenced = {
        cast(str, item.exception_id)
        for item in reply.fact_assessments.values()
        if item.exception_id is not None
    }
    if set(reply.exception_assessments) != referenced:
        raise ValueError("exception assessments must cover exactly the referenced exception ids")

    for exception_id, profile in reply.exception_assessments.items():
        activation_ids = {
            fact_id
            for fact_id, item in reply.fact_assessments.items()
            if item.role == "exception_activation" and item.exception_id == exception_id
        }
        override_ids = {
            fact_id
            for fact_id, item in reply.fact_assessments.items()
            if item.role == "exception_override" and item.exception_id == exception_id
        }
        if set(profile.activation_fact_ids) != activation_ids:
            raise ValueError("exception activation links differ from typed fact assessments")
        if set(profile.override_fact_ids) != override_ids:
            raise ValueError("exception override links differ from typed fact assessments")

        activation_statuses = [reply.fact_assessments[fact_id].status for fact_id in activation_ids]
        if profile.activation_status == "reported_true" and any(
            status != "established_true" for status in activation_statuses
        ):
            raise ValueError("reported exception activation requires established activation facts")
        if profile.activation_status == "reported_false" and not any(
            status == "established_false" for status in activation_statuses
        ):
            raise ValueError("reported-false exception requires a false activation fact")
        if profile.activation_status in {"unreported_possible", "genuinely_ambiguous"} and not any(
            status == "unknown" for status in activation_statuses
        ):
            raise ValueError("unreported/ambiguous exception activation requires an unknown fact")
        if profile.activation_status == "unreported_possible" and any(
            status != "unknown" for status in activation_statuses
        ):
            raise ValueError("unreported exception cannot contain established activation facts")
        if (
            profile.activation_status == "genuinely_ambiguous"
            and "established_false" in activation_statuses
        ):
            raise ValueError("false activation fact decides the conjunctive exception")

        override_statuses = [reply.fact_assessments[fact_id].status for fact_id in override_ids]
        if profile.override_status == "reported_true" and any(
            status != "established_true" for status in override_statuses
        ):
            raise ValueError("reported exception override requires established override facts")
        if profile.override_status == "reported_false" and not any(
            status == "established_false" for status in override_statuses
        ):
            raise ValueError("reported-false override requires a false override fact")
        if profile.override_status in {"unreported", "genuinely_ambiguous"} and not any(
            status == "unknown" for status in override_statuses
        ):
            raise ValueError("unreported/ambiguous override requires an unknown fact")


def _exception_structure_blocks(profile: ExceptionRuleAssessment) -> bool:
    return (
        profile.default_rule.status != "supported" or profile.exception_rule.status != "supported"
    )


def _fact_blocks(
    claim_layer: str,
    item: TypedFactAssessment,
    exceptions: dict[str, ExceptionRuleAssessment],
    facts: dict[str, TypedFactAssessment],
) -> bool:
    if item.status != "unknown":
        return False
    if (
        item.role == "candidate_uncertainty"
        and item.source_fact_id is not None
        and item.correspondence is not None
        and item.correspondence.status == "supported"
        and item.effect == "answer_changes"
    ):
        source = facts[item.source_fact_id]
        if source.role == "exception_activation":
            return _fact_blocks(claim_layer, source, exceptions, facts)
    if (
        item.role == "exception_activation"
        and item.exception_id is not None
        and item.effect == "answer_changes"
    ):
        profile = exceptions[item.exception_id]
        if profile.activation_status == "unreported_possible" and not _exception_structure_blocks(
            profile
        ):
            return False
    return scheduling._fact_blocks(claim_layer, item)


def _validate_review_semantics(
    request: dict[str, Any], reply: DefeasibleLiteralTruthAnswerRevalidation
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
    for profile in reply.exception_assessments.values():
        _require_policy(request, profile.default_rule.evidence_ids, "ordinary/default rule")
        _require_policy(request, profile.exception_rule.evidence_ids, "exception rule")
        _require_context(request, profile.activation_evidence_ids, "exception activation")
        _require_policy(request, profile.override_evidence_ids, "exception override")
        _require_context(request, profile.override_evidence_ids, "exception override")
    if reply.alternative_bases.status != "not_applicable":
        _require_policy(request, reply.alternative_bases.evidence_ids, "alternative-basis check")

    if reply.applicability.claim_layer != request["claim_layer"]:
        raise ValueError("review changed the code-owned applicability claim layer")
    diagnostic = previous._selected_diagnostic_value(reply.applicability)
    previous._validate_diagnostic_relation(reply.literal_target_truth, diagnostic)
    _validate_fact_roles(request, reply)

    candidate = request["frozen_candidate"]["answer"]
    blockers = [
        reply.target_layer.status != "supported",
        reply.decisive_rule.status != "supported",
        reply.reported_facts.status != "supported",
        reply.scope_interpretation.status != "supported",
        reply.literal_target_truth.value != candidate,
        any(_exception_structure_blocks(item) for item in reply.exception_assessments.values()),
        any(
            _fact_blocks(
                request["claim_layer"], item, reply.exception_assessments, reply.fact_assessments
            )
            for item in reply.fact_assessments.values()
        ),
    ]

    if candidate == "no":
        if reply.alternative_bases.status == "not_applicable":
            raise ValueError("negative review must address relevant alternative bases")
        blockers.append(reply.alternative_bases.status != "covered")
    elif reply.alternative_bases.status not in {"covered", "not_applicable"}:
        blockers.append(True)

    blocked = any(blockers)
    if reply.decision == "retain" and blocked:
        raise ValueError("retain conflicts with literal truth or defeasible materiality findings")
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
        value = legacy._strict_json_object(raw_bytes, "V3.4.5 defeasible review response")
        reply = DefeasibleLiteralTruthAnswerRevalidation.model_validate(value)
        _validate_review_semantics(request, reply)
    except (TypeError, ValueError) as error:
        return {
            **base,
            "status": "invalid",
            "operational_reason": "v345_revalidation_invalid",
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
        raise ValueError("V3.4.5 review result is invalid or foreign")
    try:
        rebuilt = validate_review(bundle, request, bytes.fromhex(result["raw_hex"]))
    except (TypeError, ValueError) as error:
        raise ValueError("V3.4.5 review result bytes are invalid") from error
    if rebuilt != result:
        raise ValueError("V3.4.5 review result changed")


def resolve_lanes(
    bundle: dict[str, Any],
    proposal_results: dict[str, dict[str, Any]],
    review_results: dict[str, tuple[dict[str, Any], dict[str, Any]]],
) -> dict[str, Any]:
    return previous._resolve_lanes_with_review_api(
        bundle,
        proposal_results,
        review_results,
        prepare_review=prepare_review_request,
        verify_review=verify_review_result,
        resolution_format=RESOLUTION_FORMAT,
    )
