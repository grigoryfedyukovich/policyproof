"""Check exact GOV.UK publication scope, cutoffs and supplemental citations."""

from datetime import datetime, timedelta

import pytest

from bench import answer_specific_experiment_io as io
from bench import answer_specific_govuk_publications as govuk
from bench import answer_specific_source_audit as source

PUBLICATION = govuk.Publication(
    "/government/publications/room-reservations/staff-approvals",
    "01234567-89ab-cdef-0123-456789abcdef",
)
ONE = "<p>The report records one approved reservation for the west room.</p>"
TWO = "<p>The countersignature is recorded on a separate form.</p>"
BODY = f"{ONE}\n{TWO}"
FIRST = "2025-06-01T08:00:00+01:00"
MAJOR = "2025-06-05T17:00:00+01:00"
STORED = "2025-06-06T12:00:00+01:00"
LATEST = datetime.fromisoformat(STORED)
CASE = {
    "id": "c-123456789abcdef012345678",
    "question": "Is the west room reservation approved?",
    "policy_text": "The appointments ledger lists this reservation as received.",
    "scenario": "The request names the west room.",
}


def snapshot(**overrides):
    return io._canonical(
        {
            "base_path": PUBLICATION.path,
            "content_id": PUBLICATION.content_id,
            "locale": "en",
            "schema_name": "html_publication",
            "document_type": "html_publication",
            "title": "Staff approvals report",
            "withdrawn_notice": {},
            "first_published_at": FIRST,
            "public_updated_at": MAJOR,
            "updated_at": STORED,
            "details": {"body": BODY},
            **overrides,
        }
    )


def read(raw, **options):
    return govuk.read_body(raw, PUBLICATION, snapshot_sha256=io._digest(raw), **options)


def test_latest_body_requires_its_store_timestamp_even_after_the_last_major_update():
    raw = snapshot()
    assert govuk.read_body(raw, PUBLICATION, snapshot_sha256=io._digest(raw)).text == BODY
    assert read(raw, as_of=LATEST).store_updated_at == LATEST
    assert read(raw, as_of=datetime.fromisoformat("2025-06-06T11:00:00Z")).text == BODY
    assert read(raw, as_of=LATEST - timedelta(microseconds=1)) is None
    assert read(raw, as_of=datetime.fromisoformat(MAJOR)) is None
    with pytest.raises(ValueError, match="cutoff must include a timezone"):
        read(raw, as_of=datetime(2025, 6, 6))
    with pytest.raises(ValueError, match="SHA-256 pin"):
        govuk.read_body(raw, PUBLICATION, snapshot_sha256="0" * 64)


@pytest.mark.parametrize(
    "altered",
    [
        {"base_path": PUBLICATION.path + "-other"},
        {"content_id": "01234567-89ab-cdef-0123-456789abcdee"},
        {"locale": "cy"},
        {"document_type": "research", "schema_name": "publication"},
        {"withdrawn_notice": False},
        {"first_published_at": "2025-06-08T08:00:00Z"},
        {"updated_at": "2025-06-06"},
        {"updated_at": None},
        {"updated_at": "2025-06-01T08:00:00Z"},
        {"details": []},
        {"details": {"body": 17}},
    ],
)
def test_wrong_identity_or_malformed_publication_metadata_fails_closed(altered):
    with pytest.raises(ValueError):
        read(snapshot(**altered))


@pytest.mark.parametrize(
    "altered", [{"withdrawn_notice": {"explanation": "withdrawn"}}, {"details": {}}]
)
def test_withdrawn_or_empty_body_is_unavailable(altered):
    assert read(snapshot(**altered)) is None


def capture(request, citation, answer="yes"):
    request_bytes = io._canonical(request)
    reply = io._canonical(
        {
            "answer": answer,
            "basis": "decisive" if answer != "abstain" else "missing_rule",
            "yes_means": "The west room reservation is approved.",
            "reason": "This is a test response.",
            "evidence_ids": [citation],
        }
    )
    receipt = io._capture_receipt(io._digest(request_bytes), reply)
    return source.SourceReviewCapture(request_bytes, reply, receipt)


