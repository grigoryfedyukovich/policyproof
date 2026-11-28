"""Check exact-evidence admission and directional consequences."""

from copy import deepcopy

import pytest

from bench.portfolio_admission import project_candidate, validate_admission
from bench.roadmap_full_inputs import policy_id

POLICY = "A claim can be filed online only by a resident. An in-person filing is also available."
SUPPLEMENT = "A resident qualifies for the online procedure only with a current card."


def _cite(source: str, quote: str) -> dict[str, str]:
    return {"source": source, "quote": quote}


def _case(answer: str) -> dict:
    return {
        "question": "Can a nonresident visitor file a claim online?",
        "scenario": "I am a nonresident visitor. My card is current.",
        "candidate": {"answer": answer, "rationale": "Online residence requirement."},
        "evidence": [{"candidate_id": "supplement-1", "text": SUPPLEMENT}],
        "published": "unused",
    }


def _review(direction: str = "necessary") -> dict:
    return {
        "target": "exact",
        "proposition": "Whether the visitor can file a claim online",
        "rationale": "Residence is necessary for the online procedure.",
        "rule": {
            "direction": direction,
            "formula": [["a"]],
            "evidence": [
                _cite(policy_id(POLICY), "A claim can be filed online only by a resident.")
            ],
        },
        "facts": {"a": ["residence", "false", _cite("S", "I am a nonresident visitor.")]},
    }


def test_candidate_projection_uses_only_candidate_fields():
    result = {
        "answer": "yes",
        "proposition": "Uses online procedure",
        "rationale": "Residence requirement met.",
        "evidence": {"source": "S", "quote": "I live here", "gold": "no"},
        "published": "no",
        "reference": "no",
        "gap": "irrelevant",
    }
    assert project_candidate(result) == {
        "answer": "yes",
        "proposition": "Uses online procedure",
        "grounds": {
            "rationale": "Residence requirement met.",
            "evidence": _cite("S", "I live here"),
        },
    }
    with pytest.raises(ValueError, match="binary"):
        project_candidate({"answer": "abstain"})


@pytest.mark.parametrize(
    ("direction", "status", "answer", "decision", "possible"),
    [
        ("necessary", "false", "no", "admit", ["no"]),
        ("necessary", "false", "yes", "reject", ["no"]),
        ("necessary", "true", "yes", "hold", ["yes", "no"]),
        ("sufficient", "false", "no", "hold", ["yes", "no"]),
        ("sufficient", "true", "yes", "admit", ["yes"]),
        ("sufficient", "true", "no", "reject", ["yes"]),
        ("exhaustive", "false", "no", "admit", ["no"]),
        ("exhaustive", "true", "yes", "admit", ["yes"]),
    ],
)
def test_direction_controls_implication(direction, status, answer, decision, possible):
    case = _case(answer)
    review = _review(direction)
    if status == "true":
        case["scenario"] = "I am a resident."
        review["facts"]["a"] = ["residence", "true", _cite("S", case["scenario"])]
    result = validate_admission(case, review, POLICY)
    assert result["decision"] == decision
    assert result["possible"] == possible


def test_alternatives_and_exceptions_produce_a_material_completion_pair():
    review = _review("exhaustive")
    review["rule"]["formula"] = [["a", "!b"], ["c"]]
    review["facts"]["b"] = ["expired card", "false", _cite("S", "My card is current.")]
    review["facts"]["c"] = ["temporary filing authorization", "unknown", None]
    result = validate_admission(_case("no"), review, POLICY)
    assert result["decision"] == "hold"
    assert result["reason"] == "material_unknown"
    assert result["materiality"] == {"varied_atom": "c", "yes": {"c": True}, "no": {"c": False}}

    review["rule"]["direction"] = "sufficient"
    assert validate_admission(_case("no"), review, POLICY)["materiality"] is None


def test_unknown_exception_outside_decisive_route_is_immaterial():
    review = _review("sufficient")
    review["rule"]["formula"] = [["a", "!b"], ["c"]]
    review["facts"]["b"] = ["campaign restrictions", "unknown", None]
    review["facts"]["c"] = ["current card", "true", _cite("S", "My card is current.")]
    result = validate_admission(_case("yes"), review, POLICY)
    assert result["decision"] == "admit"
    assert result["materiality"] is None


def test_target_fit_and_missing_rules_have_distinct_dispositions():
    for target, expected in (
        ("different", ("reject", "different_target")),
        ("unclear", ("hold", "unclear_target")),
        ("exact", ("hold", "missing_rule")),
    ):
        review = {**_review(), "target": target, "rule": None, "facts": {}}
        result = validate_admission(_case("yes"), review, POLICY)
        assert (result["decision"], result["reason"]) == expected


def test_citations_require_exact_appropriate_source_verbatim_and_can_use_supplements():
    case = _case("no")
    review = _review()
    review["rule"]["evidence"].append(_cite("supplement-1", SUPPLEMENT))
    assert validate_admission(case, review, POLICY)["decision"] == "admit"
    review["facts"]["a"][2] = _cite("Q", "nonresident visitor")
    assert validate_admission(case, review, POLICY)["decision"] == "admit"

    for citation in (_cite("S", "I am a nonresident visitor."), _cite("foreign-id", SUPPLEMENT)):
        invalid = deepcopy(review)
        invalid["rule"]["evidence"] = [citation]
        assert validate_admission(case, invalid, POLICY) is None

    for citation in (
        None,
        _cite("S", "I am a Nonresident Visitor."),
        _cite("Q", "My card is current."),
    ):
        invalid = deepcopy(review)
        invalid["facts"]["a"][2] = citation
        assert validate_admission(case, invalid, POLICY) is None


@pytest.mark.parametrize(
    "formula", [[], [[]], [["a", "!a"]], [["a"], ["!a"]], [["a"], ["a"]], [["b"]]]
)
def test_malformed_or_vacuous_formulas_are_invalid(formula):
    review = _review()
    review["rule"]["formula"] = formula
    assert validate_admission(_case("no"), review, POLICY) is None


def test_duplicate_conditions_and_cited_unknown_are_invalid():
    review = _review()
    review["rule"]["formula"] = [["a", "b"]]
    review["facts"]["b"] = ["  RESIDENCE  ", "unknown", None]
    assert validate_admission(_case("no"), review, POLICY) is None
    review["facts"]["b"] = ["current card", "unknown", _cite("S", "My card is current.")]
    assert validate_admission(_case("no"), review, POLICY) is None
