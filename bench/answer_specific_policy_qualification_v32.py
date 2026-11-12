"""Source-policy qualification for V3.2 counterexample authority.

This module is deliberately opt-in. It does not become a global admission gate for
ordinary source-cited answers. Before a frozen V3.2 policy contract is used as
counterexample authority, callers can bind it to an independently qualified literal
target and require selected source-qualified contrast worlds to remain expressible.
Known source-scope gaps keep the contract diagnostic-only rather than converting
absence of source coverage into a Boolean conclusion.
"""

from __future__ import annotations

import copy
from typing import Any, Literal

from pydantic import Field, StrictBool, StrictInt, model_validator

from bench import answer_specific_applicability_qualification_v333 as applicability
from bench import answer_specific_counterexample_v32 as facts
from bench import answer_specific_reference_v3 as reference
from bench import answer_specific_review as legacy
from bench import answer_specific_review_v3 as review
from bench.answer_specific_review import Record

FORMAT = "answer-specific-policy-qualification-v3.2"
ANSWER_PROTOCOL = "answer-specific-literal-answer-v3.2"
ANSWER_PROTOCOL_V321 = "answer-specific-literal-answer-v3.2.1"
ANSWER_BUNDLE_FORMAT = "answer-specific-literal-answer-bundle-v3.2"
ANSWER_BUNDLE_FORMAT_V321 = "answer-specific-literal-answer-bundle-v3.2.1"


class ContrastProbe(Record):
    """A source-qualified world that the frozen graph must be able to express."""

    probe_id: facts.Identifier
    expected_literal_yes: StrictBool
    rationale: str = Field(min_length=1)
    evidence_ids: tuple[str, ...] = Field(min_length=1)
    completion: facts.FactCompletion


class ScopeLimitation(Record):
    """A known source/target gap that prevents counterexample authority."""

    limitation_id: facts.Identifier
    description: str = Field(min_length=1)
    evidence_ids: tuple[str, ...] = Field(min_length=1)


class QualificationSpec(Record):
    contrast_probes: tuple[ContrastProbe, ...] = Field(default=(), max_length=64)
    scope_limitations: tuple[ScopeLimitation, ...] = Field(default=(), max_length=64)

    @model_validator(mode="after")
    def nonvacuous(self) -> QualificationSpec:
        if not self.contrast_probes and not self.scope_limitations:
            raise ValueError("qualification needs a contrast probe or an explicit scope limitation")
        return self


class LiteralAnswer(Record):
    """Model-owned answer fields; target interpretation is supplied by code."""

    answer: Literal["yes", "no", "abstain"]
    grounds: tuple[review.GroundV3, ...]
    decisive_ground_indices: tuple[StrictInt, ...]
    rationale: str = Field(min_length=1)
    uncertainties: tuple[review.UncertaintyV3, ...] = ()


ANSWER_PROMPT = """Read the complete policy, literal question and scenario. Answer the exact
frozen literal_target, including its full scope, mode, quantifier, time and conditions.
Code owns the target; do not return or replace its interpretation. Return a cited YES, NO
or abstention with grounds, decisive ground indices, rationale and remaining uncertainties.
A missing graph or unqualified counterexample model is not a reason to abstain. Distinguish
missing case facts from missing source support, and do not assume either. Source-rule
citations must be policy text; observed-fact citations must be question/scenario. Inferences
may cite any supplied domain. Do not narrow broad relief or obligation to one payment,
route or legal basis, or turn an actual outcome into mere possibility. The target is an
empirical source-only interpretation, not proof of either answer. Return exactly one
LiteralAnswer schema-root JSON object, without interpretation, labels or bookkeeping."""

ANSWER_PROMPT_V321 = (
    ANSWER_PROMPT
    + """
The source_applicability_frame was independently frozen before this candidate request. It is
not a proposed answer. Do not change its claim_layer, conditions, condition IDs, citations or
applicability uncertainty IDs. For a conditional_route target, missing present satisfaction
of a bound antecedent is a visible applicability concern but does not by itself change the
conditional proposition. For present_eligibility or actual_outcome, do not assume a missing
substantive condition. For rule_or_type, do not strengthen the target into successful current
presentation or present eligibility. Keep any additional uncertainty separate from the
code-owned source frame."""
)


