import json

import pytest

from bench.portfolio_compact import CandidateReply, GuidedReply
from bench.portfolio_recovery import GroundedCandidate, evidence_receipt, main, resolve, run
from bench.portfolio_runtime import Packet


def grounded(packet, answer="yes", **updates):
    return GroundedCandidate.model_validate({
        "answer": answer,
        "rationale": "The permit requirement applies.",
        "target_span": packet.question,
        "basis": "case",
        "evidence": [
            {"source": "P", "quote": packet.policy},
            {"source": "S", "quote": packet.scenario},
        ],
    } | updates)


def test_source_receipts_bind_the_original_target_and_do_not_claim_verification():
    packet = Packet(question="Do I qualify?", scenario="I hold a permit.",
                    policy="Applicants qualify if they hold a permit.")
    raw = grounded(packet)
    result = resolve(packet, None, raw)
    assert result["answer"] == "yes"
    assert result["verification"] == "unverified"
    assert result["evidence"]["status"] == "bound"
    for span in result["evidence"]["spans"]:
        source = {"P": packet.policy, "S": packet.scenario}[span["source"]]
        assert source[span["start"]:span["end"]] == span["quote"]
    assert evidence_receipt(packet, raw.model_copy(update={"target_span": "qualify?"}))["status"] == "unbound_target"
    assert evidence_receipt(packet, raw.model_copy(update={"evidence": raw.evidence[:1]}))["status"] == "incomplete_evidence"


@pytest.mark.parametrize(("usable", "answer", "lane"), [
    (True, "no", "ordinary"),
    (False, "yes", "initial"),
])
def test_disagreeing_saved_candidates_trigger_one_grounded_ordinary_pass(usable, answer, lane):
    packet = Packet(question="Do I qualify?", scenario="I lack a permit.",
                    policy="Applicants must hold a permit to qualify.")
    initial = CandidateReply(answer="yes", rationale="I thought I qualified.")
    alternative = CandidateReply(answer="no", rationale="I am missing a permit.")
    ordinary = grounded(packet, "no")
    if not usable:
        ordinary.evidence[-1].quote = "I might lack a permit."
    observed = []

    def transport(wire):
        observed.append(json.loads(wire))
        return ordinary.model_dump_json().encode()

    result = run(packet, transport, initial=initial, saved=[alternative], capture_evidence=True)
    assert len(observed) == 1
    assert observed[0]["prior"] == [initial.model_dump(), alternative.model_dump()]
    assert "evidence" in observed[0]["schema"]["properties"]
    assert result["answer"] == answer
    assert result["selection"] == lane
    assert result["ordinary_evidence"]["status"] == ("bound" if usable else "unbound_evidence")


def test_plain_ordinary_reply_is_selected_without_a_citation_requirement():
    packet = Packet(question="Do I qualify?", scenario="I lack a permit.",
                    policy="Applicants must hold a permit to qualify.")
    initial = CandidateReply(answer="yes", rationale="I thought I qualified.", uncertain=True)
    ordinary = CandidateReply(answer="no", rationale="I do not hold the required permit.")
    wires = []

    def transport(wire):
        wires.append(json.loads(wire))
        return ordinary.model_dump_json().encode()

    outcome = run(packet, transport, initial=initial)
    assert len(wires) == 1
    assert wires[0]["inputs"] == packet.model_dump()
    assert wires[0]["prior"] == [initial.model_dump()]
    assert "evidence" not in wires[0]["schema"]["properties"]
    assert outcome["answer"] == "no"
    assert outcome["selection"] == "ordinary"
    assert outcome["evidence"]["status"] == "unavailable"
    assert outcome["verification"] == "unverified"


def test_assurance_does_not_replace_the_selected_answer():
    packet = Packet(question="Do I qualify?", scenario="I lack a permit.",
                    policy="Applicants must hold a permit to qualify.")
    initial = CandidateReply(answer="yes", rationale="I thought I qualified.")
    proof = GuidedReply.model_validate({
        "answer": "no", "rationale": "A required permit is missing.",
        "proof": {
            "target": {"mode": "personal_eligibility", "span": packet.question},
            "facts": [{"condition": "holds a permit", "source": "S",
                       "quote": packet.scenario, "status": "false"}],
            "rules": [{"toward": "yes", "direction": "necessary", "scope": "target",
                       "clauses": [packet.policy], "when": {"all": [1]}}],
        },
    })
    assert "assurance" not in resolve(packet, initial)
    output = resolve(packet, initial, proof=proof)
    assert output["answer"] == "yes"
    assert output["rationale"] == initial.rationale
    assert output["assurance"]["status"] == "disagrees"
    assert output["assurance"]["supported"] == ["no"]


def test_mixed_explanation_survives_reconsideration_and_criteria_stops_after_first_reply():
    packet = Packet(question="What are the requirements, and can I apply?",
                    scenario="I hold a permit.", policy="Permit holders can apply.")
    initial = CandidateReply(answer="abstain", rationale="The rule is in the policy.",
                             criteria="A permit is required.")
    reconsidered = CandidateReply(answer="yes", rationale="Permit holders can apply.")
    result = run(packet, lambda _: reconsidered.model_dump_json().encode(), initial=initial)
    assert result["kind"] == "mixed"
    assert result["answer"] == "yes"
    assert result["criteria"] == initial.criteria
    criteria = packet.model_copy(update={"question": "What are the requirements?"})
    raw = CandidateReply(answer="abstain", rationale="Hold a permit.",
                         criteria="Hold a permit.").model_dump_json().encode()
    calls = []
    def transport(wire):
        calls.append(wire)
        return raw
    result = run(criteria, transport)
    assert len(calls) == 1
    assert result["kind"] == "criteria"
    assert result["criteria"] == "Hold a permit."


def test_missing_initial_reply_has_one_ordinary_recovery_attempt():
    packet = Packet(question="Do I qualify?", scenario="I hold a permit.",
                    policy="Applicants qualify if they hold a permit.")
    candidate = CandidateReply(answer="yes", rationale="Permit holders qualify.")
    responses = iter((None, candidate.model_dump_json().encode()))
    result = run(packet, lambda _: next(responses))
    assert result["answer"] == "yes"
    assert result["selection"] == "ordinary"
    assert [item["status"] for item in result["captures"]] == ["missing_or_oversized_reply", "completed"]


def test_reconsider_cli_requests_citations_only_with_the_option(tmp_path, monkeypatch, capsysbinary):
    packet = Packet(question="Do I qualify?", scenario="", policy="Permit holders can apply.")
    base = CandidateReply(answer="abstain", rationale="The permit status is unknown.")
    file = tmp_path / "request-input.json"
    file.write_text(json.dumps({"inputs": packet.model_dump(), "prior": [base.model_dump()]}))
    argv = ["portfolio_recovery", "reconsider", "--input", str(file)]
    monkeypatch.setattr("sys.argv", argv)
    main()
    plain = json.loads(capsysbinary.readouterr().out)
    monkeypatch.setattr("sys.argv", [*argv, "--capture-evidence"])
    main()
    evidence = json.loads(capsysbinary.readouterr().out)
    assert plain["inputs"] == evidence["inputs"]
    assert plain["prior"] == evidence["prior"]
    assert "evidence" not in plain["schema"]["properties"]
    assert "evidence" in evidence["schema"]["properties"]
