"""V3 answer-material review controls; no model calls."""

import copy
import json

from bench import answer_specific_review_v3 as R

PUBLIC = {
    "id": "review-v3-control",
    "policy_text": "Members may reserve the room unless suspended. Suspended members may not reserve.",
    "question": "May I reserve the room?",
    "scenario": "I am a member and I am not suspended.",
}


def raw(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def cite(req, source):
    return next(x["citation_id"] for x in req["citation_catalog"] if x["source"] == source)


def proposal_value(req, *, answer="yes", uncertainties=None, extra_ground=False):
    grounds = [
        {
            "kind": "source_rule",
            "claim": "A non-suspended member may reserve the room.",
            "evidence_ids": [cite(req, "policy_text")],
        },
        {
            "kind": "observed_fact",
            "claim": "The questioner is a member and is not suspended.",
            "evidence_ids": [cite(req, "scenario")],
        },
    ]
    if extra_ground:
        grounds.append(
            {
                "kind": "source_rule",
                "claim": "An intentionally unused broad rule.",
                "evidence_ids": [cite(req, "policy_text")],
            }
        )
    return {
        "answer": answer,
        "interpretation": {
            "yes_means": "The questioner is permitted to reserve this room now.",
            "answer_mode": "permission" if answer != "abstain" else "permission",
            "quantifier": "individual",
            "time": "The current stated scenario.",
            "scope": "The questioner and this room.",
            "explicit_conditions": [],
            "evidence_ids": [cite(req, "question")],
        },
        "grounds": grounds,
        "decisive_ground_indices": [0, 1] if answer != "abstain" else [],
        "rationale": "The stated route applies and the exception is absent.",
        "uncertainties": list(uncertainties or []),
    }


def bound(req, **kwargs):
    result = R.validate_proposal(req, raw(proposal_value(req, **kwargs)))
    assert result["status"] == "valid", result
    return result


def blocker(challenge_req, source_id, affected, *, effect="cannot_change_claim"):
    value = {
        "blocker_id": "b000",
        "source_id": source_id,
        "affected_component_ids": list(affected),
        "claim": challenge_req["claim_frame"],
        "effect": effect,
        "reason": "Synthetic claim-materiality assessment.",
        "evidence_ids": [cite(challenge_req, "policy_text")],
        "unsupported_step": None,
        "defeating_completion": None,
    }
    if effect == "decisive_source_gap":
        value["unsupported_step"] = "The decisive permission premise lacks source support."
    if effect == "defeating_completion":
        value["defeating_completion"] = {
            "fixed_claim": challenge_req["claim_frame"],
            "preserved_reported_fact_component_ids": challenge_req["reported_fact_component_ids"],
            "additional_assumptions": ["A source-compatible exception applies."],
            "opposite_result_reason": "The same fixed claim would then be false.",
            "evidence_ids": [cite(challenge_req, "policy_text")],
        }
    return value


def issue(req, component, *, issue_id="i1", severity="concern", kind="missing_support"):
    return {
        "issue_id": issue_id,
        "severity": severity,
        "kind": kind,
        "affected_component_ids": [component],
        "reason": "Synthetic atomic review issue.",
        "evidence_ids": [cite(req, "policy_text")],
    }


def challenge(req, proposal_result, *, issues=(), blockers=()):
    request = R.prepare_challenge(req, proposal_result)
    value = {"issues": list(issues), "blocker_assessments": list(blockers)}
    result = R.validate_challenge(request, raw(value))
    return request, result


def test_supported_binary_answer_is_retained():
    req = R.prepare_proposal(PUBLIC)
    p = bound(req)
    _, c = challenge(req, p)
    assert c["status"] == "valid"
    decision = R.reduce_answer(p, c)
    assert decision["empirical_answer"] == "yes"
    assert decision["primary_reason"] == "retained"


def test_duplicate_raw_polarity_cannot_pass_proposal_validation():
    req = R.prepare_proposal(PUBLIC)
    ambiguous = b'{"answer":"no",' + raw(proposal_value(req))[1:]
    result = R.validate_proposal(req, ambiguous)
    assert result["status"] == "invalid"
    assert result["error"] == "duplicate JSON key"


def test_duplicate_review_keys_cannot_retain_a_binary():
    req = R.prepare_proposal(PUBLIC)
    proposal = bound(req)
    challenger = R.prepare_challenge(req, proposal)
    ambiguous = b'{"issues":false,"issues":[],"blocker_assessments":[]}'
    review = R.validate_challenge(challenger, ambiguous)
    assert review["status"] == "invalid"
    assert review["error"] == "duplicate JSON key"
    assert R.reduce_answer(proposal, review)["primary_reason"] == "review_invalid"


def test_review_response_no_longer_authors_aggregate_judgments_or_reverse_links():
    req = R.prepare_proposal(PUBLIC)
    p = bound(req)
    challenge_req = R.prepare_challenge(req, p)
    properties = challenge_req["response_schema"]["properties"]
    assert set(properties) == {"issues", "blocker_assessments"}
    assert "target_alignment" not in properties
    assert "scenario_derivation" not in properties
    assert "included_commitment_fidelity" not in properties


def test_unclaimed_unknown_remains_visible_without_defeating_answer():
    req = R.prepare_proposal(PUBLIC)
    uncertainty = {
        "kind": "missing_fact",
        "description": "An unrelated administrative fact is unspecified.",
        "affected_ground_indices": [],
        "evidence_ids": [cite(req, "policy_text")],
    }
    p = bound(req, uncertainties=[uncertainty])
    challenge_req = R.prepare_challenge(req, p)
    b = blocker(challenge_req, "u000", ["u000"], effect="unknown")
    _, c = challenge(req, p, blockers=[b])
    assert c["status"] == "valid", c
    decision = R.reduce_answer(p, c)
    assert decision["empirical_answer"] == "yes"
    assert decision["unknown_blocker_ids"] == ["b000"]


def test_unknown_target_meaning_is_not_treated_like_irrelevant_unknown():
    req = R.prepare_proposal(PUBLIC)
    uncertainty = {
        "kind": "target_meaning",
        "description": "The literal target meaning is unresolved.",
        "affected_ground_indices": [],
        "evidence_ids": [cite(req, "question")],
    }
    p = bound(req, uncertainties=[uncertainty])
    challenge_req = R.prepare_challenge(req, p)
    b = blocker(challenge_req, "u000", ["u000"], effect="unknown")
    _, c = challenge(req, p, blockers=[b])
    decision = R.reduce_answer(p, c)
    assert decision["empirical_answer"] == "abstain"
    assert decision["primary_reason"] == "target_unresolved"


def test_decisive_source_gap_blocks_without_fabricated_opposite_world():
    req = R.prepare_proposal(PUBLIC)
    uncertainty = {
        "kind": "missing_source",
        "description": "The decisive permission rule may be incomplete.",
        "affected_ground_indices": [0],
        "evidence_ids": [cite(req, "policy_text")],
    }
    p = bound(req, uncertainties=[uncertainty])
    challenge_req = R.prepare_challenge(req, p)
    b = blocker(challenge_req, "u000", ["u000"], effect="decisive_source_gap")
    _, c = challenge(req, p, blockers=[b])
    assert c["status"] == "valid", c
    decision = R.reduce_answer(p, c)
    assert decision["primary_reason"] == "decisive_source_gap"
    assert decision["empirical_answer"] == "abstain"


def test_concrete_defeating_completion_preserves_target_and_reported_facts():
    req = R.prepare_proposal(PUBLIC)
    p = bound(req)
    challenge_req = R.prepare_challenge(req, p)
    i = issue(challenge_req, "g000")
    b = blocker(challenge_req, "i1", ["g000"], effect="defeating_completion")
    _, c = challenge(req, p, issues=[i], blockers=[b])
    assert c["status"] == "valid", c
    decision = R.reduce_answer(p, c)
    assert decision["primary_reason"] == "answer_material_counterexample"


def test_narrowed_defeating_completion_is_rejected():
    req = R.prepare_proposal(PUBLIC)
    p = bound(req)
    challenge_req = R.prepare_challenge(req, p)
    i = issue(challenge_req, "g000")
    b = blocker(challenge_req, "i1", ["g000"], effect="defeating_completion")
    b["defeating_completion"]["fixed_claim"]["answer_mode"] = "route_exists"
    _, c = challenge(req, p, issues=[i], blockers=[b])
    assert c["status"] == "invalid"


def test_completion_that_drops_a_reported_fact_is_rejected():
    req = R.prepare_proposal(PUBLIC)
    p = bound(req)
    challenge_req = R.prepare_challenge(req, p)
    i = issue(challenge_req, "g000")
    b = blocker(challenge_req, "i1", ["g000"], effect="defeating_completion")
    b["defeating_completion"]["preserved_reported_fact_component_ids"] = []
    _, c = challenge(req, p, issues=[i], blockers=[b])
    assert c["status"] == "invalid"


def test_blocker_cannot_change_mode_quantifier_time_scope_or_conditions():
    req = R.prepare_proposal(PUBLIC)
    uncertainty = {
        "kind": "missing_fact",
        "description": "An irrelevant detail is unknown.",
        "affected_ground_indices": [],
        "evidence_ids": [cite(req, "policy_text")],
    }
    p = bound(req, uncertainties=[uncertainty])
    challenge_req = R.prepare_challenge(req, p)
    for field, value in (
        ("answer_mode", "approved_outcome"),
        ("quantifier", "all"),
        ("time", "A later time."),
        ("scope", "A broader population."),
        ("explicit_conditions", ["A new condition."]),
    ):
        b = blocker(challenge_req, "u000", ["u000"], effect="unknown")
        b["claim"] = copy.deepcopy(challenge_req["claim_frame"])
        b["claim"][field] = value
        _, c = challenge(req, p, blockers=[b])
        assert c["status"] == "invalid", field


def test_unused_defective_commitment_does_not_veto_independent_answer():
    req = R.prepare_proposal(PUBLIC)
    p = bound(req, extra_ground=True)
    i = issue(
        R.prepare_challenge(req, p),
        "g002",
        severity="defect",
        kind="source_mismatch",
    )
    _, c = challenge(req, p, issues=[i])
    assert c["status"] == "valid", c
    decision = R.reduce_answer(p, c)
    assert decision["empirical_answer"] == "yes"
    assert decision["included_commitment_fidelity"] == "defective"


def test_answer_sensitive_unknown_concern_is_not_a_global_unknown_veto():
    req = R.prepare_proposal(PUBLIC)
    p = bound(req)
    challenge_req = R.prepare_challenge(req, p)
    i = issue(challenge_req, "g000")
    b = blocker(challenge_req, "i1", ["g000"], effect="unknown")
    _, c = challenge(req, p, issues=[i], blockers=[b])
    assert c["status"] == "valid", c
    decision = R.reduce_answer(p, c)
    assert decision["scenario_derivation"] == "unresolved"
    assert decision["empirical_answer"] == "yes"
    assert decision["unknown_blocker_ids"] == ["b000"]


def test_target_concern_still_withholds_and_must_be_explicitly_target_typed():
    req = R.prepare_proposal(PUBLIC)
    p = bound(req)
    challenge_req = R.prepare_challenge(req, p)
    i = issue(challenge_req, "target", kind="target_meaning")
    b = blocker(challenge_req, "i1", ["target"], effect="unknown")
    _, c = challenge(req, p, issues=[i], blockers=[b])
    assert R.reduce_answer(p, c)["primary_reason"] == "target_unresolved"

    bad = issue(challenge_req, "target", kind="source_mismatch")
    b = blocker(challenge_req, "i1", ["target"], effect="unknown")
    _, invalid = challenge(req, p, issues=[bad], blockers=[b])
    assert invalid["status"] == "invalid"


def test_review_for_another_first_response_cannot_retain_this_answer():
    req = R.prepare_proposal(PUBLIC)
    first = bound(req)
    second = bound(req, extra_ground=True)
    _, review = challenge(req, first)
    decision = R.reduce_answer(second, review)
    assert decision["empirical_answer"] == "abstain"
    assert decision["primary_reason"] == "review_parent_mismatch"


def test_review_for_another_public_request_cannot_retain_this_answer():
    req = R.prepare_proposal(PUBLIC)
    first = bound(req)
    _, review = challenge(req, first)
    other = R.prepare_proposal({**PUBLIC, "id": "different-case"})
    decision = R.reduce_answer(bound(other), review)
    assert decision["primary_reason"] == "review_parent_mismatch"


def test_issue_cannot_reuse_a_component_identity_as_its_blocker_source():
    req = R.prepare_proposal(PUBLIC)
    p = bound(req)
    i = issue(R.prepare_challenge(req, p), "g000", issue_id="g000")
    _, review = challenge(req, p, issues=[i])
    assert review["status"] == "invalid"
    assert "collides" in review["error"]
