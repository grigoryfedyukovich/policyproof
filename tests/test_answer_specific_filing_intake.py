from __future__ import annotations

import hashlib
import io
import json
import subprocess
import sys
from dataclasses import asdict
from datetime import date
from zipfile import ZipFile

import pytest

from bench import answer_specific_company_history as history
from bench import answer_specific_filing_intake as intake
from bench import answer_specific_filing_records as filings

COMPANY = "01234567"
CHARITY = "1234567"
HISTORY = f"{intake.COMPANY_HOST}/company/{COMPANY}/filing-history"
COMPANY_TARGET = filings.FilingTarget("companies-house", COMPANY, 2023)
CHARITY_TARGET = filings.FilingTarget("charity-commission", CHARITY, 2023)
HEADER = (
    "registered_charity_number\tfin_period_end_date\tdate_annual_return_received\t"
    "date_accounts_received\treporting_due_date\tsuppression_ind\n"
)


def snapshot(url, raw):
    return intake.Snapshot(url, hashlib.sha256(raw).hexdigest(), raw)


def charity(*rows):
    raw = io.BytesIO()
    with ZipFile(raw, "w") as archive:
        archive.writestr(intake.CHARITY_MEMBER, HEADER + "\n".join(rows))
    return snapshot(intake.CHARITY_URL, raw.getvalue())


def document(number=COMPANY, id_="original"):
    return f"/company/{number}/filing-history/{id_}/document?format=pdf"


def company(*rows, url=HISTORY, printed=COMPANY, next_page=None):
    lines = [
        "<html>",
        f'<p id="company-number"> Company number <strong>{printed}</strong></p>',
        '<table id="fhTable">',
        "<tr>" + "".join(f"<th>{h}</th>" for h in intake.COMPANY_HEADER) + "</tr>",
    ]
    lines.extend(
        f"<tr><td>{filed}</td><td>{kind}</td><td>{description}</td>"
        f'<td><a href="{link}">View PDF</a></td></tr>'
        for filed, kind, description, link in rows
    )
    lines.append("</table>")
    if next_page:
        lines.append(f'<a href="{next_page}">Next</a>')
    return snapshot(url, "".join(lines).encode())


def test_end_to_end_batch_uses_each_registry_window_and_returns_provenance():
    # Accounts receipt is late; the annual return was received by its deadline.
    ccew = charity("1234567\t2023-04-30\t2024-02-29\t2024-03-30\t2024-02-29\tFalse")
    # An April month end rolls to January 31, including a filing on that day.
    ch = company(("31 Jan 2024", "AA", "Accounts made up to 30 April 2023", document()))
    a, b = intake.evaluate([CHARITY_TARGET, COMPANY_TARGET], [ccew, ch])
    assert (a.answer, a.deadline) == ("yes", date(2024, 2, 29))
    assert (b.answer, b.deadline) == ("yes", date(2024, 1, 31))
    for result, source in ((a, ccew), (b, ch)):
        assert result.record.entity_id == result.target.entity_id
        assert (result.record.source.url, result.record.source.snapshot_sha256) == (
            source.url,
            source.sha256,
        )
    assert a.record.source.locator.endswith(".txt:2")
    assert b.record.source.locator.endswith("/filing-history/original/document")


@pytest.mark.parametrize(
    ("annual", "due", "suppressed", "reason"),
    [
        ("", "2024-02-29", "False", "missing_or_invalid_dates"),
        ("2024-02-28", "2024-02-29", "True", "missing_or_invalid_dates"),
        ("2024-02-28", "2024-03-31", "False", "unverified_standard_deadline"),
        ("2023-02-28", "2024-02-29", "False", "missing_or_invalid_dates"),
    ],
)
def test_charity_requires_its_own_receipt_and_verified_deadline(annual, due, suppressed, reason):
    source = charity(f"1234567\t2023-04-30\t{annual}\t2024-02-28\t{due}\t{suppressed}")
    (result,) = intake.evaluate([CHARITY_TARGET], [source])
    assert (result.answer, result.reason) == ("abstain", reason)


def test_multiple_periods_are_unresolved_until_exact_target_selected():
    source = charity(
        "1234567\t2023-02-28\t2023-12-29\t\t2023-12-28\tFalse",
        "1234567\t2023-04-30\t2024-02-27\t\t2024-02-29\tFalse",
    )
    exact = filings.FilingTarget("charity-commission", CHARITY, date(2023, 2, 28))
    broad, narrow = intake.evaluate([CHARITY_TARGET, exact], [source])
    assert (broad.answer, broad.reason) == ("abstain", "ambiguous_records")
    assert narrow.answer == "no"


