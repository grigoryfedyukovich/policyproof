"""Resolve the dated Royal Assent event for an exact UK Parliament Bill."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from typing import Any, Literal

from bench import answer_specific_uk_legislation as legislation
from bench.answer_specific_catalogue_records import load_json

_BILLS = "https://bills-api.parliament.uk/api/v1/Bills"
_ACT = "https://www.legislation.gov.uk"
_ENACTED_LINK = re.compile(rf"{re.escape(_ACT)}(/ukpga/([0-9]{{4}})/([1-9][0-9]*))(?:/contents)?/enacted")
_DAY = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_DC = "{http://purl.org/dc/elements/1.1/}"
_UKM = "{http://www.legislation.gov.uk/namespaces/metadata}"
_ROYAL_ASSENT = 11

AssentState = Literal[
    "no_dated_assent",
    "stage_unavailable",
    "stage_conflict",
    "act_link_unavailable",
    "act_version_unavailable",
    "date_conflict",
    "corroborated",
]


@dataclass(frozen=True)
class BillAssentQuestion:
    bill_id: int
    cutoff: date

    def __post_init__(self) -> None:
        if type(self.bill_id) is not int or self.bill_id < 1 or type(self.cutoff) is not date:
            raise ValueError("an exact Parliament Bill ID and calendar cutoff are required")

    @property
    def text(self) -> str:
        return (
            f"Had the Bill recorded at https://bills.parliament.uk/bills/{self.bill_id} "
            f"received Royal Assent by the end of {self.cutoff.isoformat()}?"
        )


@dataclass(frozen=True)
class AssentCapture:
    """Exact publisher response with a caller-supplied provenance pin."""

    url: str
    raw: bytes
    sha256: str

    def json_at(self, url: str) -> dict[str, Any]:
        if self.url != url:
            raise ValueError("Bill capture belongs to another publisher route")
        result = load_json(self.raw, self.sha256)
        if not isinstance(result, dict):
            raise ValueError("Bill response must be a JSON object")
        return result


@dataclass(frozen=True)
class BillAssent:
    answer: Literal["yes", "no", "abstain"]
    state: AssentState
    parliament_date: date | None = None
    act_xml_url: str | None = None


def _stage_date(stage: dict[str, Any], bill_id: int) -> date | None:
    if stage.get("stageId") != _ROYAL_ASSENT or stage.get("description") != "Royal Assent":
        return None
    stage_id = stage.get("id")
    if type(stage_id) is not int or stage_id < 1:
        raise ValueError("Royal Assent stage has no exact stage identity")
    sittings = stage.get("stageSittings")
    if not isinstance(sittings, list):
        raise ValueError("Royal Assent stage sittings must be a list")
    dates = set()
    for sitting in sittings:
        if (
            not isinstance(sitting, dict)
            or sitting.get("billId") != bill_id
            or sitting.get("billStageId") != stage_id
            or sitting.get("stageId") != _ROYAL_ASSENT
        ):
            raise ValueError("Royal Assent sitting belongs to another Bill or stage")
        timestamp = sitting.get("date")
        if not isinstance(timestamp, str) or not re.fullmatch(rf"{_DAY.pattern}T00:00:00", timestamp):
            return None
        dates.add(date.fromisoformat(timestamp[:10]))
    return dates.pop() if len(dates) == 1 else None


def _title(text: str) -> str:
    return " ".join(text.replace("’", "'").split())


def _act_links(publications: dict[str, Any], bill_id: int, title: str) -> set[tuple[str, str]]:
    records = publications.get("publications")
    if publications.get("billId") != bill_id or not isinstance(records, list):
        raise ValueError("publications response belongs to another Bill")
    links = set()
    for entry in records:
        kind = entry.get("publicationType") if isinstance(entry, dict) else None
        if not isinstance(kind, dict):
            raise ValueError("invalid Bill publication record")
        if kind.get("id") != 6 or kind.get("name") != "Act of Parliament":
            continue
        attached = entry.get("links")
        if not isinstance(attached, list):
            raise ValueError("invalid Act publication links")
        for link in attached:
            url = link.get("url") if isinstance(link, dict) else None
            match = _ENACTED_LINK.fullmatch(url) if isinstance(url, str) else None
            if match is None:
                continue
            path, year, chapter = match.groups()
            publication_title = entry.get("title")
            suffix = f" (c. {chapter})"
            name = _title(publication_title) if isinstance(publication_title, str) else ""
            act_title = name.removesuffix(suffix)
            if not name.endswith(suffix) or act_title not in {title, f"{title} {year}"}:
                raise ValueError("linked Act publication title and chapter do not identify this Bill")
            links.add((path, act_title))
    return links


def _enactment_date(capture: AssentCapture, act_path: str, title: str) -> date:
    root = legislation._read_xml(capture.raw, capture.sha256)
    edition = f"{act_path}/enacted"
    metadata = root.findall(f"{_UKM}Metadata")
    if (
        root.tag != f"{legislation._NS}Legislation"
        or not legislation._uri(root.get("IdURI"), f"/id{act_path}")
        or not legislation._uri(root.get("DocumentURI"), edition)
        or len(metadata) != 1
    ):
        raise ValueError("Act XML identifies another instrument or edition")
    (record,) = metadata
    identifiers = record.findall(f"{_DC}identifier")
    titles = record.findall(f"{_DC}title")
    if (
        len(identifiers) != 1
        or not legislation._uri(identifiers[0].text, edition)
        or len(titles) != 1
        or _title(titles[0].text or "") != title
    ):
        raise ValueError("Act metadata does not identify the exact enacted Act")
    enactment = record.findall(f"{_UKM}PrimaryMetadata/{_UKM}EnactmentDate")
    value = enactment[0].get("Date") if len(enactment) == 1 else None
    if value is None or _DAY.fullmatch(value) is None:
        raise ValueError("Act metadata must report one exact enactment day")
    return date.fromisoformat(value)


def check_bill_assent(
    target: BillAssentQuestion,
    detail: AssentCapture,
    *,
    stage: AssentCapture | None = None,
    publications: AssentCapture | None = None,
    enacted_act: AssentCapture | None = None,
) -> BillAssent:
    """Compare two explicit dates before answering a retrospective event question."""
    bill_url = f"{_BILLS}/{target.bill_id}"
    bill = detail.json_at(bill_url)
    title = bill.get("shortTitle")
    if bill.get("billId") != target.bill_id or not isinstance(title, str) or not title.strip():
        raise ValueError("Bill detail does not identify the exact Bill")
    current_stage = bill.get("currentStage")
    if bill.get("isAct") is not True or not isinstance(current_stage, dict):
        return BillAssent("abstain", "no_dated_assent")
    assent = _stage_date(current_stage, target.bill_id)
    if assent is None:
        return BillAssent("abstain", "no_dated_assent")
    if stage is None:
        return BillAssent("abstain", "stage_unavailable")
    stage_id = current_stage["id"]
    explicit = stage.json_at(f"{bill_url}/Stages/{stage_id}")
    if explicit.get("id") != stage_id or _stage_date(explicit, target.bill_id) != assent:
        return BillAssent("abstain", "stage_conflict")
    if publications is None:
        return BillAssent("abstain", "act_link_unavailable", assent)
    links = _act_links(publications.json_at(f"{bill_url}/Publications"), target.bill_id, _title(title))
    if len(links) != 1:
        return BillAssent("abstain", "act_link_unavailable", assent)
    ((act_path, act_title),) = links
    act_url = f"{_ACT}{act_path}/enacted/data.xml"
    if enacted_act is None:
        return BillAssent("abstain", "act_version_unavailable", assent, act_url)
    if enacted_act.url != act_url:
        raise ValueError("Act XML capture belongs to another publisher route")
    if _enactment_date(enacted_act, act_path, act_title) != assent:
        return BillAssent("abstain", "date_conflict", assent, act_url)
    return BillAssent("yes" if assent <= target.cutoff else "no", "corroborated", assent, act_url)
