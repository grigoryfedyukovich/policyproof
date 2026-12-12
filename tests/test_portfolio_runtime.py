import json

import pytest

from bench.portfolio_runtime import Comparison, Packet, collect, compare, evaluate, main, request, run
from bench.roadmap_full_inputs import digest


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
        "formula_for": "yes",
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


@pytest.mark.parametrize(
    ("scenario", "observed", "limit", "unit", "verification"),
    [
        ("Turnover was £90,000.", "90,000", "85,000", "£", "supported_under_bindings"),
        ("Turnover was £90,000.", "£90,000", "£85,000", "GBP", "supported_under_bindings"),
        ("Turnover was $90,000.", "90,000", "85,000", "GBP", "uncovered"),
        ("Turnover exceeded £90,000.", "90,000", "85,000", "£", "uncovered"),
        ("Turnover was about £90,000.", "90,000", "85,000", "£", "uncovered"),
        ("Turnover was £90,000-£95,000.", "90,000", "85,000", "£", "uncovered"),
        ("Turnover was £9,00.", "9,00", "85,000", "£", "uncovered"),
    ],
)
def test_quantity_binds_formatted_currency_without_assuming_exact_bounds(
    scenario, observed, limit, unit, verification
):
    clause = "Turnover must be more than £85,000."
    packet = Packet(question="Do I qualify?", scenario=scenario, policy=clause)
    fact = {
        "condition": "turnover exceeds the threshold",
        "source": "S",
        "quote": scenario,
        "comparison": {
            "kind": "quantity",
            "observed": observed,
            "limit": limit,
            "unit": unit,
            "operator": "gt",
            "rule_span": clause,
        },
    }
    checked = collect(request(packet), json.dumps(reply(packet, proof(clause, fact))).encode())
    assert checked["verification"] == verification
    if verification == "supported_under_bindings":
        assert checked["trace"][0]["comparisons"] == {"a": "true"}


def test_unknown_route_requirements_preserve_general_availability_and_conditions():
    clause = "Individuals may apply if they hold a permit."
    packet = Packet(question="Is there a way to apply?", scenario="", policy=clause)
    route = key(mode="route_availability", operation="apply")
    ground = proof(clause, {"condition": "holds a permit"}, claim=route)
    raw = reply(packet, ground, answered=route)
    raw["binding"]["target"] = route

    result = evaluate(packet, [raw])
    assert result["answer"] == "yes"
    assert result["verification"] == "uncovered"
    assert result["conditions"] == raw["binding"]["conditions"]
    assert result["trace"][0]["materiality"]["varied_atom"] == "a"


def test_sufficient_yes_rule_cannot_be_submitted_as_a_no_ground():
    clause = "A permit holder may apply. Other applicants cannot apply."
    packet = Packet(question="Can I apply?", scenario="I hold a permit.", policy=clause)
    fact = {"condition": "holds a permit", "source": "S", "quote": packet.scenario, "status": "true"}
    ground = proof(clause, fact, polarity="no")
    raw = reply(packet, ground, answer="no")

    result = collect(request(packet), json.dumps(raw).encode())
    assert result["answer"] == "no"
    assert result["verification"] == "uncovered"
    assert result["trace"][0]["reason"] == "insufficient_direction_for_no"

    ground["direction"] = "exhaustive"
    assert evaluate(packet, [raw])["verification"] == "contradiction"

    ground["direction"] = "necessary"
    ground["formula"] = [["!a"]]
    ground["clauses"] = ["Permit holders cannot apply."]
    packet = packet.model_copy(update={"policy": ground["clauses"][0]})
    assert evaluate(packet, [raw])["verification"] == "supported_under_bindings"


def test_explicit_no_formula_checks_an_exemption_and_preserves_route_scope():
    clause = "Permit holders do not have to file."
    packet = Packet(question="Do I have to file?", scenario="I hold a permit.", policy=clause)
    fact = {"condition": "holds a permit", "source": "S", "quote": packet.scenario, "status": "true"}
    ground = proof(clause, fact, polarity="no", formula_for="no")
    raw = reply(packet, ground, answer="no")

    result = collect(request(packet), json.dumps(raw).encode())
    assert result["answer"] == "no"
    assert result["verification"] == "supported_under_bindings"
    assert result["trace"][0]["formula_for"] == "no"

    ground["facts"]["a"] = {"condition": "holds a permit"}
    result = evaluate(packet, [raw])
    assert result["answer"] == "abstain"
    assert result["verification"] == "material_unknown"

    ground["facts"]["a"] = fact
    ground["scope"] = "route"
    result = evaluate(packet, [raw])
    assert result["answer"] == "abstain"
    assert result["trace"][0]["reason"] == "local_scope"


