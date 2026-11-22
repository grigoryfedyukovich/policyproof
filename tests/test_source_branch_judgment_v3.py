"""Check both primitive-fact branches under the same whole question."""

from copy import deepcopy
from itertools import product

import pytest

from bench import repair_evaluation_v2 as evaluation
from bench import source_branch_judgment as common
from bench import source_branch_judgment_v3 as review
from bench import source_fidelity_review_v3 as source

PUBLIC = {
    "id": "c-123456789abcdef012345678",
    "policy_text": (
        "A resident with a registered delegate can appeal through the delegate.\n"
        "A resident without a registered delegate can appeal directly."
    ),
    "scenario": "The resident received a notice.",
    "question": "Can the resident lodge an appeal?",
}
TARGET = evaluation.seal_target(
    PUBLIC,
    {
        "meaning": "The resident can lodge an appeal.",
        "actor_description": "The resident with the notice.",
        "scope_description": "The resident received a notice.",
        "identity": {
            "actor": "anchored_entity",
            "actor_anchors": [{"source": "scenario", "quote": "The resident"}],
            "composition": "single",
            "parts": [
                {
                    "part_id": "appeal",
                    "action": {"source": "question", "quote": "lodge an appeal"},
                    "polarity": "positive",
                    "mode": "permission",
                    "quantifier": "individual",
                    "scope": [{"source": "scenario", "quote": "received a notice"}],
                }
            ],
        },
    },
)


def prepare():
    base = source.source_request(PUBLIC, TARGET)
    evidence = next(
        row["citation_id"]
        for row in base["citation_catalog"]
        if "with a registered delegate" in row["quote"]
    )
    return review.source_request(
        PUBLIC,
        TARGET,
        {
            "proposition": "The resident has a registered delegate.",
            "policy_quote": "with a registered delegate",
            "evidence_ids": [evidence],
        },
    )


def reply(request, false, true):
    return {
        "source_request_sha256": request["request_sha256"],
        "citation_catalog_sha256": request["citation_catalog_sha256"],
        "branches": [
            {
                "branch": branch,
                "policy_scope": "licensed" if answer is not None else "unresolved",
                "answer": answer,
                "reason": "Fixture for branch judgment.",
                "evidence_ids": request["condition"]["evidence_ids"],
            }
            for branch, answer in zip(("fact_true", "fact_false"), (true, false), strict=True)
        ],
    }


@pytest.mark.parametrize(("false", "true"), tuple(product(("yes", "no", None), repeat=2)))
def test_only_matching_supported_branches_yield_a_determined_answer(false, true):
    request = prepare()
    result = review.assess_judgment(request, reply(request, false, true))
    assert [row["branch"] for row in result["branches"]] == request["admitted_branches"]
    if None in (false, true):
        assert result["status"] == "source_unresolved" and result["answer"] is None
    elif false != true:
        assert result["status"] == "fact_undetermined" and result["answer"] is None
    else:
        assert result["status"] == "determined" and result["answer"] == true
    assert result["publication_authority"] == "none"
    assert result["semantic_truth_verified"] is False


@pytest.mark.parametrize(
    "change", ["foreign", "duplicate", "missing", "unlicensed", "context_only"]
)
def test_branch_reply_needs_both_scoped_licensed_citations(change):
    request = prepare()
    response = reply(request, "yes", "yes")
    if change == "foreign":
        response["branches"][0]["branch"] = "unregistered"
    elif change == "duplicate":
        response["branches"][0] = response["branches"][1]
    elif change == "missing":
        response["branches"].pop()
    elif change == "unlicensed":
        response["branches"][0]["policy_scope"] = "unresolved"
    else:
        response["branches"][0]["evidence_ids"] = [
            row["citation_id"] for row in request["citation_catalog"] if row["source"] == "scenario"
        ]
    with pytest.raises(ValueError):
        review.assess_judgment(request, response)


def test_condition_and_both_branches_are_bound_to_exact_target_and_source():
    request = prepare()
    response = reply(request, "yes", "yes")
    changed = deepcopy(request)
    changed.pop("request_sha256")
    changed["admitted_branches"] = ["fact_true"]
    with pytest.raises(ValueError, match="canonical fact or target"):
        review.assess_judgment(common._seal(changed), response)

    condition = deepcopy(request["condition"])
    condition["policy_quote"] = "with a different delegate"
    with pytest.raises(ValueError, match="quote its cited policy condition"):
        review.source_request(PUBLIC, TARGET, condition)

    fresh = review.source_request(
        PUBLIC,
        TARGET,
        {
            **request["condition"],
            "proposition": "The registered delegate is the resident's sibling.",
        },
    )
    with pytest.raises(ValueError, match="different request or citation catalog"):
        review.assess_judgment(fresh, response)


def test_licensed_branch_requires_the_sources_for_its_own_branch():
    original = prepare()
    with_delegate = original["condition"]["evidence_ids"][0]
    without_delegate = next(
        row["citation_id"]
        for row in original["citation_catalog"]
        if "without a registered delegate" in row["quote"] and row["citation_id"] != with_delegate
    )
    bound = review.source_request(
        PUBLIC,
        TARGET,
        original["condition"],
        required_sources={"fact_false": [[without_delegate]], "fact_true": [[with_delegate]]},
    )
    assert original["protocol"] == review.PROTOCOL and "required_sources" not in original
    assert bound["protocol"] == review.PROTOCOL_BOUND_SOURCES
    stale = reply(bound, "yes", "yes")
    with pytest.raises(ValueError, match="cite every required source group"):
        review.assess_judgment(bound, stale)
    stale["branches"][1]["evidence_ids"] = [without_delegate]
    accepted = review.assess_judgment(bound, stale)
    assert accepted["answer"] == "yes" and accepted["publication_authority"] == "none"
    missing = reply(bound, None, "yes")
    assert review.assess_judgment(bound, missing)["status"] == "source_unresolved"
    with pytest.raises(ValueError, match="different request or citation catalog"):
        review.assess_judgment(bound, reply(original, "yes", "yes"))


def test_bound_groups_require_separate_unique_policy_citations():
    original = prepare()
    shared = original["condition"]["evidence_ids"][0]
    scenario = next(
        r["citation_id"] for r in original["citation_catalog"] if r["source"] == "scenario"
    )
    with pytest.raises(ValueError, match="duplicate citation"):
        review.source_request(
            PUBLIC,
            TARGET,
            original["condition"],
            required_sources={"fact_false": [[shared], [shared]], "fact_true": [[shared]]},
        )
    with pytest.raises(ValueError, match="wrong public-input domain"):
        review.source_request(
            PUBLIC,
            TARGET,
            original["condition"],
            required_sources={"fact_false": [[scenario]], "fact_true": [[shared]]},
        )