def test_company_rejects_wrong_document_wrong_period_and_amended_record():
    source = company(
        ("3 Feb 2024", "AA", "Amended accounts made up to 30 April 2023", document(id_="amend")),
        (
            "2 Feb 2024",
            "CS01",
            "Confirmation statement made on 1 February 2024",
            document(id_="cs"),
        ),
        ("1 Feb 2024", "AA", "Accounts made up to 31 December 2022", document(id_="previous")),
    )
    (result,) = intake.evaluate([COMPANY_TARGET], [source])
    assert (result.answer, result.reason) == ("abstain", "missing_record")


def test_company_rejects_divergent_source_identity_and_wrong_document_owner():
    good_row = ("31 Jan 2024", "AA", "Accounts made up to 30 April 2023", document())
    wrong_page = company(good_row, printed="01234568")
    wrong_document = company((*good_row[:3], document(number="01234568")))
    (a,) = intake.evaluate([COMPANY_TARGET], [wrong_page])
    (b,) = intake.evaluate([COMPANY_TARGET], [wrong_document])
    assert (a.answer, a.reason) == ("abstain", "unverified_history")
    assert (b.answer, b.reason) == ("abstain", "missing_or_invalid_dates")


def test_company_requires_history_through_target_or_end_of_listing():
    original = ("1 Feb 2024", "AA", "Accounts made up to 30 April 2023", document())
    first = company(original, next_page="?page=2")
    (incomplete,) = intake.evaluate([COMPANY_TARGET], [first])
    second = company(
        original,
        (
            "1 Nov 2022",
            "CS01",
            "Confirmation statement made on 30 October 2022",
            document(id_="old"),
        ),
        url=HISTORY + "?page=2",
        next_page="?page=3",
    )
    (complete,) = intake.evaluate([COMPANY_TARGET], [second, first])
    assert (incomplete.answer, incomplete.reason) == ("abstain", "incomplete_history")
    assert complete.answer == "no"


def test_company_distinguishes_same_document_overlap_from_two_originals_or_conflict():
    desc = "Accounts made up to 30 April 2023"
    first = company(("2 Feb 2024", "AA", desc, document()), next_page="?page=2")
    other = company(("1 Feb 2024", "AA", desc, document(id_="other")), url=HISTORY + "?page=2")
    conflict = company(("1 Feb 2024", "AA", desc, document()), url=HISTORY + "?page=2")
    (a,) = intake.evaluate([COMPANY_TARGET], [first, other])
    (b,) = intake.evaluate([COMPANY_TARGET], [first, conflict])
    assert (a.answer, a.reason) == ("abstain", "ambiguous_records")
    assert (b.answer, b.reason) == ("abstain", "conflicting_record")


def test_untrusted_snapshot_and_missing_snapshot_are_distinct():
    with pytest.raises(ValueError, match="digest"):
        intake.evaluate([COMPANY_TARGET], [intake.Snapshot(HISTORY, "0" * 64, b"html")])
    with pytest.raises(ValueError, match="unsupported registry snapshot URL"):
        intake.evaluate([CHARITY_TARGET], [snapshot("https://irrelevant.example/", b"")])
    (decision,) = intake.evaluate([COMPANY_TARGET], [])
    assert (decision.answer, decision.reason) == ("abstain", "missing_snapshot")


def test_offline_cli_keeps_exact_period_and_pinned_source(tmp_path):
    raw = company(("1 Feb 2024", "AA", "Accounts made up to 30 April 2023", document()))
    file = tmp_path / "history.html"
    file.write_bytes(raw.raw)
    response = subprocess.run(
        [
            sys.executable,
            "-m",
            "bench.answer_specific_filing_intake",
            "--target",
            "companies-house",
            COMPANY,
            "2023-04-30",
            "--snapshot",
            HISTORY,
            raw.sha256,
            str(file),
        ],
        check=True,
        capture_output=True,
    )
    (row,) = json.loads(response.stdout)
    assert row["answer"] == "no"
    assert row["target"]["period"] == "2023-04-30"
    assert row["record"]["source"]["snapshot_sha256"] == raw.sha256


