from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from app.compiler.z3_compiler import CompiledPolicy, compile_policy
from app.dsl.ast import Claim, PolicyModule
from app.dsl.canonicalize import canonicalize_expr, semantic_hash
from app.llm.intake import AcceptedTranslation
from app.verifier.agreement import (
    ClaimComparison,
    EquivalenceStatus,
    compare_claims,
)
from app.verifier.models import Finding, VerificationResult
from app.verifier.verification import verify_claim


class AlignmentStatus(StrEnum):
    ALIGNED = "ALIGNED"
    PARTIAL = "PARTIAL"
    DEGRADED = "DEGRADED"  # Legacy wire value; new results use PARTIAL with reasons.
    AMBIGUOUS = "AMBIGUOUS"
    NO_TRANSLATION = "NO_TRANSLATION"
    SOLVER_UNKNOWN = "SOLVER_UNKNOWN"


class ClaimSupport(BaseModel):
    model_config = ConfigDict(extra="forbid")
    translator_id: str
    claim_id: str


class AlignedClaimGroup(BaseModel):
    model_config = ConfigDict(extra="forbid")
    group_id: str
    representative_claim_id: str
    support: list[ClaimSupport]
    missing_translator_ids: list[str]
    confidence_numerator: int
    confidence_denominator: int
    accepted: bool
    ambiguous: bool = False
    solver_unknown: bool = False
    comparison_notes: list[ClaimComparison] = Field(default_factory=list)


class ClaimGroupVerification(BaseModel):
    model_config = ConfigDict(extra="forbid")
    group: AlignedClaimGroup
    finding: Finding
    verification: VerificationResult | None = None


class BatchEnsembleResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: AlignmentStatus
    translator_ids: list[str]
    required_agreement: int
    groups: list[ClaimGroupVerification]
    intake_errors: list[str] = Field(default_factory=list)
    declared_ambiguities: dict[str, list[dict]] = Field(default_factory=dict)
    unsupported_fragments: dict[str, list[dict]] = Field(default_factory=dict)
    degradation_reasons: tuple[str, ...] = ()


@dataclass
class _MutableGroup:
    representative: Claim
    members: dict[str, Claim] = field(default_factory=dict)
    ambiguous: bool = False
    notes: list[ClaimComparison] = field(default_factory=list)


def _group_id(claim: Claim) -> str:
    payload = semantic_hash(
        {
            "premise": canonicalize_expr(claim.premise).model_dump(
                mode="json",
                exclude_none=True,
            ),
            "conclusion": canonicalize_expr(claim.conclusion).model_dump(
                mode="json",
                exclude_none=True,
            ),
        }
    )
    return f"cg_{payload[:20]}"


def align_translations(
    module: PolicyModule,
    translations: list[AcceptedTranslation],
    *,
    required_agreement: int,
    timeout_ms: int = 2_000,
    expected_translator_ids: list[str] | None = None,
    compiled: CompiledPolicy | None = None,
) -> list[tuple[AlignedClaimGroup, Claim]]:
    accepted_translator_ids = [item.envelope.translator_id for item in translations]
    if len(set(accepted_translator_ids)) != len(accepted_translator_ids):
        raise ValueError("translator_id values must be unique in one ensemble")
    translator_ids = expected_translator_ids or accepted_translator_ids
    if len(set(translator_ids)) != len(translator_ids):
        raise ValueError("expected translator IDs must be unique")
    if not set(accepted_translator_ids).issubset(set(translator_ids)):
        raise ValueError("accepted translator IDs must be included in expected_translator_ids")
    if required_agreement < 1 or required_agreement > len(translator_ids):
        raise ValueError("required_agreement must be between 1 and the ensemble size")

    # Compile the immutable policy once for all O(n²) semantic comparisons.
    compiled_policy = compiled or compile_policy(module)
    groups: list[_MutableGroup] = []
    for translation in translations:
        translator_id = translation.envelope.translator_id
        for claim in translation.canonical_claims:
            equivalents: list[tuple[_MutableGroup, ClaimComparison]] = []
            unknown_comparisons: list[tuple[_MutableGroup, ClaimComparison]] = []
            for group in groups:
                comparison = compare_claims(
                    module,
                    group.representative,
                    claim,
                    timeout_ms=timeout_ms,
                    compiled=compiled_policy,
                )
                if comparison.status == EquivalenceStatus.UNKNOWN:
                    group.ambiguous = True
                    group.notes.append(comparison)
                    unknown_comparisons.append((group, comparison))
                    continue
                if comparison.status == EquivalenceStatus.EQUIVALENT:
                    equivalents.append((group, comparison))

            if len(equivalents) == 1 and translator_id not in equivalents[0][0].members:
                group, comparison = equivalents[0]
                group.members[translator_id] = claim
                group.notes.append(comparison)
                if unknown_comparisons:
                    group.ambiguous = True
                    group.notes.extend(item for _, item in unknown_comparisons)
            elif len(equivalents) == 0:
                groups.append(
                    _MutableGroup(
                        representative=claim,
                        members={translator_id: claim},
                        ambiguous=bool(unknown_comparisons),
                        notes=[item for _, item in unknown_comparisons],
                    )
                )
            else:
                # Multiple equivalent matches, or duplicate equivalent claims from
                # one translator, mean the decomposition is not one-to-one.
                for group, comparison in equivalents:
                    group.ambiguous = True
                    group.notes.append(comparison)
                groups.append(
                    _MutableGroup(
                        representative=claim,
                        members={translator_id: claim},
                        ambiguous=True,
                        notes=[comparison for _, comparison in equivalents],
                    )
                )

    result: list[tuple[AlignedClaimGroup, Claim]] = []
    total = len(translator_ids)
    for group in groups:
        support = [
            ClaimSupport(translator_id=tid, claim_id=claim.claim_id)
            for tid, claim in sorted(group.members.items())
        ]
        missing = sorted(set(translator_ids) - set(group.members))
        solver_unknown = any(note.status == EquivalenceStatus.UNKNOWN for note in group.notes)
        accepted = len(support) >= required_agreement and not group.ambiguous and not solver_unknown
        result.append(
            (
                AlignedClaimGroup(
                    group_id=_group_id(group.representative),
                    representative_claim_id=group.representative.claim_id,
                    support=support,
                    missing_translator_ids=missing,
                    confidence_numerator=len(support),
                    confidence_denominator=total,
                    accepted=accepted,
                    ambiguous=group.ambiguous,
                    solver_unknown=solver_unknown,
                    comparison_notes=group.notes,
                ),
                group.representative,
            )
        )
    result.sort(key=lambda item: (-item[0].confidence_numerator, item[0].group_id))
    return result


