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


@pytest.mark.parametrize(
    ("question", "clause", "offered"),
    [
        ("Can I apply for the grant?", "Applicants in this district may apply for the grant.", True),
        ("Can I apply for a travel grant?", "You can receive a travel grant if you live in the district.", False),
        ("Am I allowed to apply for a travel grant?", "You will receive a travel grant if you live in the district.", False),
        ("Can I submit my claim?", "If you live in the district, you may submit a claim.", True),
        ("Can I claim compensation?", "You can claim compensation if you were injured during service.", True),
        ("Can I claim compensation?", "You will receive compensation if you were injured during service.", False),
        ("Can I claim compensation?", "You can claim a travel allowance if you were injured during service.", False),
        ("Can our charity apply for charitable rate relief?",
         "Charities and community amateur sports clubs can apply for charitable rate relief.", True),
        ("Can our company apply for charitable rate relief?",
         "Charities and community amateur sports clubs can apply for charitable rate relief.", False),
        ("Can our union apply for statutory recognition?",
         "The union can apply to the Central Arbitration Committee (CAC) for ‘statutory recognition’.", True),
        ("Can our employer apply for statutory recognition?",
         "The union can apply to the Central Arbitration Committee (CAC) for ‘statutory recognition’.", False),
        ("Can our employer apply to the Central Arbitration Committee for statutory recognition?",
         "The employer can apply to the Central Arbitration Committee (CAC) for ‘statutory recognition’.", True),
        ("Can our union apply to the council for statutory recognition?",
         "The union can apply to the Central Arbitration Committee (CAC) for ‘statutory recognition’.", False),
        ("Can our union apply for a different benefit?",
         "The union can apply to the Central Arbitration Committee (CAC) for ‘statutory recognition’.", False),
        ("Can our community amateur sports club apply for charitable rate relief?",
         "Charities and community amateur sports clubs can apply for charitable rate relief.", True),
        ("Can I apply for my own service records?",
         "You can apply for your own records if you served in the armed forces.", True),
        ("Can I apply for my own service records?",
         "You can apply for your own records if you are a registered patient.", False),
        ("Can I apply for my own service records?",
         "You can apply for a deceased person’s service records if you are next of kin.", False),
        ("Can I apply for a deceased person’s service records?",
         "You can apply for someone else’s service records if you have lasting power of attorney.", False),
        ("Can I apply online for a replacement child passport?",
         "You can apply online for a first adult passport.", False),
        ("Can I apply for the grant online?",
         "You may apply for the grant by calling the helpline or applying online.", True),
        ("Can I apply for the grant via the website?", "You can apply for the grant online.", True),
        ("Can I apply for the grant online?", "You can apply for the grant by calling the helpline.", False),
        ("Can I apply for the grant online?", "You can apply for the grant by post but not online.", False),
        ("Can I apply for the grant online?", "You cannot apply for the grant online.", False),
        ("Can I apply for the grant online?", "You may apply for the grant and track progress online.", False),
        ("Can I apply for the grant online?", "You may apply for the grant if you registered online.", False),
        ("Can I apply for the travel grant online?", "You can apply for the housing grant online.", False),
        ("Can I apply for a travel grant from the council?",
         "You can apply for a travel grant from the university.", False),
        ("Can I apply for a discretionary grant from the Crown?",
         "applying for a discretionary grant - if you were a shareholder", True),
        ("Can I apply to register for CIS online?", "You can register for CIS online.", True),
        ("Can I register for CIS through the website as a sole trader?",
         "If you are a sole trader, you can register for CIS online.", True),
        ("Can I apply to register for CIS online?", "You can apply for gross payment status online.", False),
        ("Can I apply for the medal on behalf of the veteran?",
         "You can apply on behalf of a veteran if you have lasting power of attorney.", True),
        ("Can I apply for the medal on behalf of the veteran?",
         "You can apply for a medal if you served in the armed forces.", False),
        ("May I apply for my uncle’s medal on his behalf?",
         "You can apply for a medal if you served in the armed forces.", False),
        ("May I apply for my uncle’s medal on his behalf?",
         "You can apply on behalf of a veteran if you have lasting power of attorney.", True),
        ("Can I apply for a medal on behalf of a deceased veteran?",
         "You can apply on behalf of a veteran if you have lasting power of attorney.", False),
        ("Can I apply for a medal on behalf of a deceased veteran?",
         "You can apply for a medal on behalf of a veteran who has died if you are their next of kin.", True),
        ("Can I apply for the grant?", "Apply for a discretionary grant", False),
        ("Can I apply for the grant?", "applying for a discretionary grant - if you were a shareholder", True),
        ("Can I apply for and receive the grant?", "You will receive the grant if you live in the district.", False),
        ("Can I apply for and receive the grant?",
         "You may apply for the grant if you live in the district. You will receive the grant if you live in the district.", True),
        ("Will I receive a discretionary grant from the Crown?",
         "Applicants in this district may apply for the grant.", False),
        ("Can I apply for and receive the grant?", "Applicants in this district may apply for the grant.", False),
        ("Will my application be approved?", "Applicants in this district can submit an application.", False),
        ("Will I get an application form?", "Applicants in this district can apply for a form.", True),
        ("Will I receive the grant?",
         "If you will receive a grant, you can apply for early processing.", False),
        ("Will I receive the grant?", "Applying does not mean that you will receive a grant.", False),
        ("Will I receive the grant?", "You will receive an application form for the grant.", False),
        ("Will I receive the grant?", "You may be able to get the grant if you are a resident.", False),
        ("Will I receive the £3,000 financial support?", "You may be eligible to apply for financial support.", False),
        ("Will the authority award me travel support?", "Residents can apply for travel support.", False),
        ("Will my travel support claim be approved?", "Residents can apply online.", False),
        ("If I apply for a discretionary payment, will I receive it?",
         "The council can check if you are eligible for a discretionary payment.", False),
        ("Am I eligible for the grant?", "You may be eligible to apply for the grant.", False),
        ("Do I qualify for the grant?", "The council can check if you are eligible for the grant.", False),
        ("Am I eligible to apply for the grant?", "Residents may apply for the grant.", True),
        ("Do I qualify for the grant?", "Applicants who reside in the district qualify for the grant.", True),
        ("Will I be eligible for a travel grant?",
         "You can get a travel grant if you live in the district.", True),
        ("Will I receive a travel grant?", "You can get a travel grant if you live in the district.", False),
        ("Will I be eligible for a travel grant?", "You may get a travel grant if you live in the district.", False),
        ("Will I be eligible for a travel grant?", "You can get a travel grant if you live in the district and:", False),
        ("Will I be eligible for a travel grant?", "You can receive a claim form if you live in the district.", False),
        ("Will I be eligible for a travel grant?", "You may apply for a travel grant if you live in the district.", False),
        ("Will I receive a decision letter?", "Applicants can request a copy of their decision letter.", True),
        ("Will I still receive guardians allowance payments for my dependant?",
         "You can apply for Guardian’s Allowance if you live in the district.", False),
        ("Will I continue to receive the grant?", "Residents in the district can apply for the grant.", False),
        ("Will I continue receiving the grant?",
         "You will continue to receive the grant if you reside in the district.", True),
        ("How much allowance will I get?", "You will receive £400 if you reside in the district.", False),
        ("What is my total amount of relief?", "You will receive £400 if you reside in the district.", False),
        ("Do I qualify and, if so, how much will I receive?",
         "You will receive £400 if you reside in the district.", False),
        ("Will I receive £400?", "You will receive £400 if you reside in the district.", True),
        ("If I receive a benefit, can I apply for the grant?",
         "Applicants in this district may apply for the grant.", True),
        ("Will I receive the grant?",
         "If the applicant lives in the district, the council will award the grant after application.", True),
    ],
)
def test_application_evidence_does_not_settle_award(question, clause, offered):
    packet, raw = setup()
    packet = packet.model_copy(update={"question": question, "policy": clause})
    binding = raw["binding"]
    binding["question_span"] = question
    binding["grounds"][0]["clauses"] = [clause]
    # The untrusted producer labels each citation as a sufficient whole-target rule.
    binding["grounds"][0]["direction"] = "sufficient"
    result = collect(request(packet), canonical(raw), with_fact_clarification=True)
    assert ("fact_clarification" in result) is offered
    if offered:
        assert resolve(packet, result["replies"], result["fact_clarification"], "yes")["answer"] == "yes"


