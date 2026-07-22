from __future__ import annotations

import json

from pydantic import BaseModel, ConfigDict, Field

from app.compiler.z3_compiler import CompiledPolicy
from app.dsl.ast import PolicyModule
from app.llm.intake import TranslationIntakeError, parse_translation_output
from app.verifier.alignment import AlignmentStatus, BatchEnsembleResult, verify_aligned_translations
from app.verifier.models import Finding, VerificationResult


class EnsembleVerificationResult(BaseModel):
    """Compatibility response for one-claim callers from the 0.1 vertical slice."""

    model_config = ConfigDict(extra="forbid")
    finding: Finding
    agreement_numerator: int
    agreement_denominator: int
    selected_claim_id: str | None = None
    clusters: list[dict]
    verification: VerificationResult | None = None
    intake_errors: list[str] = Field(default_factory=list)


def _declared_translator_id(raw: str, index: int) -> str:
    try:
        value = json.loads(raw)
    except json.JSONDecodeError:
        return f"translator[{index}]"
    translator_id = value.get("translator_id") if isinstance(value, dict) else None
    return (
        translator_id
        if isinstance(translator_id, str) and translator_id
        else f"translator[{index}]"
    )


def verify_translation_batch_ensemble(
    module: PolicyModule,
    raw_outputs: list[str],
    *,
    required_agreement: int | None = None,
    timeout_ms: int = 2_000,
    high_assurance: bool = False,
    secondary_timeout_ms: int | None = None,
    compiled: CompiledPolicy | None = None,
) -> BatchEnsembleResult:
    if not raw_outputs:
        return BatchEnsembleResult(
            status=AlignmentStatus.NO_TRANSLATION,
            translator_ids=[],
            required_agreement=required_agreement or 1,
            groups=[],
            intake_errors=["no translator outputs supplied"],
        )
    required = required_agreement or len(raw_outputs)
    if required < 1 or required > len(raw_outputs):
        raise ValueError("required_agreement must be between 1 and the number of outputs")

    expected_ids = [_declared_translator_id(raw, index) for index, raw in enumerate(raw_outputs)]
    accepted = []
    errors: list[str] = []
    seen_translators: set[str] = set()
    for index, raw in enumerate(raw_outputs):
        try:
            parsed = parse_translation_output(raw, module)
        except TranslationIntakeError as error:
            errors.append(f"translator[{index}]: {error}")
            continue
        translator_id = parsed.envelope.translator_id
        if translator_id in seen_translators:
            errors.append(f"translator[{index}]: duplicate translator_id {translator_id}")
            continue
        seen_translators.add(translator_id)
        accepted.append(parsed)

    # Preserve one denominator position per submitted output even when an invalid
    # output reused a translator ID.
    unique_expected: list[str] = []
    counts: dict[str, int] = {}
    for item in expected_ids:
        count = counts.get(item, 0)
        counts[item] = count + 1
        unique_expected.append(item if count == 0 else f"{item}#{count + 1}")

    return verify_aligned_translations(
        module,
        accepted,
        required_agreement=required,
        timeout_ms=timeout_ms,
        intake_errors=errors,
        expected_translator_ids=unique_expected,
        high_assurance=high_assurance,
        secondary_timeout_ms=secondary_timeout_ms,
        compiled=compiled,
    )


def verify_translation_ensemble(
    module: PolicyModule,
    raw_outputs: list[str],
    *,
    required_agreement: int | None = None,
    timeout_ms: int = 2_000,
    high_assurance: bool = False,
    secondary_timeout_ms: int | None = None,
) -> EnsembleVerificationResult:
    batch = verify_translation_batch_ensemble(
        module,
        raw_outputs,
        required_agreement=required_agreement,
        timeout_ms=timeout_ms,
        high_assurance=high_assurance,
        secondary_timeout_ms=secondary_timeout_ms,
    )
    denominator = len(raw_outputs)
    if batch.status == AlignmentStatus.SOLVER_UNKNOWN:
        return EnsembleVerificationResult(
            finding=Finding.SOLVER_UNKNOWN,
            agreement_numerator=0,
            agreement_denominator=denominator,
            clusters=[],
            intake_errors=batch.intake_errors,
        )
    if not batch.groups:
        return EnsembleVerificationResult(
            finding=Finding.NO_TRANSLATION,
            agreement_numerator=0,
            agreement_denominator=denominator,
            clusters=[],
            intake_errors=batch.intake_errors,
        )

    best = max(batch.groups, key=lambda item: item.group.confidence_numerator)
    cluster_payload = [item.group.model_dump(mode="json") for item in batch.groups]
    if len(batch.groups) != 1:
        return EnsembleVerificationResult(
            finding=Finding.TRANSLATION_AMBIGUOUS,
            agreement_numerator=best.group.confidence_numerator,
            agreement_denominator=denominator,
            selected_claim_id=best.group.representative_claim_id,
            clusters=cluster_payload,
            intake_errors=[
                *batch.intake_errors,
                "multiple aligned claims require the batch ensemble endpoint",
            ],
        )
    if (
        not best.group.accepted
        or batch.status == AlignmentStatus.AMBIGUOUS
        or best.verification is None
    ):
        return EnsembleVerificationResult(
            finding=Finding.TRANSLATION_AMBIGUOUS,
            agreement_numerator=best.group.confidence_numerator,
            agreement_denominator=denominator,
            selected_claim_id=best.group.representative_claim_id,
            clusters=cluster_payload,
            intake_errors=batch.intake_errors,
        )
    return EnsembleVerificationResult(
        finding=best.verification.finding,
        agreement_numerator=best.group.confidence_numerator,
        agreement_denominator=denominator,
        selected_claim_id=best.group.representative_claim_id,
        clusters=cluster_payload,
        verification=best.verification,
        intake_errors=batch.intake_errors,
    )
