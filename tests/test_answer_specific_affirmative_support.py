from copy import deepcopy

import pytest

from bench import answer_specific_affirmative_support as affirmative
from bench import answer_specific_experiment_io as io

PUBLIC = {
    "id": "c-" + "a" * 24,
    "question": "Can I apply for my renewal online?",
    "scenario": "I hold the required current permit.",
    "policy_text": "Renewals may be submitted online by holders of a current permit.",
}


def packet():
    # In a recovery only the newly cited operative rule is eligible for support.
    request = affirmative.prepare_request(PUBLIC, "I may submit this renewal online.", ["c003"])
    catalog = {item["source"]: item for item in request["citation_catalog"]}
    policy, question, fact = (catalog[k] for k in ("policy_text", "question", "scenario"))
    cut = {"rule_id": policy["citation_id"], "rule_quote": policy["quote"]}
    reply = {
        "question_id": question["citation_id"],
        "question_quote": question["quote"],
        "requirements": [
            {
                **cut,
                "state": "satisfied",
                "fact_id": fact["citation_id"],
                "fact_quote": fact["quote"],
            }
        ],
        "support": cut,
        "reason": "The cited material and the reported permit establish the online route.",
    }
    return request, reply


def test_positive_support_requires_grounded_material_prerequisites():
    request, full = packet()
    assert affirmative.supports_affirmative(
        affirmative.validate_reply(request, io._canonical(full))
    )
    unknown = deepcopy(full)
    unknown["requirements"][0].update(state="unreported", fact_id=None, fact_quote=None)
    held = affirmative.validate_reply(request, io._canonical(unknown))
    assert not affirmative.supports_affirmative(held)


@pytest.mark.parametrize(
    ("field", "replacement", "message"),
    [
        ("fact_quote", "My permit has already expired.", "must quote the case"),
        ("fact_id", "c003", "must quote the case"),
        ("rule_quote", "Only former permit holders can renew.", "must quote its policy rule"),
    ],
)
def test_prerequisite_evidence_cannot_change_a_quoted_fact_or_rule(field, replacement, message):
    request, broken = packet()
    broken["requirements"][0][field] = replacement
    with pytest.raises(ValueError, match=message):
        affirmative.validate_reply(request, io._canonical(broken))


def test_affirmative_review_can_withhold_a_conditional_answer_with_an_exact_question():
    request, reply = packet()
    reply["support"] = None
    reply["requirements"] = []
    assert not affirmative.supports_affirmative(
        affirmative.validate_reply(request, io._canonical(reply))
    )
    reply["question_quote"] = "Can I register a new vendor permit?"
    with pytest.raises(ValueError, match="must quote the original question"):
        affirmative.validate_reply(request, io._canonical(reply))
