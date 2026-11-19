"""Opt-in bounded acquisition for the Companies House filing intake."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Literal
from urllib.request import HTTPRedirectHandler, Request, build_opener

from bench import answer_specific_filing_intake as intake
from bench.answer_specific_filing_records import FilingDecision, FilingTarget

DEFAULT_MAX_PAGES = 6
MAX_PAGE_BYTES = 1_500_000
TIMEOUT_SECONDS = 16
AcquisitionStatus = Literal["complete", "page_limit", "fetch_failed", "unverified_history"]


@dataclass(frozen=True, slots=True)
class PageReceipt:
    url: str
    sha256: str
    file: str
    byte_count: int


@dataclass(frozen=True, slots=True)
class HistoryAcquisition:
    status: AcquisitionStatus
    requests: int
    captures: tuple[PageReceipt, ...]
    decision: FilingDecision
    next_url: str | None
    error: str | None


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(
        self, req: Request, fp: object, code: int, msg: str, headers: object, newurl: str
    ) -> None:
        return None


def _fetch(url: str) -> bytes:
    opener = build_opener(_NoRedirect)
    request = Request(url, headers={"User-Agent": "PolicyProof filing-history benchmark"})
    with opener.open(request, timeout=TIMEOUT_SECONDS) as response:
        if response.status != 200:
            raise OSError(f"unexpected HTTP status {response.status}")
        raw: bytes = response.read(MAX_PAGE_BYTES + 1)
        return raw


def _publish(path: Path, raw: bytes) -> None:
    # A result or receipt becomes visible only after its bytes have been written.
    with NamedTemporaryFile(dir=path.parent, prefix=f".{path.name}-", delete=False) as stream:
        staged = Path(stream.name)
        try:
            stream.write(raw)
            stream.close()
            os.link(staged, path)
        finally:
            staged.unlink(missing_ok=True)


def _json(value: object) -> str:
    return json.dumps(value, default=date.isoformat, indent=2, sort_keys=True) + "\n"


def acquire_company_history(
    target: FilingTarget,
    output_dir: Path,
    *,
    max_pages: int = DEFAULT_MAX_PAGES,
    fetch: Callable[[str], bytes] | None = None,
) -> HistoryAcquisition:
    """Save fresh captures and stop when the shared intake can settle history scope."""
    if target.registry != "companies-house":
        raise ValueError("history acquisition requires a Companies House target")
    if type(max_pages) is not int or max_pages < 1:
        raise ValueError("max_pages must be a positive integer")

    # A fresh directory claims ownership before any requests. Each run is self-contained.
    output_dir.mkdir(mode=0o700)
    _publish(
        output_dir / "request.json",
        _json(
            {
                "protocol": "companies-house-history-v1",
                "target": asdict(target),
                "max_pages": max_pages,
            }
        ).encode(),
    )

    download = fetch if fetch is not None else _fetch
    next_url: str | None = f"{intake.COMPANY_HOST}/company/{target.entity_id}/filing-history"
    captures: list[PageReceipt] = []
    pages: dict[int, intake._HistoryPage] = {}
    decision = FilingDecision(target, "abstain", "missing_snapshot")
    status: AcquisitionStatus = "page_limit"
    error = None

    for request_number in range(1, max_pages + 1):
        url = next_url
        assert url is not None
        try:
            raw = download(url)
            if len(raw) > MAX_PAGE_BYTES:
                raise OSError("history page exceeded the supported size")
        except OSError as exc:
            status, error = "fetch_failed", str(exc)
            break

        name = f"page-{request_number:03d}"
        digest = hashlib.sha256(raw).hexdigest()
        receipt = PageReceipt(url, digest, name + ".html", len(raw))
        _publish(output_dir / receipt.file, raw)
        _publish(output_dir / (name + ".json"), _json(asdict(receipt)).encode())
        captures.append(receipt)

        snapshot = intake.Snapshot(receipt.url, receipt.sha256, raw)
        try:
            pages[request_number] = intake._company_page(snapshot, target.entity_id, request_number)
        except ValueError as exc:
            decision = FilingDecision(target, "abstain", "unverified_history")
            status, next_url, error = "unverified_history", None, str(exc)
            break

        decision, next_url = intake._company_history_decision(target, pages)
        if next_url is None:
            status = (
                "unverified_history"
                if decision.reason
                in {"incomplete_history", "inconsistent_pagination", "conflicting_record"}
                else "complete"
            )
            break

    result = HistoryAcquisition(status, request_number, tuple(captures), decision, next_url, error)
    _publish(output_dir / "result.json", _json(asdict(result)).encode())
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("company", help="exact company number, including leading zeroes")
    parser.add_argument("period", help="reporting year or exact period end (YYYY or YYYY-MM-DD)")
    parser.add_argument(
        "--output-dir", required=True, type=Path, help="new directory for pinned captures"
    )
    parser.add_argument("--max-pages", type=int, default=DEFAULT_MAX_PAGES)
    args = parser.parse_args()
    try:
        target = intake._target("companies-house", args.company, args.period)
        result = acquire_company_history(target, args.output_dir, max_pages=args.max_pages)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(_json(asdict(result)), end="")


if __name__ == "__main__":
    main()
