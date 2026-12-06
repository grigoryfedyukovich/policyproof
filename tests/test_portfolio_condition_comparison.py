from bench.portfolio_condition_comparison import (
    ARMS, _fixed_case, _resolve, _resolve_assignments, condition_differences, wrong_branch_units,
)


def test_fixed_answers_cannot_be_changed_and_all_branch_slots_are_required():
    fixed = {"b1": "no", "b2": "yes"}
    policy = {"u001": "Requirement"}
    assert _resolve({"condition_ids_by_branch": {"b1": ["u001"], "b2": []}}, policy, fixed) == {
        "b1": {"Requirement"}, "b2": set(),
    }
    for malformed in (
        {"condition_ids_by_branch": {"b1": []}},
        {"condition_ids_by_branch": {"b1": ["u999"], "b2": []}},
        {"condition_ids_by_branch": {"b1": ["u001", "u001"], "b2": []}},
        {"condition_ids_by_branch": {"b1": [], "b2": []}, "answer": "no"},
    ):
        assert _resolve(malformed, policy, fixed) is None


def test_shared_extra_and_omitted_conditions_are_counted_per_branch():
    responses = {"b1": {"A", "B"}, "b2": {"C"}}
    reference = {"b1": ["A", "C"], "b2": ["B"]}
    assert condition_differences(responses, reference) == {
        "b1": {"shared": ["A"], "added": ["B"], "omitted": ["C"]},
        "b2": {"shared": [], "added": ["C"], "omitted": ["B"]},
    }


def test_fixed_case_arms_differ_only_in_the_demonstration_conditions():
    policy = {"u001": "An application needs a permit."}
    case = {"policy": policy, "scenario": "", "question": "Can I apply?"}
    example = {"question": "Can I renew?", "scenario": "", "policy": {"u017": "Renew before expiry."}}
    shown, gold, requests = _fixed_case(case, [["yes", [policy["u001"]]]], example, [
        {"answer": "yes", "condition_ids": ["u017"]},
    ])
    assert shown == case | {"fixed_answers": {"b1": "yes"}}
    assert gold == {"b1": [policy["u001"]]}
    before, after = (requests[arm] for arm in ARMS)
    annotated = after["inputs"]["training_example"].copy()
    assert annotated.pop("published_conditions") == {"condition_ids_by_branch": {"b1": ["u017"]}}
    assert after | {"inputs": after["inputs"] | {"training_example": annotated}} == before


def test_unit_assignments_can_apply_to_either_both_or_neither_branch():
    fixed = {"b1": "no", "b2": "yes"}
    policy = {"u001": "A", "u002": "B", "u003": "C"}
    assignments = [{"unit_id": "u001", "branch_ids": ["b1", "b2"]},
                   {"unit_id": "u002", "branch_ids": ["b2"]}]
    assert _resolve_assignments({"assignments": assignments}, policy, fixed) == {
        "b1": {"A"}, "b2": {"A", "B"},
    }
    assert _resolve_assignments({"assignments": []}, policy, fixed) == {"b1": set(), "b2": set()}
    for item in (assignments[0], {"unit_id": "u002", "branch_ids": ["b3"]},
                 {"unit_id": "u003", "branch_ids": []}, {"unit_id": "u005", "branch_ids": ["b2"]}):
        assert _resolve_assignments({"assignments": [*assignments, item]}, policy, fixed) is None


def test_wrong_branch_counts_exclude_extra_units_absent_from_both_references():
    gold = {"b1": ["no-only", "shared"], "b2": ["yes-only", "shared"]}
    selected = {"b1": {"yes-only", "shared", "unrelated"}, "b2": {"yes-only", "shared"}}
    assert wrong_branch_units(condition_differences(selected, gold), gold) == {"b1": ["yes-only"], "b2": []}