def test_source_review_retains_the_question_and_requires_exact_body_citation():
    raw = snapshot()
    args = {"snapshot_sha256": io._digest(raw), "spans": ((0, len(ONE)),), "as_of": LATEST}
    request = govuk.prepare_review(CASE, raw, PUBLICATION, **args)
    assert PUBLICATION.content_url == f"https://www.gov.uk/api/content{PUBLICATION.path}"
    source.verify_source_review_request(request)
    assert request["public"]["question"] == CASE["question"]
    assert request["public"]["scenario"] == CASE["scenario"]
    policy = request["public"]["policy_text"]
    assert policy.startswith(CASE["policy_text"]) and ONE in policy and TWO not in policy
    assert io._digest(raw) in policy
    citations = request["citation_catalog"]
    body = next(row["citation_id"] for row in citations if "one approved" in row["quote"])
    header = next(row["citation_id"] for row in citations if "Content ID" in row["quote"])
    result = govuk.check_review(CASE, raw, PUBLICATION, capture(request, body), **args)
    assert result["answer"] == "yes" and result["assessment"] is None
    with pytest.raises(ValueError, match="must cite a publication body passage"):
        govuk.check_review(CASE, raw, PUBLICATION, capture(request, header), **args)
    result = govuk.check_review(CASE, raw, PUBLICATION, capture(request, header, "abstain"), **args)
    assert result["answer"] == "abstain"
    with pytest.raises(ValueError, match="another publication, excerpt or case"):
        govuk.check_review(
            CASE,
            raw,
            PUBLICATION,
            capture(request, body),
            **{**args, "spans": ((len(ONE) + 1, len(BODY)),)},
        )
    assert (
        govuk.prepare_review(
            CASE, raw, PUBLICATION, **{**args, "as_of": LATEST - timedelta(days=1)}
        )
        is None
    )


@pytest.mark.parametrize("spans", [(), ((0, 0),), ((0, len(BODY) + 1),), ((0, 7), (6, 10))])
def test_source_review_cannot_select_absent_or_overlapping_passages(spans):
    raw = snapshot()
    with pytest.raises(ValueError, match="passage"):
        govuk.prepare_review(CASE, raw, PUBLICATION, snapshot_sha256=io._digest(raw), spans=spans)


@pytest.mark.parametrize(
    "passage",
    ['data-marker="approvals"', "<h2>", "<!-- an approval -->", "draftStatus", "&nbsp;"],
)
def test_html_markup_and_comments_cannot_supply_publication_evidence(passage):
    body = (
        '<h2>Report</h2><p data-marker="approvals">&nbsp;</p>'
        "\n<!-- an approval -->\n<script>draftStatus</script>\n"
        "<p>The application was approved.</p>"
    )
    raw = snapshot(details={"body": body})
    start = body.index(passage)
    with pytest.raises(ValueError, match="must contain publication body text"):
        govuk.prepare_review(
            CASE,
            raw,
            PUBLICATION,
            snapshot_sha256=io._digest(raw),
            spans=((start, start + len(passage)),),
        )


def test_only_textual_citations_inside_a_valid_html_passage_count():
    body = '<p data-marker="statement">\nThe approved reservation was issued.\n</p>'
    raw = snapshot(details={"body": body})
    args = {"snapshot_sha256": io._digest(raw), "spans": ((0, len(body)),)}
    request = govuk.prepare_review(CASE, raw, PUBLICATION, **args)
    markup = next(
        r["citation_id"] for r in request["citation_catalog"] if r["quote"] == body.splitlines()[0]
    )
    words = next(
        r["citation_id"]
        for r in request["citation_catalog"]
        if "approved reservation was issued" in r["quote"]
    )
    with pytest.raises(ValueError, match="must cite a publication body passage"):
        govuk.check_review(CASE, raw, PUBLICATION, capture(request, markup), **args)
    assert (
        govuk.check_review(CASE, raw, PUBLICATION, capture(request, words), **args)["answer"]
        == "yes"
    )


def test_hidden_body_text_stays_out_of_selected_passages_with_nested_tags():
    hidden = '<div hidden><div><br>&#65; refund was approved.</div></div>'
    visible = '<p>Normal processing applies.</p>'
    body = hidden + visible
    raw = snapshot(details={"body": body})
    options = {"snapshot_sha256": io._digest(raw)}
    with pytest.raises(ValueError, match="must contain publication body text"):
        govuk.prepare_review(CASE, raw, PUBLICATION, spans=((0, len(hidden)),), **options)
    with pytest.raises(ValueError, match="exclude hidden publication text"):
        govuk.prepare_review(CASE, raw, PUBLICATION, spans=((0, len(body)),), **options)
    request = govuk.prepare_review(CASE, raw, PUBLICATION, spans=((len(hidden), len(body)),), **options)
    assert visible in request["public"]["policy_text"]
    assert "refund was approved" not in request["public"]["policy_text"]


