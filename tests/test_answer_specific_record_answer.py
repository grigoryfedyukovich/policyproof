"""The optional record-answer profile binds the actual input to its capture."""

from copy import deepcopy
from dataclasses import replace
from datetime import date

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


@pytest.fixture
def dated_sources():
    request = "Original filing. Noël asked on November 1. Unselected material."
    reply = "The department received the request. As of October 31 it had ordered no audit."
    start = request.index("Noël")
    request_bytes, reply_bytes = request.encode(), reply.encode()
    return (
        record.DatedSourceText(
            "first-request",
            date(2024, 11, 1),
            request_bytes,
            io._digest(request_bytes),
            ((start, start + len("Noël asked on November 1.")),),
        ),
        record.DatedSourceText(
            "agency-reply",
            date(2024, 12, 1),
            reply_bytes,
            io._digest(reply_bytes),
            ((reply.index("As of"), len(reply)),),
        ),
    )


def test_paired_source_case_keeps_literal_question_and_binds_role_and_excerpts(dated_sources):
    request, reply = dated_sources
    actual, stamp = record.prepare_paired_record_case(
        PUBLIC, original_request=request, official_reply=reply
    )
    assert actual["question"] == PUBLIC["question"]
    assert actual["scenario"] == (
        "Original request (2024-11-01)\nNoël asked on November 1.\n\nSeparate case context\n"
        + PUBLIC["scenario"]
    )
    assert actual["policy_text"] == (
        PUBLIC["policy_text"]
        + "\n\nOfficial reply (2024-12-01)\nAs of October 31 it had ordered no audit."
    )
    sealed = qa.prepare_prediction(actual, source_snapshot_identity=stamp)
    qa.verify_prediction_request(sealed)
    assert sealed["public"] == actual and sealed["source_snapshot_identity"] == stamp
    raw, stdin = record.prepare_record_answer(actual)
    assert qa._strict(raw)["public"] == actual and stdin.endswith(raw)
    revised, revised_stamp = record.prepare_paired_record_case(
        PUBLIC,
        original_request=request,
        official_reply=replace(reply, document_date=date(2024, 12, 2)),
    )
    assert revised["question"] == PUBLIC["question"]
    assert (revised, revised_stamp) != (actual, stamp)


def test_paired_source_case_rejects_unbound_excerpts_or_wrong_order(dated_sources):
    request, reply = dated_sources
    for changed, error in (
        (replace(reply, text_sha256="0" * 64), "SHA-256"),
        (replace(reply, spans=((True, 5),)), "out of bounds"),
        (replace(reply, spans=((0, 5_000),)), "out of bounds"),
        (replace(reply, spans=()), "at least one"),
        (replace(reply, document_id=request.document_id), "distinct document identities"),
        (replace(reply, document_date=date(2024, 10, 1)), "precedes"),
    ):
        with pytest.raises(ValueError, match=error):
            record.prepare_paired_record_case(
                PUBLIC, original_request=request, official_reply=changed
            )


@pytest.fixture
def applicant_supplements():
    earlier_text = b"The two names represented accounts of the same organization from the start."
    new_text = b"For the proposed transfer, we will now require a second approval."
    return (
        record.DatedSourceText(
            "earlier-fact",
            date(2024, 11, 10),
            earlier_text,
            io._digest(earlier_text),
            ((0, len(earlier_text)),),
        ),
        record.DatedSourceText(
            "new-commitment",
            date(2024, 11, 21),
            new_text,
            io._digest(new_text),
            ((0, len(new_text)),),
        ),
    )


def test_paired_source_case_separately_binds_applicant_supplements(
    dated_sources, applicant_supplements
):
    request, reply = dated_sources
    base, base_stamp = record.prepare_paired_record_case(
        PUBLIC, original_request=request, official_reply=reply
    )
    actual, stamp = record.prepare_paired_record_case(
        PUBLIC,
        original_request=request,
        official_reply=reply,
        applicant_supplements=applicant_supplements,
    )
    assert actual["question"] == base["question"]
    assert actual["scenario"] == base["scenario"]
    earlier, newer = applicant_supplements
    assert actual["policy_text"] == (
        PUBLIC["policy_text"]
        + "\n\nApplicant supplement (2024-11-10)\n"
        + earlier.text.decode()
        + "\n\nApplicant supplement (2024-11-21)\n"
        + newer.text.decode()
        + "\n\nOfficial reply (2024-12-01)\nAs of October 31 it had ordered no audit."
    )
    assert stamp != base_stamp
    same_words_new_source, new_stamp = record.prepare_paired_record_case(
        PUBLIC,
        original_request=request,
        official_reply=reply,
        applicant_supplements=(replace(earlier, document_id="another-source"), newer),
    )
    assert same_words_new_source == actual
    assert new_stamp != stamp
    _, new_date_stamp = record.prepare_paired_record_case(
        PUBLIC,
        original_request=request,
        official_reply=reply,
        applicant_supplements=(replace(earlier, document_date=request.document_date), newer),
    )
    assert new_date_stamp != stamp
    unchanged, unchanged_stamp = record.prepare_paired_record_case(
        PUBLIC, original_request=request, official_reply=reply, applicant_supplements=()
    )
    assert (unchanged, unchanged_stamp) == (base, base_stamp)


