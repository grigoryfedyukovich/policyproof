"""Second source reviews hold their own identity, evidence and outcome."""

import pytest

from bench import answer_specific_commitment_verification as verification
from bench import answer_specific_scope_confirmation as confirmation
from bench import answer_specific_scope_consensus as consensus
from bench import answer_specific_source_audit as source
from tests.test_answer_specific_commitment_verification import finding, parent
from tests.test_answer_specific_review import cite
from tests.test_answer_specific_scope_confirmation import capture, source_reply


@pytest.fixture
def proposed_veto():
    inputs = parent()
    prediction = source.SourceReviewCapture(*inputs)
    request = verification.prepare_verification(*inputs)
    verifier = capture(request, finding(request))
    first_request = confirmation.prepare_scope_confirmation(request, source_id="c-" + "2" * 24)
    second_request = confirmation.prepare_scope_confirmation(request, source_id="c-" + "3" * 24)
    first = capture(first_request, source_reply(first_request))
    return prediction, verifier, first, second_request


@pytest.mark.parametrize(
    ("answer", "basis", "cited", "final", "reason"),
    [
        ("abstain", "missing_fact", True, "abstain", "source_consensus_confirms"),
        ("abstain", "missing_fact", False, "yes", "source_review_split"),
        ("yes", "decisive", True, "yes", "source_review_split"),
        ("no", "decisive", True, "yes", "source_review_split"),
    ],
)
def test_only_matching_independent_source_outcomes_confirm_veto(
    proposed_veto, answer, basis, cited, final, reason
):
    prediction, verifier, first, request = proposed_veto
    body = source_reply(
        request,
        answer=answer,
        basis=basis,
        citations=None if cited else [cite(request, "question")],
    )
    second = capture(request, body)
    result = consensus.confirm_with_consensus(prediction, verifier, first, second)
    assert (result["answer"], result["reason"]) == (final, reason)
    assert result["second"]["source_receipt"] == second.trusted_receipt


def test_missing_or_reused_second_review_is_not_confirmation(proposed_veto):
    prediction, verifier, first, _ = proposed_veto
    missing = consensus.confirm_with_consensus(prediction, verifier, first)
    assert missing["answer"] == "yes" and missing["reason"] == "second_review_unavailable"
    with pytest.raises(ValueError, match="distinct review identities"):
        consensus.confirm_with_consensus(prediction, verifier, first, first)
    with pytest.raises(ValueError, match="requires a corroborated"):
        consensus.confirm_with_consensus(prediction, verifier, None, first)
