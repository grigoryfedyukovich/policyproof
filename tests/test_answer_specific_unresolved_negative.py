"""Confirm a scope witness only when both source reviews independently locate its gap."""

import pytest

from bench import answer_specific_commitment_verification as verification
from bench import answer_specific_scope_confirmation as confirmation
from bench import answer_specific_source_audit as source
from bench import answer_specific_unresolved_negative as gap
from tests.test_answer_specific_commitment_verification import finding, parent
from tests.test_answer_specific_review import cite
from tests.test_answer_specific_scope_confirmation import capture, source_reply


@pytest.fixture
def disagreement():
    frozen = parent("no")
    pred = source.SourceReviewCapture(*frozen)
    request = verification.prepare_verification(*frozen)
    reply = finding(request)
    reply["counterexample"]["kind"] = "alternative_target"
    reply["counterexample"]["branches"][0]["outcome"] = "unresolved"
    first = confirmation.prepare_scope_confirmation(request, source_id="c-" + "2" * 24)
    second = confirmation.prepare_scope_confirmation(request, source_id="c-" + "3" * 24)
    return pred, request, reply, first, second


@pytest.mark.parametrize(
    ("basis", "evidence", "confirmed"),
    [
        ("missing_rule", True, True),
        ("missing_fact", True, False),
        ("missing_rule", False, False),
    ],
)
def test_two_readers_must_identify_a_gap_at_the_same_policy_clause(
    disagreement, basis, evidence, confirmed
):
    pred, request, reply, first, second = disagreement
    a = capture(first, source_reply(first, basis="missing_rule"))
    b = capture(
        second,
        source_reply(
            second, basis=basis, citations=None if evidence else [cite(second, "question")]
        ),
    )
    decision = gap.confirm_unresolved_negative(pred, capture(request, reply), a, b)
    assert decision["confirmed"] is confirmed
    assert decision["answer"] == ("abstain" if confirmed else "no")


def test_unsupported_alternative_or_duplicate_source_cannot_confirm(disagreement):
    pred, request, reply, first, second = disagreement
    a = capture(first, source_reply(first, basis="missing_rule"))
    b = capture(second, source_reply(second, basis="missing_rule"))
    with pytest.raises(ValueError, match="distinct source"):
        gap.confirm_unresolved_negative(pred, capture(request, reply), a, a)
    reply["counterexample"]["branches"][0]["outcome"] = "yes"
    outcome = gap.confirm_unresolved_negative(pred, capture(request, reply), a, b)
    assert outcome["answer"] == "no"
