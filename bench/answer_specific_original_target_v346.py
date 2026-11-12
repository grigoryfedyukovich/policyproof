"""Atomic exception activation review (V3.4.6).

This is a separately versioned review arm over the unchanged V3.4.3 proposal
bundle and the V3.4.4 literal-truth contract.  V3.4.4 remains the strict
uncertainty semantics.  V3.4.6 consumes a candidate-blind atomic source frame and permits the narrow
unreported-exception relaxation only when every code-owned activation predicate
has predicate-specific scenario evidence showing no reported activation.
"""

from __future__ import annotations

import copy
from typing import Any, Literal, cast

from pydantic import Field, model_validator

from bench import answer_specific_applicability_qualification_v346 as atomic_applicability
from bench import answer_specific_interpretation_v34 as interpretation
from bench import answer_specific_original_target_v343 as scheduling
from bench import answer_specific_original_target_v344 as literal_previous
from bench import answer_specific_original_target_v345 as previous
from bench import answer_specific_policy_qualification_v32 as answers
from bench import answer_specific_review as legacy
from bench import answer_specific_review_v3 as review
from bench.answer_specific_review import Record

PROTOCOL = previous.PROTOCOL
BUNDLE_FORMAT = "answer-specific-original-target-proposal-bundle-v3.4.6"
REVIEW_PROTOCOL = "answer-specific-atomic-exception-revalidation-v3.4.6"
REVIEW_FORMAT = "answer-specific-atomic-exception-revalidation-v3.4.6"
RESOLUTION_FORMAT = "answer-specific-original-target-resolution-v3.4.6"
ORIGINAL_LANE_ID = previous.ORIGINAL_LANE_ID
MATERIALITY_POLICY = "atomic-exception-activation-v2"


REVIEW_PROMPT = """Independently revalidate the frozen binary candidate against the complete
policy, literal question/scenario and exact lane_literal_target. Keep literal_target_truth
separate from rule_existence, individual_applicability and successful_outcome. The unchanged
candidate may be retained only when literal_target_truth matches it and every scope, layer and
materiality check permits retention.

The source applicability frame is candidate-blind and code-owned. Its source conditions are
already atomized as ordinary prerequisites, exception activation predicates, exception
overrides, or other substantive conditions. Do not merge these predicates and do not retype a
source condition. For every exception, independently check the default rule and exception rule.
Then assess every activation predicate against the actual question/scenario. Use
predicate_specific_true or predicate_specific_false only when the cited passage bears on that
exact source-defined predicate. Use no_reported_activation when the context reports nothing
bearing on the predicate. Use positive_partial_nonmatching for related facts that do not establish
the predicate (for example generic learning versus membership in a named programme), and
conflicting when the context contains materially conflicting predicate-specific evidence.

The narrow relaxation applies only when every code-owned activation predicate for an exception
is unknown and has either no_reported_activation or positive_partial_nonmatching. Related but
nonmatching context remains visible but does not itself activate the exception or defeat the
ordinary/default rule. Conflicting evidence remains blocking. Unknown ordinary prerequisites and
unknown exception overrides remain blocking once the exception is activated or genuinely
ambiguous. Candidate uncertainties retain candidate_uncertainty provenance; an exact independently
supported correspondence may link one to one existing atomic source predicate, but never to a
compound or different predicate. Return exactly one AtomicExceptionLiteralTruthRevalidation
object."""

