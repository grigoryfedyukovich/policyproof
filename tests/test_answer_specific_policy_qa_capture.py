"""Provider-free capture binding through V7 prediction and review."""

import pytest

from bench import answer_specific_experiment_io as io
from bench import answer_specific_policy_qa_v1 as qa
from tests.test_answer_specific_policy_qa_v1 import challenge
from tests.test_answer_specific_review import PUBLIC, proposal, raw


def capture(tmp_path, request, reply):
    request_bytes = io._canonical(request)
    digest = io._digest(request_bytes)
    job = tmp_path / ("j-" + digest[:24])
    job.mkdir()
    (job / "request.json").write_bytes(request_bytes)
    return io.capture_reply(job, digest, reply)


@pytest.fixture
def v7_capture(tmp_path):
    req = qa.prepare_prediction({**PUBLIC, "id": "c-" + "1" * 24})
    encoded = raw(proposal(req))
    return req, encoded, capture(tmp_path, req, encoded)


def test_v7_receipt_is_required_across_validation_and_replay(v7_capture):
    req, encoded, receipt = v7_capture
    assert req["protocol"] == qa.PREDICTION_PROTOCOL_V7
    old = qa.prepare_prediction(req["public"], protocol=qa.PREDICTION_PROTOCOL_V6)
    assert req["prompt"] == old["prompt"] and req["response_schema"] == old["response_schema"]
    assert req["request_sha256"] != old["request_sha256"]

    with pytest.raises(ValueError, match="requires a trusted capture receipt"):
        qa.validate_prediction(req, encoded)
    trusted = {"trusted_prediction_receipt": receipt}
    result = qa.validate_prediction(req, encoded, **trusted)
    assert result["status"] == "valid"
    assert result["capture_receipt"] == receipt
    assert bytes.fromhex(result["raw_hex"]) == encoded
    qa.verify_prediction_result(req, result, **trusted)
    with pytest.raises(ValueError, match="requires a trusted capture receipt"):
        qa.verify_prediction_result(req, result)
    with pytest.raises(ValueError, match="requires a trusted capture receipt"):
        qa.prepare_challenge(req, result)
    cr = qa.prepare_challenge(req, result, **trusted)
    assert "capture_receipt" not in cr
    reply = raw(challenge(req, result))
    with pytest.raises(ValueError, match="requires a trusted capture receipt"):
        qa.validate_challenge(req, result, cr, reply)
    checked = qa.validate_challenge(req, result, cr, reply, **trusted)
    assert checked["status"] == "valid"
    with pytest.raises(ValueError, match="requires a trusted capture receipt"):
        qa.reduce_answers(req, result, checked)
    assert qa.reduce_answers(req, result, checked, **trusted)["challenged_prediction"] == "yes"


def test_v7_rejects_foreign_replies_even_when_their_citations_validate(v7_capture, tmp_path):
    req, encoded, receipt = v7_capture
    other = qa.prepare_prediction({**req["public"], "id": "c-" + "2" * 24})
    other_bytes = raw(proposal(other, answer="no"))
    other_receipt = capture(tmp_path, other, other_bytes)
    assert (
        qa.validate_prediction(other, other_bytes, trusted_prediction_receipt=other_receipt)[
            "status"
        ]
        == "valid"
    )
    for supplied_bytes, supplied_receipt in [(other_bytes, receipt), (other_bytes, other_receipt)]:
        with pytest.raises(ValueError, match="capture receipt does not bind"):
            qa.validate_prediction(req, supplied_bytes, trusted_prediction_receipt=supplied_receipt)

    result = qa.validate_prediction(req, encoded, trusted_prediction_receipt=receipt)
    stripped = {k: v for k, v in result.items() if k != "capture_receipt"}
    with pytest.raises(ValueError, match="prediction result changed"):
        qa.verify_prediction_result(req, stripped, trusted_prediction_receipt=receipt)
    forged_receipt = {
        **receipt,
        "raw_sha256": io._digest(other_bytes),
        "raw_bytes": len(other_bytes),
    }
    forged = qa.validate_prediction(req, other_bytes, trusted_prediction_receipt=forged_receipt)
    assert forged["status"] == "valid"
    with pytest.raises(ValueError, match="capture receipt does not bind"):
        qa.verify_prediction_result(req, forged, trusted_prediction_receipt=receipt)


def test_v7_keeps_a_captured_malformed_reply_as_an_operational_failure(tmp_path):
    req = qa.prepare_prediction({**PUBLIC, "id": "c-" + "1" * 24})
    encoded = b"not JSON"
    trusted = {"trusted_prediction_receipt": capture(tmp_path, req, encoded)}
    result = qa.validate_prediction(req, encoded, **trusted)
    assert result["status"] == "invalid"
    assert bytes.fromhex(result["raw_hex"]) == encoded
    outcome = qa.reduce_answers(req, result, **trusted)
    assert outcome["direct_operational_failure"] and outcome["operational_failure"]


def test_v6_historical_prediction_replays_without_a_capture_receipt():
    req = qa.prepare_prediction(PUBLIC, protocol=qa.PREDICTION_PROTOCOL_V6)
    result = qa.validate_prediction(req, raw(proposal(req)))
    assert result["status"] == "valid" and "capture_receipt" not in result
    qa.verify_prediction_result(req, result)
