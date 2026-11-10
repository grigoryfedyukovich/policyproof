"""Prospective V2 provenance controls; V1 replies never gain new authority."""

import copy

import pytest
from test_answer_specific_comparison import (
    _capture,
    baseline_payload,
    challenge_payload,
    proposal_payload,
    public,
    registration,
)
from test_answer_specific_review import PUBLIC, challenge_reply, cite, proposal, raw

from bench import answer_specific_comparison as C
from bench import answer_specific_review as R


def request():
    return R.prepare_proposal(PUBLIC, protocol=R.PROPOSAL_PROTOCOL_V2)


@pytest.mark.parametrize("context", ["policy", "mixed", "omitted", "empty"])
def test_context_is_optional_and_never_establishes_target_meaning(context):
    req = request()
    value = proposal(req)
    evidence = value["interpretation"]
    if context == "omitted":
        evidence.pop("evidence_ids")
    else:
        evidence["evidence_ids"] = [] if context == "empty" else [cite(req, "policy_text")]
        if context == "mixed":
            evidence["evidence_ids"].append(cite(req, "question"))
    result = R.validate_proposal(req, raw(value))
    assert result["status"] == "valid"
    binding = req["target_input_binding"]
    assert binding["question_sha256"] == R._bytes_digest(PUBLIC["question"].encode())
    assert binding["scenario_sha256"] == R._bytes_digest(PUBLIC["scenario"].encode())
    assert binding["provenance_only"] and not binding["semantic_truth_verified"]
    assert R.reduce_answer(result)["empirical_answer"] == "abstain"


@pytest.mark.parametrize("field", ["question_sha256", "scenario_citation_ids", "provenance_only"])
def test_resealed_code_binding_substitution_is_rejected(field):
    req = request()
    req["target_input_binding"][field] = "forged"
    req = R._seal({k: v for k, v in req.items() if k != "request_sha256"})
    with pytest.raises(ValueError, match="reconstruction"):
        R.verify_proposal_request(req)


@pytest.mark.parametrize(
    "kind", ["unknown_context", "rule_uses_scenario", "fact_uses_policy", "authored_binding"]
)
def test_real_evidence_constraints_remain_enforced(kind):
    req = request()
    value = proposal(req)
    if kind == "unknown_context":
        value["interpretation"]["evidence_ids"] = ["missing"]
    elif kind == "rule_uses_scenario":
        value["grounds"][0]["evidence_ids"] = [cite(req, "scenario")]
    elif kind == "fact_uses_policy":
        value["grounds"][1]["evidence_ids"] = [cite(req, "policy_text")]
    else:
        value["target_input_binding"] = req["target_input_binding"]
    assert R.validate_proposal(req, raw(value))["status"] == "invalid"


def test_v1_retains_its_original_rejection_and_protocol():
    old = R.prepare_proposal(PUBLIC)
    value = proposal(old)
    value["interpretation"]["evidence_ids"] = [cite(old, "policy_text")]
    assert R.validate_proposal(old, raw(value))["status"] == "invalid"
    assert R.validate_proposal(request(), raw(value))["status"] == "valid"
    forged = copy.deepcopy(old)
    forged["protocol"] = R.PROPOSAL_PROTOCOL_V2
    forged = R._seal({k: v for k, v in forged.items() if k != "request_sha256"})
    with pytest.raises(ValueError):
        R.verify_proposal_request(forged)


def test_independent_target_review_can_still_withhold_a_valid_v2_proposal():
    req = request()
    value = proposal(req)
    value["interpretation"].pop("evidence_ids")
    bound = R.validate_proposal(req, raw(value))
    challenge = R.prepare_challenge(req, bound)
    R.verify_challenge_request(challenge)
    assert challenge["target_input_binding"] == req["target_input_binding"]
    concern = {
        "concern_id": "wrong_target",
        "affected_component_ids": ["target"],
        "scopes": ["target_alignment"],
        "obligation": "Resolve whether the meaning affirms the literal question.",
        "reason": "Input identity alone cannot validate the proposed meaning.",
        "evidence_ids": [cite(req, "question")],
    }
    reply = challenge_reply(challenge, concerns=[concern])
    result = R.validate_challenge(challenge, raw(reply))
    assert result["status"] == "valid"
    assert R.reduce_answer(bound, result)["primary_reason"] == "target_mismatch"


def test_v2_runner_carries_provenance_through_both_branches(tmp_path):
    run = tmp_path / "v2"
    manifest = C.prepare_run(
        [public("case")], registration("v2"), run, proposal_protocol=R.PROPOSAL_PROTOCOL_V2
    )
    assert manifest["format"] == C.RUN_FORMAT_V2
    job_id = manifest["cases"][0]["proposal_job_id"]
    req = C.read_json(run / "jobs" / job_id / "request.json")
    value = proposal_payload(req)
    value["interpretation"].pop("evidence_ids")
    _capture(run, tmp_path, job_id, value)
    followups = C.prepare_followups(run)
    for job_id, job in followups["jobs"].items():
        child = C.read_json(run / "jobs" / job_id / "request.json")
        assert child["target_input_binding"] == req["target_input_binding"]
        if job["arm"] == "candidate":
            assert child["protocol"] == R.CHALLENGE_PROTOCOL_V2
            reply = challenge_payload(child)
        else:
            assert child["protocol"] == C.BASELINE_PROTOCOL_V2
            reply = baseline_payload(child)
            reply["interpretation"]["evidence_ids"] = [cite(child, "policy_text")]
        _capture(run, tmp_path, job_id, reply)
    rows = C.collect_run(run)
    assert len(rows) == 2 and all(r["answer"] == "yes" for r in rows)
    C.verify_run(run)
