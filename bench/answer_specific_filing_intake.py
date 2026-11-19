"""Opt-in offline intake from pinned public registry snapshots."""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import re
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import date
from html.parser import HTMLParser
from pathlib import Path
from typing import cast
from urllib.parse import urljoin, urlsplit
from zipfile import BadZipFile, ZipFile

from bench.answer_specific_filing_records import (
    FilingDecision,
    FilingRecord,
    FilingSource,
    FilingTarget,
    Registry,
    decide_filing_window,
)

CHARITY_MEMBER = "publicextract.charity_annual_return_history.txt"
CHARITY_URL = (
    "https://ccewuksprdoneregsadata1.blob.core.windows.net/data/txt/"
    "publicextract.charity_annual_return_history.zip"
)
COMPANY_HOST = "https://find-and-update.company-information.service.gov.uk"
COMPANY_PAGE = re.compile(
    re.escape(COMPANY_HOST) + r"/company/([A-Z0-9]{8})/filing-history(?:\?page=([1-9][0-9]*))?"
)
COMPANY_HEADER = [
    "Date (document was filed at Companies House)",
    "Type",
    "Description (of the document filed at Companies House)",
]
ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
EXTRACT_TIMESTAMP = re.compile(r"(\d{4}-\d{2}-\d{2})(?: 00:00:00\.\d+)?")
ENGLISH_DAY = r"[0-9]{1,2} [A-Za-z]+ [0-9]{4}"
MONTHS = {
    name: i
    for i, name in enumerate(
        (
            "january",
            "february",
            "march",
            "april",
            "may",
            "june",
            "july",
            "august",
            "september",
            "october",
            "november",
            "december",
        ),
        1,
    )
}
MONTHS.update({name[:3]: i for name, i in list(MONTHS.items())})
MONTHS["sept"] = 9


@dataclass(frozen=True, slots=True)
class Snapshot:
    url: str
    sha256: str
    raw: bytes

    def check(self) -> None:
        if hashlib.sha256(self.raw).hexdigest() != self.sha256:
            raise ValueError("snapshot digest mismatch")


def _extract_date(value: str) -> date | None:
    match = EXTRACT_TIMESTAMP.fullmatch(value)
    if match:
        try:
            return date.fromisoformat(match[1])
        except ValueError:
            pass
    return None


def _english_date(value: str) -> date | None:
    if re.fullmatch(ENGLISH_DAY, value):
        day, month, year = value.split()
        try:
            return date(int(year), MONTHS[month.lower()], int(day))
        except (KeyError, ValueError):
            pass
    return None


def _charity_records(snapshot: Snapshot, numbers: set[str]) -> dict[str, list[FilingRecord]]:
    fields = {
        "registered_charity_number",
        "fin_period_end_date",
        "date_annual_return_received",
        "reporting_due_date",
        "suppression_ind",
    }
    records: dict[str, list[FilingRecord]] = defaultdict(list)
    with ZipFile(io.BytesIO(snapshot.raw)) as zip_file:
        if zip_file.namelist() != [CHARITY_MEMBER]:
            raise ValueError("unexpected annual-return extract member")
        member = zip_file.getinfo(CHARITY_MEMBER)
        if member.file_size > 512 * 1024 * 1024:
            raise ValueError("annual-return extract exceeds the supported size")
        with (
            zip_file.open(member) as raw,
            io.TextIOWrapper(raw, encoding="utf-8-sig", newline="") as table,
        ):
            rows = csv.DictReader(table, delimiter="\t", quoting=csv.QUOTE_NONE)
            header = rows.fieldnames or []
            if len(set(header)) != len(header) or not fields.issubset(header):
                raise ValueError("invalid annual-return extract header")
            for row in rows:
                number = row["registered_charity_number"]
                if number in numbers:
                    if None in row or any(row[field] is None for field in fields):
                        raise ValueError("incomplete annual-return extract row")
                    period = _extract_date(row["fin_period_end_date"])
                    received = (
                        _extract_date(row["date_annual_return_received"])
                        if row["suppression_ind"] == "False"
                        else None
                    )
                    records[number].append(
                        FilingRecord(
                            "charity-commission",
                            number,
                            "annual_return",
                            period,
                            received,
                            FilingSource(
                                snapshot.url, snapshot.sha256, f"{CHARITY_MEMBER}:{rows.line_num}"
                            ),
                            _extract_date(row["reporting_due_date"]),
                        )
                    )
    return records


