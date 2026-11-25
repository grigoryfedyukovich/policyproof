"""Make one shared, answer-free evidence packet for all E2 final-evidence arms."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import Literal

from bench import answer_specific_experiment_io as io
from bench.answer_specific_record_answer import DatedSourceText
from bench.answer_specific_source_audit import PublicCase


@dataclass(frozen=True)
class Scope:
    subject: str
    jurisdiction: str
    as_of: date


@dataclass(frozen=True)
class Supplement:
    source: DatedSourceText
    scope: Scope
    role: Literal["factual_record", "operative_rule"]
    effective_from: date | None = None
    effective_until: date | None = None


def prepare(public: dict, scope: Scope, supplements: Sequence[Supplement]) -> tuple[bytes, str]:
    """Bind independently screened sources to the same case and produce canonical bytes."""
    case = PublicCase.model_validate(public).model_dump()
    if type(scope.as_of) is not date or not scope.subject.strip() or not scope.jurisdiction.strip():
        raise ValueError("exact target scope is required")
    if not 1 <= len(supplements) <= 2:
        raise ValueError("one or two registered supplements are required")
    seen = set()
    bindings = []
    for s in supplements:
        if s.scope != scope:
            raise ValueError("source subject, jurisdiction or target date differs")
        if s.source.document_id in seen:
            raise ValueError("duplicate document")
        seen.add(s.source.document_id)
        if s.role == "factual_record":
            if (
                s.source.document_date > scope.as_of
                or s.effective_from is not None
                or s.effective_until is not None
            ):
                raise ValueError("record must be contemporaneous factual evidence")
            target, title = "scenario", "Qualified factual record"
        elif s.role == "operative_rule":
            if (
                type(s.effective_from) is not date
                or s.source.document_date > scope.as_of
                or s.effective_from > scope.as_of
                or (
                    s.effective_until is not None
                    and (type(s.effective_until) is not date or scope.as_of >= s.effective_until)
                )
            ):
                raise ValueError("rule edition is outside the target date")
            target, title = "policy_text", "Qualified operative rule"
        else:
            raise ValueError("supplement role is outside the answer-free track")
        excerpt, identity = s.source._excerpt(title)
        case[target] += "\n\n" + excerpt
        bindings.append(
            {
                **identity,
                "effective_from": s.effective_from.isoformat() if s.effective_from else None,
                "effective_until": s.effective_until.isoformat() if s.effective_until else None,
            }
        )
    io.check_model_request({"public": case})
    packet = io._canonical(
        {
            "public": case,
            "evidence_bindings": bindings,
            "scope": {
                "subject": scope.subject,
                "jurisdiction": scope.jurisdiction,
                "as_of": scope.as_of.isoformat(),
            },
        }
    )
    return packet, io._digest(packet)
