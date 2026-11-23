"""Check that a source gap requires agreement on the sealed negative audit."""

import pytest

from bench import answer_specific_negative_evidence as negative
from bench import answer_specific_policy_qa_v1 as qa
from bench import answer_specific_source_audit as source
from tests.test_answer_specific_commitment_verification import parent
from tests.test_answer_specific_review import cite
from tests.test_answer_specific_scope_confirmation import capture, source_reply


def review(first, alias, *, answer="abstain", basis="missing_rule", policy=True):
    encoded, payload = negative.prepare_negative_evidence(first, source_id="c-" + alias * 24)
    req = qa._strict(encoded)
    reply = source_reply(
        req, answer=answer, basis=basis, citations=None if policy else [cite(req, "question")]
    )
    return capture(req, reply), payload


@pytest.mark.parametrize(
    ("answer", "basis", "policy", "result"),
    [
        ("abstain", "missing_rule", True, "abstain"),
        ("abstain", "missing_fact", True, "no"),
        ("abstain", "missing_rule", False, "no"),
        ("no", "decisive", True, "no"),
    ],
)
def test_policy_silence_requires_two_independent_shared_source_judgments(
    answer, basis, policy, result
):
    original = source.SourceReviewCapture(*parent("no"))
    first, first_stdin = review(original, "2")
    second, second_stdin = review(original, "3", answer=answer, basis=basis, policy=policy)
    scored = negative.assess_policy_silence(
        original, first, second, first_stdin=first_stdin, second_stdin=second_stdin
    )
    assert scored["answer"] == result


def test_policy_silence_binds_prompt_and_reader_identity():
    original = source.SourceReviewCapture(*parent("no"))
    first, first_stdin = review(original, "2")
    second, second_stdin = review(original, "3")
    with pytest.raises(ValueError, match="sealed original-input prompt"):
        negative.assess_policy_silence(
            original, first, second, first_stdin=first.request_bytes, second_stdin=second_stdin
        )
    with pytest.raises(ValueError, match="distinct source reviewers"):
        negative.assess_policy_silence(
            original, first, first, first_stdin=first_stdin, second_stdin=first_stdin
        )
    with pytest.raises(ValueError, match="original NO"):
        negative.prepare_negative_evidence(
            source.SourceReviewCapture(*parent()), source_id="c-" + "2" * 24
        )