def test_new_requests_require_orientation_and_legacy_replays_keep_it():
    clause = "Permit holders can apply."
    packet = Packet(question="Can I apply?", scenario="I hold a permit.", policy=clause)
    fact = {"condition": "holds a permit", "source": "S", "quote": packet.scenario, "status": "true"}
    ground = proof(clause, fact)
    del ground["formula_for"]
    raw = reply(packet, ground)
    wire = request(packet)

    assert "formula_for" in json.loads(wire)["schema"]["$defs"]["Ground"]["required"]
    result = collect(wire, json.dumps(raw).encode())
    assert result["answer"] == raw["answer"]
    assert result["rationale"] == raw["rationale"]
    assert result["verification"] == "unavailable_bindings"
    capture = result["captures"][0]
    assert capture["status"] == "completed_with_invalid_binding"
    assert capture["binding_errors"] == [
        {"field": "binding.grounds.0.formula_for", "type": "missing"}
    ]

    replay = evaluate(packet, [raw])
    assert replay["verification"] == "supported_under_bindings"
    assert replay["trace"][0]["formula_for"] == "yes"
    assert "formula_for" not in ground


def test_exception_in_a_separate_clause_must_be_excluded_in_every_rule_branch():
    rule = "Residents must pay the fee."
    exception = "A resident with both a waiver and a refund is exempt from the fee."
    packet = Packet(
        question="Do I have to pay the fee?",
        scenario="I live here. I have a waiver. I do not have a refund.",
        policy=rule + "\n\n" + exception,
    )
    target = key(mode="personal_obligation", operation="pay the fee", modality="have to")
    ground = proof(
        rule,
        {"condition": "resident", "source": "S", "quote": "I live here.", "status": "true"},
        claim=target,
        exceptions=[{"quote": exception, "when": [["b", "c"]]}],
        formula=[["a", "!b"], ["a", "c"]],
    )
    ground["facts"].update(
        b={"condition": "has a waiver", "source": "S", "quote": "I have a waiver.", "status": "true"},
        c={"condition": "has a refund", "source": "S", "quote": "I do not have a refund.", "status": "false"},
    )
    raw = reply(packet, ground, answered=target)
    raw["binding"]["target"] = target
    wire = request(packet)
    result = collect(wire, json.dumps(raw).encode())
    assert result["trace"][0]["reason"] == "exception_outside_rule"

    ground["clauses"].append(exception)
    result = collect(wire, json.dumps(raw).encode())
    assert result["answer"] == "yes"
    assert result["verification"] == "uncovered"
    assert result["trace"][0]["reason"] == "exception_not_excluded"
    assert result["trace"][0]["counterexample"] == {"a": True, "b": True, "c": True}

    ground["formula"] = [["a", "!b"], ["a", "!c"]]
    result = collect(wire, json.dumps(raw).encode())
    assert result["verification"] == "supported_under_bindings"
    assert result["trace"][0]["exceptions"] == ground["exceptions"]

    unknown = packet.model_copy(update={"scenario": "I live here. I have a waiver."})
    ground["facts"]["c"] = {"condition": "has a refund"}
    result = collect(request(unknown), json.dumps(raw).encode())
    assert result["answer"] == "abstain"
    assert result["verification"] == "material_unknown"
    assert result["trace"][0]["materiality"]["varied_atom"] == "c"

    ground["exceptions"][0]["when"] = [["b", "d"]]
    result = collect(wire, json.dumps(raw).encode())
    assert result["trace"][0]["reason"] == "invalid_exception_formula"