class _CompanyTable(HTMLParser):
    """Extract the filing table with the printed company number and row links."""

    def __init__(self) -> None:
        super().__init__()
        self.identities: list[str] = []
        self.identity: list[str] | None = None
        self.tables: list[list[tuple[list[str], list[str]]]] = []
        self.table: list[tuple[list[str], list[str]]] | None = None
        self.row: list[str] | None = None
        self.cell: list[str] | None = None
        self.links: list[str] = []
        self.next_links: list[str | None] = []
        self.row_links: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        if tag == "p" and attributes.get("id") == "company-number":
            self.identity = []
        elif tag == "table" and attributes.get("id") == "fhTable":
            self.table = []
        elif tag == "tr" and self.table is not None:
            self.row, self.row_links = [], []
        elif tag in {"td", "th"} and self.row is not None:
            self.cell = []
        elif tag == "a":
            href = attributes.get("href")
            if (
                attributes.get("id") == "next-page"
                or "next" in (attributes.get("rel") or "").split()
            ):
                self.next_links.append(href)
            if href:
                self.links.append(href)
                if self.row is not None:
                    self.row_links.append(href)

    def handle_endtag(self, tag: str) -> None:
        if tag == "p" and self.identity is not None:
            self.identities.append(" ".join("".join(self.identity).split()))
            self.identity = None
        elif tag in {"td", "th"} and self.cell is not None and self.row is not None:
            self.row.append(" ".join("".join(self.cell).split()))
            self.cell = None
        elif tag == "tr" and self.row is not None and self.table is not None:
            self.table.append((self.row, self.row_links))
            self.row = None
        elif tag == "table" and self.table is not None:
            self.tables.append(self.table)
            self.table = None

    def handle_data(self, data: str) -> None:
        if self.identity is not None:
            self.identity.append(data)
        if self.cell is not None:
            self.cell.append(data)


@dataclass(frozen=True, slots=True)
class _HistoryPage:
    next_url: str | None
    filing_dates: tuple[date, ...]
    records: tuple[FilingRecord, ...]

    @property
    def has_next(self) -> bool:
        return self.next_url is not None


def _document_locator(links: list[str], number: str) -> str | None:
    path = re.compile(rf"/company/{number}/filing-history/[A-Za-z0-9_-]+/document")
    documents = set()
    for link in links:
        resolved = urlsplit(urljoin(COMPANY_HOST, link))
        if (resolved.scheme, resolved.netloc) == (
            "https",
            urlsplit(COMPANY_HOST).netloc,
        ) and path.fullmatch(resolved.path):
            documents.add(COMPANY_HOST + resolved.path)
    return next(iter(documents)) if len(documents) == 1 else None


def _company_page(snapshot: Snapshot, number: str, page_number: int) -> _HistoryPage:
    page = _CompanyTable()
    page.feed(snapshot.raw.decode("utf-8"))
    page.close()
    if page.identities != [f"Company number {number}"]:
        raise ValueError("company snapshot printed a different company number")
    if len(page.tables) != 1 or not page.tables[0] or page.tables[0][0][0][:3] != COMPANY_HEADER:
        raise ValueError("company filing table unavailable")
    dates = []
    records = []
    for row_number, (cells, links) in enumerate(page.tables[0][1:], 1):
        if len(cells) < 3:
            continue
        when, kind, title = cells[:3]
        filed = _english_date(when)
        if filed is not None:
            dates.append(filed)
        title = title.lower()
        if (
            kind != "AA"
            or "accounts" not in title
            or re.search(r"\b(amended|revised|replacement|restated)\b", title)
        ):
            continue
        periods = re.findall(rf"\bmade up to ({ENGLISH_DAY})\b", title)
        period_end = _english_date(periods[0]) if len(periods) == 1 else None
        locator = _document_locator(links, number)
        records.append(
            FilingRecord(
                "companies-house",
                number,
                "original_accounts",
                period_end,
                filed if locator else None,
                FilingSource(snapshot.url, snapshot.sha256, locator or f"fhTable:row:{row_number}"),
            )
        )
    next_url = f"{COMPANY_HOST}/company/{number}/filing-history?page={page_number + 1}"
    if any(not href or urljoin(snapshot.url, href) != next_url for href in page.next_links):
        raise ValueError("company history advertised an invalid next page")
    has_next = any(urljoin(snapshot.url, href) == next_url for href in page.links)
    return _HistoryPage(next_url if has_next else None, tuple(dates), tuple(records))


