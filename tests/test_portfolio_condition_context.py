from bench.portfolio_condition_context import context_features


def packet():
    return {
        "question": "Can I prove property ownership?", "scenario": "The house is in Kent.",
        "fixed_answers": {"b1": "yes", "b2": "no"},
        "policy": {
            "u001": "<h2>Property ownership</h2>",
            "u002": "<p>Show one of the following:</p>",
            "u003": "<li>a freehold</li>",
            "u004": "<li>a long lease</li>",
            "u005": "<h2>Contact details</h2>",
            "u006": "<p>Contact the office.</p>",
        },
    }


def test_fragment_keeps_its_own_lead_in_and_heading_only():
    case = packet()
    vectors = {(slot, text): features for slot, text, features, _ in context_features(case)}
    member = vectors["b1", case["policy"]["u003"]]
    assert member["structure/list_cue=any"] == 1.0
    assert member["heading/term=ownership"] == 1.0
    assert member["yes/structure/has_lead_in"] == 1.0
    contact = vectors["b2", case["policy"]["u006"]]
    assert "structure/has_lead_in" not in contact
    assert "heading/term=ownership" not in contact


def test_context_vectorization_does_not_consult_published_conditions():
    case = packet()
    first = list(context_features(case | {"conditions": {"b1": [], "b2": ["<li>a long lease</li>"]}}))
    second = list(context_features(case | {"conditions": {"b1": ["<li>a freehold</li>"], "b2": []}}))
    assert first == second
