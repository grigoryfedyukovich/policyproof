"""Freeze a polarity-free inventory and pass only its readings downstream."""

import pytest

from bench import answer_specific_experiment_io as io
from bench import answer_specific_prediction_recovery as native
from bench import answer_specific_reading_inventory as inventory
from bench import answer_specific_source_audit as source
from bench.answer_specific_source_audit import SourceReviewCapture
from tests.test_answer_specific_paired_reading import PUBLIC, packet


def captured(fit="assess", *, change=None):
    _, readings, _ = packet()
    request = inventory.prepare_request(PUBLIC)
    reply = {
        **readings.model_dump(mode="json"),
        "alternative_fit": fit,
        "fit_reason": "Checked the question and scenario for the closest competing reading.",
    }
    if change is not None:
        change(reply)
    wire, raw = io._canonical(request), io._canonical(reply)
    return request, SourceReviewCapture(wire, raw, io._capture_receipt(io._digest(wire), raw))


def test_independent_adjudication_gets_only_the_readings_and_cited_public_input():
    request, review = captured()
    assert (
        native._validated_answer(
            request, review.raw_reply, review.trusted_receipt, review.request_bytes
        )
        == inventory.CAPTURE_KIND
    )
    _, readings, _ = packet()
    adjudication = inventory.prepare_adjudication(review)
    assert adjudication["readings"] == readings.model_dump(mode="json")
    assert adjudication["public"] == request["public"]
    assert inventory.prepare_adjudication(captured("exclude")[1]) == adjudication
    with pytest.raises(ValueError, match="does not bind"):
        inventory.prepare_adjudication(
            SourceReviewCapture(
                review.request_bytes, review.raw_reply + b"\n", review.trusted_receipt
            )
        )


@pytest.mark.parametrize("defect", ["missing_alternative", "answer", "duplicate", "policy_context"])
def test_unqualified_inventory_cannot_prepare_adjudication(defect):
    def change(reply):
        if defect == "missing_alternative":
            del reply["second"]
        elif defect == "answer":
            reply["first"]["answer"] = "yes"
        elif defect == "duplicate":
            reply["second"]["yes_means"] = reply["first"]["yes_means"]
        elif defect == "policy_context":
            reply["second"]["context_evidence_ids"] = reply["second"]["policy_evidence_ids"]

    request, review = captured(change=change)
    with pytest.raises(ValueError):
        native._validated_answer(
            request, review.raw_reply, review.trusted_receipt, review.request_bytes
        )
    with pytest.raises(ValueError):
        inventory.prepare_adjudication(review)


def shared_capture(*, change=None):
    _, _, anchors = packet()
    request = inventory.prepare_request(PUBLIC, protocol=inventory.SHARED_FRAME_PROTOCOL)
    values = {
        "context_evidence_ids": list(anchors["context_evidence_ids"]),
        "template": "For the stated reservation today, I can [VARIANT] at the club.",
        "varying_dimension": "modality",
        "first_value": {
            "value": "submit a request",
            "policy_evidence_ids": list(anchors["policy_evidence_ids"]),
        },
        "second_value": {
            "value": "obtain the reservation",
            "policy_evidence_ids": list(anchors["policy_evidence_ids"]),
        },
    }
    response = {"frame": values, "alternative_fit": "assess", "fit_reason": "Both readings fit."}
    if change is not None:
        change(values)
    wire, raw = io._canonical(request), io._canonical(response)
    return request, SourceReviewCapture(wire, raw, io._capture_receipt(io._digest(wire), raw))


def test_shared_frame_expands_only_the_named_slot_and_binds_the_adjudication():
    from bench import answer_specific_paired_reading as pair

    request, review = shared_capture()
    assert (
        native._validated_answer(
            request, review.raw_reply, review.trusted_receipt, review.request_bytes
        )
        == inventory.CAPTURE_KIND
    )
    adjudication = inventory.prepare_adjudication(review)
    assert adjudication["protocol"] == pair.SHARED_FRAME_PROTOCOL
    assert adjudication["public"] == request["public"]
    assert adjudication["readings"]["first"]["yes_means"] == (
        "For the stated reservation today, I can submit a request at the club."
    )
    assert adjudication["readings"]["second"]["yes_means"] == (
        "For the stated reservation today, I can obtain the reservation at the club."
    )
    assert "alternative_fit" not in adjudication
    assert "fit_reason" not in adjudication
    pair.verify_request(adjudication)
    adjudication["readings"]["second"]["yes_means"] += " before noon"
    with pytest.raises(ValueError, match="request changed"):
        pair.verify_request(adjudication)


@pytest.mark.parametrize(
    "template", ["No placeholder.", "[VARIANT]", "I [VARIANT] [VARIANT] today."]
)
def test_shared_frame_rejects_missing_repeated_and_empty_scope(template):
    def change(values):
        values["template"] = template

    request, review = shared_capture(change=change)
    with pytest.raises(ValueError, match="shared frame"):
        inventory.validate_reply(request, review.raw_reply)


@pytest.mark.parametrize(
    ("basis", "answer", "context", "eligible"),
    [
        ("missing_fact", "abstain", True, True),
        ("ambiguous_target", "abstain", True, True),
        ("missing_fact", "abstain", False, False),
        ("missing_rule", "abstain", True, False),
        ("decisive", "yes", True, False),
    ],
)
def test_only_cited_fact_or_meaning_holds_route_to_inventory(basis, answer, context, eligible):
    request = source.prepare_source_review(PUBLIC)
    _, _, anchors = packet()
    evidence = list(anchors["policy_evidence_ids"])
    if context:
        evidence.extend(anchors["context_evidence_ids"])
    wire = io._canonical(request)
    raw = io._canonical(
        {
            "answer": answer,
            "basis": basis,
            "yes_means": "I can reserve the room.",
            "reason": "Whether the requested reservation is paid remains open.",
            "evidence_ids": evidence,
        }
    )
    capture = SourceReviewCapture(wire, raw, io._capture_receipt(io._digest(wire), raw))
    routed = inventory.prepare_inventory_for_hold(capture)
    assert (routed is not None) == eligible
    if routed is not None:
        assert routed["protocol"] == inventory.SHARED_FRAME_PROTOCOL
        assert routed["public"] == request["public"]
        assert "answer" not in routed
