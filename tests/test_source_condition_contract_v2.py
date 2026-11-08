"""Offline controls for proof-backed source-issue relevance.

These are synthetic development controls.  They intentionally model the stopped
run's mechanisms (especially the categorical exclusion) without claiming to be
the unavailable frozen c01-c08 artifacts.
"""

import copy

import pytest
import test_commitment_repair_v34_controls as fixture

from bench import source_condition_contract_v2 as contract
from bench import source_fidelity_review_v3 as review


def truth():
    return dict(op="bool", bool_value=True)


def both(*args):
    return dict(op="and", args=list(args))


def formula(declarations, rules, premise, query):
    return dict(
        declarations=declarations,
        rules=[dict(rule_id=name, assertion=assertion, evidence=[]) for name, assertion in rules],
        premise=premise,
        query=query,
        outputs=sorted(d["symbol_id"] for d in declarations if d["role"] == "decision"),
        interpretation="Synthetic source-issue relevance control.",
        uncertainties=[],
        premise_evidence=[],
        question_evidence=[],
    )


def source_ids(source):
    result = {}
    for owner in ("policy_text", "question", "scenario"):
        result[owner] = next(
            entry["citation_id"] for entry in source["citation_catalog"] if entry["source"] == owner
        )
    return result


def predicate(pid, symbol, role, cite):
    return dict(
        predicate_id=pid,
        symbol_id=symbol,
        role=role,
        sort="Bool",
        interpretation=pid.replace("_", " "),
        source_quote_ids=[cite],
    )


def media_case(*, premise=None, source_issue=None, unresolved=()):
    public = dict(
        id="reconstructed-media-exclusion",
        policy_text=(
            "Video game parcels are excluded from this mailing category. "
            "Other listed mailing requirements may also apply."
        ),
        scenario="The parcel contains a video game; advertising status is not supplied.",
        question="Is this parcel eligible for the mailing category?",
    )
    target = fixture.target(public, mode="eligibility")
    declarations = [
        fixture.declaration("video_game"),
        fixture.declaration("advertising"),
        fixture.declaration("eligible", "decision"),
    ]
    premise = premise or fixture.ref("video_game")
    candidate = formula(
        declarations,
        [
            (
                "video_game_exclusion",
                fixture.implies(fixture.ref("eligible"), fixture.neg(fixture.ref("video_game"))),
            )
        ],
        premise,
        fixture.ref("eligible"),
    )
    source = review.source_request(public, target)
    cites = source_ids(source)
    draft = dict(
        candidate_query=fixture.ref("eligible"),
        predicates=[
            predicate("video_game", "video_game", "fact", cites["policy_text"]),
            predicate("advertising", "advertising", "fact", cites["policy_text"]),
            predicate("eligibility", "eligible", "decision", cites["question"]),
        ],
        target_parts=[
            dict(
                part_id="answer",
                mode="eligibility",
                polarity="positive",
                positive_expression=fixture.ref("eligible"),
                predicate_ids=["eligibility"],
                source_quote_ids=[cites["question"]],
                interpretation="Eligibility for the mailing category.",
            )
        ],
        necessary_conditions=[
            dict(
                condition_id="not_video_game",
                part_id="answer",
                commitment_id="video_game_exclusion",
                applicability=truth(),
                condition=fixture.neg(fixture.ref("video_game")),
                predicate_ids=["video_game"],
                source_quote_ids=[cites["policy_text"]],
                interpretation="Eligibility requires the parcel not to be a video game.",
            )
        ],
        unresolved_interpretations=list(unresolved),
        source_interpretation="Synthetic categorical exclusion with potentially omitted details.",
    )
    if source_issue is not None:
        issue = copy.deepcopy(source_issue)
        issue.setdefault("source_quote_ids", [cites["policy_text"]])
        restriction = issue.get("restriction")
        if restriction is not None:
            restriction.setdefault("source_quote_ids", [cites["policy_text"]])
            for alternative in restriction.get("alternatives", []):
                alternative.setdefault("source_quote_ids", [cites["policy_text"]])
        draft["source_issues"] = [issue]
    sealed = contract.seal_contract(public, target, candidate, source, draft)
    return public, target, source, candidate, sealed, cites


