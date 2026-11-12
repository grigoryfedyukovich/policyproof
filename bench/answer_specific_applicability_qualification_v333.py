"""Source-only applicability-frame qualification for answer review V3.3.3.

This opt-in protocol runs after a literal target is frozen and before any candidate
answer is requested.  It binds the claim layer, source-substantive applicability
conditions, their citations, and stable code-owned uncertainty identities without
seeing a candidate answer, evaluator reference, score, or selection outcome.

The bound frame is a qualification artifact, not semantic certification.  It is
consumed by the versioned literal-answer and revalidation paths; legacy target,
answer, and review protocols remain unchanged.
"""

from __future__ import annotations

import copy
from typing import Any, Literal

from pydantic import Field, model_validator

from bench import answer_specific_reference_v3 as reference
from bench import answer_specific_review as legacy
from bench.answer_specific_review import Record

PROTOCOL = "answer-specific-applicability-qualification-v3.3.3"
FORMAT = "answer-specific-applicability-frame-v3.3.3"
FRAME_FORMAT = "answer-specific-source-applicability-frame-v1"

ClaimLayer = Literal[
    "conditional_route",
    "present_eligibility",
    "rule_or_type",
    "actual_outcome",
]

PROMPT = """Read only the complete frozen policy, literal question, literal scenario and
already-bound literal_target. Before any candidate answer exists, qualify the applicability
frame of that exact target. Do not answer the question and do not use or infer any dataset
label, candidate answer, prior review, score, selection outcome or preferred polarity.

Choose exactly one claim_layer. conditional_route means literal YES itself states a route or
rule under source-substantive antecedent conditions; present_eligibility means literal YES
asserts that the current instance satisfies substantive eligibility requirements;
rule_or_type means literal YES states a rule, category, accepted type or other proposition
that does not assert present instance eligibility or an actual completed outcome; and
actual_outcome means literal YES asserts an actual approval, payment, recovery, decision or
other completed/current outcome. Keep rule/type claims distinct from actual outcomes. Do not
weaken an actual outcome into eligibility or route existence, and do not strengthen a
conditional route or rule/type claim into present eligibility or successful presentation.

List only source-substantive applicability conditions whose satisfaction is relevant at the
chosen layer. Do not mechanically copy literal_target.explicit_conditions: contextual
qualifiers, time/scope phrases and already-assumed antecedents are not automatically separate
applicability requirements, while a source requirement omitted from that text must not be
ignored merely because copying the target would preserve a YES. For a conditional route,
include the source antecedents that define that route. For present eligibility, include the
substantive requirements for the current instance. For rule_or_type, do not add current-case
requirements merely because a particular presentation could later need them. For an actual
outcome, keep any substantive requirements distinct from the outcome itself.

Cite each condition to policy_text. Optional context_evidence_ids may point only to the
literal question/scenario passages that bear on whether the condition is presently known;
they do not establish its status. Cite the overall layer decision to both the question and
policy. The validator assigns stable condition and applicability-uncertainty identities after
this response; do not return IDs. Return exactly one SourceApplicabilityQualification object
and no bookkeeping fields."""


class SourceApplicabilityCondition(Record):
    description: str = Field(min_length=1)
    policy_evidence_ids: tuple[str, ...] = Field(min_length=1)
    context_evidence_ids: tuple[str, ...] = ()


