from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.dsl.ast import Claim, PolicyModule
from app.llm.intake import TranslationIntakeError, parse_translation_output
from app.verifier.agreement import cluster_claims
from app.verifier.models import Evidence, Finding, VerificationResult
from app.verifier.verification import verify_claim


class EnsembleVerificationResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    finding: Finding
    agreement_numerator: int
    agreement_denominator: int
    selected_claim_id: str | None = None
    clusters: list[dict]
    verification: VerificationResult | None = None
    intake_errors: list[str] = Field(default_factory=list)


def verify_translation_ensemble(
    module: PolicyModule,
    raw_outputs: list[str],
    *,
    required_agreement: int | None = None,
    timeout_ms: int = 2_000,
) -> EnsembleVerificationResult:
    if not raw_outputs:
        return EnsembleVerificationResult(
            finding=Finding.NO_TRANSLATION,
            agreement_numerator=0,
            agreement_denominator=0,
            clusters=[],
            intake_errors=["no translator outputs supplied"],
        )
    required = required_agreement or len(raw_outputs)
    if required < 1 or required > len(raw_outputs):
        raise ValueError("required_agreement must be between 1 and the number of outputs")

    accepted: list[Claim] = []
    errors: list[str] = []
    for index, raw in enumerate(raw_outputs):
        try:
            parsed = parse_translation_output(raw, module)
        except TranslationIntakeError as error:
            errors.append(f"translator[{index}]: {error}")
            continue
        if len(parsed.canonical_claims) != 1:
            errors.append(
                f"translator[{index}]: vertical slice requires exactly one claim; got {len(parsed.canonical_claims)}"
            )
            continue
        accepted.append(parsed.canonical_claims[0])

    if not accepted:
        return EnsembleVerificationResult(
            finding=Finding.NO_TRANSLATION,
            agreement_numerator=0,
            agreement_denominator=len(raw_outputs),
            clusters=[],
            intake_errors=errors,
        )

    clusters = cluster_claims(module, accepted)
    best = max(clusters, key=lambda item: item.confidence_numerator)
    cluster_payload = [item.model_dump(mode="json") for item in clusters]
    if best.confidence_numerator < required or errors:
        return EnsembleVerificationResult(
            finding=Finding.TRANSLATION_AMBIGUOUS,
            agreement_numerator=best.confidence_numerator,
            agreement_denominator=len(raw_outputs),
            selected_claim_id=best.representative_claim_id,
            clusters=cluster_payload,
            intake_errors=errors,
        )

    selected = next(claim for claim in accepted if claim.claim_id == best.representative_claim_id)
    verification = verify_claim(module, selected, timeout_ms=timeout_ms)
    return EnsembleVerificationResult(
        finding=verification.finding,
        agreement_numerator=best.confidence_numerator,
        agreement_denominator=len(raw_outputs),
        selected_claim_id=selected.claim_id,
        clusters=cluster_payload,
        verification=verification,
        intake_errors=errors,
    )
