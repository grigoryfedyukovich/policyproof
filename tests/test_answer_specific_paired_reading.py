"""Check paired-reading reduction and native wire binding."""

import pytest

from bench import answer_specific_experiment_io as io
from bench import answer_specific_paired_reading as pair
from bench import answer_specific_prediction_recovery as native
from bench import answer_specific_source_audit as source
from tests.test_answer_specific_review_v3 import cite

PUBLIC = {
    "id": "c-" + "1" * 24,
    "policy_text": "Members may file a reservation request. The club approves only paid requests.",
    "question": "Can I reserve the room?",
    "scenario": "I am a club member.",
}


def packet():
    base = source.prepare_source_review(PUBLIC)
    anchors = {
        "context_evidence_ids": (cite(base, "question"), cite(base, "scenario")),
        "policy_evidence_ids": (cite(base, "policy_text"),),
    }
    readings = pair.ReadingPair(
        first=pair.Reading(yes_means="I may file a reservation request.", **anchors),
        second=pair.Reading(yes_means="My membership qualifies me for the reservation.", **anchors),
    )
    return pair.prepare_request(PUBLIC, readings), readings, anchors


@pytest.mark.parametrize(
    ("first", "second", "answer", "reason"),
    [
        (("viable", "yes"), ("viable", "yes"), "yes", "viable_readings_agree"),
        (("viable", "no"), ("excluded", None), "no", "viable_readings_agree"),
        (("viable", "yes"), ("viable", "no"), "abstain", "viable_readings_disagree"),
        (("viable", "yes"), ("viable", "abstain"), "abstain", "viable_reading_unresolved"),
        (("viable", "yes"), ("uncertain", None), "abstain", "reading_fit_unresolved"),
        (("excluded", None), ("excluded", None), "abstain", "no_viable_reading"),
    ],
)
def test_native_result_follows_each_viable_reading(first, second, answer, reason):
    request, _, anchors = packet()
    reply = {
        key: {
            **anchors,
            "reason": "Checked reading against the supplied context.",
            "fit": fit,
            "answer": a,
        }
        for key, (fit, a) in (("first", first), ("second", second))
    }
    wire, raw = io._canonical(request), io._canonical(reply)
    assert (
        native._validated_answer(request, raw, io._capture_receipt(io._digest(wire), raw), wire)
        == answer
    )
    assert pair.reduce_pair(pair.validate_reply(request, raw)) == (answer, reason)


def test_paired_review_rejects_foreign_anchors_and_unbound_assessments():
    request, readings, anchors = packet()
    no_question = readings.first.model_copy(
        update={
            "context_evidence_ids": (cite(request, "scenario"),),
        }
    )
    with pytest.raises(ValueError, match="original question"):
        pair.prepare_request(PUBLIC, readings.model_copy(update={"first": no_question}))
    with pytest.raises(ValueError, match="distinct"):
        pair.prepare_request(PUBLIC, readings.model_copy(update={"first": readings.second}))
    row = {**anchors, "reason": "Checked the original case.", "fit": "excluded", "answer": "no"}
    with pytest.raises(ValueError, match="only a viable reading"):
        pair.validate_reply(request, io._canonical({"first": row, "second": row}))
    altered = request | {"prompt": "Choose the first reading."}
    with pytest.raises(ValueError, match="request changed"):
        pair.verify_request(altered)


def branch_packet(*, dimension="case_fact", protocol=pair.BRANCH_PROTOCOL):
    _, _, anchors = packet()
    frame = pair.SharedFrame(
        template="I can reserve the room [VARIANT].",
        varying_dimension=dimension,
        context_evidence_ids=anchors["context_evidence_ids"],
        first_value=pair.ReadingValue(
            value="with a paid deposit", policy_evidence_ids=anchors["policy_evidence_ids"]
        ),
        second_value=pair.ReadingValue(
            value="without paying a deposit", policy_evidence_ids=anchors["policy_evidence_ids"]
        ),
    )
    request = pair.prepare_request(PUBLIC, frame, protocol=protocol)
    base = {**anchors, "fit": "viable", "narrower_subtype": False, "scope_quote": None}
    reply = {
        name: {
            **base,
            "reason": "Applied the source rule to the registered branch.",
            "answer": answer,
            "assumed_value": variant.value if dimension == "case_fact" else None,
        }
        for name, answer, variant in (
            ("first", "yes", frame.first_value),
            ("second", "no", frame.second_value),
        )
    }
    return request, reply


def check_native(request, reply):
    wire, raw = io._canonical(request), io._canonical(reply)
    return native._validated_answer(request, raw, io._capture_receipt(io._digest(wire), raw), wire)


def test_case_completion_applies_distinct_stipulations_before_reducing():
    request, reply = branch_packet()
    assert request["branch_kind"] == "case_completion"
    assert check_native(request, reply) == "abstain"
    reply["second"].update(fit="excluded", answer=None, assumed_value=None)
    assert check_native(request, reply) == "yes"


@pytest.mark.parametrize(
    ("dimension", "assumed"),
    [
        ("case_fact", None),
        ("case_fact", "a different assumption"),
        ("referent", "with a paid deposit"),
    ],
)
def test_branch_assumption_must_match_kind_and_registered_value(dimension, assumed):
    request, reply = branch_packet(dimension=dimension)
    reply["first"]["assumed_value"] = assumed
    with pytest.raises(ValueError, match="frozen schema"):
        check_native(request, reply)
    with pytest.raises(ValueError, match="exact registered case assumption"):
        pair.validate_reply(request, io._canonical(reply))


def test_unanchored_subtype_cannot_block_a_supported_general_reading():
    request, reply = branch_packet(dimension="referent")
    reply["second"].update(narrower_subtype=True, fit="uncertain", answer=None)
    with pytest.raises(ValueError, match="frozen schema"):
        check_native(request, reply)
    with pytest.raises(ValueError, match="original-context quote"):
        pair.validate_reply(request, io._canonical(reply))
    reply["second"]["scope_quote"] = PUBLIC["policy_text"]
    with pytest.raises(ValueError, match="cited question or scenario"):
        pair.validate_reply(request, io._canonical(reply))
    reply["second"].update(scope_quote=None, fit="excluded")
    assert check_native(request, reply) == "yes"


@pytest.mark.parametrize("answer", ["yes", "no", "abstain"])
def test_double_narrowing_requires_adjudicating_the_original_question(answer):
    request, reply = branch_packet(dimension="referent", protocol=pair.ORIGINAL_QUESTION_PROTOCOL)
    original = {
        "yes_means": "I can reserve the room at the club.",
        "answer": answer,
        "reason": "The broad original question was assessed independently of the two subtypes.",
        "policy_evidence_ids": reply["first"]["policy_evidence_ids"],
        "context_evidence_ids": reply["first"]["context_evidence_ids"],
    }
    with pytest.raises(ValueError, match="frozen schema"):
        check_native(request, {**reply, "original_question": original})
    for branch in reply.values():
        branch.update(fit="excluded", narrower_subtype=True, answer=None)
    with pytest.raises(ValueError, match="frozen schema"):
        check_native(request, {**reply, "original_question": None})
    assert check_native(request, {**reply, "original_question": original}) == answer
    original["context_evidence_ids"] = [cite(request, "scenario")]
    with pytest.raises(ValueError, match="original question"):
        pair.validate_reply(request, io._canonical({**reply, "original_question": original}))
