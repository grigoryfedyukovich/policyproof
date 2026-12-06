from bench.portfolio_condition_learning import _dot
from bench.portfolio_condition_ranking import _rank_metrics, branch_features, train_pairwise, training_branches


def policy_case():
    yes = "<li>A permit is required.</li>"
    no = "<li>A prohibition prevents approval.</li>"
    return {
        "question": "Can the applicant proceed?", "scenario": "An application is pending.",
        "policy": {"u001": yes, "u002": no, "u003": "<p>See the website for advice.</p>"},
        "fixed_answers": {"b1": "yes", "b2": "no"}, "conditions": {"b1": [yes], "b2": [no]},
    }


def test_pairwise_training_compares_only_units_from_the_same_branch():
    case = policy_case()
    branch_rows = training_branches([case])
    assert len(branch_rows) == 2
    for polarity, (positives, negatives) in zip(("yes", "no"), branch_rows, strict=True):
        assert len(positives) == 1 and len(negatives) == 2
        assert all(branch[f"answer={polarity}"] == 1.0
                   for branch in (*positives, *(features for features, _ in negatives)))


def test_same_unit_can_rank_differently_between_fixed_answers():
    case = policy_case()
    weights, records = train_pairwise([case])
    values = {(slot, text): _dot(weights, features) for slot, text, features, _ in branch_features(case)}
    yes = case["conditions"]["b1"][0]
    no = case["conditions"]["b2"][0]
    assert records["pair_updates"] > 0
    assert values["b1", yes] > values["b1", no]
    assert values["b2", no] > values["b2", yes]


def test_rank_metrics_give_ties_half_credit_and_no_separating_threshold():
    case = {"conditions": {"branch": ["required"]}}
    rows = [("branch", "required", 2), ("branch", "tie", 2), ("branch", "lower", 0)]
    assert _rank_metrics(case, rows) == {
        "branch_auc": [.75], "recall_at_gold_count": [.5], "exact_threshold_exists": False,
    }
