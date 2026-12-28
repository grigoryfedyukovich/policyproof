from bench.policy_disagreement.r8_synthesis import narrative_prediction
from bench.policy_disagreement.r83_portfolio import paired, select
from bench.policy_disagreement.witness import cedar_domain


def test_fallback_prefers_complete_clause_even_when_decisions_differ():
    domain = cedar_domain()
    open_vector = "01" * 32
    backup = ("whole", "1" * 64)
    chosen = select(("clause", open_vector), backup)
    assert chosen == ("clause", open_vector)
    assert narrative_prediction([chosen[1]], {"status": "accepted", "facts": {}}, domain) == "open"
    assert select(("clause", "0" * 64), backup) == ("clause", "0" * 64)
    assert select(("clause", None), backup) == backup
    assert select(("clause", None), ("whole", None)) == ("none", None)


def test_paired_scores_distinguish_new_coverage_from_corrections():
    assert paired(
        {1: None, 2: None, 3: "yes", 4: "no", 5: "open"},
        {1: "yes", 2: "yes", 3: "no", 4: "yes", 5: "open"},
        {1: "yes", 2: "no", 3: "yes", 4: "yes", 5: "open"},
    ) == {
        "unanswered_to_correct": 1,
        "unanswered_to_wrong": 1,
        "correct_to_wrong": 1,
        "wrong_to_correct": 1,
        "correct_to_correct": 1,
    }