def test_paired_source_case_rejects_invalid_supplement_bindings(
    dated_sources, applicant_supplements
):
    request, reply = dated_sources
    earlier, newer = applicant_supplements
    for items, error in (
        ((replace(earlier, document_id=request.document_id),), "distinct document identities"),
        ((replace(earlier, document_id=reply.document_id),), "distinct document identities"),
        ((earlier, earlier), "distinct document identities"),
        ((replace(earlier, document_date=date(2024, 10, 31)),), "between"),
        ((replace(earlier, document_date=date(2024, 12, 2)),), "between"),
        ((replace(earlier, text=earlier.text + b" altered"),), "SHA-256"),
        ((newer, earlier), "chronological"),
    ):
        with pytest.raises(ValueError, match=error):
            record.prepare_paired_record_case(
                PUBLIC, original_request=request, official_reply=reply, applicant_supplements=items
            )


def test_predecision_record_keeps_independent_facts_on_the_context_side(dated_sources):
    original, reply = dated_sources
    prior = replace(reply, document_id="earlier-audit-register", document_date=date(2024, 10, 31))
    actual, stamp = record.prepare_predecision_record_case(
        PUBLIC, original_request=original, case_records=(prior,)
    )
    assert actual["question"] == PUBLIC["question"]
    assert actual["policy_text"] == PUBLIC["policy_text"]
    assert actual["scenario"] == (
        "Original request (2024-11-01)\nNoël asked on November 1.\n\nSeparate case context\n"
        + PUBLIC["scenario"]
        + "\n\nFirst-party factual record (2024-10-31)\nAs of October 31 it had ordered no audit."
    )
    sealed = qa.prepare_prediction(actual, source_snapshot_identity=stamp)
    qa.verify_prediction_request(sealed)
    assert sealed["source_snapshot_identity"] == stamp
    prior_quote = "As of October 31 it had ordered no audit."
    assert {row["source"] for row in sealed["citation_catalog"] if prior_quote in row["quote"]} == {
        "scenario"
    }
    identical_text, different_stamp = record.prepare_predecision_record_case(
        PUBLIC,
        original_request=original,
        case_records=(replace(prior, document_id="second-record"),),
    )
    assert actual == identical_text
    assert stamp != different_stamp


def test_predecision_record_rejects_later_unpinned_and_duplicate_sources(dated_sources):
    original, later = dated_sources
    prior = replace(later, document_date=original.document_date)
    record.prepare_predecision_record_case(PUBLIC, original_request=original, case_records=(prior,))
    for case_records, error in (
        ((later,), "after the original request"),
        ((replace(prior, text=prior.text + b" added"),), "SHA-256"),
        ((replace(prior, document_id=original.document_id),), "distinct document identities"),
        ((prior, prior), "distinct document identities"),
    ):
        with pytest.raises(ValueError, match=error):
            record.prepare_predecision_record_case(
                PUBLIC, original_request=original, case_records=case_records
            )


def test_dated_policy_case_binds_operating_window_and_exact_rule_text():
    text = "Current rules. The form requires a written decision. Omit this unrelated paragraph."
    statement = "The form requires a written decision."
    start = text.index(statement)
    source_text = record.DatedSourceText(
        "Exact Form Standard",
        date(2024, 2, 1),
        text.encode(),
        io._digest(text.encode()),
        ((start, start + len(statement)),),
    )
    rule = record.DatedPolicyText(source_text, date(2024, 4, 1), date(2025, 4, 1))
    cut = date(2024, 4, 1)
    result, stamp = record.prepare_dated_policy_case(PUBLIC, operative_on=cut, rules=(rule,))
    assert result["question"] == PUBLIC["question"] and result["scenario"] == PUBLIC["scenario"]
    assert result["policy_text"].endswith(statement)
    assert "Exact Form Standard" in result["policy_text"]
    assert "unrelated" not in result["policy_text"]
    assert record.prepare_dated_policy_case(PUBLIC, operative_on=cut, rules=(rule,)) == (
        result,
        stamp,
    )
    sealed = qa.prepare_prediction(result, source_snapshot_identity=stamp)
    qa.verify_prediction_request(sealed)
    assert any(
        statement in x["quote"] and x["source"] == "policy_text" for x in sealed["citation_catalog"]
    )
    changed, changed_stamp = record.prepare_dated_policy_case(
        PUBLIC, operative_on=date(2024, 4, 2), rules=(rule,)
    )
    assert (changed, changed_stamp) != (result, stamp)


def test_dated_policy_case_rejects_stale_future_and_foreign_rules():
    text = b"The filing period is 20 days."
    source_text = record.DatedSourceText(
        "Filing Standard",
        date(2023, 2, 1),
        text,
        io._digest(text),
        ((0, len(text)),),
    )
    cut = date(2024, 4, 1)
    rule = record.DatedPolicyText(source_text, date(2024, 3, 1))
    for rules, error in (
        ((replace(rule, effective_until=cut),), "outside its effective period"),
        ((replace(rule, effective_from=date(2024, 4, 2)),), "outside its effective period"),
        ((replace(rule, effective_until=rule.effective_from),), "invalid effective period"),
        (
            (replace(rule, source=replace(source_text, document_date=date(2024, 4, 2))),),
            "published after",
        ),
        ((replace(rule, source=replace(source_text, text=b"different")),), "SHA-256"),
        ((rule, replace(rule, effective_from=cut)), "distinct document identities"),
    ):
        with pytest.raises(ValueError, match=error):
            record.prepare_dated_policy_case(PUBLIC, operative_on=cut, rules=rules)
