"""Prospective atomic challenge wire format; never adapts frozen V3 replies.

Models author each issue/materiality once. The compiler derives reverse links,
component sets, claim copies and mechanical preservation identities. Semantic
compatibility of a completion remains an empirical reviewer judgment, not proof.
"""

from __future__ import annotations

import copy
from typing import Annotated, Any, cast

from pydantic import Field, model_validator

from bench import answer_specific_review_v3 as previous
from bench.answer_specific_review import Record

PROTOCOL = "answer-specific-challenge-v3.1"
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


def prepare_challenge(proposal_request: dict[str, Any], bound: dict[str, Any]) -> dict[str, Any]:
    legacy = previous.prepare_challenge(proposal_request, bound)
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
        protocol=PROTOCOL, prompt=PROMPT, required_uncertainty_ids=ids, response_schema=schema
    )
    return previous.previous._seal(body)


def verify_challenge_request(request: dict[str, Any]) -> None:
    if not isinstance(request, dict) or request.get("protocol") != PROTOCOL:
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
        if prepare_challenge(proposal_request, bound) != request:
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
        "raw_sha256": previous.previous._bytes_digest(raw_bytes),
    }
    try:
        value = previous.previous._strict_json_object(raw_bytes, "V3.1 challenge response")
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