def prepare_answer_bundle(
    target_request: dict[str, Any],
    bound_target: dict[str, Any],
    *,
    applicability_request: dict[str, Any] | None = None,
    applicability_binding: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Fix the literal target and optionally a source-qualified applicability frame."""

    reference.verify_target_binding(target_request, bound_target)
    if (applicability_request is None) != (applicability_binding is None):
        raise ValueError("source-framed answer requires both applicability request and binding")
    framed = applicability_binding is not None
    if framed:
        assert applicability_request is not None and applicability_binding is not None
        applicability.verify_applicability_binding(
            target_request, bound_target, applicability_request, applicability_binding
        )
    base = review.prepare_proposal(
        target_request["public"],
        source_snapshot_identity=target_request["source_snapshot_identity"],
    )
    request_body: dict[str, Any] = {
        "protocol": ANSWER_PROTOCOL_V321 if framed else ANSWER_PROTOCOL,
        "public": copy.deepcopy(target_request["public"]),
        "citation_catalog": copy.deepcopy(target_request["citation_catalog"]),
        "source_snapshot_identity": target_request["source_snapshot_identity"],
        "target_request_sha256": target_request["request_sha256"],
        "target_raw_sha256": bound_target["raw_sha256"],
        "literal_target": copy.deepcopy(bound_target["target"]),
        "prompt": ANSWER_PROMPT_V321 if framed else ANSWER_PROMPT,
        "response_schema": LiteralAnswer.model_json_schema(),
    }
    if framed:
        assert applicability_binding is not None
        request_body["source_applicability_frame"] = copy.deepcopy(
            applicability_binding["frame"]
        )
        request_body["source_applicability_frame_sha256"] = applicability_binding[
            "frame_sha256"
        ]
    model_request = legacy._seal(request_body)
    body: dict[str, Any] = {
        "format": ANSWER_BUNDLE_FORMAT_V321 if framed else ANSWER_BUNDLE_FORMAT,
        "target_request": copy.deepcopy(target_request),
        "bound_target": copy.deepcopy(bound_target),
        "base_proposal_request": base,
        "request": model_request,
    }
    if framed:
        body["applicability_request"] = copy.deepcopy(applicability_request)
        body["applicability_binding"] = copy.deepcopy(applicability_binding)
    return legacy._seal(body)


def verify_answer_bundle(bundle: dict[str, Any]) -> None:
    try:
        format_name = bundle.get("format")
        if format_name == ANSWER_BUNDLE_FORMAT:
            rebuilt = prepare_answer_bundle(bundle["target_request"], bundle["bound_target"])
        elif format_name == ANSWER_BUNDLE_FORMAT_V321:
            rebuilt = prepare_answer_bundle(
                bundle["target_request"],
                bundle["bound_target"],
                applicability_request=bundle["applicability_request"],
                applicability_binding=bundle["applicability_binding"],
            )
        else:
            raise ValueError("foreign literal-answer bundle")
        if rebuilt != bundle:
            raise ValueError("literal answer target or request changed")
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError("literal-answer bundle binding or reconstruction changed") from error


def validate_answer(bundle: dict[str, Any], raw_bytes: bytes) -> dict[str, Any]:
    """Compile the new wire explicitly; preserve actual request/raw identities."""

    verify_answer_bundle(bundle)
    base = {
        "request_sha256": bundle["request"]["request_sha256"],
        "raw_sha256": legacy._bytes_digest(raw_bytes),
        "target_sha256": bundle["bound_target"]["target_sha256"],
    }
    try:
        value = legacy._strict_json_object(raw_bytes, "literal answer response")
        authored = LiteralAnswer.model_validate(value)
        interpretation = copy.deepcopy(bundle["bound_target"]["target"])
        interpretation["evidence_ids"] = interpretation.pop("question_evidence_ids")
        interpretation.pop("context_evidence_ids")
        parsed = review.AnswerProposalV3.model_validate(
            {
                **authored.model_dump(mode="json"),
                "interpretation": interpretation,
            }
        )
        review._validate_proposal_semantics(bundle["base_proposal_request"], parsed)
    except (KeyError, TypeError, ValueError) as error:
        return {
            **base,
            "status": "invalid",
            "operational_reason": "literal_answer_invalid",
            "error": str(error),
        }
    parent = {
        "status": "valid",
        "operational_reason": None,
        "request_sha256": bundle["base_proposal_request"]["request_sha256"],
        "citation_catalog_sha256": bundle["base_proposal_request"]["citation_catalog_sha256"],
        "raw_sha256": base["raw_sha256"],
        "proposal": review._bound_semantic(parsed),
    }
    return {
        **base,
        "status": "valid",
        "operational_reason": None,
        "wire_answer": authored.model_dump(mode="json"),
        "native_parent": parent,
        "target_derived_in_code": True,
        "graph_required": False,
        "semantic_truth_verified": False,
        "publication_authority": "none",
    }


def _unique(values: list[str], description: str) -> None:
    if len(values) != len(set(values)):
        raise ValueError("duplicate " + description)


def _source_evidence(request: dict[str, Any], evidence_ids: tuple[str, ...]) -> None:
    reference._check_evidence(
        request,
        evidence_ids,
        allowed_sources={"policy_text", "question", "scenario"},
    )


def _probe_result(contract: dict[str, Any], probe: ContrastProbe) -> dict[str, Any]:
    expected_answer = "yes" if probe.expected_literal_yes else "no"
    # check_completion proves the opposite of its parent answer. Supplying only
    # the already frozen interpretation and opposite parent polarity lets us use
    # the exact production checker without constructing or scoring a model answer.
    synthetic_parent = {
        "answer": "no" if probe.expected_literal_yes else "yes",
        "interpretation": facts.target_interpretation(contract),
    }
    checked = facts.check_completion(contract, synthetic_parent, probe.completion)
    expressible = (
        checked.get("status") == "admitted" and checked.get("derived_answer") == expected_answer
    )
    return {
        "probe_id": probe.probe_id,
        "expected_literal_yes": probe.expected_literal_yes,
        "expected_answer": expected_answer,
        "status": "expressible" if expressible else "unproven",
        "checker": checked,
    }


def qualify_policy(
    target_request: dict[str, Any],
    bound_target: dict[str, Any],
    policy_contract: dict[str, Any],
    spec: dict[str, Any] | QualificationSpec,
) -> dict[str, Any]:
    """Qualify one frozen policy only for V3.2 counterexample authority.

    Qualification is conservative. Exact target identity is mandatory. Every
    registered contrast probe must be admitted by the unchanged fact-only checker,
    and any declared unresolved source-scope limitation rejects authority. A
    rejection does not invalidate the policy contract for diagnostics and does not
    imply either answer polarity.
    """

    reference.verify_target_binding(target_request, bound_target)
    facts.verify_policy(policy_contract)
    parsed = QualificationSpec.model_validate(spec)
    _unique([row.probe_id for row in parsed.contrast_probes], "contrast probe")
    _unique([row.limitation_id for row in parsed.scope_limitations], "scope limitation")

    if (
        policy_contract["public"] != target_request["public"]
        or policy_contract["public_sha256"] != target_request["public_sha256"]
        or policy_contract["source_snapshot_identity"] != target_request["source_snapshot_identity"]
    ):
        raise ValueError("policy and qualified target belong to different source snapshots")

    for probe in parsed.contrast_probes:
        _source_evidence(target_request, probe.evidence_ids)
    for limitation in parsed.scope_limitations:
        _source_evidence(target_request, limitation.evidence_ids)

    target_matches = policy_contract["spec"]["target"] == bound_target["target"]
    results: list[dict[str, Any]] = []
    if target_matches:
        results = [_probe_result(policy_contract, probe) for probe in parsed.contrast_probes]

    reasons: list[str] = []
    if not target_matches:
        reasons.append("policy_target_differs_from_qualified_literal_target")
    if any(row["status"] != "expressible" for row in results):
        reasons.append("required_contrast_not_expressible")
    if parsed.scope_limitations:
        reasons.append("unresolved_source_scope")

    qualified = not reasons
    body = {
        "format": FORMAT,
        "status": "qualified" if qualified else "rejected",
        "counterexample_authority": qualified,
        "reasons": reasons,
        "public_sha256": target_request["public_sha256"],
        "source_snapshot_identity": target_request["source_snapshot_identity"],
        "target_request_sha256": target_request["request_sha256"],
        "target_raw_sha256": bound_target["raw_sha256"],
        "target_sha256": bound_target["target_sha256"],
        "policy_contract_sha256": policy_contract["request_sha256"],
        "spec": parsed.model_dump(mode="json"),
        "probe_results": results,
        "scope_limitations": [row.model_dump(mode="json") for row in parsed.scope_limitations],
        "proof_scope": "counterexample_authority_under_qualified_frozen_abstraction",
        "semantic_truth_verified": False,
        "publication_authority": "none",
        "global_answer_admission_gate": False,
    }
    return legacy._seal(body)


def verify_policy_qualification(
    qualification: dict[str, Any],
    target_request: dict[str, Any],
    bound_target: dict[str, Any],
    policy_contract: dict[str, Any],
) -> None:
    """Reconstruct one qualification from its frozen inputs and compare exactly."""

    try:
        if qualification.get("format") != FORMAT:
            raise ValueError("foreign qualification format")
        rebuilt = qualify_policy(
            target_request,
            bound_target,
            policy_contract,
            qualification["spec"],
        )
        if rebuilt != qualification:
            raise ValueError("policy qualification reconstruction changed")
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError("invalid V3.2 policy qualification") from error


def require_counterexample_authority(
    qualification: dict[str, Any],
    target_request: dict[str, Any],
    bound_target: dict[str, Any],
    policy_contract: dict[str, Any],
) -> dict[str, Any]:
    """Verify qualification and return a defensive copy of the authorized contract."""

    verify_policy_qualification(qualification, target_request, bound_target, policy_contract)
    if qualification["status"] != "qualified" or not qualification["counterexample_authority"]:
        raise ValueError("source-policy contract is not qualified for counterexample authority")
    return copy.deepcopy(policy_contract)