def test_open_ended_criteria_cannot_be_verified_as_a_binary_answer():
    clause = "Permit holders are exempt from the fee."
    packet = Packet(
        question="What are the exemption requirements?",
        scenario="I have a permit.",
        policy=clause,
    )
    target = key(mode="criteria", operation="list exemption requirements", modality="criteria")
    ground = proof(
        clause,
        {"condition": "has a permit", "source": "S", "quote": packet.scenario, "status": "true"},
        claim=target,
    )
    raw = reply(packet, ground, answered=target)
    raw["binding"]["target"] = target
    raw["binding"]["obligation"] = "missing_clause"
    raw["binding"]["obligation_detail"] = "Find the complete exemption rule."
    raw_bytes = json.dumps(raw).encode()
    result = collect(request(packet), raw_bytes)
    assert result["answer"] == "abstain"
    assert result["unchecked_answer"] == "abstain"
    assert result["rationale"] == raw["rationale"]
    assert result["verification"] == "criteria_response"
    assert result["trace"] == [{"reply": 0, "status": "criteria_response"}]
    assert result["captures"][0]["response"] == raw_bytes.decode()

    sent = []

    def transport(wire):
        sent.append(wire)
        return raw_bytes

    assert run(packet, transport, max_calls=2)["verification"] == "criteria_response"
    assert sent == [request(packet)]
    assert evaluate(packet, [raw])["answer"] == "yes"


@pytest.mark.parametrize(
    ("question", "answer"),
    [
        ("Which documents must I provide?", "abstain"),
        ("List the eligibility requirements.", "abstain"),
        ("Do I meet the eligibility requirements?", "yes"),
        ("What are the requirements, and do I meet them?", "yes"),
        ("What if I meet the requirements?", "yes"),
    ],
)
def test_criteria_routing_respects_the_original_question_without_a_binding(question, answer):
    packet = Packet(question=question, scenario="", policy="Permit holders can apply.")
    raw = {"answer": "yes", "rationale": "The permit requirement applies."}
    result = collect(request(packet), json.dumps(raw).encode())
    assert result["answer"] == answer
    assert result["rationale"] == raw["rationale"]


def test_legacy_exception_quotes_replay_but_new_replies_require_an_applicability_formula():
    clause = "Residents without a waiver qualify for relief."
    packet = Packet(question="Do I qualify?", scenario="I have no waiver.", policy=clause)
    ground = proof(
        clause,
        {"condition": "has no waiver", "source": "S", "quote": packet.scenario, "status": "true"},
        exceptions=["without a waiver"],
    )
    raw = reply(packet, ground)
    wire = request(packet)
    schema = json.loads(wire)["schema"]["$defs"]
    assert schema["Ground"]["properties"]["exceptions"]["items"] == {
        "$ref": "#/$defs/ExceptionBinding"
    }
    assert set(schema["ExceptionBinding"]["required"]) == {"quote", "when"}

    result = collect(wire, json.dumps(raw).encode())
    assert result["answer"] == "yes"
    assert result["verification"] == "unavailable_bindings"
    assert result["captures"][0]["status"] == "completed_with_invalid_binding"
    assert evaluate(packet, [raw])["verification"] == "supported_under_bindings"


@pytest.mark.parametrize(
    ("source", "quote", "bound", "observed", "unit", "result"),
    [
        ("I worked over 7 years.", "over 7 years", "gt", "7", "years", "true"),
        ("I worked over 6 months.", "over 6 months", "gt", "6", "months", "true"),
        ("I worked at least 6 months.", "at least 6 months", "ge", "6", "months", "unknown"),
        ("I worked under 6 months.", "under 6 months", "lt", "6", "months", "false"),
        ("I worked over 5 months.", "over 5 months", "gt", "5", "months", "unknown"),
        ("I worked over 7 years.", "7 years", "gt", "7", "years", None),
        ("I worked no more than 7 years.", "more than 7 years", "gt", "7", "years", None),
        ("I worked around 7 years.", "around 7 years", "gt", "7", "years", None),
        ("I worked over 7 days.", "over 7 days", "gt", "7", "days", None),
    ],
)
def test_bounded_duration_requires_a_cited_qualifier_and_proven_threshold(
    source, quote, bound, observed, unit, result
):
    clause = "Applicants qualify with more than 6 months of work."
    packet = Packet(question="Do I qualify?", scenario=source, policy=clause)
    fact = {
        "condition": "work lasted more than six months",
        "source": "S",
        "quote": quote,
        "comparison": {
            "kind": "quantity",
            "observed": observed,
            "observed_unit": unit,
            "observed_bound": bound,
            "limit": "6",
            "unit": "months",
            "operator": "gt",
            "rule_span": clause,
        },
    }
    checked = collect(request(packet), json.dumps(reply(packet, proof(clause, fact))).encode())
    trace = checked["trace"][0]
    if result is None:
        assert trace["reason"] == "unbound_comparison"
    else:
        assert trace["comparisons"] == {"a": result}
        assert checked["answer"] == ("yes" if result == "true" else "abstain")


