"""Exercise official written-reply identity, document structure and signed dates."""

from dataclasses import replace
from datetime import date
from hashlib import sha256
from io import BytesIO
from xml.sax.saxutils import escape
from zipfile import ZipFile

import pytest

from bench import answer_specific_europarl_records as ep

QUESTION = ep.EuropeanWrittenQuestion(
    "E-10-2025-000020", date(2025, 1, 2), "Can local councils apply?"
)
NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def capture(url, paragraphs, *, raw_first=False, footnotes="", mirror=False):
    stream = BytesIO()
    paragraphs = [
        paragraph
        if raw_first and i == 0
        else f"<w:p><w:r><w:t>{escape(paragraph)}</w:t></w:r></w:p>"
        for i, paragraph in enumerate(paragraphs)
    ]
    with ZipFile(stream, "w") as document:
        document.writestr(
            "word/document.xml",
            f'<w:document xmlns:w="{NS}"><w:body>{"".join(paragraphs)}</w:body></w:document>',
        )
        if footnotes:
            document.writestr(
                "word/footnotes.xml", f'<w:footnotes xmlns:w="{NS}">{footnotes}</w:footnotes>'
            )
    raw = stream.getvalue()
    return ep.EuropeanDocumentCapture(
        url,
        url.replace(ep._DISTRIBUTION, ep._MIRROR, 1) if mirror else url,
        raw,
        sha256(raw).hexdigest(),
    )


def original(
    *, ref=QUESTION.document_reference, submitted="2.1.2025", recipient="to the Commission"
):
    return capture(
        QUESTION.question_url,
        [
            f"Question for written answer {ref}/rev.1",
            recipient,
            "1. Can local councils apply?",
            f"Submitted: {submitted}",
        ],
    )


def test_grouped_reply_keeps_signed_date_and_footnote_text():
    raw_header = (
        "<w:p><w:r><w:t>ENE-000019/2025E-000020/2025</w:t>"
        "<w:br/><w:t>Answer given by Officer</w:t></w:r></w:p>"
    )
    answer = capture(
        QUESTION.answer_url,
        [
            raw_header,
            "on behalf of the Commission",
            "(2.3.2025)",
            "Councils can apply.",
        ],
        raw_first=True,
        mirror=True,
        footnotes=('<w:footnote w:id="1"><w:p><w:r><w:t>Article 4</w:t></w:r></w:p></w:footnote>'),
    )
    record = ep.read_written_reply(QUESTION, original=original(), answer=answer)
    assert record.signed_on == date(2025, 3, 2)
    assert record.question_references == ("E-000019/2025", "E-000020/2025")
    assert record.paragraphs == ("Councils can apply.",)
    assert record.footnotes == ("[1] Article 4",)


@pytest.mark.parametrize(
    "header",
    [
        "ENE-000019/2025",
        "ENE-000020/2024",
        "ENE-000020/2025E-000020/2025",
        "ENE-000019/2025 cites E-000020/2025",
    ],
)
def test_only_explicit_written_reply_group_membership_qualifies(header):
    answer = capture(
        QUESTION.answer_url,
        [
            header,
            "Answer given by Officer (2.3.2025)",
            "See also E-000020/2025.",
        ],
    )
    with pytest.raises(ValueError, match="outside the European Parliament answer header"):
        ep.read_written_reply(QUESTION, original=original(), answer=answer)


def test_council_format_requires_its_own_recipient_bound_dated_heading():
    answer = capture(QUESTION.answer_url, ["EN", "E-000020/2025", "Reply", "(2.3.2025)", "Yes."])
    council = original(recipient="to the Council")
    verified = ep.read_written_reply(QUESTION, original=council, answer=answer)
    assert verified.signer is None
    assert verified.paragraphs == ("Yes.",)
    with pytest.raises(ValueError, match="exact written-answer heading"):
        ep.read_written_reply(QUESTION, original=original(), answer=answer)


def test_wrong_document_route_bytes_question_text_or_date_are_rejected():
    answer = capture(
        QUESTION.answer_url, ["ENE-000020/2025 Answer given by Officer (2.3.2025)", "Yes."]
    )
    for bad in (
        replace(answer, effective_url=answer.effective_url + "?other=1"),
        replace(answer, requested_url=QUESTION.question_url),
        replace(answer, sha256="0" * 64),
    ):
        with pytest.raises(ValueError):
            ep.read_written_reply(QUESTION, original=original(), answer=bad)
    for bad in (original(ref="E-000019/2025"), original(submitted="3.1.2025")):
        with pytest.raises(ValueError):
            ep.read_written_reply(QUESTION, original=bad, answer=answer)
    with pytest.raises(ValueError, match="question unit is absent"):
        ep.read_written_reply(
            replace(QUESTION, question_unit="Are councils approved?"),
            original=original(),
            answer=answer,
        )
    early = capture(
        QUESTION.answer_url, ["ENE-000020/2025 Answer given by Officer (1.1.2025)", "Yes."]
    )
    with pytest.raises(ValueError, match="predates"):
        ep.read_written_reply(QUESTION, original=original(), answer=early)
