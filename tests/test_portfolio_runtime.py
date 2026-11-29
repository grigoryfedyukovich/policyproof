import json

from bench.portfolio_runtime import Packet, evaluate, request, run


def key(**updates):
    return (
        dict(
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
        | updates
    )


def reply(packet, ground, *, answer="yes", answered=None):
    return {
        "answer": answer,
        "rationale": "Direct reply.",
        "binding": {
            "target": key(),
            "answered": answered or key(),
            "question_span": packet.question,
            "grounds": [ground],
            "conditions": ["If the applicable requirement is met."],
        },
    }


def proof(clause, facts, **updates):
    return {
        "claim": key(),
        "argument": "The cited requirement applies.",
        "polarity": "yes",
        "scope": "target",
        "direction": "sufficient",
        "clauses": [clause],
        "formula": [["a"]],
        "facts": {"a": facts},
    } | updates


def test_recompute_units_and_operand_changes():
    clause = "Applicants qualify with at least 20 hours."
    p = Packet(question="Do I qualify?", scenario="I work 19 hours.", policy=clause)
    fact = dict(
        condition="reported hours meet the threshold",
        status="true",
        source="S",
        quote="I work 19 hours.",
        comparison={
            "kind": "quantity",
            "observed": "19",
            "limit": "20",
            "unit": "hours",
            "operator": "ge",
            "rule_span": clause,
        },
    )
    checked = evaluate(p, [reply(p, proof(clause, fact))])
    assert checked["verification"] == "defeated_ground"
    assert checked["answer"] == "abstain"
    proper = p.model_copy(update={"scenario": "I work 20 hours."})
    corrected = fact | {
        "quote": proper.scenario,
        "comparison": fact["comparison"] | {"observed": "20"},
    }
    assert (
        evaluate(proper, [reply(proper, proof(clause, corrected))])["verification"]
        == "supported_under_bindings"
    )
    wrong = corrected | {"comparison": corrected["comparison"] | {"unit": "days"}}
    assert evaluate(proper, [reply(proper, proof(clause, wrong))])["verification"] == "uncovered"


def test_month_is_interval_and_strict_cutoff_is_recomputed():
    clause = "Applicants qualify with a test before 15 February 2001."
    p = Packet(question="Do I qualify?", scenario="My test was in February 2001.", policy=clause)
    fact = dict(
        condition="test before cutoff",
        status="true",
        source="S",
        quote=p.scenario,
        comparison={
            "kind": "date",
            "observed": "February 2001",
            "limit": "15 February 2001",
            "unit": "",
            "operator": "lt",
            "rule_span": clause,
        },
    )
    assert evaluate(p, [reply(p, proof(clause, fact))])["verification"] == "material_unknown"


def test_unknown_blocks_repetition_but_preserves_an_independent_ground():
    clause = "Applicants qualify when residence is established."
    p = Packet(
        question="Do I qualify?",
        scenario="I have a waiver.",
        policy=clause + " A waiver also qualifies.",
    )
    unknown = proof(clause, {"condition": "residence established"})
    original = reply(p, unknown)
    legacy = {"answer": "yes", "rationale": "Second generator repeats the answer."}
    hold = evaluate(p, [original, legacy])
    assert hold["answer"] == "abstain" and hold["conditions"]
    alternate = proof(
        "A waiver also qualifies.",
        {
            "condition": "holds waiver",
            "source": "S",
            "quote": p.scenario,
            "status": "true",
        },
        argument="The independent waiver supplies eligibility.",
    )
    assert evaluate(p, [original, reply(p, alternate)])["answer"] == "yes"


def test_target_change_and_local_exclusion_cannot_answer_global_question():
    clause = "The panel route requires a nomination."
    p = Packet(question="Do I qualify?", scenario="", policy=clause)
    local = proof(
        clause, {"condition": "nomination"}, scope="route", polarity="no", direction="necessary"
    )
    result = evaluate(p, [reply(p, local, answer="no")])
    assert result["answer"] == "abstain"
    mismatch = evaluate(
        p, [reply(p, local, answered=key(mode="route_availability", route="panel"))]
    )
    assert mismatch["verification"] == "target_mismatch"


def test_recorded_transport_is_bounded_and_ignores_case_identifiers():
    p = Packet(question="Can I appeal?", scenario="", policy="Appeals are accepted.")
    captured = []

    def transport(wire):
        captured.append(wire)
        return b'{"answer":"yes","rationale":"Appeals are accepted."}'

    assert run(p, transport, max_calls=2)["verification"] == "unavailable_bindings"
    assert captured == [request(p)]
    extra = json.loads(captured[0])
    assert set(extra["inputs"]) == {"question", "scenario", "policy"}
    assert run(p, transport, packet_bytes=1)["captures"][0]["status"] == "packet_limit"
    assert len(captured) == 1
