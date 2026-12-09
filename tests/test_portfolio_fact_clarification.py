import json

import pytest

from bench.portfolio_fact_clarification import prepare, resolve
from bench.portfolio_runtime import Packet, collect, evaluate, request, run
from bench.roadmap_full_inputs import canonical, digest


def key():
    return dict(
        mode="personal_eligibility",
        subject="applicant",
        operation="receive relief",
        route="",
        time="",
        jurisdiction="",
        quantity="",
        modality="eligibility",
        condition="",
    )


def response(packet, clause, facts, formula):
    return {
        "answer": "abstain",
        "rationale": "One reported fact is missing.",
        "binding": {
            "target": key(),
            "answered": key(),
            "question_span": packet.question,
            "obligation": "missing_fact",
            "obligation_detail": "Confirm residence.",
            "grounds": [
                {
                    "claim": key(),
                    "argument": "Residence determines eligibility.",
                    "polarity": "yes",
                    "formula_for": "yes",
                    "scope": "target",
                    "direction": "exhaustive",
                    "clauses": [clause],
                    "formula": formula,
                    "facts": facts,
                }
            ],
            "conditions": ["If residence is confirmed."],
        },
    }


def setup():
    clause = "Applicants who reside in the district qualify for relief."
    packet = Packet(question="Do I qualify?", scenario="I am an applicant.", policy=clause)
    raw = response(
        packet,
        clause,
        {
            "a": {
                "condition": "applicant",
                "status": "true",
                "source": "S",
                "quote": "I am an applicant.",
            },
            "b": {"condition": "reside in the district"},
        },
        [["a", "b"]],
    )
    return packet, raw


def test_exhaustive_single_missing_fact_can_be_clarified_and_preserves_policy():
    packet, raw = setup()
    before = prepare(packet, [raw])
    assert before is not None
    assert before["question"] == "Is this statement true? “reside in the district”"
    assert before["case_sha256"] == digest(canonical(packet.model_dump()))
    assert before["reply_sha256"] == digest(canonical(raw))
    original_policy = packet.policy

    yes = resolve(packet, [raw], before, "yes")
    no = resolve(packet, [raw], before, "no")
    assert (yes["answer"], yes["status"]) == ("yes", "supported_under_bindings")
    assert (no["answer"], no["status"]) == ("abstain", "unresolved")
    assert packet.policy == original_policy


@pytest.mark.parametrize("reply", ["unknown"])
def test_unknown_clarification_preserves_abstention(reply):
    packet, raw = setup()
    offer = prepare(packet, [raw])
    assert resolve(packet, [raw], offer, reply) == {
        "answer": "abstain",
        "rationale": raw["rationale"],
        "status": "unresolved",
    }


def test_option_or_invalid_and_tampered_requests_are_rejected():
    packet, raw = setup()
    offer = prepare(packet, [raw])
    with pytest.raises(ValueError):
        resolve(packet, [raw], offer, "maybe")
    with pytest.raises(ValueError):
        resolve(packet, [raw], offer | {"condition": "different fact"}, "yes")
    with pytest.raises(ValueError):
        resolve(
            packet.model_copy(update={"scenario": "I am not an applicant."}), [raw], offer, "yes"
        )


def test_sufficient_one_sided_rule_cannot_turn_no_into_a_verified_answer():
    packet, raw = setup()
    ground = raw["binding"]["grounds"][0]
    ground["direction"] = "sufficient"
    checked = evaluate(packet, [raw], current_contract=True)
    assert checked["answer"] == "abstain"
    offer = prepare(packet, [raw])
    assert offer is not None
    assert resolve(packet, [raw], offer, "no")["answer"] == "abstain"


def test_multiple_unknowns_and_unbound_original_are_ineligible():
    packet, raw = setup()
    raw["binding"]["grounds"][0]["facts"]["c"] = {"condition": "has a permit"}
    raw["binding"]["grounds"][0]["formula"] = [["a", "b", "c"]]
    assert prepare(packet, [raw]) is None
    packet, raw = setup()
    raw["binding"]["grounds"][0]["facts"]["a"]["quote"] = "No matching source."
    assert prepare(packet, [raw]) is None


def test_opt_in_runtime_and_collect_leave_default_result_unchanged():
    packet, raw = setup()
    raw_bytes = json.dumps(raw).encode()
    wire = request(packet)
    default = collect(wire, raw_bytes)
    enabled = collect(wire, raw_bytes, with_fact_clarification=True)
    assert "fact_clarification" not in default
    assert enabled["fact_clarification"] == prepare(packet, enabled["replies"])
    assert {k: v for k, v in enabled.items() if k != "fact_clarification"} == default

    sent = []

    def transport(payload):
        sent.append(payload)
        return raw_bytes

    normal = run(packet, transport)
    assert "fact_clarification" not in normal
    sent.clear()
    opted_in = run(packet, transport, with_fact_clarification=True)
    assert opted_in["fact_clarification"] == prepare(packet, opted_in["replies"])
    assert normal["verification"] == opted_in["verification"] == "material_unknown"
    assert len(sent) == 1