def test_clipping_a_rule_quote_cannot_reverse_the_policy_comparator():
    clause = "more than 6 months"
    packet = Packet(
        question="Do I qualify?",
        scenario="I worked 7 months.",
        policy="Applicants qualify with no more than 6 months of work.",
    )
    fact = {
        "condition": "work lasted more than six months",
        "source": "S",
        "quote": packet.scenario,
        "comparison": {
            "kind": "quantity",
            "observed": "7",
            "limit": "6",
            "unit": "months",
            "operator": "gt",
            "rule_span": clause,
        },
    }
    result = evaluate(packet, [reply(packet, proof(clause, fact))])
    assert result["trace"][0]["reason"] == "unbound_comparison"
    assert result["verification"] == "uncovered"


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


@pytest.mark.parametrize(("written", "observed", "expected"), [
    ("19th September 2021", "19th September 2021", "false"),
    ("20th September 2021", "20th September 2021", "true"),
    ("21st September 2021", "21st September 2021", "true"),
    ("21th September 2021", "21th September 2021", None),
    ("0 September 2021", "0 September 2021", None),
    ("20th September 2021", "September 2021", None),
])
def test_ordinal_dates_keep_exact_day_binding_and_comparator_scope(written, observed, expected):
    clause = "The exclusion applies on or after 20 September 2021."
    scenario = f"I reached the relevant age on the {written}."
    check = Comparison(kind="date", observed=observed, limit="20 September 2021", unit="", operator="ge", rule_span=clause)
    assert compare(scenario, scenario, check, [clause], clause) == expected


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


@pytest.mark.parametrize(
    ("max_calls", "changed_target", "echo_case", "verification"),
    [
        (1, False, None, "uncovered"),
        (2, False, None, "supported_under_bindings"),
        (2, True, None, "uncovered"),
        (2, False, "match", "supported_under_bindings"),
        (2, False, "wrong_atom", "uncovered"),
        (2, False, "extra_echo_field", "uncovered"),
        (2, False, "extra_reply_field", "uncovered"),
    ],
)
def test_fact_rebinding_is_bounded_and_preserves_the_original_target(
    max_calls, changed_target, echo_case, verification
):
    clause = "Temporary members who submit identification can apply."
    packet = Packet(
        question="What are the requirements, and can I apply?",
        scenario="I am a temporary member. I have submitted identification.",
        policy=clause,
    )
    first = proof(
        clause,
        {
            "condition": "temporary member",
            "source": "S",
            "quote": "I am a temporary member.",
            "status": "true",
        },
        formula=[["a", "b", "c"]],
    )
    first["facts"].update(
        b={
            "condition": "submitted identification",
            "source": "S",
            "quote": "I have submitted identification.",
            "status": "true",
        },
        c={"condition": "policy requires identification", "status": "true"},
    )
    repaired = first | {
        "formula": [["a", "b"]],
        "facts": {atom: first["facts"][atom] for atom in ("a", "b")},
    }
    raw = reply(packet, first)
    repaired_raw = reply(packet, repaired)
    if changed_target:
        different = key(operation="renew membership")
        repaired.update(claim=different)
        repaired_raw["binding"].update(target=different, answered=different)
    requests = []
    responses = []

    def transport(wire):
        payload = json.loads(wire)
        requests.append(payload)
        candidate = raw if len(requests) == 1 else repaired_raw
        if len(requests) == 2 and echo_case is not None:
            echo = payload["refinement"] | {"detail": "Moved the policy text to the rule."}
            if echo_case == "wrong_atom":
                echo["fact_atom"] = "a"
            if echo_case == "extra_echo_field":
                echo["new_atom"] = "d"
            candidate = candidate | {"refinement": echo}
            if echo_case == "extra_reply_field":
                candidate["additional"] = "unexpected"
        response = json.dumps(candidate).encode()
        responses.append(response)
        return response

    result = run(packet, transport, max_calls=max_calls)
    assert result["answer"] == "yes"
    assert result["verification"] == verification
    assert result["trace"][0]["fact_atom"] == "c"
    assert len(requests) == max_calls
    if max_calls == 2:
        repair = requests[1]["refinement"]
        assert (repair["kind"], repair["ground_index"], repair["fact_atom"]) == ("rebind_fact", 0, "c")
        assert requests[0]["inputs"] == requests[1]["inputs"]
    if changed_target:
        assert result["captures"][1]["refinement_status"] == "unusable_fact_rebinding"
        assert len(result["replies"]) == 1
    if echo_case is not None:
        capture = result["captures"][1]
        assert capture["response"] == responses[1].decode()
        assert capture["response_sha256"] == digest(responses[1])
        if echo_case == "match":
            assert capture["ignored_refinement_echo"] is True
            assert len(result["replies"]) == 2
            assert "refinement" not in result["replies"][1]
        else:
            assert capture["status"] == "invalid_reply"
            assert len(result["replies"]) == 1


