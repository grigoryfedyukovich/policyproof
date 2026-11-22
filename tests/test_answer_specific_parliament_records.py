"""Verify exact parliamentary question identity and publication editions."""

from dataclasses import replace
from datetime import date, datetime
from hashlib import sha256
from json import dumps

import pytest

from bench import answer_specific_experiment_io as io
from bench import answer_specific_parliament_records as parliament
from bench import answer_specific_review_v3 as review
from bench import answer_specific_source_audit as source

QUESTION = parliament.WrittenQuestion(
    "Commons",
    date(2025, 6, 4),
    "12345",
    "To ask the Minister whether stage A completed and who signed the notice.",
)
ORIGINAL = "<p>Stage A completed. The published record does not identify who signed.</p>"
REVISED = "<p>Stage A did not complete. The earlier answer used a different notice.</p>"


def detail(**fields):
    return dumps(
        {
            "links": [],
            "value": {
                "house": QUESTION.house,
                "dateTabled": "2025-06-04T00:00:00",
                "uin": QUESTION.uin,
                "questionText": QUESTION.text,
                "isWithdrawn": False,
                "answerIsHolding": False,
                "answerIsCorrection": False,
                "dateAnswered": "2025-06-18T00:00:00",
                "dateAnswerCorrected": None,
                "answeringBodyName": "Cabinet Office",
                "answerText": ORIGINAL,
                **fields,
            },
        }
    ).encode()


def lookup(raw, *, question=QUESTION, as_of=None):
    return parliament.read_answer(
        raw, question, snapshot_sha256=sha256(raw).hexdigest(), as_of=as_of
    )


def test_original_answer_stays_bound_to_full_question_and_exact_bytes():
    raw = detail()
    assert lookup(raw) == parliament.WrittenAnswer(
        "Cabinet Office", date(2025, 6, 18), ORIGINAL, False
    )
    assert lookup(raw, as_of=date(2025, 6, 4)) is None
    assert lookup(raw, as_of=date(2025, 6, 18)).text == ORIGINAL
    with pytest.raises(ValueError, match="SHA-256 pin"):
        parliament.read_answer(raw, QUESTION, snapshot_sha256="0" * 64)


@pytest.mark.parametrize(
    "fields",
    [
        {"house": "Lords"},
        {"uin": "12344"},
        {"dateTabled": "2025-06-05T00:00:00"},
        {"dateTabled": None},
        {"questionText": "To ask the Minister whether stage A completed"},
    ],
)
def test_same_group_answer_cannot_cross_question_identity(fields):
    with pytest.raises(ValueError, match="different question"):
        lookup(detail(**fields))


@pytest.mark.parametrize(
    "fields",
    [
        {"isWithdrawn": True},
        {"answerIsHolding": True},
        {"dateAnswered": None},
        {"answerText": None},
        {"answerText": "  "},
    ],
)
def test_missing_or_interim_reply_is_unavailable(fields):
    assert lookup(detail(**fields)) is None


def test_exact_unanswered_publisher_record_can_have_null_reply_flags():
    raw = detail(dateAnswered=None, answerText=None, answerIsHolding=None, answerIsCorrection=None)
    result = parliament.inspect_answer(raw, QUESTION, snapshot_sha256=sha256(raw).hexdigest())
    assert result == parliament.AnswerAvailability("unanswered")
    assert lookup(raw) is None


@pytest.mark.parametrize("flag", ["answerIsHolding", "answerIsCorrection"])
def test_published_reply_requires_definite_edition_flags(flag):
    with pytest.raises(ValueError, match=f"requires a Boolean {flag}"):
        lookup(detail(**{flag: None}))


@pytest.mark.parametrize(
    ("fields", "cutoff", "status"),
    [
        ({"isWithdrawn": True}, None, "withdrawn"),
        ({"answerIsHolding": True}, None, "interim"),
        ({}, date(2025, 6, 17), "before_publication"),
        ({"answerText": None}, None, "missing_text"),
        (
            {"answerIsCorrection": True, "dateAnswerCorrected": "2025-06-19"},
            date(2025, 6, 18),
            "missing_original_edition",
        ),
        (
            {"answerIsCorrection": True, "dateAnswerCorrected": "2025-06-18", "answerText": None},
            date(2025, 6, 18),
            "missing_text",
        ),
    ],
)
def test_reply_diagnostic_keeps_nonbinary_availability_reasons_separate(fields, cutoff, status):
    raw = detail(**fields)
    result = parliament.inspect_answer(
        raw, QUESTION, snapshot_sha256=sha256(raw).hexdigest(), as_of=cutoff
    )
    assert result == parliament.AnswerAvailability(status)
    assert lookup(raw, as_of=cutoff) is None


