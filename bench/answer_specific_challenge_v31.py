"""Prospective atomic challenge wire format; never adapts frozen V3 replies.

Models author each issue/materiality once. The compiler derives reverse links,
component sets, claim copies and mechanical preservation identities. Semantic
compatibility of a completion remains an empirical reviewer judgment, not proof.
"""

from __future__ import annotations

import copy
import re
from typing import Annotated, Any, cast

from pydantic import Field, model_validator

from bench import answer_specific_policy_qa_v1 as wire
from bench import answer_specific_review_v3 as previous
from bench.answer_specific_review import Record

PROTOCOL = "answer-specific-challenge-v3.1"
CONDITIONAL_PROTOCOL = "answer-specific-challenge-v3.2-conditions"
PROMPT = """Independently review the frozen proposal against the complete policy, literal
question and scenario. Author each issue once. Each concern must carry its own materiality
assessment; demonstrated defects must not carry a separate assessment. The issue's affected
component IDs determine its scope; kind is a diagnostic description, not a second scope tag.
Fill uncertainty_assessments with exactly the required uncertainty IDs, once each, using the
request's required_uncertainty_ids. Do not author blocker IDs, source links, repeated affected
components, aggregate judgments, or copies of the claim frame: code derives those.
Judge effects on the exact frozen YES proposition and claim frame. Unknown details about
unclaimed consequences must not defeat the answer. A decisive source gap must name the exact
unsupported decisive step. A defeating completion must preserve the complete fixed target
and every reported scenario fact, and explain concrete additional assumptions and the
opposite result. Do not silently change modality, time, quantifier, scope or conditions.
Use only local component/citation identities. Return one AnswerChallengeV31 schema-root JSON
object. No replacement answer, evaluator labels, metadata or provenance bookkeeping."""
CONDITIONAL_GUIDANCE = """

Before judging the frozen answer, inspect any condition in the literal question,
including "if", "subject to", "provided", or "as part of any" language. Distinguish a
question about what follows when the stated condition holds from a question about
whether the condition is already satisfied or planned. Check whether the candidate
retained the condition. If two reasonable readings materially differ, describe the
alternative, cite the wording and operative answer, and assess the effect on the whole
answer. Preserve a supported answer when the unresolved point concerns a separate
event, falls outside a stated condition, or leaves the answer invariant."""
SHAPE_PROTOCOL = "answer-specific-challenge-v3.3-answer-shape"
SHAPE_GUIDANCE = """

Check the answer shape requested by the literal question. If it requests separate
findings for named items, roles, cases, dates or provisions, one binary about
whether all of them satisfy a proposition does not answer that request. A single
counterexample can refute a true universal question, and one positive instance
can answer a true existential question. Preserve those explicit binary scopes.
A bare list can admit more than one reading. Check what findings the question
asks the respondent to supply. If the answer would differ between a plausible
separate-results reading and the frozen single claim, report the exact wording,
missing results and material target scope issue. When the proposition and answer
shape agree, preserve a supported verdict even if unrelated outcomes remain
unknown. Attach a demonstrated shape mismatch to the target component."""
NEGATIVE_SUPPORT_PROTOCOL = "answer-specific-challenge-v3.4-negative-support"
NEGATIVE_SUPPORT_GUIDANCE = """

This proposal answers NO. Read the literal affirmative question and identify the
specific rule or fact that would defeat it. Check whether the decisive ground uses
an express prohibition, a failed necessary condition, or an exhaustive set of
alternatives. A failed route can settle a question expressly about that route. It
cannot rule out other applicable routes when the question asks whether any route
exists. Check for an operative restriction on the full relevant set before treating
examples or permission under one condition as exclusive. A missing fact needed to
establish permission does not establish that a required condition failed.
If a decisive inference lacks that restriction or premise, cite the operative
passage and identify the precise unsupported step on the decisive component. If a
source actually supplies a same-scope route the proposal rules out, cite that
route and the reported facts establishing its applicability. Distinguish a
question about permission to apply from a question about approval or a downstream
effect. For a question that asks for separate answers to both, preserve both
requests. If it asks whether both conditions hold together, one definitively
failed condition is enough to answer NO. Retain a supported NO despite unknowns
outside the actual question or uncertainty that cannot change its result."""
_PROMPT_SUFFIXES = {
    PROTOCOL: "",
    CONDITIONAL_PROTOCOL: CONDITIONAL_GUIDANCE,
    SHAPE_PROTOCOL: SHAPE_GUIDANCE,
    NEGATIVE_SUPPORT_PROTOCOL: NEGATIVE_SUPPORT_GUIDANCE,
}
PROTOCOLS = frozenset(_PROMPT_SUFFIXES)
_CONDITION_CUES = re.compile(
    r"\b(?:if|unless|subject\s+to|provided\s+that|as\s+part\s+of\s+any)\b",
    re.IGNORECASE,
)