def test_acquisition_uses_published_next_and_replays_pinned_receipts(tmp_path, monkeypatch, capsys):
    original = ("1 Feb 2024", "AA", "Accounts made up to 30 April 2023", document())
    first = company(original, next_page="?page=2")
    second = company(
        original,
        ("2 Nov 2022", "CS01", "Confirmation statement", document(id_="old")),
        url=HISTORY + "?page=2",
        next_page="?page=3",
    )
    pages = {p.url: p.raw for p in (first, second)}
    calls = []

    def fetch(url):
        calls.append(url)
        return pages[url]

    monkeypatch.setattr(history, "_fetch", fetch)
    run = tmp_path / "capture"
    monkeypatch.setattr(sys, "argv", ["company-history", COMPANY, "2023", "--output-dir", str(run)])
    history.main()
    outcome = json.loads(capsys.readouterr().out)
    assert outcome == json.loads((run / "result.json").read_bytes())
    assert outcome["status"] == "complete"
    assert outcome["decision"]["answer"] == "no"
    assert outcome["next_url"] is None
    assert calls == [first.url, second.url]
    for page_number, capture in enumerate(outcome["captures"], 1):
        assert capture == json.loads((run / f"page-{page_number:03d}.json").read_bytes())
        assert hashlib.sha256((run / capture["file"]).read_bytes()).hexdigest() == capture["sha256"]
    pinned = [
        intake.Snapshot(c["url"], c["sha256"], (run / c["file"]).read_bytes())
        for c in outcome["captures"]
    ]
    assert (
        json.loads(history._json(asdict(intake.evaluate([COMPANY_TARGET], pinned)[0])))
        == (outcome["decision"])
    )


def test_acquisition_separates_budget_from_transport_failure_and_missing_record(tmp_path):
    first = company(next_page="?page=2")
    calls = []

    def fetch(url):
        calls.append(url)
        if url == HISTORY:
            return first.raw
        raise TimeoutError("test timeout")

    limited = history.acquire_company_history(
        COMPANY_TARGET, tmp_path / "limit", max_pages=1, fetch=fetch
    )
    assert (limited.status, limited.requests, limited.decision.reason) == (
        "page_limit",
        1,
        "incomplete_history",
    )
    assert limited.next_url == HISTORY + "?page=2"
    assert calls == [HISTORY]
    calls.clear()
    failed = history.acquire_company_history(COMPANY_TARGET, tmp_path / "failure", fetch=fetch)
    assert (failed.status, failed.requests, failed.decision.reason) == (
        "fetch_failed",
        2,
        "incomplete_history",
    )
    assert len(failed.captures) == 1
    assert failed.next_url == HISTORY + "?page=2"
    assert calls == [HISTORY, HISTORY + "?page=2"]
    absent = history.acquire_company_history(
        COMPANY_TARGET, tmp_path / "absent", fetch=lambda _: company().raw
    )
    assert (absent.status, absent.requests, absent.decision.reason) == (
        "complete",
        1,
        "missing_record",
    )
    assert absent.next_url is None


@pytest.mark.parametrize("next_url", ["https://example.com/page", "?page=3"])
def test_acquisition_rejects_invalid_explicit_next_page(tmp_path, next_url):
    original = ("3 Feb 2024", "AA", "Original accounts made up to 30 April 2023", document())
    raw = company(original).raw + f'<a id="next-page" href="{next_url}">Next</a>'.encode()
    calls = []

    def fetch(url):
        calls.append(url)
        return raw

    result = history.acquire_company_history(COMPANY_TARGET, tmp_path / "invalid", fetch=fetch)
    assert (result.status, result.decision.answer, result.next_url) == (
        "unverified_history",
        "abstain",
        None,
    )
    assert calls == [HISTORY]
    assert len(result.captures) == 1
    assert intake.evaluate([COMPANY_TARGET], [snapshot(HISTORY, raw)])[0] == result.decision


def test_acquisition_retains_original_capture_and_rejects_duplicate_run_directory(tmp_path):
    def fetch(url):
        assert url == HISTORY
        return company().raw

    folder = tmp_path / "run"
    first = history.acquire_company_history(COMPANY_TARGET, folder, fetch=fetch)
    saved = (folder / "result.json").read_bytes()
    with pytest.raises(FileExistsError):
        history.acquire_company_history(
            COMPANY_TARGET, folder, fetch=lambda _: pytest.fail("fetch")
        )
    assert json.loads(saved)["captures"][0]["sha256"] == first.captures[0].sha256
    assert (folder / "result.json").read_bytes() == saved


def test_acquisition_rejects_other_registries_before_fetch(tmp_path):
    with pytest.raises(ValueError, match="Companies House target"):
        history.acquire_company_history(CHARITY_TARGET, tmp_path / "wrong")
    assert not (tmp_path / "wrong").exists()
