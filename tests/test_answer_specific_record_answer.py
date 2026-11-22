"""The optional record-answer profile binds the actual input to its capture."""

from copy import deepcopy

import pytest

from bench import answer_specific_experiment_io as io
from bench import answer_specific_policy_qa_v1 as qa
from bench import answer_specific_record_answer as record
from bench import answer_specific_source_audit as source

PUBLIC = {
    "id": "c-1234567890abcdef12345678",
    "question": "Had the department ordered an audit by November 1?",
    "policy_text": "The department had not commissioned an audit as of December 1.",
    "scenario": "Publication date of the question: November 1.",
}


def test_profile_preserves_the_existing_source_contract_and_distinct_exact_input():
    raw, stdin = record.prepare_record_answer(PUBLIC)
    assert raw == io._canonical(source.prepare_source_review(PUBLIC))
    assert stdin == record.PREFIX + raw
    source.verify_source_review_request(qa._strict(raw))


def test_reply_binds_the_full_profile_response_and_observed_capture(tmp_path):
    raw, stdin = record.prepare_record_answer(PUBLIC)
    reply = io._canonical(
        {
            "answer": "no",
            "basis": "decisive",
            "yes_means": "An audit was commissioned by November 1.",
            "reason": "The department confirmed no audit as of the later date.",
            "evidence_ids": ["c003"],
        }
    )
    directory = tmp_path / ("j-" + io._digest(raw)[:24])
    directory.mkdir()
    (directory / "request.json").write_bytes(raw)
    receipt = io.capture_reply(directory, io._digest(raw), reply)
    assert record.validate_record_answer(raw, stdin, reply, trusted_receipt=receipt).answer == "no"

    dated_raw, dated_stdin = record.prepare_record_answer(
        PUBLIC, protocol=record.DATE_BOUND_PROTOCOL
    )
    assert dated_raw == raw
    assert dated_stdin == record.PREFIX + record.DATE_BOUND_GUIDANCE + b"\n" + raw
    assert (
        record.validate_record_answer(
            raw, dated_stdin, reply, trusted_receipt=receipt, protocol=record.DATE_BOUND_PROTOCOL
        ).answer
        == "no"
    )
    for changed in (raw, b"Other instructions.\n" + raw):
        with pytest.raises(ValueError, match="exact evidence-only"):
            record.validate_record_answer(raw, changed, reply, trusted_receipt=receipt)
    with pytest.raises(ValueError, match="exact evidence-only"):
        record.validate_record_answer(raw, dated_stdin, reply, trusted_receipt=receipt)

    altered = deepcopy(receipt)
    altered["raw_sha256"] = "f" * 64
    with pytest.raises(ValueError):
        record.validate_record_answer(raw, stdin, reply, trusted_receipt=altered)
