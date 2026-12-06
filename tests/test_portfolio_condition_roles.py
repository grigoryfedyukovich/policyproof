from bench.portfolio_condition_comparison import condition_differences
from bench.portfolio_condition_roles import resolve


PACKET = {"policy": {"u001": "A permit is required.", "u002": "See the application guide.",
                     "u003": "A decision is needed."},
          "scenario": "The applicant holds a permit.", "fixed_answers": {"b1": "yes", "b2": "no"}}


def nomination(unit, branch, role, quote=None):
    return {"source_unit_id": unit, "branch_id": branch, "role": role, "scenario_quote": quote}


def test_filter_requires_exact_reported_fact_evidence_and_keeps_uncertain_units():
    raw = {"nominations": [
        nomination("u001", "b1", "reported_fact", "The applicant holds a permit."),
        nomination("u001", "b2", "reported_fact", "The applicant has no permit."),
        nomination("u002", "b1", "procedural_advice"),
        nomination("u003", "b1", "uncertain"),
    ]}
    before, after, removed, flagged = resolve(raw, PACKET)
    assert before["b1"] == set(PACKET["policy"].values())
    assert after == {"b1": {"A decision is needed."}, "b2": {"A permit is required."}}
    assert {(row["branch"], row["unit"]) for row in removed} == {("b1", "u001"), ("b1", "u002")}
    assert flagged == [{"branch": "b2", "unit": "u001", "role": "reported_fact", "status": "role_evidence_mismatch"}]


def test_a_wrong_role_can_remove_a_published_condition_and_duplicate_pairs_are_invalid():
    selection = nomination("u001", "b1", "rule_context")
    before, after, _, _ = resolve({"nominations": [selection]}, PACKET)
    expected = {"b1": ["A permit is required."], "b2": []}
    assert condition_differences(before, expected)["b1"]["omitted"] == []
    assert condition_differences(after, expected)["b1"]["omitted"] == ["A permit is required."]
    assert resolve({"nominations": [selection, selection]}, PACKET) is None


def test_duplicate_source_text_stays_when_one_occurrence_is_retained():
    packet = PACKET | {"policy": PACKET["policy"] | {"u004": "A permit is required."}}
    result = resolve({"nominations": [
        nomination("u001", "b1", "rule_context"),
        nomination("u004", "b1", "unresolved_condition"),
    ]}, packet)
    _, after, removals, _ = result
    assert after["b1"] == {"A permit is required."}
    assert removals[0]["removed_from_view"] is False
