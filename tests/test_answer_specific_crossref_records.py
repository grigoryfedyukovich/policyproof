"""Crossref facts preserve the exact DOI and captured field semantics."""

import hashlib
import json

import pytest

from bench.answer_specific_crossref_records import work_facts

DOI = "10.1234/ISSUE.A/1"
SCOPE = "the captured Crossref record for 10.1234/issue.a/1"


def work(**fields):
    return {"DOI": DOI, **fields}


def snapshot(*rows, **envelope):
    return json.dumps(
        {"status": "ok", "message-type": "work-list", "message": {"items": rows}, **envelope}
    ).encode()


def facts(raw, **changes):
    selectors = {"snapshot_sha256": hashlib.sha256(raw).hexdigest(), "doi": DOI, "scope": SCOPE}
    return work_facts(raw, **(selectors | changes))


def replies(raw, **changes):
    return tuple(fact.reply for fact in facts(raw, **changes))


def test_exact_doi_and_inclusive_threshold():
    selected = work(
        **{
            "type": "journal-article",
            "license": [{"URL": "https://publisher.example/restricted#terms"}],
            "is-referenced-by-count": 5,
        }
    )
    other = {"DOI": DOI + "0", "type": "book", "license": [], "is-referenced-by-count": 50}
    raw = snapshot(other, selected)
    results = facts(raw, doi="10.1234/issue.A/1")
    assert tuple(f.reply for f in results) == ("yes", "yes", "yes")
    assert [f.field for f in results] == ["type", "license", "is-referenced-by-count"]
    for fact in results:
        assert fact.kind == "Crossref work record"
        assert fact.subject == "10.1234/issue.a/1"
        assert fact.scope == SCOPE
        assert fact.subject in fact.question
        assert fact.snapshot_sha256 == hashlib.sha256(raw).hexdigest()
    assert replies(raw, minimum_references=6) == ("yes", "yes", "no")
    assert replies(raw, doi=DOI + "0") == ("no", "no", "yes")
    assert replies(raw, doi=DOI + "1") == ("unknown", "unknown", "unknown")


def test_exact_work_envelope():
    raw = snapshot(**{"message-type": "work", "message": work(type="JOURNAL-ARTICLE")})
    assert replies(raw) == ("yes", "unknown", "unknown")
    assert replies(raw, doi=DOI + "1") == ("unknown", "unknown", "unknown")


@pytest.mark.parametrize(
    "fields,expected",
    [
        ({}, ("unknown", "unknown", "unknown")),
        ({"type": None, "license": None, "is-referenced-by-count": None}, ("unknown",) * 3),
        ({"type": "N/A", "license": [], "is-referenced-by-count": 0}, ("unknown", "no", "no")),
        ({"type": "book", "license": [{"URL": None}]}, ("no", "no", "unknown")),
        ({"type": "", "license": [{}]}, ("unknown", "no", "unknown")),
    ],
)
def test_unavailable_fields_are_distinct_from_observed_negative_fields(fields, expected):
    assert replies(snapshot(work(**fields))) == expected


@pytest.mark.parametrize(
    "url,expected",
    [
        ("HTTP://publisher.example/a%20b#terms", "yes"),
        ("https://[2001:db8::1]:443/license", "yes"),
        ("https://例.example/license", "yes"),
        ("ftp://publisher.example/license", "no"),
        ("//publisher.example/license", "no"),
        ("https:///license", "no"),
        ("https://", "no"),
        ("https://.:443/license", "no"),
        ("https://invalid host/license", "no"),
        ("https://publisher.example:invalid/license", "no"),
        ("https://publisher.example:99999/license", "no"),
        ("https://[2001:db8::1]garbage/license", "no"),
        ("https://publisher.example/raw space", "no"),
        ("https://publisher.example/bad%escape%", "no"),
        (" https://publisher.example/license", "no"),
    ],
)
def test_license_requires_a_valid_absolute_http_url(url, expected):
    assert replies(snapshot(work(license=[{"URL": url}])))[1] == expected


def test_at_least_one_valid_recorded_url_suffices():
    raw = snapshot(work(license=[{"URL": "https://"}, {"URL": "https://example.com/license"}]))
    assert replies(raw) == ("unknown", "yes", "unknown")


@pytest.mark.parametrize(
    "fields,error",
    [
        ({"type": False}, "work type"),
        ({"license": "https://example.com/license"}, "license must be an array"),
        ({"license": [False]}, "license entries"),
        ({"license": [{"URL": True}]}, "license URL"),
        ({"is-referenced-by-count": True}, "cited-by count"),
        ({"is-referenced-by-count": "5"}, "cited-by count"),
        ({"is-referenced-by-count": 5.0}, "cited-by count"),
        ({"is-referenced-by-count": -1}, "cited-by count"),
    ],
)
def test_malformed_record_fields_are_rejected(fields, error):
    with pytest.raises(ValueError, match=error):
        facts(snapshot(work(**fields)))


def test_casefolded_duplicate_dois_are_ambiguous():
    with pytest.raises(ValueError, match="ambiguous Crossref DOI"):
        facts(snapshot(work(type="journal-article"), {"DOI": DOI.lower(), "type": "book"}))


@pytest.mark.parametrize(
    "raw,changes,error",
    [
        (snapshot(work()), {"doi": " https://doi.org/10.1234/issue.a/1"}, "exact DOI"),
        (snapshot(work()), {"scope": " "}, "nonempty scope"),
        (snapshot(work()), {"minimum_references": True}, "threshold"),
        (snapshot(work()), {"minimum_references": -1}, "threshold"),
        (snapshot(work()), {"snapshot_sha256": "0" * 64}, "snapshot"),
        (snapshot(work(), status="failed"), {}, "successful Crossref response"),
        (snapshot({"type": "journal-article"}), {}, "exact DOI"),
        (snapshot(**{"message-type": "member"}), {}, "work or work-list"),
    ],
)
def test_invalid_source_or_selector_fails_closed(raw, changes, error):
    with pytest.raises(ValueError, match=error):
        facts(raw, **changes)
