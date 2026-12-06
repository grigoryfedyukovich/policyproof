from bench.portfolio_interpretation_benchmark import KEYED_PROTOCOL, execute, request, score
from bench.portfolio_interpretation_cases import cases, rule
from bench.portfolio_interpretation_scope_controls import cases as scope_cases


def test_executor_distinguishes_a_failed_route_from_a_missing_fact():
    rules = [rule("A", "yes", ["permit"]), rule("B", "yes", ["sponsor"])]
    absent = execute({"permit": "false", "sponsor": "false"}, rules, False)
    unknown = execute({"permit": "false", "sponsor": "unknown"}, rules, False)
    covered = execute({"permit": "true", "sponsor": "unknown"}, rules, False)
    assert absent["answer"] == unknown["answer"] == "abstain"
    assert absent["material_unknowns"] == []
    assert unknown["material_unknowns"] == ["sponsor"]
    assert covered["answer"] == "yes"
    assert covered["material_unknowns"] == []


def test_score_reports_right_answer_with_wrong_target_and_keeps_missing_cases():
    public, expected = cases()
    cid = next(k for k, x in expected["cases"].items() if x["control_name"] == "negotiation-permission")
    packet = public[cid]
    wrong = {
        "target": "duty", "negated": True,
        "facts": {"above_threshold": {"value": "true", "quote": packet["scenario"]}},
        "rules": [rule("A", "yes", ["above_threshold"]), rule("B", "no", ["!above_threshold"])],
    }
    result = score(public, expected, {cid: wrong})
    assert result["cases"][cid]["checks"]["answer"]
    assert not result["cases"][cid]["checks"]["target"]
    assert not result["cases"][cid]["checks"]["rules_and_conditions"]
    assert result["totals"]["enrolled"] == 28
    assert result["totals"]["missing"] == 27


def test_exact_but_irrelevant_quote_does_not_count_as_fact_grounding():
    public, expected = cases()
    cid, truth = next((k, x) for k, x in expected["cases"].items() if x["control_name"] == "negotiation-distractor")
    prediction = {
        "target": truth["target"], "negated": truth["negated"], "rules": truth["rules"],
        "facts": {"above_threshold": {"value": "true", "quote": "The building has 40 offices."}},
    }
    row = score(public, expected, {cid: prediction})["cases"][cid]
    assert row["checks"]["facts"]
    assert not row["checks"]["fact_grounding"]


def test_public_case_ids_and_requests_exclude_oracle_fields():
    public, expected = cases()
    assert all(cid.startswith("c-") and len(cid) == 26 for cid in public)
    assert all("derived" not in packet and "fact_quote_anchors" not in packet and
               "family" not in packet for packet in public.values())
    assert len(expected["counterfactuals"]) == 21


def test_keyed_protocol_requires_one_offered_key_in_target_id():
    public, expected = cases()
    cid, truth = next((k, x) for k, x in expected["cases"].items() if x["control_name"] == "negotiation-permission")
    packet = public[cid]
    schema = request(packet, protocol=KEYED_PROTOCOL)["schema"]
    assert schema["properties"]["target_id"]["enum"] == ["duty", "permission"]
    assert "target" not in schema["properties"]
    assert "target_id" in schema["required"]
    reply = {
        "target_id": truth["target"], "negated": truth["negated"], "rules": truth["rules"],
        "facts": {"above_threshold": {"value": "true", "quote": packet["scenario"]}},
    }
    outcomes = score(public, expected, {cid: reply}, protocol=KEYED_PROTOCOL)
    assert all(outcomes["cases"][cid]["checks"].values())
    for invalid in (
        reply | {"target_id": packet["target_vocabulary"]["permission"]},
        reply | {"target_id": "unoffered"},
        reply | {"target": "permission"},
        {k: v for k, v in reply.items() if k != "target_id"} | {"target": "permission"},
    ):
        assert score(public, expected, {cid: invalid}, protocol=KEYED_PROTOCOL)["cases"][cid]["status"] == "invalid"


def test_scope_holdout_separates_local_rejection_open_routes_and_global_veto():
    public, expected = scope_cases()
    oracle = {row["control_name"]: row for row in expected["cases"].values()}
    assert cases()[0].keys().isdisjoint(public)
    assert len(public) == 24
    assert len(expected["counterfactuals"]) == 20
    assert oracle["archive-staff-no"]["derived"]["answer"] == "no"
    assert oracle["archive-guest-yes"]["derived"]["answer"] == "yes"
    assert oracle["archive-open-unknown"]["derived"]["status"] == "unresolved"
    assert oracle["archive-open-unknown"]["derived"]["material_unknowns"] == []
    assert oracle["archive-closed-no"]["derived"]["answer"] == "no"
    assert oracle["carrier-global-veto"]["derived"]["answer"] == "no"
    assert oracle["carrier-veto-unknown"]["derived"]["material_unknowns"] == ["leaking"]
    assert oracle["fellowship-committee-unknown"]["derived"]["answer"] == "yes"
    assert oracle["fellowship-committee-unknown"]["derived"]["material_unknowns"] == []