@pytest.mark.parametrize(
    ("heading", "offered"),
    [("Apply for the records of someone who's deceased", True), ("Apply for someone else’s records", False)],
)
def test_deceased_service_record_rule_uses_its_policy_heading(heading, offered):
    clause = "You can apply for a copy of someone else’s service records if you are the next of kin."
    packet = Packet(
        question="Can I apply for a deceased person’s service records?",
        scenario="I have not said whether I am the next of kin.",
        policy=f"{heading}\n{clause}",
    )
    raw = response(packet, clause, {"a": {"condition": "I am the next of kin"}}, [["a"]])
    raw["binding"]["grounds"][0]["direction"] = "sufficient"
    result = collect(request(packet), canonical(raw), with_fact_clarification=True)
    assert ("fact_clarification" in result) is offered


@pytest.mark.parametrize(
    ("cite_research", "same_rule", "offered"),
    [(True, True, True), (False, True, False), (True, False, False)],
)
def test_researcher_role_requires_cited_option_under_the_requested_rule(cite_research, same_rule, offered):
    rule = "You can apply for a copy of someone else’s service records if any of the following apply:"
    kin = "you’re their immediate next of kin"
    research = "you have a general research interest"
    lines = ["Apply for the records of someone who's deceased", rule, kin]
    if not same_rule:
        lines.append("Apply for other records")
    lines.append(research)
    packet = Packet(
        question="Can I apply for a deceased person’s service records as a researcher?",
        scenario="I do not have next-of-kin consent. I have not said whether I have a general research interest.",
        policy="\n".join(lines),
    )
    raw = response(packet, rule, {"a": {"condition": "I have a general research interest"}}, [["a"]])
    ground = raw["binding"]["grounds"][0]
    ground.update(direction="sufficient", clauses=[rule, research if cite_research else kin])
    result = collect(request(packet), canonical(raw), with_fact_clarification=True)
    assert ("fact_clarification" in result) is offered