def protocol_for_question(question: str) -> str:
    """Select the prompt for callers opting into literal condition review."""
    return CONDITIONAL_PROTOCOL if _CONDITION_CUES.search(question) else PROTOCOL


class Completion(Record):
    additional_assumptions: tuple[str, ...] = Field(min_length=1)
    opposite_result_reason: str = Field(min_length=1)
    evidence_ids: tuple[str, ...] = Field(min_length=1)


class Materiality(Record):
    effect: previous.BlockerEffect
    reason: str = Field(min_length=1)
    evidence_ids: tuple[str, ...] = Field(min_length=1)
    unsupported_step: str | None = None
    defeating_completion: Completion | None = None

    @model_validator(mode="after")
    def proof_shape(self) -> Materiality:
        if self.effect == "decisive_source_gap":
            if not self.unsupported_step or self.defeating_completion is not None:
                raise ValueError("source gap needs its unsupported step and no completion")
        elif self.effect == "defeating_completion":
            if self.defeating_completion is None or self.unsupported_step is not None:
                raise ValueError("defeating effect needs its completion and no source-gap step")
        elif self.unsupported_step is not None or self.defeating_completion is not None:
            raise ValueError("unknown/nonmaterial assessment cannot carry decisive proof")
        return self


class Issue(previous.AtomicIssue):
    materiality: Materiality | None = None

    @model_validator(mode="after")
    def own_materiality(self) -> Issue:
        if (self.severity == "concern") != (self.materiality is not None):
            raise ValueError("each concern needs one assessment; a defect needs none")
        return self


UncertaintyId = Annotated[str, Field(pattern=r"^u[0-9]{3}$")]


class AnswerChallengeV31(Record):
    issues: tuple[Issue, ...] = ()
    uncertainty_assessments: dict[UncertaintyId, Materiality]


def prepare_challenge(
    proposal_request: dict[str, Any], bound: dict[str, Any], *, protocol: str = PROTOCOL
) -> dict[str, Any]:
    if not isinstance(protocol, str) or protocol not in PROTOCOLS:
        raise ValueError("unsupported atomic V3 challenge protocol")
    legacy = previous.prepare_challenge(proposal_request, bound)
    if protocol == NEGATIVE_SUPPORT_PROTOCOL and legacy["frozen_proposal"]["answer"] != "no":
        raise ValueError("negative-support review requires a NO proposal")
    body = {key: value for key, value in legacy.items() if key != "request_sha256"}
    ids = [u["uncertainty_id"] for u in legacy["frozen_proposal"]["uncertainties"]]
    schema = AnswerChallengeV31.model_json_schema()
    schema["properties"]["uncertainty_assessments"] = {
        "type": "object",
        "properties": {uid: {"$ref": "#/$defs/Materiality"} for uid in ids},
        "required": ids,
        "additionalProperties": False,
    }
    body.update(
        protocol=protocol,
        prompt=PROMPT + _PROMPT_SUFFIXES[protocol],
        required_uncertainty_ids=ids,
        response_schema=schema,
    )
    return previous.previous._seal(body)


