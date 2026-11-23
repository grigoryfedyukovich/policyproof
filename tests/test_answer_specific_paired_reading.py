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