def test_source_spans_preserve_visible_character_references_without_rewriting_them():
    body = "<p>&#65;&#80;&#80;&#82;&#79;&#86;&#69;&#68;</p>"
    raw = snapshot(details={"body": body})
    args = {"snapshot_sha256": io._digest(raw), "spans": ((0, len(body)),)}
    request = govuk.prepare_review(CASE, raw, PUBLICATION, **args)
    citation = next(r["citation_id"] for r in request["citation_catalog"] if r["quote"] == body)
    assert (
        govuk.check_review(CASE, raw, PUBLICATION, capture(request, citation), **args)["answer"]
        == "yes"
    )


def test_changed_publication_body_revalidates_the_same_words_at_new_offsets():
    original = "<p>approved</p>"
    raw = snapshot(details={"body": original})
    args = {"snapshot_sha256": io._digest(raw), "spans": ((3, 11),)}
    prepared = govuk.prepare_review(CASE, raw, PUBLICATION, **args)
    assert prepared == govuk.prepare_review(CASE, raw, PUBLICATION, **args)

    updated = '<p a="approved">pending</p>'
    raw = snapshot(details={"body": updated})
    start = updated.index("approved")
    with pytest.raises(ValueError, match="must contain publication body text"):
        govuk.prepare_review(
            CASE,
            raw,
            PUBLICATION,
            snapshot_sha256=io._digest(raw),
            spans=((start, start + len("approved")),),
        )


def test_detailed_guide_binds_the_document_type_and_snapshot_date():
    guide = govuk.Publication("/guidance/staff-approvals", PUBLICATION.content_id, "detailed_guide")
    raw = snapshot(base_path=guide.path, document_type="detailed_guide", schema_name="detailed_guide")
    assert govuk.read_body(raw, guide, snapshot_sha256=io._digest(raw), as_of=LATEST).text == BODY
    assert govuk.read_body(raw, guide, snapshot_sha256=io._digest(raw), as_of=LATEST - timedelta(days=1)) is None
    with pytest.raises(ValueError, match="outside the requested"):
        read(raw)


def test_guide_chapter_binds_its_own_body_and_rejects_cross_chapter_replay():
    first = govuk.Publication("/staff-approvals", PUBLICATION.content_id, "guide", "first")
    second = govuk.Publication(first.path, first.content_id, "guide", "second")
    parts = [{"slug": c.chapter, "title": "Shared title", "body": ONE} for c in (first, second)]
    raw = snapshot(base_path=first.path, document_type="guide", schema_name="guide", details={"parts": parts})
    args = {"snapshot_sha256": io._digest(raw), "spans": ((0, len(ONE)),), "as_of": LATEST}
    request = govuk.prepare_review(CASE, raw, first, **args)
    assert govuk.read_body(raw, first, snapshot_sha256=io._digest(raw)).text == ONE
    assert govuk.read_body(raw, first, snapshot_sha256=io._digest(raw), as_of=LATEST - timedelta(days=1)) is None
    assert first.content_url == "https://www.gov.uk/api/content/staff-approvals"
    assert "Source https://www.gov.uk/staff-approvals/first" in request["public"]["policy_text"]
    citation = next(row["citation_id"] for row in request["citation_catalog"] if row["quote"] == ONE)
    assert govuk.check_review(CASE, raw, first, capture(request, citation), **args)["answer"] == "yes"
    with pytest.raises(ValueError, match="another publication"):
        govuk.check_review(CASE, raw, second, capture(request, citation), **args)
    missing = govuk.Publication(first.path, first.content_id, "guide", "missing")
    assert govuk.read_body(raw, missing, snapshot_sha256=io._digest(raw)) is None
    duplicate = snapshot(base_path=first.path, document_type="guide", schema_name="guide",
                         details={"parts": [parts[0], parts[0]]})
    with pytest.raises(ValueError, match="unique"):
        govuk.read_body(duplicate, first, snapshot_sha256=io._digest(duplicate))