def test_eligibility_requirement_only_resolves_failure_of_the_requirement():
    packet = Packet(
        question="Am I eligible to wind up the company under these circumstances?",
        scenario="The company owes me the required minimum.",
        policy="To wind up a company you must:\nbe owed the required minimum\nbe able to prove the company cannot pay",
    )
    raw = response(packet, packet.policy, {"a": {"condition": "I can prove the company cannot pay"}}, [["a"]])
    ground = raw["binding"]["grounds"][0]
    ground.update(direction="necessary", polarity="no")
    result = collect(request(packet), canonical(raw), with_fact_clarification=True)
    offer = result["fact_clarification"]
    assert resolve(packet, result["replies"], offer, "yes")["answer"] == "abstain"
    assert resolve(packet, result["replies"], offer, "unknown")["answer"] == "abstain"
    assert resolve(packet, result["replies"], offer, "no")["answer"] == "no"

    ground.update(direction="exhaustive", polarity="yes")
    assert "fact_clarification" not in collect(request(packet), canonical(raw), with_fact_clarification=True)

    ground.update(direction="necessary", polarity="no")
    wrong_action = packet.model_copy(update={"question": "Am I eligible to receive the company's funds?"})
    raw["binding"]["question_span"] = wrong_action.question
    assert "fact_clarification" not in collect(request(wrong_action), canonical(raw), with_fact_clarification=True)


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
