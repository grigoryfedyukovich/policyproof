from bench.portfolio_aggregate import (
    CHECKED_ORDER,
    MISSING,
    Finding,
    aggregate,
    candidate,
    compact_first,
    result_pin,
)
from bench.portfolio_aggregate_replay import supporting_evidence
from bench.roadmap_full_inputs import policy_id


def capture(answer, **fields):
    return candidate(
        {"status": "completed", "result": {"answer": answer, "rationale": "Saved reply.", **fields}}
    )


def pool(**lanes):
    return dict.fromkeys((*CHECKED_ORDER, "R2"), MISSING) | lanes


def finding(result, status, reason):
    return Finding("A", result_pin(result), "original target", status, reason, "saved check", {})


def test_failure_recovery_keeps_explicit_abstention_and_isolates_bad_row():
    primary = candidate({"status": "completed", "result": {"answer": []}})
    anchor = capture("no")
    assert primary.status == "malformed"
    assert compact_first(primary, anchor) == (anchor, "N")
    assert compact_first(MISSING, anchor) == (MISSING, "R2")
    abstention = capture("abstain")
    assert compact_first(abstention, anchor) == (abstention, "R2")


def test_single_archived_candidate_survives_missing_and_failed_positions():
    malformed = candidate({"status": "completed", "result": None})
    only = capture("yes")
    result = aggregate(pool(A=malformed, C=only))
    assert (result["answer"], result["selected_lane"]) == ("yes", "C")
    assert aggregate(pool(A=malformed))["answer"] == "failure"
    assert aggregate(pool())["answer"] == "missing"


def test_binding_blocks_exact_copies_and_preserves_independent_candidate():
    prior = capture("no", rationale="Only a local route failed.")
    alternate = capture("yes", rationale="An independent route applies.")
    checked = finding(prior.result, "block", "alternative_routes_open")
    result = aggregate(pool(A=prior, B=prior, C=alternate), (checked,))
    assert (result["answer"], result["selected_lane"]) == ("yes", "C")
    assert result["blocked_lanes"] == ["A", "B"]
    different = finding(alternate.result, "block", "not the A reply")
    assert aggregate(pool(A=prior), (different,))["answer"] == "no"


def test_qualified_sidecar_keeps_an_overall_answer_unresolved():
    hold = capture("abstain")
    guarded = finding(hold.result, "qualified", "alternative_routes_open")
    result = aggregate(pool(A=hold), (guarded,))
    assert result["answer"] == "abstain"
    assert result["qualified_or_criteria"][0]["reason"] == "alternative_routes_open"


def test_reviewed_rule_fills_an_abstention_and_preserves_an_independent_reply():
    original = capture("abstain")
    addition = capture("yes", rationale="An archived publisher passage covers the route.")
    assert aggregate(pool(A=original, reviewed_rule=addition))["selected_lane"] == "reviewed_rule"
    independent = capture("no", rationale="An independent rule covers the case.")
    assert aggregate(pool(A=independent, reviewed_rule=addition))["selected_lane"] == "A"


def test_primary_and_alternative_citations_are_retained_only_when_bound():
    policy = "One route. Another route."
    source = policy_id(policy)
    saved = capture(
        "yes",
        evidence={"source": source, "quote": "One route."},
        decisive_grounds=[
            {
                "claim": "A second route exists.",
                "evidence": [
                    {"source": source, "quote": "Another route."},
                    {"source": "external", "quote": "Different wording."},
                    {"source": "external", "quote": "Absent text."},
                ],
            }
        ],
    )
    bound = supporting_evidence(
        saved,
        {"question": "Can I use it?", "scenario": "I have applied."},
        policy,
        {"external": "Different wording."},
    )
    assert [item["quote"] for item in bound["citations"]] == [
        "One route.",
        "Another route.",
        "Different wording.",
    ]
    assert bound["unbound_citations"] == [{"source": "external", "quote": "Absent text."}]


def test_outcome_only_record_is_available_to_comparison_but_not_production():
    from bench.portfolio_aggregate import Candidate

    lanes = pool(A=Candidate("archived_outcome_only", "no"))
    assert aggregate(lanes, require_response=False)["answer"] == "no"
    assert aggregate(lanes)["answer"] == "abstain"
    assert aggregate(lanes | {"B": capture("yes")})["selected_lane"] == "B"
