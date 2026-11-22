"""Qualify exact ICO notice cross-checks against the linked ruling."""

from dataclasses import replace
from datetime import date
from io import BytesIO

import pytest
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from bench import answer_specific_experiment_io as io
from bench import answer_specific_ico_records as ico
from bench import answer_specific_source_audit as source

CASE = ico.NoticeSection(
    "IC-123456-A1B2",
    date(2026, 9, 25),
    "FOI 22",
    "https://ico.org.uk/action-weve-taken/decision-notices/2026/09/ic-123456-a1b2/",
)
ATTACHMENT = "/media2/data13/ic-123456-a1b2.pdf"
RULING_URL = "https://ico.org.uk" + ATTACHMENT
FINDING = "The Commissioner rejected the authority's reliance on section 22."
REVIEW_ID = "c-" + "a" * 24


def ruling(*lines):
    writer = PdfWriter()
    page = writer.add_blank_page(width=612, height=792)
    name = NameObject
    page[name("/Resources")] = DictionaryObject(
        {
            name("/Font"): DictionaryObject(
                {
                    name("/F1"): DictionaryObject(
                        {
                            name("/Type"): name("/Font"),
                            name("/Subtype"): name("/Type1"),
                            name("/BaseFont"): name("/Helvetica"),
                        }
                    )
                }
            )
        }
    )
    operations = ["BT /F1 11 Tf 72 720 Td"]
    for line in lines:
        literal = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        operations.append(f"({literal}) Tj 0 -14 Td")
    operations.append("ET")
    content = DecodedStreamObject()
    content.set_data("\n".join(operations).encode())
    page[name("/Contents")] = content
    out = BytesIO()
    writer.write(out)
    return out.getvalue()


def capture(*, reference=CASE.notice_id, day="25 September 2026", body=FINDING, tags="FOI 22: Upheld"):
    html = (
        f'<meta property="og:url" content="{CASE.url}">'
        '<span>Date</span><strong>25 September 2026</strong>'
        f'<span>Decision(s)</span><strong>{tags}</strong>'
        f'<further-Reading x-href="{ATTACHMENT}"></further-Reading>'
    ).encode()
    pdf = ruling(f"Reference: {reference}", f"Date: {day}", "Decision", body)
    return ico.NoticeCapture(html, io._digest(html), pdf, io._digest(pdf), RULING_URL)


def reviews(evidence, *, answer="yes", body_citation=True, scope="full_question", target=CASE):
    request = ico.prepare_ruling_review(target, evidence, review_id=REVIEW_ID)
    assert request is not None
    assert "Upheld" not in request["public"]["policy_text"]
    quote = "reliance on section 22" if body_citation else "Ruling SHA-256"
    citations = [
        entry["citation_id"]
        for entry in request["citation_catalog"]
        if entry["source"] == "policy_text" and quote in entry["quote"]
    ]
    assert citations
    packet = io._canonical(request)
    raw = io._canonical(
        {
            "answer": answer,
            "basis": "decisive",
            "yes_means": target.question,
            "reason": FINDING,
            "evidence_ids": citations,
        }
    )
    receipt = io._capture_receipt(io._digest(packet), raw)
    opinion = source.ScopeAssessment(
        request_sha256=receipt["request_sha256"],
        raw_sha256=receipt["raw_sha256"],
        scope=scope,
        reason="Operator evaluated the original section finding.",
        evidence_ids=citations,
    )
    return source.SourceReviewCapture(packet, raw, receipt), opinion


def test_matching_publisher_tag_and_finding_require_exact_first_reply_and_reviewed_scope():
    inputs = capture()
    result = ico.inspect_evidence(CASE, inputs)
    assert (result.state, result.tag_answer) == ("eligible", "yes")
    assert (
        ico.corroborate_disposition(CASE, inputs, review_id=REVIEW_ID).status
        == "ruling_review_missing"
    )
    review, scope = reviews(inputs)
    checked = ico.corroborate_disposition(
        CASE, inputs, review_id=REVIEW_ID, review=review, scope=scope
    )
    assert checked == ico.NoticeDisposition("yes", "corroborated")
    with pytest.raises(ValueError, match="different notice"):
        ico.corroborate_disposition(
            CASE, inputs, review_id="c-" + "b" * 24, review=review, scope=scope
        )
    with pytest.raises(ValueError, match="different first response"):
        ico.corroborate_disposition(
            CASE,
            inputs,
            review_id=REVIEW_ID,
            review=review,
            scope=scope.model_copy(update={"raw_sha256": "a" * 64}),
        )