def verify_challenge_request(request: dict[str, Any]) -> None:
    protocol = request.get("protocol") if isinstance(request, dict) else None
    if not isinstance(protocol, str) or protocol not in PROTOCOLS:
        raise ValueError("not a V3.1 challenge request")
    try:
        legacy = copy.deepcopy(request)
        legacy.pop("request_sha256")
        legacy.pop("required_uncertainty_ids")
        legacy.update(
            protocol=previous.CHALLENGE_PROTOCOL,
            prompt=previous.CHALLENGE_PROMPT,
            response_schema=previous.AnswerChallengeV3.model_json_schema(),
        )
        previous.verify_challenge_request(previous.previous._seal(legacy))
        proposal_request = previous.prepare_proposal(
            request["public"],
            semantic_target=request["semantic_target"],
            source_snapshot_identity=request["source_snapshot_identity"],
        )
        bound = {
            "status": "valid",
            "request_sha256": request["proposal_request_sha256"],
            "raw_sha256": request["proposal_raw_sha256"],
            "citation_catalog_sha256": request["citation_catalog_sha256"],
            "proposal": request["frozen_proposal"],
        }
        if prepare_challenge(proposal_request, bound, protocol=protocol) != request:
            raise ValueError("V3.1 request reconstruction changed")
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError("V3.1 request binding or reconstruction changed") from error


def _compile(request: dict[str, Any], reply: AnswerChallengeV31) -> previous.AnswerChallengeV3:
    if set(reply.uncertainty_assessments) != set(request["required_uncertainty_ids"]):
        raise ValueError("uncertainty assessments must cover exactly the frozen uncertainty IDs")
    issues = []
    for issue in reply.issues:
        value = issue.model_dump(mode="json", exclude={"materiality"})
        # The authored component attachment owns scope. The diagnostic kind does
        # not supply a second, contradictory scope declaration.
        if "target" in issue.affected_component_ids:
            value["kind"] = "target_meaning"
        issues.append(previous.AtomicIssue.model_validate(value))
    by_issue = {issue.issue_id: issue for issue in issues}
    blockers: list[dict[str, Any]] = []
    assessments = list(reply.uncertainty_assessments.items()) + [
        (issue.issue_id, issue.materiality)
        for issue in reply.issues
        if issue.materiality is not None
    ]
    for source_id, materiality in assessments:
        assert materiality is not None
        value = materiality.model_dump(mode="json")
        completion = value["defeating_completion"]
        if completion is not None:
            completion.update(
                fixed_claim=copy.deepcopy(request["claim_frame"]),
                preserved_reported_fact_component_ids=list(request["reported_fact_component_ids"]),
            )
        value.update(
            blocker_id=f"b{len(blockers):03d}",
            source_id=source_id,
            affected_component_ids=list(
                previous._expected_blocker_components(request, source_id, by_issue)
            ),
            claim=copy.deepcopy(request["claim_frame"]),
        )
        blockers.append(value)
    return cast(
        previous.AnswerChallengeV3,
        previous.AnswerChallengeV3.model_validate(
            {
                "issues": [issue.model_dump(mode="json") for issue in issues],
                "blocker_assessments": blockers,
            }
        ),
    )


def validate_challenge(request: dict[str, Any], raw_bytes: bytes) -> dict[str, Any]:
    verify_challenge_request(request)
    base = {
        "request_sha256": request["request_sha256"],
        "proposal_request_sha256": request["proposal_request_sha256"],
        "proposal_raw_sha256": request["proposal_raw_sha256"],
        "raw_sha256": previous.previous._bytes_digest(raw_bytes)
        if isinstance(raw_bytes, bytes)
        else None,
    }
    try:
        if not isinstance(raw_bytes, bytes):
            raise TypeError("V3.1 challenge response must be raw bytes")
        value = wire._strict(raw_bytes)
        reply = AnswerChallengeV31.model_validate(value)
        canonical = _compile(request, reply)
        previous._validate_challenge_semantics(request, canonical)
    except (TypeError, ValueError) as error:
        return {
            **base,
            "status": "invalid",
            "operational_reason": "review_invalid",
            "error": str(error),
        }
    return {
        **base,
        "status": "valid",
        "operational_reason": None,
        "wire_challenge": reply.model_dump(mode="json"),
        "challenge": canonical.model_dump(mode="json"),
        "derived_judgments": previous._scope_statuses(request, canonical),
        "mechanical_links_derived_in_code": True,
        "semantic_truth_verified": False,
    }
