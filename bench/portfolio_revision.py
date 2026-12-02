"""Shared provenance and change admission for opt-in answer reviews."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

from bench.portfolio_runtime import Packet, Strict, Text, _span
from bench.roadmap_full_inputs import canonical, digest

Operation = Literal["normalization", "semantic_revision", "containment"]
Support = Literal["definitive", "qualified", "unsupported", "inadequate", "disputed"]


class PolicySpan(Strict):
    """Character offsets within the text identified by its UTF-8 SHA-256."""

    policy_sha256: str
    start: int
    end: int


PolicyReference = Text | PolicySpan


def policy_excerpt(policy: str, reference: PolicyReference) -> str | None:
    """Resolve one contiguous excerpt; old references still require exact unique text."""
    if isinstance(reference, str):
        return reference if _span(policy, reference) else None
    if reference.policy_sha256 != digest(policy.encode()) or not (0 <= reference.start < reference.end <= len(policy)):
        return None
    text = policy[reference.start:reference.end]
    return text if text.strip() else None


def change_id(packet: Packet | Mapping[str, Any], original: dict, proposed: dict, operation: Operation) -> str:
    inputs = packet.model_dump() if isinstance(packet, Packet) else dict(packet)
    return digest(canonical([inputs, original, proposed, operation]))


@dataclass(frozen=True)
class RevisionAssessment:
    """Separate recorded assessment of this exact change and its whole target.

    The caller supplies a separate judgment. The digest pins the inputs and
    surfaces it addresses. It cannot establish the truth of the judgment.
    """

    change_id: str
    scope: Literal["whole", "partial", "unresolved"]
    support: Support
    original_support: Support | None = None


def admission(
    packet: Packet | Mapping[str, Any], original: dict, proposed: dict, operation: Operation,
    assessment: RevisionAssessment | None,
) -> str:
    """Apply the structural change contract and require independent target support."""
    old, new = original.get("answer"), proposed.get("answer")
    if operation == "normalization" and (
        old not in ("yes", "no") or new not in ("yes", "no") or old == new
        or proposed != original | {"answer": new}
    ):
        return "invalid_normalization"
    if operation == "semantic_revision" and new not in ("yes", "no"):
        return "invalid_semantic_revision"
    if operation == "containment":
        qualified = new == old and proposed != original and proposed.get("uncertain") is True
        if old not in ("yes", "no") or (new != "abstain" and not qualified):
            return "invalid_containment"
    if assessment is None:
        return "assessment_missing"
    if assessment.change_id != change_id(packet, original, proposed, operation):
        return "assessment_unbound"
    if assessment.support not in ("definitive", "qualified"):
        return "assessment_" + assessment.support
    if assessment.scope != "whole":
        return "target_unresolved"
    if assessment.original_support == "definitive" or (
        operation == "containment" and assessment.original_support == "qualified"
    ):
        return "original_supported"
    return "admitted"