def test_fact_rebinding_echo_requires_an_explicit_matching_refinement_request():
    packet = Packet(question="Can I apply?", scenario="", policy="Permit holders can apply.")
    echo = {"kind": "rebind_fact", "ground_index": 0, "fact_atom": "a", "detail": "Rechecked."}
    raw = json.dumps({"answer": "yes", "rationale": "Permit holders can apply.", "refinement": echo}).encode()

    initial = collect(request(packet), raw)
    assert initial["answer"] == "failure"
    assert initial["captures"][0]["status"] == "invalid_reply"

    followup = collect(request(packet, obligation=echo | {"detail": "Recheck the fact."}), raw)
    assert followup["answer"] == "yes"
    assert followup["captures"][0]["ignored_refinement_echo"] is True


def test_invalid_optional_binding_preserves_direct_reply_without_refinement():
    packet = Packet(question="Can I appeal?", scenario="", policy="Appeals are accepted.")
    raw = b'{"answer":"yes","rationale":"Appeals are accepted.","binding":{"target":"appeal"}}'
    sent = []

    def transport(wire):
        sent.append(wire)
        return raw

    result = run(packet, transport, max_calls=2)
    assert sent == [request(packet)]
    assert result["answer"] == "yes"
    assert result["rationale"] == "Appeals are accepted."
    assert result["verification"] == "unavailable_bindings"
    (capture,) = result["captures"]
    assert capture["status"] == "completed_with_invalid_binding"
    assert capture["request_sha256"] == digest(sent[0])
    assert capture["response_sha256"] == digest(raw)
    assert capture["response"] == raw.decode()
    assert {"field": "binding.target", "type": "model_type"} in capture["binding_errors"]


def test_invalid_direct_reply_is_not_salvaged_with_invalid_binding():
    packet = Packet(question="Can I appeal?", scenario="", policy="Appeals are accepted.")
    invalid_replies = (
        b'{"answer":"yes","rationale":"  ","binding":"invalid"}',
        b'{"answer":"maybe","rationale":"There is an appeal route.","binding":"invalid"}',
    )
    for raw in invalid_replies:
        result = collect(request(packet), raw)
        assert result["answer"] == "failure"
        assert result["captures"][0]["status"] == "invalid_reply"


def test_request_and_collect_cli_keep_canonical_bytes(tmp_path, monkeypatch, capsysbinary):
    packet = Packet(question="Can I appeal?", scenario="", policy="Appeals are accepted.")
    case_file = tmp_path / "case.json"
    request_file = tmp_path / "request.json"
    response_file = tmp_path / "first-reply.json"
    result_file = tmp_path / "result.json"
    case_file.write_text(json.dumps(packet.model_dump()))
    response_file.write_bytes(b'{"answer":"yes","rationale":"Appeals are accepted."}')
    monkeypatch.setattr("sys.argv", ["portfolio_runtime", "request", "--input", str(case_file)])
    main()
    assert capsysbinary.readouterr().out == request(packet)
    monkeypatch.setattr(
        "sys.argv",
        ["portfolio_runtime", "request", "--input", str(case_file), "--output", str(request_file)],
    )
    main()
    wire = request_file.read_bytes()
    assert wire == request(packet)
    assert json.loads(wire)["schema"]["$defs"]["Binding"]["properties"]["target"] == {
        "$ref": "#/$defs/Key"
    }
    monkeypatch.setattr(
        "sys.argv",
        [
            "portfolio_runtime",
            "collect",
            "--input",
            str(request_file),
            "--response",
            str(response_file),
            "--output",
            str(result_file),
        ],
    )
    main()
    result = json.loads(result_file.read_bytes())
    assert result["answer"] == "yes"
    assert result["evidence_mode"] == "supplied_canonical_request_and_reply_delivery_unverified"
    assert result["captures"][0]["request_sha256"] == digest(wire)
    with pytest.raises(ValueError, match="canonical runtime request"):
        collect(wire + b"\n", response_file.read_bytes())