def _company_history_decision(
    target: FilingTarget, pages: dict[int, _HistoryPage]
) -> tuple[FilingDecision, str | None]:
    """Return the decision and an exact next URL when more history can resolve scope."""
    if not pages:
        return FilingDecision(target, "abstain", "missing_snapshot"), None
    if any(index != expected for expected, index in enumerate(sorted(pages), 1)):
        return FilingDecision(target, "abstain", "incomplete_history"), None
    records = []
    document_facts: dict[str, tuple[date | None, date | None]] = {}
    dates: list[date] = []
    for index in range(1, max(pages) + 1):
        page = pages[index]
        if index < max(pages) and not page.has_next:
            return FilingDecision(target, "abstain", "inconsistent_pagination"), None
        dates.extend(page.filing_dates)
        for record in page.records:
            locator = record.source.locator
            if locator.startswith(COMPANY_HOST):
                facts = (record.period_end, record.filed_on)
                if locator in document_facts:
                    if document_facts[locator] != facts:
                        return FilingDecision(target, "abstain", "conflicting_record"), None
                    continue
                document_facts[locator] = facts
            records.append(record)
    last = pages[max(pages)]
    ordered = all(a >= b for a, b in zip(dates, dates[1:], strict=False))
    if not ordered:
        return FilingDecision(target, "abstain", "incomplete_history"), None
    if last.has_next and (not dates or dates[-1] >= target.earliest_period_end):
        return FilingDecision(target, "abstain", "incomplete_history"), last.next_url
    return decide_filing_window(target, records), None


def evaluate(
    targets: Sequence[FilingTarget], snapshots: Sequence[Snapshot]
) -> list[FilingDecision]:
    """Read each frozen snapshot once, then evaluate every requested filing window."""
    charity_numbers = {t.entity_id for t in targets if t.registry == "charity-commission"}
    company_numbers = {t.entity_id for t in targets if t.registry == "companies-house"}
    companies: dict[str, dict[int, _HistoryPage]] = defaultdict(dict)
    invalid_companies = set()
    charity: dict[str, list[FilingRecord]] | None = None
    for snapshot in snapshots:
        snapshot.check()
        if snapshot.url == CHARITY_URL:
            if charity is not None:
                raise ValueError("one annual-return extract snapshot required")
            charity = _charity_records(snapshot, charity_numbers)
            continue
        match = COMPANY_PAGE.fullmatch(snapshot.url)
        if not match:
            raise ValueError("unsupported registry snapshot URL")
        number, number_on_page = match.groups()
        if number not in company_numbers:
            continue
        index = int(number_on_page or 1)
        if index in companies[number]:
            raise ValueError("duplicate company history page")
        try:
            companies[number][index] = _company_page(snapshot, number, index)
        except ValueError:
            invalid_companies.add(number)
    decisions = []
    for t in targets:
        if t.registry == "charity-commission":
            decisions.append(
                decide_filing_window(t, charity.get(t.entity_id, ()))
                if charity is not None
                else FilingDecision(t, "abstain", "missing_snapshot")
            )
        elif t.entity_id in invalid_companies:
            decisions.append(FilingDecision(t, "abstain", "unverified_history"))
        else:
            decisions.append(_company_history_decision(t, companies[t.entity_id])[0])
    return decisions


def _target(registry: str, entity: str, period: str) -> FilingTarget:
    if re.fullmatch(r"[0-9]{4}", period):
        return FilingTarget(cast(Registry, registry), entity, int(period))
    if ISO_DATE.fullmatch(period):
        return FilingTarget(cast(Registry, registry), entity, date.fromisoformat(period))
    raise ValueError("expected YYYY or YYYY-MM-DD")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--target",
        nargs=3,
        action="append",
        required=True,
        metavar=("REGISTRY", "ENTITY", "PERIOD"),
    )
    parser.add_argument(
        "--snapshot", nargs=3, action="append", default=[], metavar=("URL", "SHA256", "FILE")
    )
    args = parser.parse_args()
    try:
        targets = [_target(*target) for target in args.target]
        snapshots = [
            Snapshot(url, sha, Path(path).read_bytes()) for url, sha, path in args.snapshot
        ]
        answers = evaluate(targets, snapshots)
    except (OSError, ValueError, BadZipFile, csv.Error) as error:
        parser.error(str(error))
    print(json.dumps([asdict(answer) for answer in answers], default=date.isoformat))


if __name__ == "__main__":
    main()