FactRole = Literal[
    "ordinary_prerequisite",
    "exception_activation",
    "exception_override",
    "other_substantive_condition",
    "interpretation_missing_fact",
    "candidate_uncertainty",
]
ActivationEvidenceStatus = Literal[
    "predicate_specific_true",
    "predicate_specific_false",
    "no_reported_activation",
    "positive_partial_nonmatching",
    "conflicting",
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


class TypedFactAssessment(previous.TypedFactAssessment):
    pass


class PredicateActivationEvidence(Record):
    status: ActivationEvidenceStatus
    reason: str = Field(min_length=1)
    evidence_ids: tuple[str, ...] = Field(min_length=1)


class ExceptionRuleAssessment(Record):
    activation_fact_ids: tuple[str, ...] = Field(min_length=1)
    override_fact_ids: tuple[str, ...] = ()
    default_rule: ReviewCheck
    exception_rule: ReviewCheck
    activation_evidence: dict[str, PredicateActivationEvidence]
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
        if set(self.activation_evidence) != set(self.activation_fact_ids):
            raise ValueError("activation evidence must cover exactly the activation predicates")
        if self.override_status == "not_applicable" and self.override_fact_ids:
            raise ValueError("not-applicable override cannot name override facts")
        if self.override_status != "not_applicable" and not self.override_fact_ids:
            raise ValueError("material override status requires override facts")
        return self


class AtomicExceptionLiteralTruthRevalidation(Record):
    decision: literal_previous.ReviewDecision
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
    def reject_vacuous_nonblocking_unknowns(self) -> AtomicExceptionLiteralTruthRevalidation:
        for item in self.fact_assessments.values():
            if item.status == "not_applicable" and item.effect not in {
                "answer_invariant",
                "procedure_only",
                "outcome_only",
            }:
                raise ValueError("not-applicable fact cannot carry answer-changing materiality")
        return self


def _proposal_request_for(bundle: dict[str, Any], lane_id: str) -> dict[str, Any]:
    verify_proposal_bundle(bundle)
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
    schema: dict[str, Any] = AtomicExceptionLiteralTruthRevalidation.model_json_schema()
    schema["properties"]["fact_assessments"] = {
        "type": "object",
        "properties": {
            row["fact_id"]: {
                "allOf": [
                    {"$ref": "#/$defs/TypedFactAssessment"},
                    {
                        "properties": {
                            "role": {
                                "const": row["source_role"]
                                if row["origin"] == "source_applicability_condition"
                                else row["origin"]
                            },
                            "exception_id": {"const": row.get("source_exception_id")},
                        }
                    },
                ]
            }
            for row in facts
        },
        "required": fact_ids,
        "additionalProperties": False,
    }
    exception_ids = sorted(
        {row["source_exception_id"] for row in facts if row.get("source_exception_id") is not None}
    )

    def exact_ids(ids: list[str]) -> dict[str, Any]:
        return {
            "type": "array",
            "minItems": len(ids),
            "maxItems": len(ids),
            "uniqueItems": True,
            **({"items": {"enum": ids}} if ids else {}),
        }

    exception_properties = {}
    for eid in exception_ids:
        activation = [
            row["fact_id"]
            for row in facts
            if row.get("source_exception_id") == eid
            and row.get("source_role") == "exception_activation"
        ]
        overrides = [
            row["fact_id"]
            for row in facts
            if row.get("source_exception_id") == eid
            and row.get("source_role") == "exception_override"
        ]
        exception_properties[eid] = {
            "allOf": [
                {"$ref": "#/$defs/ExceptionRuleAssessment"},
                {
                    "properties": {
                        "activation_fact_ids": exact_ids(activation),
                        "override_fact_ids": exact_ids(overrides),
                        "activation_evidence": {
                            "type": "object",
                            "properties": {
                                fid: {"$ref": "#/$defs/PredicateActivationEvidence"}
                                for fid in activation
                            },
                            "required": activation,
                            "additionalProperties": False,
                        },
                        "override_status": {
                            "enum": [
                                "reported_true",
                                "reported_false",
                                "unreported",
                                "genuinely_ambiguous",
                            ]
                            if overrides
                            else ["not_applicable"]
                        },
                    }
                },
            ]
        }
    schema["properties"]["exception_assessments"] = {
        "type": "object",
        "properties": exception_properties,
        "required": exception_ids,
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
    schema["$defs"]["PredicateActivationEvidence"]["properties"]["evidence_ids"] = evidence(context)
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
            "stage": "atomic_exception_revalidation",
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
        raise ValueError("not a V3.4.6 atomic-exception revalidation request")
    if request.get("materiality_policy") != MATERIALITY_POLICY:
        raise ValueError("V3.4.6 materiality policy changed")
    lane_id = request.get("lane_id")
    if not isinstance(lane_id, str):
        raise ValueError("V3.4.6 review lacks a lane identity")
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
            "stage": "atomic_exception_revalidation",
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
        raise ValueError("V3.4.6 review request binding or reconstruction changed")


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


def _catalog_rows(request: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {item["fact_id"]: item for item in request["fact_catalog"]}


def _activation_state(profile: ExceptionRuleAssessment) -> str:
    statuses = [
        profile.activation_evidence[fact_id].status for fact_id in profile.activation_fact_ids
    ]
    if any(status == "predicate_specific_false" for status in statuses):
        return "reported_false"
    if statuses and all(status == "predicate_specific_true" for status in statuses):
        return "reported_true"
    nonactivating = {"no_reported_activation", "positive_partial_nonmatching"}
    if statuses and all(status in nonactivating for status in statuses):
        return "unreported_possible"
    return "genuinely_ambiguous"


def _validate_fact_roles(
    request: dict[str, Any], reply: AtomicExceptionLiteralTruthRevalidation
) -> None:
    rows = _catalog_rows(request)
    origins = {fact_id: row["origin"] for fact_id, row in rows.items()}
    for fact_id, item in reply.fact_assessments.items():
        row = rows[fact_id]
        origin = row["origin"]
        if origin == "source_applicability_condition":
            expected_role = row.get("source_role")
            expected_exception = row.get("source_exception_id")
            if item.role != expected_role or item.exception_id != expected_exception:
                raise ValueError("source condition role/exception identity is code-owned")
        elif origin == "candidate_uncertainty" and item.role != "candidate_uncertainty":
            raise ValueError("candidate uncertainty cannot be retyped as a source exception")
        elif origin == "interpretation_missing_fact" and (
            item.role != "interpretation_missing_fact" or item.exception_id is not None
        ):
            raise ValueError("interpretation missing fact cannot acquire a source-exception role")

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

    code_exceptions = {
        row["source_exception_id"]
        for row in rows.values()
        if row.get("source_exception_id") is not None
    }
    if set(reply.exception_assessments) != code_exceptions:
        raise ValueError("exception assessments must cover exactly the code-owned exception ids")

    for exception_id, profile in reply.exception_assessments.items():
        activation_ids = {
            fact_id
            for fact_id, row in rows.items()
            if row.get("source_role") == "exception_activation"
            and row.get("source_exception_id") == exception_id
        }
        override_ids = {
            fact_id
            for fact_id, row in rows.items()
            if row.get("source_role") == "exception_override"
            and row.get("source_exception_id") == exception_id
        }
        if set(profile.activation_fact_ids) != activation_ids:
            raise ValueError("exception activation links differ from code-owned atomic predicates")
        if set(profile.override_fact_ids) != override_ids:
            raise ValueError("exception override links differ from code-owned atomic predicates")

        for fact_id in activation_ids:
            fact = reply.fact_assessments[fact_id]
            evidence = profile.activation_evidence[fact_id]
            if evidence.status == "predicate_specific_true" and fact.status != "established_true":
                raise ValueError("predicate-specific true evidence requires established-true fact")
            if evidence.status == "predicate_specific_false" and fact.status != "established_false":
                raise ValueError(
                    "predicate-specific false evidence requires established-false fact"
                )
            if (
                evidence.status
                in {
                    "no_reported_activation",
                    "positive_partial_nonmatching",
                    "conflicting",
                }
                and fact.status != "unknown"
            ):
                raise ValueError("nondecisive activation evidence requires unknown fact status")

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
        if source.role in {"exception_activation", "exception_override"}:
            return _fact_blocks(claim_layer, source, exceptions, facts)
    if (
        item.role == "exception_activation"
        and item.exception_id is not None
        and item.effect == "answer_changes"
    ):
        profile = exceptions[item.exception_id]
        if _activation_state(profile) in {
            "unreported_possible",
            "reported_false",
        } and not _exception_structure_blocks(profile):
            return False
    if item.role == "exception_override" and item.exception_id is not None:
        profile = exceptions[item.exception_id]
        if _activation_state(profile) in {"unreported_possible", "reported_false"}:
            return False
    return scheduling._fact_blocks(claim_layer, item)


def _validate_review_semantics(
    request: dict[str, Any], reply: AtomicExceptionLiteralTruthRevalidation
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
        for evidence in profile.activation_evidence.values():
            _require_context(request, evidence.evidence_ids, "exception activation predicate")
        _require_policy(request, profile.override_evidence_ids, "exception override")
        _require_context(request, profile.override_evidence_ids, "exception override")
    if reply.alternative_bases.status != "not_applicable":
        _require_policy(request, reply.alternative_bases.evidence_ids, "alternative-basis check")

    if reply.applicability.claim_layer != request["claim_layer"]:
        raise ValueError("review changed the code-owned applicability claim layer")
    diagnostic = literal_previous._selected_diagnostic_value(reply.applicability)
    literal_previous._validate_diagnostic_relation(reply.literal_target_truth, diagnostic)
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
        raise ValueError(
            "retain conflicts with literal truth or atomic exception materiality findings"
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
        "lane_id": request["lane_id"],
        "raw_sha256": legacy._bytes_digest(raw_bytes) if isinstance(raw_bytes, bytes) else None,
        "raw_hex": raw_bytes.hex() if isinstance(raw_bytes, bytes) else None,
    }
    try:
        value = legacy._strict_json_object(raw_bytes, "V3.4.6 atomic exception review response")
        reply = AtomicExceptionLiteralTruthRevalidation.model_validate(value)
        _validate_review_semantics(request, reply)
    except (TypeError, ValueError) as error:
        return {
            **base,
            "status": "invalid",
            "operational_reason": "v346_revalidation_invalid",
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
        raise ValueError("V3.4.6 review result is invalid or foreign")
    try:
        rebuilt = validate_review(bundle, request, bytes.fromhex(result["raw_hex"]))
    except (TypeError, ValueError) as error:
        raise ValueError("V3.4.6 review result bytes are invalid") from error
    if rebuilt != result:
        raise ValueError("V3.4.6 review result changed")


# --- V3.4.6 proposal-bundle integration ------------------------------------
# These definitions intentionally override the inherited aliases above.  The
# model-call topology is unchanged: the V3.4.6 atomic applicability response
# replaces the older flat source qualification and feeds the same proposal lanes.

DEFAULT_MAX_PROPOSALS = scheduling.DEFAULT_MAX_PROPOSALS
MAX_PROPOSALS = scheduling.MAX_PROPOSALS


def _atomic_original_source_conditions(
    target_request: dict[str, Any], applicability_binding: dict[str, Any]
) -> list[dict[str, Any]]:
    question_ids = [
        row["citation_id"]
        for row in target_request["citation_catalog"]
        if row["source"] == "question"
    ]
    result: list[dict[str, Any]] = []
    for item in applicability_binding["frame"]["conditions"]:
        context = list(item["context_evidence_ids"])
        result.append(
            {
                "fact_id": item["uncertainty_id"],
                "description": item["description"],
                "origin": "source_applicability_condition",
                "condition_id": item["condition_id"],
                "predicate_id": item["predicate_id"],
                "source_role": item["role"],
                "source_exception_id": item["exception_id"],
                "evidence_ids": list(item["policy_evidence_ids"]) + (context or question_ids),
            }
        )
    return result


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
    if not isinstance(max_proposals, int) or isinstance(max_proposals, bool):
        raise ValueError("proposal budget must be an integer")
    if not 1 <= max_proposals <= MAX_PROPOSALS:
        raise ValueError(f"proposal budget must be between 1 and {MAX_PROPOSALS}")
    interpretation.verify_interpretation_binding(
        target_request, bound_target, interpretation_request, interpretation_binding
    )
    atomic_applicability.verify_applicability_binding(
        target_request, bound_target, applicability_request, applicability_binding
    )

    frame = interpretation_binding["frame"]
    original_frame = applicability_binding["frame"]
    original_request = scheduling._proposal_request(
        target_request=target_request,
        bound_target=bound_target,
        interpretation_request=interpretation_request,
        interpretation_binding=interpretation_binding,
        lane_id=ORIGINAL_LANE_ID,
        lane_kind="original_target",
        target=bound_target["target"],
        claim_layer=original_frame["claim_layer"],
        source_applicability_frame=original_frame,
        source_facts=_atomic_original_source_conditions(target_request, applicability_binding)
        + scheduling._original_interpretation_facts(frame),
        ranking_metadata={
            "preference_status": frame["preference_status"],
            "preferred_reading_id": frame["preferred_reading_id"],
            "canonical_target_reserved": True,
        },
        reading_id=None,
        fit="original_target",
    )

    viable = [row for row in frame["readings"] if scheduling._viable(row)]
    covered_by_original = [row for row in viable if row["matches_original_target"]]
    alternatives = [row for row in viable if not row["matches_original_target"]]
    alternatives.sort(key=lambda row: (row["fit"] != "preferred_contextual", row["reading_id"]))
    scheduled = alternatives[: max_proposals - 1]
    unscheduled = alternatives[max_proposals - 1 :]

    requests: dict[str, dict[str, Any]] = {ORIGINAL_LANE_ID: original_request}
    for row in scheduled:
        visible = scheduling._reading_visible(row)
        claim_layer = scheduling._claim_layer_for_mode(row["proposition"]["answer_mode"])
        derived_frame = {
            "format": "answer-specific-reading-applicability-frame-v3.4.6",
            "claim_layer": claim_layer,
            "derivation": "answer_mode",
            "answer_mode": row["proposition"]["answer_mode"],
            "conditions": [],
            "exceptions": [],
        }
        requests[row["reading_id"]] = scheduling._proposal_request(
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
            ranking_metadata=scheduling._reading_ranking(frame, row),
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
            {**scheduling._reading_visible(row), "reason": "proposal_budget_exhausted"}
            for row in unscheduled
        ],
        "rejected_readings": [
            scheduling._reading_visible(row)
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
        "atomic_source_conditions": True,
        "original_target_preserved": True,
        "same_target_repair": False,
    }
    return legacy._seal(body)


def verify_proposal_bundle(bundle: dict[str, Any]) -> None:
    try:
        if not isinstance(bundle, dict) or bundle.get("format") != BUNDLE_FORMAT:
            raise ValueError("foreign V3.4.6 proposal bundle")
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
        raise ValueError("V3.4.6 proposal bundle is incomplete or foreign") from error
    if rebuilt != bundle:
        raise ValueError("V3.4.6 proposal bundle changed")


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
        value = legacy._strict_json_object(raw_bytes, "V3.4.6 lane answer response")
        authored = answers.LiteralAnswer.model_validate(value)
        target = copy.deepcopy(request["lane_literal_target"])
        target["evidence_ids"] = target.pop("question_evidence_ids")
        target.pop("context_evidence_ids")
        parsed = review.AnswerProposalV3.model_validate(
            {**authored.model_dump(mode="json"), "interpretation": target}
        )
        review._validate_proposal_semantics(scheduling._base_proposal_request(bundle), parsed)
    except (KeyError, TypeError, ValueError) as error:
        return {
            **base,
            "status": "invalid",
            "operational_reason": "v346_proposal_invalid",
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
            "request_sha256": scheduling._base_proposal_request(bundle)["request_sha256"],
            "citation_catalog_sha256": scheduling._base_proposal_request(bundle)[
                "citation_catalog_sha256"
            ],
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
        "operational_reason": "v346_proposal_missing",
    }


def verify_proposal_result(bundle: dict[str, Any], lane_id: str, result: dict[str, Any]) -> None:
    request = _proposal_request_for(bundle, lane_id)
    if isinstance(result, dict) and result.get("status") == "missing":
        if result != record_missing_proposal(bundle, lane_id):
            raise ValueError("missing V3.4.6 proposal result changed")
        return
    if (
        not isinstance(result, dict)
        or result.get("lane_id") != lane_id
        or result.get("request_sha256") != request["request_sha256"]
        or not isinstance(result.get("raw_hex"), str)
    ):
        raise ValueError("V3.4.6 proposal result is invalid or foreign")
    try:
        rebuilt = validate_proposal(bundle, lane_id, bytes.fromhex(result["raw_hex"]))
    except (TypeError, ValueError) as error:
        raise ValueError("V3.4.6 proposal result bytes are invalid") from error
    if rebuilt != result:
        raise ValueError("V3.4.6 proposal result changed")


def resolve_lanes(
    bundle: dict[str, Any],
    proposal_results: dict[str, dict[str, Any]],
    review_results: dict[str, tuple[dict[str, Any], dict[str, Any]]],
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
    full_frame = bundle["interpretation_binding"]["frame"]
    ambiguity_visible = (
        len([row for row in full_frame["readings"] if scheduling._viable(row)]) > 1
        or full_frame["preference_status"] != "unique_preference"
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
            "original_target_preserved": True,
            "same_target_repair": False,
        }
    )
