from collections import Counter

import pytest

from bench.policy_disagreement.review_score import result, summarize
from bench.policy_disagreement.review_trial import choose_panel, pair_payload, response
from bench.policy_disagreement.study import stable
from bench.policy_disagreement.witness import cedar_domain

POLICY = {
    "domain": "cedar",
    "origin": "cedar_c3",
    "status": "executable",
    "source": "Approval is required for reading.\n\nDeny requests without permission.",
    "original": {"op": "bool", "bool_value": True},
}
EDIT = {
    "id": "mock-m001",
    "status": "distinguished",
    "edit": "reverse_constant",
    "witness_index": 0,
    "random_index": 1,
    "order": ["alternative", "original"],
    "alternative": {"op": "bool", "bool_value": False},
    "facts": {"approved": False},
    "predictions": [True, False],
    "random_scenario": {"approved": True},
    "random_predictions": [True, False],
}
JOB = {"author": "opaque-author", "packet_sha256": "a" * 64}
CITATION = {"clause_id": "source:p0001", "excerpt": "Approval is required for reading."}


def test_paired_public_packets_conceal_provenance_and_hold_order():
    example_a, example_b, example_c = [pair_payload(POLICY, EDIT, arm) for arm in "ABC"]
    assert example_a["scenario"] is None
    assert example_b["scenario"]["facts"] == {"approved": True}
    assert example_c["scenario"]["facts"] == {"approved": False}
    assert example_c["scenario"]["predictions"] == {"A": False, "B": True}
    assert example_a["candidates"] == {"A": "False", "B": "True"}
    assert example_a == example_b | {"scenario": None} == example_c | {"scenario": None}
    assert {"origin", "order", "edit", "reference", "status"}.isdisjoint(example_b)


def test_panel_has_one_representative_per_natural_policy_witness():
    selection = {
        "d01": POLICY
        | {
            "mutations": [
                EDIT,
                EDIT | {"id": "mock-m002"},
                EDIT | {"id": "mock-m003", "witness_index": 1},
            ]
        },
        "invalid": {"status": "invalid"},
    }
    panel = choose_panel(selection)
    assert len(panel) == 2
    assert Counter(row["policy"] for row in panel.values()) == {"d01": 2}
    assert any(row["mutation"] == "mock-m003" for row in panel.values())


def test_response_resolves_grounding_and_validates_a_bounded_repair():
    packet = pair_payload(POLICY, EDIT, "A")
    repaired = response(
        stable(
            {
                **JOB,
                "choice": "repair",
                "reason": "The source requires approval.",
                "citation": CITATION,
                "expression": "approved and not edit",
            }
        ),
        JOB,
        packet,
        POLICY,
    )
    assert repaired["status"] == "accepted"
    assert repaired["resolved_span"]["start"] == 0
    assert repaired["formula"]["op"] == "and"
    with pytest.raises(ValueError):
        response(
            stable(
                {
                    **JOB,
                    "choice": "repair",
                    "reason": "Unknown input.",
                    "citation": CITATION,
                    "expression": "guessed_consent",
                }
            ),
            JOB,
            packet,
            POLICY,
        )
    with pytest.raises(ValueError, match="absent"):
        response(
            stable(
                {
                    **JOB,
                    "choice": "A",
                    "reason": "Quote is absent.",
                    "citation": CITATION | {"excerpt": "Invented source language."},
                }
            ),
            JOB,
            packet,
            POLICY,
        )


def test_score_compares_identical_reserved_cases_and_keeps_unanswered():
    domain = cedar_domain()
    original = [True] * 64
    alternate = [False] * 64
    truth = [False] * 64
    reserved = tuple(range(2, 64))
    keep = {
        "status": "accepted",
        "choice": "B",
        "citation": CITATION,
        "syntax_repair": None,
        "reason": "Source default deny.",
    }
    abstention = result(
        {"status": "abstain"},
        original,
        alternate,
        truth,
        reserved,
        ("original", "alternative"),
        domain,
    )
    improved = result(
        keep, original, alternate, truth, reserved, ("original", "alternative"), domain
    )
    original_outcome = result(
        keep | {"choice": "A"},
        original,
        alternate,
        truth,
        reserved,
        ("original", "alternative"),
        domain,
    )
    doc = {
        "arms": {"A": abstention, "B": original_outcome, "C": improved},
        "baseline": {
            "correct": 0,
            "wrong": 62,
            "unanswered": 0,
            "reserved_exact": False,
            "whole_policy_exact": False,
        },
    }
    scored = summarize([doc])
    assert len(improved["corrected"]) == 62
    assert {0, 1}.isdisjoint(improved["corrected"])
    assert scored["comparisons"]["C_vs_B"]["paired_net_difference"] == 62
    assert scored["comparisons"]["C_vs_A"]["both_admitted_pairs"] == 0
    assert scored["arms"]["A"]["unanswered"] == 62
