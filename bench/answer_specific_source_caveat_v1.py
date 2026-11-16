"""Neutral, sealed source-caveat presentation for answer-specific review.

This opt-in presentation keeps every code-owned source condition visible but does
not promote compiler slots into semantic prerequisites.  It gives a later
independent reviewer the exact source predicate identity and citation inventory
needed to justify whether a notice is an explicit prerequisite, exception,
scope restriction, contextual/procedural note, or unresolved source role.

No source-review verdict, expected answer, historical label, or correctness
feedback is added.  V3.5.3 requests and hashes are unchanged unless this wrapper
is explicitly selected.
"""

from __future__ import annotations

import copy
from typing import Any, Final, Literal

from pydantic import Field, model_validator

from bench import answer_specific_original_target_v353 as v353
from bench import answer_specific_review as legacy
from bench.answer_specific_review import Record

PROFILE: Final = "answer-specific-source-caveat-relevance-v1"
PROTOCOL: Final = "answer-specific-source-caveat-presentation-v1"

CompilerRole = Literal[
    "ordinary_prerequisite",
    "exception_activation",
    "exception_override",
    "other_substantive_condition",
]

GUIDANCE: Final = """
Source-caveat presentation: every notice below remains visible and sealed.  The
existing compiler_role records where an earlier source pass placed the text; it
is not by itself proof that the notice is a substantive condition of the exact
questioned predicate.  A later review may treat a notice as an explicit
prerequisite, exception, or scope restriction only with predicate-specific,
source-cited justification tied to the notice's exact code_owned_predicate_id.
Contextual or procedural notes must not manufacture a prerequisite.  If the
source role cannot be resolved from the cited text, preserve it as
unresolved_source_role rather than guessing.
"""


class SourceCaveatNotice(Record):
    notice_id: str = Field(pattern=r"^a[0-9]{3}$")
    condition_id: str = Field(min_length=1)
    code_owned_predicate_id: str = Field(min_length=1)
    compiler_role: CompilerRole
    source_exception_id: str | None = None
    description: str = Field(min_length=1)
    policy_evidence_ids: tuple[str, ...] = Field(min_length=1)
    context_evidence_ids: tuple[str, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def unique_evidence(self) -> SourceCaveatNotice:
        if len(set(self.policy_evidence_ids)) != len(self.policy_evidence_ids):
            raise ValueError("duplicate policy evidence in source caveat notice")
        if len(set(self.context_evidence_ids)) != len(self.context_evidence_ids):
            raise ValueError("duplicate context evidence in source caveat notice")
        return self


class SourceCaveatPresentation(Record):
    protocol: Literal["answer-specific-source-caveat-presentation-v1"] = PROTOCOL
    profile: Literal["answer-specific-source-caveat-relevance-v1"] = PROFILE
    base_v353_request_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    source_snapshot_identity: str = Field(min_length=1)
    lane_id: str = Field(min_length=1)
    lane_literal_target_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    notices: tuple[SourceCaveatNotice, ...]
    guidance: str = GUIDANCE
    presentation_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")

    @model_validator(mode="after")
    def exact_guidance(self) -> SourceCaveatPresentation:
        if self.guidance != GUIDANCE:
            raise ValueError("source caveat guidance changed")
        return self


def _citation_groups(request: dict[str, Any]) -> tuple[set[str], set[str]]:
    catalog = request.get("citation_catalog")
    if not isinstance(catalog, list):
        raise ValueError("source caveat presentation requires a citation catalog")
    policy = {
        str(row["citation_id"])
        for row in catalog
        if isinstance(row, dict) and row.get("source") == "policy_text"
    }
    context = {
        str(row["citation_id"])
        for row in catalog
        if isinstance(row, dict) and row.get("source") in {"question", "scenario"}
    }
    if not policy or not context:
        raise ValueError("source caveat presentation requires policy and context citations")
    return policy, context


def _notice_rows(base_request: dict[str, Any]) -> list[dict[str, Any]]:
    policy_ids, context_ids = _citation_groups(base_request)
    rows = []
    for fact in base_request.get("fact_catalog", []):
        if fact.get("origin") != "source_applicability_condition":
            continue
        evidence = tuple(str(value) for value in fact.get("evidence_ids", []))
        policy = tuple(value for value in evidence if value in policy_ids)
        context = tuple(value for value in evidence if value in context_ids)
        if not policy or not context:
            raise ValueError("source caveat notice lost policy/context evidence")
        condition_id = fact.get("condition_id")
        predicate_id = fact.get("predicate_id")
        role = fact.get("source_role")
        if not isinstance(condition_id, str) or not condition_id:
            raise ValueError("source caveat notice lacks a condition identity")
        if not isinstance(predicate_id, str) or not predicate_id:
            raise ValueError("source caveat notice lacks a predicate identity")
        if role not in {
            "ordinary_prerequisite",
            "exception_activation",
            "exception_override",
            "other_substantive_condition",
        }:
            raise ValueError("source caveat notice has an unsupported compiler role")
        rows.append(
            SourceCaveatNotice(
                notice_id=str(fact["fact_id"]),
                condition_id=condition_id,
                code_owned_predicate_id=predicate_id,
                compiler_role=role,
                source_exception_id=fact.get("source_exception_id"),
                description=str(fact["description"]),
                policy_evidence_ids=policy,
                context_evidence_ids=context,
            ).model_dump(mode="json")
        )
    ids = [row["notice_id"] for row in rows]
    if len(ids) != len(set(ids)):
        raise ValueError("source caveat notice identities collide")
    return rows


def _body(base_request: dict[str, Any]) -> dict[str, Any]:
    return {
        "protocol": PROTOCOL,
        "profile": PROFILE,
        "base_v353_request_sha256": base_request["request_sha256"],
        "source_snapshot_identity": base_request["source_snapshot_identity"],
        "lane_id": base_request["lane_id"],
        "lane_literal_target_sha256": legacy.digest(base_request["lane_literal_target"]),
        "notices": _notice_rows(base_request),
        "guidance": GUIDANCE,
    }


def prepare_presentation(base_request: dict[str, Any]) -> dict[str, Any]:
    """Build a neutral caveat inventory from one verified V3.5.3 review request."""

    if base_request.get("protocol") != v353.REVIEW_PROTOCOL:
        raise ValueError("source caveat presentation requires a V3.5.3 review request")
    sealed_body = {k: copy.deepcopy(v) for k, v in base_request.items() if k != "request_sha256"}
    if base_request.get("request_sha256") != legacy.digest(sealed_body):
        raise ValueError("source caveat parent request seal changed")
    body = _body(base_request)
    result = {**body, "presentation_sha256": legacy.digest(body)}
    SourceCaveatPresentation.model_validate(result)
    return result


def verify_presentation(presentation: dict[str, Any], base_request: dict[str, Any]) -> None:
    """Rebuild the presentation and reject role, citation, text, or hash tampering."""

    SourceCaveatPresentation.model_validate(presentation)
    expected = prepare_presentation(base_request)
    if expected != presentation:
        raise ValueError("source caveat presentation binding changed")


def candidate_blind_view(presentation: dict[str, Any]) -> dict[str, Any]:
    """Return the model-visible source inventory, which contains no candidate verdict data."""

    parsed = SourceCaveatPresentation.model_validate(presentation).model_dump(mode="json")
    return copy.deepcopy(parsed)