class SourceApplicabilityQualification(Record):
    claim_layer: ClaimLayer
    conditions: tuple[SourceApplicabilityCondition, ...] = Field(default=(), max_length=32)
    rationale: str = Field(min_length=1)
    evidence_ids: tuple[str, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def nonvacuous_route(self) -> SourceApplicabilityQualification:
        if self.claim_layer == "conditional_route" and not self.conditions:
            raise ValueError("conditional-route qualification requires source antecedents")
        descriptions = [item.description for item in self.conditions]
        if len(descriptions) != len(set(descriptions)):
            raise ValueError("duplicate applicability condition")
        return self


def prepare_applicability_request(
    target_request: dict[str, Any], bound_target: dict[str, Any]
) -> dict[str, Any]:
    """Prepare a candidate-blind source qualification for one frozen literal target."""

    reference.verify_target_binding(target_request, bound_target)
    body = {
        "protocol": PROTOCOL,
        "stage": "source_applicability_qualification",
        "prompt": PROMPT,
        "public": copy.deepcopy(target_request["public"]),
        "public_sha256": target_request["public_sha256"],
        "citation_catalog": copy.deepcopy(target_request["citation_catalog"]),
        "citation_catalog_sha256": target_request["citation_catalog_sha256"],
        "source_snapshot_identity": target_request["source_snapshot_identity"],
        "target_request_sha256": target_request["request_sha256"],
        "target_raw_sha256": bound_target["raw_sha256"],
        "target_sha256": bound_target["target_sha256"],
        "literal_target": copy.deepcopy(bound_target["target"]),
        "response_schema": SourceApplicabilityQualification.model_json_schema(),
    }
    return legacy._seal(body)


def verify_applicability_request(request: dict[str, Any]) -> None:
    if not isinstance(request, dict) or request.get("protocol") != PROTOCOL:
        raise ValueError("not a V3.3.3 source-applicability request")
    try:
        target_request = {
            key: copy.deepcopy(request[key])
            for key in (
                "public",
                "public_sha256",
                "citation_catalog",
                "citation_catalog_sha256",
                "source_snapshot_identity",
            )
        }
        # The canonical target request itself is supplied by the caller to binding
        # verification.  Standalone request verification checks only self-contained
        # hashes and schema reconstruction; it never invents a target response.
        if legacy.digest(request["public"]) != request["public_sha256"]:
            raise ValueError("public hash changed")
        if legacy._catalog_identity(request["public"], request["citation_catalog"]) != request[
            "citation_catalog_sha256"
        ]:
            raise ValueError("citation catalog changed")
        if not request["source_snapshot_identity"]:
            raise ValueError("missing source snapshot")
        if not all(
            isinstance(request[key], str) and len(request[key]) == 64
            for key in ("target_request_sha256", "target_raw_sha256", "target_sha256")
        ):
            raise ValueError("target binding hashes are malformed")
        expected = legacy._seal(
            {
                "protocol": PROTOCOL,
                "stage": "source_applicability_qualification",
                "prompt": PROMPT,
                **target_request,
                "target_request_sha256": request["target_request_sha256"],
                "target_raw_sha256": request["target_raw_sha256"],
                "target_sha256": request["target_sha256"],
                "literal_target": copy.deepcopy(request["literal_target"]),
                "response_schema": SourceApplicabilityQualification.model_json_schema(),
            }
        )
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError("source-applicability request is incomplete or foreign") from error
    if expected != request:
        raise ValueError("source-applicability request binding or reconstruction changed")


def _check_layer_evidence(request: dict[str, Any], evidence_ids: tuple[str, ...]) -> None:
    catalog = legacy._citation_map(request)
    legacy._check_evidence(catalog, evidence_ids)
    sources = {catalog[key]["source"] for key in evidence_ids}
    if "question" not in sources or "policy_text" not in sources:
        raise ValueError("claim-layer qualification needs question and policy evidence")


def validate_applicability_qualification(
    target_request: dict[str, Any],
    bound_target: dict[str, Any],
    request: dict[str, Any],
    raw_bytes: bytes,
) -> dict[str, Any]:
    """Validate and bind one candidate-blind applicability frame."""

    reference.verify_target_binding(target_request, bound_target)
    verify_applicability_request(request)
    if (
        request["target_request_sha256"] != target_request["request_sha256"]
        or request["target_raw_sha256"] != bound_target["raw_sha256"]
        or request["target_sha256"] != bound_target["target_sha256"]
        or request["literal_target"] != bound_target["target"]
        or request["source_snapshot_identity"] != target_request["source_snapshot_identity"]
    ):
        raise ValueError("source-applicability request belongs to a different frozen target")

    raw_sha256 = legacy._bytes_digest(raw_bytes) if isinstance(raw_bytes, bytes) else None
    base = {
        "request_sha256": request["request_sha256"],
        "target_request_sha256": target_request["request_sha256"],
        "target_raw_sha256": bound_target["raw_sha256"],
        "target_sha256": bound_target["target_sha256"],
        "raw_sha256": raw_sha256,
    }
    try:
        value = legacy._strict_json_object(raw_bytes, "source-applicability response")
        qualification = SourceApplicabilityQualification.model_validate(value)
        _check_layer_evidence(request, qualification.evidence_ids)
        catalog = legacy._citation_map(request)
        for condition in qualification.conditions:
            legacy._check_evidence(
                catalog, condition.policy_evidence_ids, allowed_sources={"policy_text"}
            )
            legacy._check_evidence(
                catalog,
                condition.context_evidence_ids,
                allowed_sources={"question", "scenario"},
            )
    except (TypeError, ValueError) as error:
        return {
            **base,
            "status": "invalid",
            "operational_reason": "source_applicability_invalid",
            "error": str(error),
        }

    authored = qualification.model_dump(mode="json")
    frame = {
        "format": FRAME_FORMAT,
        "claim_layer": qualification.claim_layer,
        "conditions": [
            {
                "condition_id": f"c{index:03d}",
                "uncertainty_id": f"a{index:03d}",
                **condition.model_dump(mode="json"),
            }
            for index, condition in enumerate(qualification.conditions)
        ],
        "rationale": qualification.rationale,
        "evidence_ids": list(qualification.evidence_ids),
    }
    return {
        **base,
        "format": FORMAT,
        "status": "valid",
        "operational_reason": None,
        "qualification": authored,
        "frame": frame,
        "frame_sha256": legacy.digest(frame),
        "candidate_answer_seen": False,
        "reference_seen": False,
        "semantic_truth_verified": False,
        "publication_authority": "none",
    }


def verify_applicability_binding(
    target_request: dict[str, Any],
    bound_target: dict[str, Any],
    request: dict[str, Any],
    bound: dict[str, Any],
) -> None:
    """Reconstruct an applicability binding from its exact source-only response."""

    reference.verify_target_binding(target_request, bound_target)
    verify_applicability_request(request)
    if (
        not isinstance(bound, dict)
        or bound.get("format") != FORMAT
        or bound.get("status") != "valid"
        or bound.get("request_sha256") != request["request_sha256"]
        or bound.get("target_sha256") != bound_target["target_sha256"]
        or bound.get("frame_sha256") != legacy.digest(bound.get("frame"))
    ):
        raise ValueError("source-applicability binding is invalid or foreign")
    try:
        rebuilt = validate_applicability_qualification(
            target_request,
            bound_target,
            request,
            legacy._canonical(bound["qualification"]),
        )
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError("source-applicability qualification payload is invalid") from error
    if rebuilt != bound:
        raise ValueError("source-applicability binding changed")
