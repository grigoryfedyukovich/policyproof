"""Exact-record decisions for the two registered standard filing-window checks."""

from __future__ import annotations

import re
from calendar import monthrange
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from typing import Literal

Registry = Literal["charity-commission", "companies-house"]
DocumentType = Literal["annual_return", "original_accounts", "other"]
Answer = Literal["yes", "no", "abstain"]
REQUIRED_DOCUMENT: dict[Registry, DocumentType] = {
    "charity-commission": "annual_return",
    "companies-house": "original_accounts",
}


@dataclass(frozen=True, slots=True)
class FilingTarget:
    registry: Registry
    entity_id: str
    period: date | int

    def __post_init__(self) -> None:
        match self.registry:
            case "charity-commission":
                valid_entity = re.fullmatch(r"[1-9][0-9]*", self.entity_id)
            case "companies-house":
                valid_entity = re.fullmatch(r"[A-Z0-9]{8}", self.entity_id)
            case _:
                raise ValueError("unsupported registry")
        if not valid_entity or isinstance(self.period, bool) or not 1 <= self.year < 9999:
            raise ValueError(
                "expected a registry-specific entity identifier and a supported period"
            )

    @property
    def year(self) -> int:
        return self.period if isinstance(self.period, int) else self.period.year

    @property
    def earliest_period_end(self) -> date:
        return date(self.period, 1, 1) if isinstance(self.period, int) else self.period


@dataclass(frozen=True, slots=True)
class FilingSource:
    url: str
    snapshot_sha256: str
    locator: str


@dataclass(frozen=True, slots=True)
class FilingRecord:
    registry: Registry
    entity_id: str
    document_type: DocumentType
    period_end: date | None
    filed_on: date | None
    source: FilingSource
    recorded_deadline: date | None = None


@dataclass(frozen=True, slots=True)
class FilingDecision:
    target: FilingTarget
    answer: Answer
    reason: str
    record: FilingRecord | None = None
    deadline: date | None = None


def filing_deadline(registry: Registry, period_end: date) -> date | None:
    """Compute the specified standard window from the supplied reference date."""
    months = 10 if registry == "charity-commission" else 9
    year_offset, month_index = divmod(period_end.month - 1 + months, 12)
    year, month = period_end.year + year_offset, month_index + 1
    if year > date.max.year:
        return None
    month_end = monthrange(year, month)[1]
    day = period_end.day
    if registry == "charity-commission":
        day = min(day, month_end)
    elif day == monthrange(period_end.year, period_end.month)[1]:
        day = month_end
    return date(year, month, day) if day <= month_end else None


def decide_filing_window(target: FilingTarget, records: Iterable[FilingRecord]) -> FilingDecision:
    """Decide only from a unique applicable record in a qualified source view."""
    applicable = []
    for record in records:
        if (
            record.registry != target.registry
            or record.entity_id != target.entity_id
            or record.document_type != REQUIRED_DOCUMENT[target.registry]
        ):
            continue
        if record.period_end is None:
            return FilingDecision(target, "abstain", "missing_period_end")
        if isinstance(target.period, int):
            matches = record.period_end.year == target.period
        else:
            matches = record.period_end == target.period
        if matches:
            applicable.append(record)
    if len(applicable) != 1:
        reason = "ambiguous_records" if applicable else "missing_record"
        return FilingDecision(target, "abstain", reason)

    record = applicable[0]
    end, received = record.period_end, record.filed_on
    if end is None or received is None or received < end:
        return FilingDecision(target, "abstain", "missing_or_invalid_dates", record)
    deadline = filing_deadline(target.registry, end)
    if deadline is None:
        return FilingDecision(target, "abstain", "unresolved_deadline", record)
    if target.registry == "charity-commission" and record.recorded_deadline != deadline:
        return FilingDecision(target, "abstain", "unverified_standard_deadline", record, deadline)
    return FilingDecision(
        target, "yes" if received <= deadline else "no", "compared_filing_date", record, deadline
    )