def additional_issue():
    return dict(
        issue_id="missing_manual_details",
        part_id="answer",
        commitment_ids=["video_game_exclusion"],
        omitted_fragment="The supplied source notes that additional manual details were not captured.",
        possible_semantic_effect=(
            "The omitted details may add further mailing requirements but are audited not to waive "
            "the explicit video-game exclusion."
        ),
        effect_class="restricted",
        restriction=dict(
            kind="additional_necessary_conditions_only",
            decisive_condition_ids=["not_video_game"],
            basis="Omitted details may only add requirements and cannot override the cited exclusion.",
        ),
    )


def test_categorical_exclusion_can_clear_additional_only_missing_source_issue():
    public, target, source, candidate, sealed, _ = media_case(source_issue=additional_issue())
    result = contract.qualify(public, target, candidate, source, sealed, candidate)
    assert result["status"] == "qualified", result
    assert result["source_issues"][0]["issue_id"] == "missing_manual_details"
    proof = result["issue_relevance"][0]
    assert proof["status"] == "nonblocking"
    assert proof["proof_kind"] == "additional_necessary_conditions_only"
    assert proof["target_status"] == "categorical_negative"
    assert proof["decisive_condition_ids"] == ["not_video_game"]


def test_unknown_source_gap_stays_blocking_even_when_current_candidate_is_negative():
    issue = additional_issue()
    issue.update(effect_class="unknown", restriction=None)
    public, target, source, candidate, sealed, _ = media_case(source_issue=issue)
    result = contract.qualify(public, target, candidate, source, sealed, candidate)
    assert result["status"] == "blocked"
    assert "source_issue:missing_manual_details" in result["blocking_reasons"]
    assert result["issue_relevance"][0]["status"] == "blocking"


def test_possible_override_stays_blocking_even_with_an_explicit_exclusion():
    issue = additional_issue()
    issue.update(effect_class="possible_override", restriction=None)
    public, target, source, candidate, sealed, _ = media_case(source_issue=issue)
    result = contract.qualify(public, target, candidate, source, sealed, candidate)
    assert result["status"] == "blocked"
    assert "override" in result["issue_relevance"][0]["blocking_reason"]


def test_additional_only_restriction_cannot_clear_an_affirmative_or_open_target():
    issue = additional_issue()
    public, target, source, parent, sealed, _ = media_case(
        premise=fixture.neg(fixture.ref("video_game")), source_issue=issue
    )
    # Add a source-compatible sufficient rule so the scenario entails a positive target.
    candidate = copy.deepcopy(parent)
    candidate["rules"].append(
        dict(
            rule_id="non_video_game_grant",
            assertion=fixture.implies(
                fixture.neg(fixture.ref("video_game")), fixture.ref("eligible")
            ),
            evidence=[],
        )
    )
    result = contract.qualify(public, target, parent, source, sealed, candidate)
    assert result["status"] == "blocked"
    assert result["issue_relevance"][0]["target_status"] == "categorical_positive"


def test_enumerated_alternatives_must_be_exhaustive_and_answer_invariant():
    issue = dict(
        issue_id="advertising_variants",
        part_id="answer",
        commitment_ids=["video_game_exclusion"],
        omitted_fragment="Advertising treatment is not shown in the supplied excerpt.",
        possible_semantic_effect="The only audited alternatives are advertising present or absent.",
        effect_class="restricted",
        restriction=dict(
            kind="enumerated_alternatives",
            exhaustive=True,
            completeness_basis="Advertising is Boolean and both source-audited alternatives are represented.",
            alternatives=[
                dict(
                    alternative_id="advertising_present",
                    assumption=fixture.ref("advertising"),
                    predicate_ids=["advertising"],
                    interpretation="Advertising is present.",
                ),
                dict(
                    alternative_id="advertising_absent",
                    assumption=fixture.neg(fixture.ref("advertising")),
                    predicate_ids=["advertising"],
                    interpretation="Advertising is absent.",
                ),
            ],
        ),
    )
    public, target, source, candidate, sealed, _ = media_case(source_issue=issue)
    result = contract.qualify(public, target, candidate, source, sealed, candidate)
    assert result["status"] == "qualified", result
    assert result["issue_relevance"][0]["proof_kind"] == "enumerated_alternatives"

    incomplete = copy.deepcopy(issue)
    incomplete["restriction"]["alternatives"] = incomplete["restriction"]["alternatives"][:1]
    public, target, source, candidate, sealed, _ = media_case(source_issue=incomplete)
    result = contract.qualify(public, target, candidate, source, sealed, candidate)
    assert result["status"] == "blocked"
    coverage = next(
        check
        for check in result["issue_relevance"][0]["solver_checks"]
        if check["check_id"].endswith("alternatives_exhaust_candidate_theory")
    )
    assert not coverage["passed"]


