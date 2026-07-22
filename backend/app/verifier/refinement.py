from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.dsl.ast import PolicyModule, SymbolDecl
from app.dsl.canonicalize import semantic_hash
from app.dsl.renderer import render_rule
from app.llm.provider import ProviderCallError
from app.llm.services import AnswerRevisionService, ClaimTranslationService
from app.verifier.alignment import AlignmentStatus, BatchEnsembleResult
from app.verifier.ensemble import verify_translation_batch_ensemble
from app.verifier.models import Finding


class RefinementStatus(StrEnum):
    VERIFIED = "VERIFIED"
    EXHAUSTED = "EXHAUSTED"
    NO_PROGRESS = "NO_PROGRESS"
    MANUAL_REVIEW_REQUIRED = "MANUAL_REVIEW_REQUIRED"
    PROVIDER_ERROR = "PROVIDER_ERROR"
    UNSUPPORTED_ADDITION = "UNSUPPORTED_ADDITION"


class WitnessDifference(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    symbol_id: str
    supports_value: Any = None
    refutes_value: Any = None


class RelevantRule(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    rule_id: str
    name: str
    structured_english: str
    source_excerpts: tuple[str, ...] = ()


class RefinementFeedbackItem(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    group_id: str
    finding: Finding
    sufficient_rule_ids: tuple[str, ...] = ()
    witness_differences: tuple[WitnessDifference, ...] = ()
    note: str | None = None


class RefinementFeedback(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    instruction: str
    items: tuple[RefinementFeedbackItem, ...]
    relevant_rules: tuple[RelevantRule, ...] = ()
    declared_ambiguities: tuple[str, ...] = ()
    unsupported_fragments: tuple[str, ...] = ()


class RefinementIteration(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    iteration: int = Field(ge=0)
    answer: str
    answer_hash: str
    translation_fingerprint: str
    batch_result: BatchEnsembleResult
    feedback: RefinementFeedback | None = None
    proposed_revision: str | None = None
    revision_id: str | None = None
    reviser_provider: str | None = None
    reviser_model: str | None = None


class AnswerRefinementResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    refinement_id: str | None = None
    status: RefinementStatus
    policy_model_id: str
    question: str
    original_answer: str
    final_answer: str
    iterations: tuple[RefinementIteration, ...]
    final_batch: BatchEnsembleResult | None = None
    error: str | None = None


def _answer_hash(answer: str) -> str:
    normalized = " ".join(answer.split())
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def _translation_fingerprint(batch: BatchEnsembleResult) -> str:
    return semantic_hash(
        {
            "status": batch.status.value,
            "groups": [
                {
                    "group_id": item.group.group_id,
                    "finding": item.finding.value,
                    "accepted": item.group.accepted,
                    "support": item.group.confidence_numerator,
                    "denominator": item.group.confidence_denominator,
                }
                for item in batch.groups
            ],
            "ambiguity_keys": sorted(batch.declared_ambiguities),
            "unsupported_keys": sorted(batch.unsupported_fragments),
            "intake_errors": batch.intake_errors,
        }
    )


def _strictly_verified(batch: BatchEnsembleResult) -> bool:
    return bool(
        batch.status == AlignmentStatus.ALIGNED
        and batch.groups
        and not batch.intake_errors
        and not batch.declared_ambiguities
        and not batch.unsupported_fragments
        and all(
            item.group.accepted
            and item.verification is not None
            and item.finding == Finding.VALID
            and item.verification.independently_validated
            for item in batch.groups
        )
    )


def _requires_manual_review(batch: BatchEnsembleResult) -> str | None:
    if batch.status in {AlignmentStatus.NO_TRANSLATION, AlignmentStatus.SOLVER_UNKNOWN}:
        return f"translation/solver status is {batch.status.value}"
    if batch.unsupported_fragments:
        return "the answer contains content outside the published policy vocabulary"
    blocking = {
        Finding.IMPOSSIBLE_PREMISES,
        Finding.POLICY_MODEL_INVALID,
        Finding.TOO_COMPLEX,
        Finding.SOLVER_UNKNOWN,
        Finding.INTERNAL_VALIDATION_ERROR,
        Finding.NO_TRANSLATION,
    }
    blocked = sorted({item.finding.value for item in batch.groups if item.finding in blocking})
    if blocked:
        return "refinement is blocked by findings: " + ", ".join(blocked)
    return None


def _json_value(value: Any) -> Any:
    if hasattr(value, "numerator") and hasattr(value, "denominator"):
        return f"{value.numerator}/{value.denominator}"
    return value


def build_refinement_feedback(
    module: PolicyModule,
    batch: BatchEnsembleResult,
    *,
    source_text_by_span: Mapping[str, str] | None = None,
) -> RefinementFeedback:
    name_map = {
        item.symbol_id: item.name for item in module.declarations if isinstance(item, SymbolDecl)
    }
    rule_map = {rule.rule_id: rule for rule in module.rules}
    required_rule_ids: set[str] = set()
    items: list[RefinementFeedbackItem] = []
    findings: set[Finding] = set()

    for group_result in batch.groups:
        findings.add(group_result.finding)
        verification = group_result.verification
        sufficient = () if verification is None else verification.evidence.sufficient_rule_ids
        required_rule_ids.update(sufficient)
        differences: list[WitnessDifference] = []
        note = None if verification is None else verification.evidence.note
        if verification is not None:
            supports = verification.evidence.supports_conclusion or {}
            refutes = verification.evidence.refutes_conclusion or {}
            for symbol_id in sorted(set(supports) | set(refutes)):
                left = supports.get(symbol_id)
                right = refutes.get(symbol_id)
                if left != right:
                    differences.append(
                        WitnessDifference(
                            symbol_id=symbol_id,
                            supports_value=_json_value(left),
                            refutes_value=_json_value(right),
                        )
                    )
        items.append(
            RefinementFeedbackItem(
                group_id=group_result.group.group_id,
                finding=group_result.finding,
                sufficient_rule_ids=tuple(sufficient),
                witness_differences=tuple(differences),
                note=note,
            )
        )

    relevant_rules: list[RelevantRule] = []
    for rule_id in sorted(required_rule_ids):
        rule = rule_map.get(rule_id)
        if rule is None:
            continue
        excerpts: list[str] = []
        for ref in rule.provenance:
            span_text = (
                None if source_text_by_span is None else source_text_by_span.get(ref.span_id)
            )
            if span_text is not None:
                excerpts.append(span_text[ref.start : ref.end])
        relevant_rules.append(
            RelevantRule(
                rule_id=rule.rule_id,
                name=rule.name,
                structured_english=render_rule(rule, name_map),
                source_excerpts=tuple(excerpts),
            )
        )

    if Finding.SATISFIABLE_BUT_NOT_ENTAILED in findings:
        instruction = (
            "Make the answer conditional on the witness differences or explicitly state "
            "which required fact is missing."
        )
    elif Finding.INVALID in findings:
        instruction = "Remove or correct conclusions contradicted by the cited policy rules."
    elif Finding.TRANSLATION_AMBIGUOUS in findings or batch.declared_ambiguities:
        instruction = "Rewrite ambiguous references explicitly without introducing new facts."
    else:
        instruction = "Revise only the unsupported claims using the supplied solver evidence."

    ambiguity_messages = tuple(
        str(item.get("message", item))
        for values in batch.declared_ambiguities.values()
        for item in values
    )
    unsupported_messages = tuple(
        str(item.get("text", item))
        for values in batch.unsupported_fragments.values()
        for item in values
    )
    return RefinementFeedback(
        instruction=instruction,
        items=tuple(items),
        relevant_rules=tuple(relevant_rules),
        declared_ambiguities=ambiguity_messages,
        unsupported_fragments=unsupported_messages,
    )


def refine_answer(
    *,
    module: PolicyModule,
    question: str,
    initial_answer: str,
    revision_service: AnswerRevisionService,
    translators: Sequence[tuple[str, ClaimTranslationService]],
    required_agreement: int | None = None,
    max_iterations: int = 3,
    timeout_ms: int = 2_000,
    high_assurance: bool = False,
    secondary_timeout_ms: int | None = None,
    source_text_by_span: Mapping[str, str] | None = None,
    reviser_id: str = "answer_reviser",
) -> AnswerRefinementResult:
    if not translators:
        raise ValueError("at least one claim translator is required")
    if max_iterations < 0 or max_iterations > 10:
        raise ValueError("max_iterations must be between 0 and 10")
    required = required_agreement or len(translators)
    if required < 1 or required > len(translators):
        raise ValueError("required_agreement must be within the translator ensemble size")

    current_answer = initial_answer.strip()
    seen_answer_hashes = {_answer_hash(current_answer)}
    seen_translation_fingerprints: set[str] = set()
    iterations: list[RefinementIteration] = []
    final_batch: BatchEnsembleResult | None = None

    for iteration_index in range(max_iterations + 1):
        raw_outputs: list[str] = []
        try:
            text = f"Question: {question}\nAnswer: {current_answer}"
            for translator_id, service in translators:
                output = service.translate(
                    text=text,
                    module=module,
                    translator_id=translator_id,
                )
                raw_outputs.append(output.raw_output)
        except ProviderCallError as error:
            return AnswerRefinementResult(
                status=RefinementStatus.PROVIDER_ERROR,
                policy_model_id=module.module_id,
                question=question,
                original_answer=initial_answer,
                final_answer=current_answer,
                iterations=tuple(iterations),
                final_batch=final_batch,
                error=str(error),
            )

        batch = verify_translation_batch_ensemble(
            module,
            raw_outputs,
            required_agreement=required,
            timeout_ms=timeout_ms,
            high_assurance=high_assurance,
            secondary_timeout_ms=secondary_timeout_ms,
        )
        final_batch = batch
        answer_digest = _answer_hash(current_answer)
        translation_digest = _translation_fingerprint(batch)

        if _strictly_verified(batch):
            iterations.append(
                RefinementIteration(
                    iteration=iteration_index,
                    answer=current_answer,
                    answer_hash=answer_digest,
                    translation_fingerprint=translation_digest,
                    batch_result=batch,
                )
            )
            return AnswerRefinementResult(
                status=RefinementStatus.VERIFIED,
                policy_model_id=module.module_id,
                question=question,
                original_answer=initial_answer,
                final_answer=current_answer,
                iterations=tuple(iterations),
                final_batch=batch,
            )

        manual_reason = _requires_manual_review(batch)
        if manual_reason is not None:
            iterations.append(
                RefinementIteration(
                    iteration=iteration_index,
                    answer=current_answer,
                    answer_hash=answer_digest,
                    translation_fingerprint=translation_digest,
                    batch_result=batch,
                )
            )
            return AnswerRefinementResult(
                status=RefinementStatus.MANUAL_REVIEW_REQUIRED,
                policy_model_id=module.module_id,
                question=question,
                original_answer=initial_answer,
                final_answer=current_answer,
                iterations=tuple(iterations),
                final_batch=batch,
                error=manual_reason,
            )

        if translation_digest in seen_translation_fingerprints:
            iterations.append(
                RefinementIteration(
                    iteration=iteration_index,
                    answer=current_answer,
                    answer_hash=answer_digest,
                    translation_fingerprint=translation_digest,
                    batch_result=batch,
                )
            )
            return AnswerRefinementResult(
                status=RefinementStatus.NO_PROGRESS,
                policy_model_id=module.module_id,
                question=question,
                original_answer=initial_answer,
                final_answer=current_answer,
                iterations=tuple(iterations),
                final_batch=batch,
                error="the translated logical claims repeated without improvement",
            )
        seen_translation_fingerprints.add(translation_digest)

        if iteration_index == max_iterations:
            iterations.append(
                RefinementIteration(
                    iteration=iteration_index,
                    answer=current_answer,
                    answer_hash=answer_digest,
                    translation_fingerprint=translation_digest,
                    batch_result=batch,
                )
            )
            return AnswerRefinementResult(
                status=RefinementStatus.EXHAUSTED,
                policy_model_id=module.module_id,
                question=question,
                original_answer=initial_answer,
                final_answer=current_answer,
                iterations=tuple(iterations),
                final_batch=batch,
                error="maximum answer-revision iterations reached",
            )

        feedback = build_refinement_feedback(
            module,
            batch,
            source_text_by_span=source_text_by_span,
        )
        try:
            revision = revision_service.revise(
                question=question,
                original_answer=initial_answer,
                current_answer=current_answer,
                module=module,
                feedback=feedback.model_dump(mode="json"),
                iteration=iteration_index + 1,
                reviser_id=reviser_id,
            )
        except ProviderCallError as error:
            iterations.append(
                RefinementIteration(
                    iteration=iteration_index,
                    answer=current_answer,
                    answer_hash=answer_digest,
                    translation_fingerprint=translation_digest,
                    batch_result=batch,
                    feedback=feedback,
                )
            )
            return AnswerRefinementResult(
                status=RefinementStatus.PROVIDER_ERROR,
                policy_model_id=module.module_id,
                question=question,
                original_answer=initial_answer,
                final_answer=current_answer,
                iterations=tuple(iterations),
                final_batch=batch,
                error=str(error),
            )

        proposal = revision.parsed
        if proposal.unsupported_additions:
            iterations.append(
                RefinementIteration(
                    iteration=iteration_index,
                    answer=current_answer,
                    answer_hash=answer_digest,
                    translation_fingerprint=translation_digest,
                    batch_result=batch,
                    feedback=feedback,
                    proposed_revision=proposal.revised_answer,
                    revision_id=proposal.revision_id,
                    reviser_provider=revision.provider,
                    reviser_model=revision.model_name,
                )
            )
            return AnswerRefinementResult(
                status=RefinementStatus.UNSUPPORTED_ADDITION,
                policy_model_id=module.module_id,
                question=question,
                original_answer=initial_answer,
                final_answer=current_answer,
                iterations=tuple(iterations),
                final_batch=batch,
                error="revision declared unsupported additions: "
                + "; ".join(proposal.unsupported_additions),
            )

        revised_answer = proposal.revised_answer.strip()
        revised_digest = _answer_hash(revised_answer)
        iterations.append(
            RefinementIteration(
                iteration=iteration_index,
                answer=current_answer,
                answer_hash=answer_digest,
                translation_fingerprint=translation_digest,
                batch_result=batch,
                feedback=feedback,
                proposed_revision=revised_answer,
                revision_id=proposal.revision_id,
                reviser_provider=revision.provider,
                reviser_model=revision.model_name,
            )
        )
        if proposal.no_change_reason is not None or revised_digest in seen_answer_hashes:
            return AnswerRefinementResult(
                status=RefinementStatus.NO_PROGRESS,
                policy_model_id=module.module_id,
                question=question,
                original_answer=initial_answer,
                final_answer=current_answer,
                iterations=tuple(iterations),
                final_batch=batch,
                error=proposal.no_change_reason or "revision repeated a previous answer",
            )
        seen_answer_hashes.add(revised_digest)
        current_answer = revised_answer

    return AnswerRefinementResult(
        status=RefinementStatus.EXHAUSTED,
        policy_model_id=module.module_id,
        question=question,
        original_answer=initial_answer,
        final_answer=current_answer,
        iterations=tuple(iterations),
        final_batch=(iterations[-1].batch_result if iterations else None),
        error="maximum refinement iterations exhausted",
    )
