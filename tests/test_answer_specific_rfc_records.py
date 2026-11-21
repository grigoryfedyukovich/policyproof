"""Pinned RFC index observations stay tied to the exact RFC and fields."""

import hashlib

import pytest

from bench.answer_specific_rfc_records import rfc_facts

NS = "https://www.rfc-editor.org/rfc-index"


def index(entries):
    return f'<rfc-index xmlns="{NS}">{entries}</rfc-index>'.encode()


def entry(fields, number=2):
    return f"<rfc-entry><doc-id>RFC{number}</doc-id>{fields}</rfc-entry>"


def facts(raw, **changes):
    selectors = {
        "snapshot_sha256": hashlib.sha256(raw).hexdigest(),
        "number": 2,
        "earliest_year": 2020,
        "scope": "the captured RFC Editor index",
    }
    return rfc_facts(raw, **(selectors | changes))


def replies(raw, **changes):
    return tuple(fact.reply for fact in facts(raw, **changes))


def test_uses_current_status_and_original_year_for_exact_rfc():
    raw = index(
        entry("<date><year>2021</year></date>", 20)
        + entry(
            "<date><month>January</month><year>2020</year></date>"
            "<updated-by><doc-id>RFC20</doc-id></updated-by>"
            "<publication-status>PROPOSED STANDARD</publication-status>"
            "<current-status>INTERNET STANDARD</current-status>"
        )
    )
    status, year = facts(raw)
    assert (status.reply, year.reply) == ("yes", "yes")
    assert [fact.field for fact in (status, year)] == [
        "current status",
        "original publication year",
    ]
    assert [fact.question for fact in (status, year)] == [
        "Is RFC 2's current status Internet Standard?",
        "Was RFC 2 published in 2020 or later?",
    ]
    for fact in (status, year):
        assert fact.kind == "RFC catalogue row"
        assert fact.subject == "RFC2"
        assert fact.scope == "the captured RFC Editor index"
        assert fact.snapshot_sha256 == hashlib.sha256(raw).hexdigest()
    assert replies(raw, earliest_year=2021) == ("yes", "no")


def test_known_nonstandard_status_is_no():
    raw = index(entry("<current-status>PROPOSED STANDARD</current-status>"))
    assert replies(raw) == ("no", "unknown")


@pytest.mark.parametrize(
    "rows",
    [
        entry("<current-status>INTERNET STANDARD</current-status>", 20),
        "<rfc-not-issued-entry><doc-id>RFC2</doc-id></rfc-not-issued-entry>",
        "<rfc-entry xmlns='urn:other'><doc-id>RFC2</doc-id></rfc-entry>",
        entry(
            "<other xmlns='urn:other'><current-status>INTERNET STANDARD</current-status></other>"
        ),
        entry("<publication-status>INTERNET STANDARD</publication-status>"),
        entry("<current-status>UNKNOWN</current-status><date><month>January</month></date>"),
    ],
)
def test_absence_and_explicit_unknown_never_become_negative_evidence(rows):
    assert replies(index(rows)) == ("unknown", "unknown")


@pytest.mark.parametrize(
    "rows,error",
    [
        (entry("") * 2, "duplicate RFC index entry"),
        (
            entry("") + "<rfc-not-issued-entry><doc-id>RFC2</doc-id></rfc-not-issued-entry>",
            "duplicate RFC index entry",
        ),
        (entry("<doc-id>RFC20</doc-id>"), "duplicate RFC index doc-id"),
        (entry("<current-status/>" * 2), "duplicate RFC index current-status"),
        (entry("<date/>" * 2), "duplicate RFC index date"),
        (entry("<date><year>2020</year><year>2019</year></date>"), "duplicate RFC index year"),
        (entry("<current-status>Internet Standard</current-status>"), "invalid RFC current status"),
        (entry("<current-status>INTERNET <b>STANDARD</b></current-status>"), "only text"),
        (entry("<date><year>2020.0</year></date>"), "invalid RFC publication year"),
    ],
)
def test_ambiguous_or_invalid_target_metadata_fails_closed(rows, error):
    with pytest.raises(ValueError, match=error):
        facts(index(rows))


@pytest.mark.parametrize("encoding", ["utf-8", "utf-16"])
def test_document_type_declarations_are_rejected_before_entity_use(encoding):
    document = (
        '<!DOCTYPE rfc-index [<!ENTITY status "INTERNET STANDARD">]>'
        + index(entry("<current-status>&status;</current-status>")).decode()
    )
    with pytest.raises(ValueError, match="document type declaration"):
        facts(document.encode(encoding))


@pytest.mark.parametrize("raw", [b"<rfc-index/>", b"<rfc-index", b"<!DOCTYPE rfc-index>junk"])
def test_malformed_or_foreign_index_is_rejected(raw):
    with pytest.raises(ValueError):
        facts(raw)


def test_source_hash_is_verified_before_xml_parsing():
    with pytest.raises(ValueError, match="hash|digest|SHA"):
        facts(b"not an index", snapshot_sha256="0" * 64)


@pytest.mark.parametrize(
    "changes", [{"number": True}, {"number": 0}, {"earliest_year": "2020"}, {"scope": " "}]
)
def test_invalid_selectors_are_rejected(changes):
    with pytest.raises(ValueError):
        facts(index(entry("")), **changes)