def test_corrected_answer_uses_only_the_edition_available_at_cutoff():
    raw = detail(
        answerIsCorrection=True,
        dateAnswerCorrected="2025-06-19T00:00:00",
        answerText=REVISED,
        originalAnswerText=ORIGINAL,
    )
    assert lookup(raw, as_of=date(2025, 6, 18)) == parliament.WrittenAnswer(
        "Cabinet Office", date(2025, 6, 18), ORIGINAL, False
    )
    corrected = parliament.WrittenAnswer("Cabinet Office", date(2025, 6, 19), REVISED, True)
    assert lookup(raw, as_of=date(2025, 6, 19)) == corrected == lookup(raw)
    without_earlier = detail(
        answerIsCorrection=True, dateAnswerCorrected="2025-06-19", answerText=REVISED
    )
    assert lookup(without_earlier, as_of=date(2025, 6, 18)) is None


@pytest.mark.parametrize(
    "fields",
    [
        {"answerIsHolding": 0},
        {"answerIsCorrection": True},
        {"answerIsCorrection": False, "dateAnswerCorrected": "2025-06-19"},
        {"answerIsCorrection": True, "dateAnswerCorrected": "2025-06-17"},
        {"dateAnswered": "2025-06-03"},
        {"dateAnswered": "2025-06-18invalid"},
        {"answerText": True},
        {"answeringBodyName": "  "},
    ],
)
def test_malformed_detail_does_not_admit_an_answer(fields):
    with pytest.raises(ValueError):
        lookup(detail(**fields))


def test_exact_lords_format_and_calendar_dates():
    lords = replace(QUESTION, house="Lords", uin="HL123")
    assert lords.url.endswith("/2025-06-04/HL123")
    assert lookup(detail(house="Lords", uin="HL123"), question=lords).text == ORIGINAL
    with pytest.raises(ValueError, match="UIN"):
        replace(QUESTION, uin="HL123")
    with pytest.raises(ValueError, match="calendar date"):
        lookup(detail(), as_of=datetime(2025, 6, 18))


def test_review_preserves_original_text_and_cites_only_selected_edition():
    public = {
        "id": "c-123456789abcdef012345678",
        "question": QUESTION.text,
        "policy_text": "The archive records completion and signatures separately.",
        "scenario": "Use the notice asked about in the parliamentary question.",
    }
    raw = detail(
        answerIsCorrection=True,
        dateAnswerCorrected="2025-06-19",
        answerText=REVISED,
        originalAnswerText=ORIGINAL,
    )
    pin = sha256(raw).hexdigest()
    request = parliament.prepare_review(
        public, QUESTION, raw, snapshot_sha256=pin, as_of=date(2025, 6, 18)
    )
    source.verify_source_review_request(request)
    assert request["public"]["question"] == public["question"]
    assert request["public"]["scenario"] == public["scenario"]
    evidence = request["public"]["policy_text"]
    assert evidence.startswith(public["policy_text"] + "\n\n")
    assert all(text in evidence for text in (ORIGINAL, QUESTION.url, pin, "2025-06-18"))
    assert REVISED not in evidence
    assert "2025-06-19" not in evidence
    assert (
        parliament.prepare_review(
            public, QUESTION, raw, snapshot_sha256=pin, as_of=date(2025, 6, 4)
        )
        is None
    )
    with pytest.raises(ValueError, match="complete written question"):
        parliament.prepare_review(
            {**public, "question": "Did stage A complete?"}, QUESTION, raw, snapshot_sha256=pin
        )


@pytest.fixture
def written_proposal():
    public = {
        "id": "c-123456789abcdef012345678",
        "question": QUESTION.text,
        "policy_text": "The archive records completion and signatures separately.",
        "scenario": "Use the notice asked about in the parliamentary question.",
    }
    capture = detail(
        answerIsCorrection=True,
        dateAnswerCorrected="2025-06-19",
        originalAnswerText=ORIGINAL,
        answerText=REVISED,
    )
    args = {"snapshot_sha256": io._digest(capture), "as_of": date(2025, 6, 18)}
    request = parliament.prepare_proposal(public, QUESTION, capture, **args)
    assert request is not None
    return public, capture, args, request


def proposal_reply(request, answer, *, cite_body):
    def cite(text):
        return next(
            entry["citation_id"] for entry in request["citation_catalog"] if text in entry["quote"]
        )

    header, passage = cite(QUESTION.url), cite(ORIGINAL)
    return {
        "answer": answer,
        "interpretation": {
            "yes_means": "The requested actions both happened.",
            "answer_mode": "fact",
            "quantifier": "individual",
            "time": "At the time specified by the question.",
            "scope": "The exact published question.",
            "evidence_ids": [passage],
        },
        "grounds": [
            {"kind": "source_rule", "claim": "The publication metadata.", "evidence_ids": [header]},
            {"kind": "source_rule", "claim": "The published statement.", "evidence_ids": [passage]},
        ],
        "decisive_ground_indices": [int(cite_body)] if answer != "abstain" else [],
        "rationale": "Test fixture for the answer-body support check.",
    }


