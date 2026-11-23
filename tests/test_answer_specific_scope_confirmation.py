"""Only matching blinded source evidence can activate a counterexample veto."""

import pytest

from bench import answer_specific_commitment_verification as verification
from bench import answer_specific_experiment_io as io
from bench import answer_specific_scope_confirmation as confirmation
from bench import answer_specific_source_audit as source
from tests.test_answer_specific_commitment_verification import finding, parent
from tests.test_answer_specific_review import cite, raw


def capture(request, reply):
    body = io._canonical(request)
    reply_bytes = raw(reply)
    return source.SourceReviewCapture(
        body, reply_bytes, io._capture_receipt(io._digest(body), reply_bytes)
    )


def source_reply(request, *, answer="abstain", basis="missing_fact", citations=None):
    return {
        "answer": answer,
        "basis": basis,
        "yes_means": "The member can borrow from the library in the reported situation.",
        "reason": "The cited policy and reported facts govern eligibility under the original question.",
        "evidence_ids": citations or [cite(request, "policy_text"), cite(request, "question")],
    }


@pytest.mark.parametrize("protocol", [verification.PROTOCOL, verification.PROTOCOL_V2])
@pytest.mark.parametrize(
    ("answer", "basis", "cited", "outcome", "reason"),
    [
        ("yes", "decisive", True, "yes", "source_agrees_with_candidate"),
        ("no", "decisive", True, "abstain", "independent_source_confirms"),
        ("abstain", "missing_fact", True, "abstain", "independent_source_confirms"),
        ("abstain", "ambiguous_target", True, "yes", "source_dependency_differs"),
        ("abstain", "missing_fact", False, "yes", "operative_clause_unconfirmed"),
    ],
)
def test_source_veto_requires_a_corroborated_operative_clause(
    answer, basis, cited, outcome, reason, protocol
):
    prediction = source.SourceReviewCapture(*parent())
    request = verification.prepare_verification(*parent(), protocol=protocol)
    verifier = capture(request, finding(request))
    probe = confirmation.prepare_scope_confirmation(request, source_id="c-" + "2" * 24)
    assert not {"candidate", "parent", "counterexample"} & probe.keys()
    decisions = source_reply(
        probe, answer=answer, basis=basis, citations=None if cited else [cite(probe, "question")]
    )
    score = confirmation.confirm_commitment(prediction, verifier, capture(probe, decisions))
    assert (score["answer"], score["reason"]) == (outcome, reason)


def test_unsupported_opposite_outcome_does_not_validate_a_different_witness():
    inputs = parent()
    request = verification.prepare_verification(*inputs)
    witness = finding(request)
    witness["counterexample"]["branches"][1]["outcome"] = "unresolved"
    probe = confirmation.prepare_scope_confirmation(request, source_id="c-" + "2" * 24)
    result = confirmation.confirm_commitment(
        source.SourceReviewCapture(*inputs),
        capture(request, witness),
        capture(probe, source_reply(probe, answer="no", basis="decisive")),
    )
    assert result["answer"] == "yes" and result["reason"] == "source_outcome_differs"


def test_no_review_and_existing_retention_leave_the_baseline_available():
    inputs = parent()
    first = source.SourceReviewCapture(*inputs)
    request = verification.prepare_verification(*inputs)
    witness = finding(request)
    without_review = confirmation.confirm_commitment(first, capture(request, witness))
    assert without_review["answer"] == "yes"
    assert without_review["reason"] == "source_review_unavailable"
    retain = capture(request, {**witness, "decision": "retain", "counterexample": None})
    result = confirmation.confirm_commitment(first, retain)
    assert result["answer"] == "yes" and result["reason"] == "verifier_retained"


@pytest.mark.parametrize("protocol", [verification.PROTOCOL, verification.PROTOCOL_V2])
def test_confirmation_rejects_foreign_first_response_and_nonblind_source_request(protocol):
    inputs = parent()
    first = source.SourceReviewCapture(*inputs)
    request = verification.prepare_verification(*inputs, protocol=protocol)
    verifier = capture(request, finding(request))
    assert request["public"]["id"] == "c-" + "1" * 24
    with pytest.raises(ValueError, match="distinct source-review identity"):
        confirmation.prepare_scope_confirmation(request, source_id=request["public"]["id"])
    probe = confirmation.prepare_scope_confirmation(request, source_id="c-" + "2" * 24)
    body = source_reply(probe)
    with pytest.raises(ValueError, match="blind original input"):
        confirmation.confirm_commitment(
            first, verifier, capture({**probe, "candidate": "yes"}, body)
        )
    # Even another valid capture with the same semantic answer has different bytes.
    new_raw = inputs[1] + b"\n"
    different = source.SourceReviewCapture(
        inputs[0], new_raw, io._capture_receipt(io._digest(inputs[0]), new_raw)
    )
    with pytest.raises(ValueError, match="different first prediction"):
        confirmation.confirm_commitment(different, verifier, capture(probe, body))


def test_results_cannot_be_rebound_after_source_capture():
    inputs = parent()
    request = verification.prepare_verification(*inputs)
    verifier = capture(request, finding(request))
    probe = confirmation.prepare_scope_confirmation(request, source_id="c-" + "2" * 24)
    examined = capture(probe, source_reply(probe))
    changed = source.SourceReviewCapture(
        examined.request_bytes, examined.raw_reply + b"\n", examined.trusted_receipt
    )
    with pytest.raises(ValueError, match="does not bind"):
        confirmation.confirm_commitment(source.SourceReviewCapture(*inputs), verifier, changed)
