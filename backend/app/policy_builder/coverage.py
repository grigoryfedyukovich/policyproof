from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.documents.models import NormalizedDocument
from app.dsl.ast import PolicyModule, SourceRef


class SourceCoverageGap(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    span_id: str
    start: int = Field(ge=0)
    end: int = Field(ge=0)
    text: str


class SpanCoverage(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    span_id: str
    meaningful_characters: int = Field(ge=0)
    formalized_characters: int = Field(ge=0)
    ambiguity_characters: int = Field(ge=0)
    unsupported_characters: int = Field(ge=0)
    accounted_characters: int = Field(ge=0)
    gaps: tuple[SourceCoverageGap, ...] = ()


class SourceCoverageReport(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    document_id: str
    policy_model_id: str
    meaningful_characters: int = Field(ge=0)
    formalized_characters: int = Field(ge=0)
    ambiguity_characters: int = Field(ge=0)
    unsupported_characters: int = Field(ge=0)
    accounted_characters: int = Field(ge=0)
    formalized_ratio: float = Field(ge=0, le=1)
    accounted_ratio: float = Field(ge=0, le=1)
    spans: tuple[SpanCoverage, ...]
    unknown_span_ids: tuple[str, ...] = ()
    default_publication_gate_passed: bool
    gate_failures: tuple[str, ...] = ()


def _mark(mask: list[bool], ref: SourceRef) -> None:
    for index in range(max(0, ref.start), min(len(mask), ref.end)):
        mask[index] = True


def _gaps(span_id: str, text: str, accounted: list[bool]) -> tuple[SourceCoverageGap, ...]:
    result: list[SourceCoverageGap] = []
    start: int | None = None
    for index, character in enumerate(text):
        missing = not character.isspace() and not accounted[index]
        if missing and start is None:
            start = index
        elif not missing and start is not None:
            result.append(
                SourceCoverageGap(
                    span_id=span_id,
                    start=start,
                    end=index,
                    text=text[start:index],
                )
            )
            start = None
    if start is not None:
        result.append(
            SourceCoverageGap(
                span_id=span_id,
                start=start,
                end=len(text),
                text=text[start:],
            )
        )
    return tuple(result)


def compute_source_coverage(
    document: NormalizedDocument,
    module: PolicyModule,
    *,
    minimum_accounted_ratio: float = 0.95,
) -> SourceCoverageReport:
    if not 0 <= minimum_accounted_ratio <= 1:
        raise ValueError("minimum_accounted_ratio must be between 0 and 1")
    span_map = document.span_map()
    formal_refs = [ref for item in module.declarations for ref in item.provenance]
    formal_refs.extend(ref for rule in module.rules for ref in rule.provenance)
    ambiguity_refs = [ref for item in module.ambiguities for ref in item.provenance]
    unsupported_refs = [ref for item in module.unsupported_fragments for ref in item.provenance]
    all_refs = (*formal_refs, *ambiguity_refs, *unsupported_refs)
    unknown = tuple(sorted({ref.span_id for ref in all_refs if ref.span_id not in span_map}))

    span_reports: list[SpanCoverage] = []
    totals = {"meaningful": 0, "formal": 0, "ambiguity": 0, "unsupported": 0, "accounted": 0}
    refs_by_category = {
        "formal": formal_refs,
        "ambiguity": ambiguity_refs,
        "unsupported": unsupported_refs,
    }
    for span in document.spans:
        meaningful = [not character.isspace() for character in span.text]
        masks = {name: [False] * len(span.text) for name in refs_by_category}
        for name, refs in refs_by_category.items():
            for ref in refs:
                if ref.span_id == span.span_id:
                    _mark(masks[name], ref)
        accounted = [
            masks["formal"][index] or masks["ambiguity"][index] or masks["unsupported"][index]
            for index in range(len(span.text))
        ]
        counts = {
            "meaningful": sum(meaningful),
            "formal": sum(m and meaningful[i] for i, m in enumerate(masks["formal"])),
            "ambiguity": sum(m and meaningful[i] for i, m in enumerate(masks["ambiguity"])),
            "unsupported": sum(m and meaningful[i] for i, m in enumerate(masks["unsupported"])),
            "accounted": sum(m and meaningful[i] for i, m in enumerate(accounted)),
        }
        for key, value in counts.items():
            totals[key] += value
        span_reports.append(
            SpanCoverage(
                span_id=span.span_id,
                meaningful_characters=counts["meaningful"],
                formalized_characters=counts["formal"],
                ambiguity_characters=counts["ambiguity"],
                unsupported_characters=counts["unsupported"],
                accounted_characters=counts["accounted"],
                gaps=_gaps(span.span_id, span.text, accounted),
            )
        )

    denominator = totals["meaningful"]
    accounted_ratio = totals["accounted"] / denominator if denominator else 1.0
    formalized_ratio = totals["formal"] / denominator if denominator else 1.0
    failures: list[str] = []
    if unknown:
        failures.append("source references include unknown span IDs")
    if document.document_id not in module.source_document_ids:
        failures.append("policy model does not bind the supplied document ID")
    if accounted_ratio < minimum_accounted_ratio:
        failures.append(
            f"accounted source ratio {accounted_ratio:.3f} is below {minimum_accounted_ratio:.3f}"
        )
    return SourceCoverageReport(
        document_id=document.document_id,
        policy_model_id=module.module_id,
        meaningful_characters=denominator,
        formalized_characters=totals["formal"],
        ambiguity_characters=totals["ambiguity"],
        unsupported_characters=totals["unsupported"],
        accounted_characters=totals["accounted"],
        formalized_ratio=formalized_ratio,
        accounted_ratio=accounted_ratio,
        spans=tuple(span_reports),
        unknown_span_ids=unknown,
        default_publication_gate_passed=not failures,
        gate_failures=tuple(failures),
    )