@pytest.mark.parametrize(
    ("changes", "state"),
    [
        ({"reference": "IC-123456-A1B3"}, "notice_identity_conflict"),
        ({"day": "25 September 2025"}, "decision_date_conflict"),
        ({"body": "The Commissioner rejected reliance on section 21."}, "ruling_section_unmatched"),
        ({"tags": "FOI 22: Partly upheld"}, "partly_upheld"),
        ({"tags": "FOI 21: Upheld"}, "section_unlisted"),
    ],
)
def test_conflicting_section_or_publication_metadata_cannot_release(changes, state):
    inputs = capture(**changes)
    assert ico.prepare_ruling_review(CASE, inputs, review_id="unused") is None
    assert ico.corroborate_disposition(CASE, inputs, review_id="unused") == ico.NoticeDisposition(
        "abstain", state
    )


def test_nested_provision_and_unrelated_regime_cannot_match_section_tag():
    inputs = capture(tags="FOI 40(5)(a): Not upheld", body="Section 40(5A) applies.")
    target = replace(CASE, section="FOI 40(5)(a)")
    assert ico.inspect_evidence(target, inputs).state == "ruling_section_unmatched"


def test_letter_case_in_the_pdf_reference_does_not_change_notice_identity():
    inputs = capture(reference="ic-123456-A1B2")
    assert ico.inspect_evidence(CASE, inputs).state == "eligible"


def test_partial_findings_require_explicit_scope_and_scope_bound_ruling_review():
    inputs = capture(
        tags="FOI 22: Partly upheld",
        body=FINDING + " This finding covered the first item. The exemption covered the second.",
    )
    any_part = replace(CASE, disposition_scope="any_part")
    entire = replace(CASE, disposition_scope="entire")
    assert ico.inspect_evidence(CASE, inputs).state == "partly_upheld"
    assert ico.inspect_evidence(any_part, inputs).tag_answer == "yes"
    assert ico.inspect_evidence(entire, inputs).tag_answer == "no"
    review, scope = reviews(inputs, target=any_part)
    assert ico.corroborate_disposition(
        any_part, inputs, review_id=REVIEW_ID, review=review, scope=scope
    ) == ico.NoticeDisposition("yes", "corroborated")
    with pytest.raises(ValueError, match="different notice, section or snapshot"):
        ico.corroborate_disposition(
            entire, inputs, review_id=REVIEW_ID, review=review, scope=scope
        )
    inputs = capture(tags="EIR 22: Upheld")
    target = replace(CASE, section="EIR 22")
    assert ico.inspect_evidence(target, inputs).state == "ruling_section_unmatched"


def test_publisher_link_and_capture_digests_cannot_be_swapped():
    inputs = capture()
    with pytest.raises(ValueError, match="ruling URL"):
        ico.inspect_evidence(CASE, replace(inputs, ruling_url=RULING_URL + "?copy"))
    with pytest.raises(ValueError, match="SHA-256 pin"):
        ico.inspect_evidence(CASE, replace(inputs, ruling_sha256="0" * 64))
    with pytest.raises(ValueError, match="SHA-256 pin"):
        ico.inspect_evidence(CASE, replace(inputs, detail=inputs.detail + b" "))


def test_review_must_agree_on_direction_and_cite_the_ruling_body():
    inputs = capture()
    review, scope = reviews(inputs, answer="no")
    result = ico.corroborate_disposition(
        CASE, inputs, review_id=REVIEW_ID, review=review, scope=scope
    )
    assert result == ico.NoticeDisposition("abstain", "ruling_tag_conflict")
    review, scope = reviews(inputs, body_citation=False)
    with pytest.raises(ValueError, match="cite the ruling body"):
        ico.corroborate_disposition(
            CASE, inputs, review_id=REVIEW_ID, review=review, scope=scope
        )
