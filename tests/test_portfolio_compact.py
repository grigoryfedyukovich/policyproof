import json

from bench.portfolio_compact import (
    CandidateReply,
    GuidedReply,
    check_proof,
    comparison,
    needs_reconsideration,
    parse_reply,
    reconsideration_request,
)
from bench.portfolio_runtime import Packet


def fact(condition, quote=None, status="unknown"):
    return {"condition": condition, "source": "S" if quote else None,
            "quote": quote, "status": status}


def guided(packet, facts, rules, answer="yes", mode="personal_eligibility", span=None, criteria=None):
    return GuidedReply.model_validate({
        "answer": answer, "rationale": "Reasoning from the supplied policy.", "criteria": criteria,
        "proof": {"target": {"mode": mode, "span": span or packet.question},
                  "facts": facts, "rules": rules},
    })


def test_membership_sufficient_route_does_not_establish_reverse_implication():
    permission = "Temporary members can apply for permanent membership if they submit both documents."
    documents = "Membership applications require photo identification and an address document."
    packet = Packet(
        question="Can I apply for permanent membership?",
        scenario="I have temporary membership. I submitted both documents.",
        policy=documents + " " + permission,
    )
    facts = [fact("temporary membership", "I have temporary membership.", "true"),
             fact("submitted documents", "I submitted both documents.", "true")]
    rule = {"toward": "yes", "direction": "sufficient", "scope": "target",
            "clauses": [permission], "when": {"all": [1, 2]}}
    initial = CandidateReply(answer="yes", rationale="I meet the stated route.")
    good = comparison(packet, initial, None, guided(packet, facts, [rule]))
    assert good["integrated"]["verification"] == "supported_under_bindings"
    countermodel = packet.model_copy(update={"scenario": "I lack temporary membership. I submitted both documents."})
    facts[0] = fact("temporary membership", "I lack temporary membership.", "false")
    assert check_proof(countermodel, guided(countermodel, facts, [rule]))[0]["status"] == "defeated_ground"
    claimed_reverse = rule | {"direction": "necessary", "clauses": [documents, permission]}
    wrong = comparison(countermodel, None, None, guided(countermodel, facts, [claimed_reverse], answer="no"))
    assert wrong["integrated"]["verification"] == "unverified"
    assert wrong["integrated"]["trace"][0]["status"] == "uncovered"
    claimed_reverse["clauses"] = [permission]
    assert check_proof(countermodel, guided(countermodel, facts, [claimed_reverse]))[0]["status"] == "uncovered"


def test_compile_two_part_exception_and_preserve_alternative_ground():
    duty = "Registrants must pay the fee."
    exception = "Staff who have a waiver do not pay the fee."
    alternative = "All recipients of a grant must pay the fee."
    packet = Packet(question="Must I pay?", scenario="I am registered. I am staff. I received a grant.",
                    policy=" ".join((duty, exception, alternative)))
    facts = [fact("registered", "I am registered.", "true"), fact("staff", "I am staff.", "true"),
             fact("has a waiver"), fact("received a grant", "I received a grant.", "true")]
    rule = {"toward": "yes", "direction": "sufficient", "scope": "target", "clauses": [duty],
            "when": {"all": [1]}, "exceptions": [{"quote": exception, "when": {"all": [2, 3]}}]}
    second = rule | {"clauses": [alternative], "when": {"all": [4]}, "exceptions": []}
    reply = guided(packet, facts, [rule, second], mode="personal_obligation")
    result = comparison(packet, CandidateReply(answer="abstain", rationale="Unknown waiver."), None, reply)
    trace = result["integrated"]["trace"]
    assert [row["status"] for row in trace] == ["material_unknown", "supported_under_bindings"]
    assert result["integrated"]["answer"] == "yes"


def test_bound_necessity_can_support_no_but_local_failure_cannot():
    clause = "Applicants must hold a permit to qualify."
    packet = Packet(question="Do I qualify?", scenario="I do not hold a permit.", policy=clause)
    facts = [fact("holds permit", packet.scenario, "false")]
    rule = {"toward": "yes", "direction": "necessary", "scope": "target",
            "clauses": [clause], "when": {"all": [1]}}
    initial = CandidateReply(answer="yes", rationale="I thought I qualified.")
    supported = comparison(packet, initial, None, guided(packet, facts, [rule], answer="no"))
    assert supported["integrated"]["answer"] == "no"
    assert supported["integrated"]["verification"] == "supported_under_bindings"
    local = comparison(packet, initial, None, guided(packet, facts, [rule | {"scope": "route"}], answer="no"))
    assert local["integrated"]["answer"] == "yes"
    assert local["integrated"]["verification"] == "unverified"


def test_mixed_scope_and_criteria_and_same_matched_requests():
    clause = "Approved applicants can join."
    packet = Packet(question="What are the requirements, and can I join?",
                    scenario="I am approved.", policy=clause)
    rules = [{"toward": "yes", "direction": "sufficient", "scope": "target", "clauses": [clause],
              "when": {"all": [1]}}]
    first = CandidateReply(answer="abstain", rationale="Unclear.", criteria="Approval is required.")
    assert needs_reconsideration(first)
    reply = guided(packet, [fact("approved", packet.scenario, "true")], rules, span="can I join?")
    result = comparison(packet, first, None, reply)
    assert result["integrated"]["kind"] == "mixed"
    assert result["integrated"]["criteria"] == first.criteria
    assert result["integrated"]["verification"] == "supported_under_bindings"
    wrong = reply.model_copy(deep=True)
    wrong.proof.target.span = "I join?"
    assert check_proof(packet, wrong)[0]["reason"] == "unbound_question"
    pair = [json.loads(reconsideration_request(packet, phase, first.model_dump()))
            for phase in ("ordinary", "guided")]
    assert pair[0]["inputs"] == pair[1]["inputs"]
    assert pair[0]["initial"] == pair[1]["initial"]
    assert parse_reply(reply.model_dump_json().encode(), guided=True) == reply