def check_proposal(fixture, value, **overrides):
    public, capture, args, request = fixture
    request_bytes = io._canonical(request)
    reply_bytes = io._canonical(value)
    receipt = io._capture_receipt(io._digest(request_bytes), reply_bytes)
    kwargs = {
        **args,
        "request_bytes": request_bytes,
        "reply_bytes": reply_bytes,
        "trusted_receipt": receipt,
        **overrides,
    }
    return parliament.check_proposal(public, QUESTION, capture, **kwargs)


@pytest.mark.parametrize("answer", ["yes", "no", "abstain"])
def test_written_proposal_uses_original_question_and_reviewable_edition(written_proposal, answer):
    public, capture, args, request = written_proposal
    reference = parliament.prepare_review(public, QUESTION, capture, **args)
    assert request["public"] == reference["public"]
    assert request["citation_catalog"] == reference["citation_catalog"]
    assert request["public"]["question"] == QUESTION.text
    assert ORIGINAL in request["public"]["policy_text"]
    assert REVISED not in request["public"]["policy_text"]
    body_ground = answer != "abstain"
    result = check_proposal(
        written_proposal, proposal_reply(request, answer, cite_body=body_ground)
    )
    assert result["status"] == "valid"
    assert result["proposal"]["answer"] == answer
    if body_ground:
        challenge = review.prepare_challenge(request, result)
        review.verify_challenge_request(challenge)
        checked = review.validate_challenge(challenge, b'{"issues":[],"blocker_assessments":[]}')
        assert review.reduce_answer(result, checked)["empirical_answer"] == answer


@pytest.mark.parametrize("answer", ["yes", "no"])
def test_header_or_unused_body_citation_cannot_license_written_proposal(written_proposal, answer):
    *_, request = written_proposal
    with pytest.raises(ValueError, match="must cite the written answer body in its support"):
        check_proposal(written_proposal, proposal_reply(request, answer, cite_body=False))


def test_written_proposal_rejects_foreign_first_reply_and_unavailable_edition(written_proposal):
    public, capture, args, request = written_proposal
    reply = proposal_reply(request, "yes", cite_body=True)
    with pytest.raises(ValueError, match="bind the request and reply bytes"):
        check_proposal(written_proposal, reply, reply_bytes=b"{}")
    with pytest.raises(ValueError, match="different question or written answer edition"):
        check_proposal(written_proposal, reply, as_of=date(2025, 6, 19))
    prior = {**args, "as_of": date(2025, 6, 4)}
    assert parliament.prepare_proposal(public, QUESTION, capture, **prior) is None
    with pytest.raises(ValueError, match="no written answer edition available"):
        check_proposal(written_proposal, reply, **prior)


def test_binary_review_needs_answer_body_and_matches_exact_edition():
    public = {
        "id": "c-123456789abcdef012345678",
        "question": QUESTION.text,
        "policy_text": "The archive records completion and signatures separately.",
        "scenario": "Use the notice asked about in the parliamentary question.",
    }
    raw = detail(
        answerIsCorrection=True,
        dateAnswerCorrected="2025-06-19",
        answerText=REVISED,
        originalAnswerText=ORIGINAL,
    )
    pin = sha256(raw).hexdigest()
    prior = date(2025, 6, 18)
    request = parliament.prepare_review(public, QUESTION, raw, snapshot_sha256=pin, as_of=prior)
    header = next(row["citation_id"] for row in request["citation_catalog"] if pin in row["quote"])
    body = next(
        row["citation_id"] for row in request["citation_catalog"] if ORIGINAL in row["quote"]
    )

    def capture(answer, citations):
        reply = io._canonical(
            {
                "answer": answer,
                "yes_means": "The source resolves the requested case.",
                "basis": "missing_rule" if answer == "abstain" else "decisive",
                "reason": "Test fixture for citation admission.",
                "evidence_ids": citations,
            }
        )
        raw_request = io._canonical(request)
        receipt = io._capture_receipt(io._digest(raw_request), reply)
        return source.SourceReviewCapture(raw_request, reply, receipt)

    with pytest.raises(ValueError, match="must cite the written answer body"):
        parliament.check_review(
            public, QUESTION, raw, capture("yes", [header]), snapshot_sha256=pin, as_of=prior
        )
    allowed = capture("yes", [body])
    assert (
        parliament.check_review(public, QUESTION, raw, allowed, snapshot_sha256=pin, as_of=prior)[
            "answer"
        ]
        == "yes"
    )
    assert (
        parliament.check_review(
            public, QUESTION, raw, capture("abstain", [header]), snapshot_sha256=pin, as_of=prior
        )["answer"]
        == "abstain"
    )
    with pytest.raises(ValueError, match="different question or written answer edition"):
        parliament.check_review(public, QUESTION, raw, allowed, snapshot_sha256=pin)