def test_legacy_unresolved_interpretation_remains_blocking_and_cannot_be_cleared_by_new_issue():
    issue = additional_issue()
    public, target, source, candidate, _, cites = media_case(source_issue=issue)
    unresolved = [
        dict(
            interpretation_id="category_membership_gap",
            part_id="answer",
            source_quote_ids=[cites["policy_text"]],
            reason="Membership in the source-defined category remains unresolved.",
        )
    ]
    public, target, source, candidate, sealed, _ = media_case(
        source_issue=issue, unresolved=unresolved
    )
    result = contract.qualify(public, target, candidate, source, sealed, candidate)
    assert result["status"] == "blocked"
    assert "unresolved:category_membership_gap" in result["blocking_reasons"]
    assert result["issue_relevance"][0]["status"] == "nonblocking"


def test_unknown_issue_cannot_smuggle_a_nonblocking_restriction():
    issue = additional_issue()
    issue["effect_class"] = "unknown"
    with pytest.raises(ValueError, match="cannot carry a clearing restriction"):
        media_case(source_issue=issue)


def test_candidate_rule_cannot_invent_a_decisive_observed_fact():
    public, target, source, parent, sealed, _ = media_case(
        premise=truth(), source_issue=additional_issue()
    )
    candidate = copy.deepcopy(parent)
    candidate["rules"].append(
        dict(rule_id="invented_video_game_fact", assertion=fixture.ref("video_game"), evidence=[])
    )
    result = contract.qualify(public, target, parent, source, sealed, candidate)
    assert result["status"] == "blocked"
    proof = result["issue_relevance"][0]
    assert proof["target_status"] == "categorical_negative"
    assert proof["status"] == "blocking"
    assert not proof["decisive_condition_ids"]


def test_enumeration_cannot_use_candidate_grant_as_source_sufficiency():
    issue = additional_issue()
    issue["restriction"] = dict(
        kind="enumerated_alternatives",
        exhaustive=True,
        completeness_basis="Both advertising states are represented.",
        alternatives=[
            dict(
                alternative_id="advertising_" + name,
                assumption=expr,
                predicate_ids=["advertising"],
                interpretation=name,
            )
            for name, expr in [
                ("present", fixture.ref("advertising")),
                ("absent", fixture.neg(fixture.ref("advertising"))),
            ]
        ],
    )
    public, target, source, parent, sealed, _ = media_case(
        premise=fixture.neg(fixture.ref("video_game")), source_issue=issue
    )
    candidate = copy.deepcopy(parent)
    candidate["rules"].append(
        dict(
            rule_id="unsupported_eligibility_grant", assertion=fixture.ref("eligible"), evidence=[]
        )
    )
    result = contract.qualify(public, target, parent, source, sealed, candidate)
    assert result["status"] == "blocked"
    assert result["issue_relevance"][0]["target_status"] == "categorical_positive"
    assert result["issue_relevance"][0]["status"] == "blocking"


def test_inconsistent_observed_context_cannot_clear_an_issue_vacuously():
    public, target, source, parent, sealed, _ = media_case(source_issue=additional_issue())
    candidate = copy.deepcopy(parent)
    candidate["premise"] = both(fixture.ref("video_game"), fixture.neg(fixture.ref("video_game")))
    result = contract.qualify(public, target, parent, source, sealed, candidate)
    assert result["status"] == "blocked"
    assert any("context is not nonempty" in x for x in result["blocking_reasons"])