def verify_aligned_translations(
    module: PolicyModule,
    translations: list[AcceptedTranslation],
    *,
    required_agreement: int,
    timeout_ms: int = 2_000,
    intake_errors: list[str] | None = None,
    expected_translator_ids: list[str] | None = None,
    high_assurance: bool = False,
    secondary_timeout_ms: int | None = None,
    compiled: CompiledPolicy | None = None,
) -> BatchEnsembleResult:
    errors = intake_errors or []
    translator_ids = expected_translator_ids or [
        item.envelope.translator_id for item in translations
    ]
    if not translations:
        return BatchEnsembleResult(
            status=AlignmentStatus.NO_TRANSLATION,
            translator_ids=translator_ids,
            required_agreement=required_agreement,
            groups=[],
            intake_errors=errors,
        )

    compiled_policy = compiled or compile_policy(module)
    aligned = align_translations(
        module,
        translations,
        required_agreement=required_agreement,
        timeout_ms=timeout_ms,
        expected_translator_ids=translator_ids,
        compiled=compiled_policy,
    )

    group_results: list[ClaimGroupVerification] = []
    for group, representative in aligned:
        if not group.accepted:
            group_results.append(
                ClaimGroupVerification(
                    group=group,
                    finding=(
                        Finding.SOLVER_UNKNOWN
                        if group.solver_unknown
                        else Finding.TRANSLATION_AMBIGUOUS
                    ),
                )
            )
        else:
            verification = verify_claim(
                module,
                representative,
                timeout_ms=timeout_ms,
                compiled=compiled_policy,
                high_assurance=high_assurance,
                secondary_timeout_ms=secondary_timeout_ms,
            )
            group_results.append(
                ClaimGroupVerification(
                    group=group,
                    finding=verification.finding,
                    verification=verification,
                )
            )

    declared_ambiguities = {
        item.envelope.translator_id: [
            value.model_dump(mode="json") for value in item.envelope.ambiguities
        ]
        for item in translations
        if item.envelope.ambiguities
    }
    unsupported = {
        item.envelope.translator_id: [
            value.model_dump(mode="json") for value in item.envelope.unsupported_fragments
        ]
        for item in translations
        if item.envelope.unsupported_fragments
    }
    unknown_groups = [item for item in group_results if item.group.solver_unknown]
    accepted_groups = [item for item in group_results if item.group.accepted]
    if unknown_groups and not accepted_groups:
        status = AlignmentStatus.SOLVER_UNKNOWN
    elif unknown_groups:
        status = AlignmentStatus.PARTIAL
    elif (
        declared_ambiguities
        or unsupported
        or any(not item.group.accepted for item in group_results)
    ):
        status = AlignmentStatus.AMBIGUOUS
    elif errors or any(item.group.missing_translator_ids for item in group_results):
        # A permissive k-of-n configuration may still be accepted with one failed
        # translator. PARTIAL is the single partially-accepted status; callers use
        # degradation_reasons to distinguish intake failures from solver unknowns.
        status = AlignmentStatus.PARTIAL
    elif not group_results:
        status = AlignmentStatus.NO_TRANSLATION
    else:
        status = AlignmentStatus.ALIGNED

    degradation_reasons: list[str] = []
    if unknown_groups:
        degradation_reasons.append("one or more semantic-equivalence checks returned unknown")
    if errors:
        degradation_reasons.append("one or more translator outputs failed intake")
    if any(item.group.missing_translator_ids for item in group_results):
        degradation_reasons.append("one or more accepted groups are missing translator support")

    return BatchEnsembleResult(
        status=status,
        translator_ids=translator_ids,
        required_agreement=required_agreement,
        groups=group_results,
        intake_errors=errors,
        declared_ambiguities=declared_ambiguities,
        unsupported_fragments=unsupported,
        degradation_reasons=tuple(degradation_reasons),
    )
