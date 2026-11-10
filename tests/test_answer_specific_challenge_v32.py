"""Prospective synthetic controls inspired by the reported V3.1 failure modes.

These are not reconstructions or rescoring of frozen model responses.
"""

import copy
import json

import pytest

from bench import answer_specific_challenge_v31 as old
from bench import answer_specific_challenge_v32 as C
from bench import answer_specific_counterexample_v32 as F
from bench import answer_specific_review as legacy
from bench import answer_specific_review_v3 as R


def raw(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def cite(request, source):
    return next(
        row["citation_id"] for row in request["citation_catalog"] if row["source"] == source
    )


def span(public, source, quote=None):
    quote = public[source] if quote is None else quote
    return {"source": source, "start": public[source].index(quote), "quote": quote}


def atom(name, value):
    return {"atom_id": name, "value": value}


def parents(kind="contract", *, uncertainties=False):
    if kind == "scotland":
        public = {
            "id": "synthetic-self-representation",
            "policy_text": "You may represent yourself. Courts and rules differ in Scotland.",
            "question": "Must I hire a representative?",
            "scenario": "I live in Scotland.",
        }
        yes_means = "I am obliged to hire a representative."
    else:
        public = {
            "id": "synthetic-contract-incorporation",
            "policy_text": "An employment contract incorporating the Code requires the employee to follow it.",
            "question": "Am I obliged to follow the Code?",
            "scenario": "I am an employee.",
        }
        yes_means = "I am obliged to follow the Code."
    request = R.prepare_proposal(public)
    interpretation = {
        "yes_means": yes_means,
        "answer_mode": "obligation",
        "quantifier": "individual",
        "time": "Now",
        "scope": "The questioner in the stated case",
        "explicit_conditions": [],
        "evidence_ids": [cite(request, "question")],
    }
    proposal = {
        "answer": "no",
        "interpretation": interpretation,
        "grounds": [
            {
                "kind": "source_rule",
                "claim": public["policy_text"],
                "evidence_ids": [cite(request, "policy_text")],
            },
            {
                "kind": "observed_fact",
                "claim": public["scenario"],
                "evidence_ids": [cite(request, "scenario")],
            },
        ],
        "decisive_ground_indices": [0, 1],
        "rationale": "Synthetic first-pass no; not an adjudication of a live case.",
        "uncertainties": [],
    }
    if uncertainties:
        proposal["uncertainties"] = [
            {
                "kind": "missing_fact",
                "description": "The contractual contents are unknown.",
                "evidence_ids": [cite(request, "policy_text")],
                "affected_ground_indices": [0],
            }
        ]
    spec = {
        "target": {
            **{k: v for k, v in interpretation.items() if k != "evidence_ids"},
            "question_evidence_ids": [cite(request, "question")],
        },
        "case_facts": [],
        "rules": [],
    }
    if kind == "scotland":
        spec["case_facts"] = [
            {
                "fact_id": "scotland",
                "description": "The questioner's location is Scotland.",
                "policy_spans": [span(public, "policy_text", "Scotland")],
                "observed_value": True,
                "observation_spans": [span(public, "scenario")],
            }
        ]
        spec["rules"] = [
            {
                "rule_id": "self_representation",
                "premises": [],
                "conclusion": atom(F.GOAL, False),
                "policy_spans": [span(public, "policy_text", "You may represent yourself.")],
            }
        ]
    else:
        spec["case_facts"] = [
            {
                "fact_id": "incorporated",
                "description": "This employment contract incorporates the Code.",
                "policy_spans": [span(public, "policy_text")],
            }
        ]
        spec["rules"] = [
            {
                "rule_id": "contractual_obligation",
                "premises": [atom("incorporated", True)],
                "conclusion": atom(F.GOAL, True),
                "policy_spans": [span(public, "policy_text")],
            }
        ]
    bound = R.validate_proposal(request, raw(proposal))
    assert bound["status"] == "valid", bound
    policy = F.freeze_policy(public, spec)
    return request, bound, C.prepare_challenge(request, bound, policy)


def completion_issue(request, assignments, rule_ids, *, component="g000"):
    return {
        "issue_id": "i1",
        "severity": "concern",
        "kind": "source_mismatch",
        "affected_component_ids": [component],
        "reason": "A proposed opposite completion.",
        "evidence_ids": [cite(request, "policy_text")],
        "materiality": {
            "effect": "defeating_completion",
            "reason": "The fixed claim would have the opposite answer.",
            "evidence_ids": [cite(request, "policy_text")],
            "defeating_completion": {"assignments": assignments, "rule_ids": rule_ids},
        },
    }


def challenge(request, issues=(), assessments=None):
    return C.validate_challenge(
        request,
        raw(
            {
                "issues": list(issues),
                "uncertainty_assessments": assessments or {},
            }
        ),
    )


def decision(proposal, request, result):
    return C.reduce_answer(proposal, result, request=request)


@pytest.mark.parametrize("component", ["g000", "target"])
def test_invented_scottish_rule_cannot_veto_even_when_attached_to_target(component):
    _, p, req = parents("scotland")
    issue = completion_issue(
        req, [], ["invented_scottish_representative_rule"], component=component
    )
    result = challenge(req, [issue])
    assert result["status"] == "valid", result
    assert result["completion_admission"]["i1"]["reason"] == "completion_invents_policy_rule"
    assert result["wire_challenge"]["issues"] == [
        C.Issue.model_validate(issue).model_dump(mode="json")
    ]
    assert decision(p, req, result)["empirical_answer"] == "no"
    assert not result["semantic_truth_verified"]


def test_invented_policy_disguised_as_case_fact_is_not_a_slot():
    _, p, req = parents("scotland")
    issue = completion_issue(req, [atom("scotland_requires_lawyer", True)], ["self_representation"])
    result = challenge(req, [issue])
    assert (
        result["completion_admission"]["i1"]["reason"]
        == "completion_invents_policy_or_unknown_fact"
    )
    assert decision(p, req, result)["empirical_answer"] == "no"


def test_real_contract_fact_completion_under_existing_rule_remains_a_hard_blocker():
    _, p, req = parents()
    issue = completion_issue(req, [atom("incorporated", True)], ["contractual_obligation"])
    result = challenge(req, [issue])
    assert result["status"] == "valid", result
    assert result["completion_admission"]["i1"]["status"] == "admitted"
    d = decision(p, req, result)
    assert d["empirical_answer"] == "abstain"
    assert d["primary_reason"] == "answer_material_counterexample"
    assert not d["formal_evidence_qualified"] and not d["semantic_truth_verified"]


@pytest.mark.parametrize(
    "assignments,reason",
    [
        ([], "incomplete_fact_world"),
        ([atom("incorporated", False)], "unsupported_or_out_of_order_derivation"),
        ([atom("incorporated", True), atom("incorporated", True)], "duplicate_fact_assignment"),
        ([atom(F.GOAL, True)], "completion_invents_policy_or_unknown_fact"),
    ],
)
def test_completion_never_defaults_unknowns_or_assigns_the_goal(assignments, reason):
    _, p, req = parents()
    result = challenge(req, [completion_issue(req, assignments, ["contractual_obligation"])])
    assert result["completion_admission"]["i1"]["reason"] == reason
    assert decision(p, req, result)["empirical_answer"] == "no"


def test_observed_facts_cannot_be_overwritten_even_with_the_same_value():
    _, _, req = parents("scotland")
    for value in (False, True):
        issue = completion_issue(req, [atom("scotland", value)], ["self_representation"])
        result = challenge(req, [issue])
        assert (
            result["completion_admission"]["i1"]["reason"] == "completion_reassigns_reported_fact"
        )


def refreeze(req, spec):
    request, bound = C._parent(req)
    policy = F.freeze_policy(request["public"], spec)
    return C.prepare_challenge(request, bound, policy)


def test_omitting_an_applicable_conflicting_rule_does_not_create_a_counterexample():
    _, p, req = parents()
    spec = copy.deepcopy(req["policy_contract"]["spec"])
    other = copy.deepcopy(spec["rules"][0])
    other.update(rule_id="contrary_rule", conclusion=atom(F.GOAL, False))
    spec["rules"].append(other)
    req = refreeze(req, spec)
    result = challenge(
        req, [completion_issue(req, [atom("incorporated", True)], ["contractual_obligation"])]
    )
    assert (
        result["completion_admission"]["i1"]["reason"] == "completion_conflicts_with_frozen_policy"
    )
    assert decision(p, req, result)["empirical_answer"] == "no"


def test_contradictory_reported_relationship_constraint_rejects_world():
    _, p, req = parents()
    spec = copy.deepcopy(req["policy_contract"]["spec"])
    spec["forbidden_worlds"] = [
        {
            "constraint_id": "source_relationship",
            "all_of": [atom("incorporated", True)],
            "evidence": [span(req["public"], "scenario")],
        }
    ]
    req = refreeze(req, spec)
    result = challenge(
        req, [completion_issue(req, [atom("incorporated", True)], ["contractual_obligation"])]
    )
    assert result["completion_admission"]["i1"]["reason"] == "completion_violates_frozen_constraint"
    assert decision(p, req, result)["empirical_answer"] == "no"


def test_multistep_derivation_checks_dependencies_not_merely_citation_presence():
    _, _, req = parents()
    spec = copy.deepcopy(req["policy_contract"]["spec"])
    spec["derived_facts"] = [
        {"fact_id": "contractual", "description": "A contractual requirement applies."}
    ]
    spec["rules"][0]["conclusion"] = atom("contractual", True)
    spec["rules"].append(
        {
            "rule_id": "derive_goal",
            "premises": [atom("contractual", True)],
            "conclusion": atom(F.GOAL, True),
            "policy_spans": [span(req["public"], "policy_text")],
        }
    )
    req = refreeze(req, spec)
    good = completion_issue(
        req, [atom("incorporated", True)], ["contractual_obligation", "derive_goal"]
    )
    assert challenge(req, [good])["completion_admission"]["i1"]["status"] == "admitted"
    bad = completion_issue(
        req, [atom("incorporated", True)], ["derive_goal", "contractual_obligation"]
    )
    assert (
        challenge(req, [bad])["completion_admission"]["i1"]["reason"]
        == "unsupported_or_out_of_order_derivation"
    )


@pytest.mark.parametrize(
    "field,value",
    [
        ("answer_mode", "likely_outcome"),
        ("answer_mode", "route_exists"),
        ("quantifier", "all"),
        ("quantifier", "any"),
    ],
)
def test_a_possible_world_is_not_a_likelihood_or_quantified_refutation(field, value):
    request, p, req = parents()
    spec = copy.deepcopy(req["policy_contract"]["spec"])
    spec["target"][field] = value
    p = copy.deepcopy(p)
    p["proposal"]["interpretation"][field] = value
    policy = F.freeze_policy(request["public"], spec)
    req = C.prepare_challenge(request, p, policy)
    result = challenge(
        req, [completion_issue(req, [atom("incorporated", True)], ["contractual_obligation"])]
    )
    assert result["completion_admission"]["i1"]["reason"] == "unsupported_counterexample_modality"
    assert decision(p, req, result)["empirical_answer"] == "no"


def test_counterexample_cannot_change_the_locked_yes_proposition():
    request, p, req = parents()
    spec = copy.deepcopy(req["policy_contract"]["spec"])
    spec["target"]["yes_means"] = "A different proposition."
    policy = F.freeze_policy(request["public"], spec)
    req = C.prepare_challenge(request, p, policy)
    result = challenge(
        req, [completion_issue(req, [atom("incorporated", True)], ["contractual_obligation"])]
    )
    assert (
        result["completion_admission"]["i1"]["reason"] == "claim_differs_from_frozen_source_target"
    )


def test_unproven_completion_does_not_mask_an_independent_target_defect():
    _, p, req = parents("scotland")
    issues = [
        completion_issue(req, [], ["invented_rule"]),
        {
            "issue_id": "i2",
            "severity": "defect",
            "kind": "target_meaning",
            "affected_component_ids": ["target"],
            "reason": "A separate demonstrated mismatch.",
            "evidence_ids": [cite(req, "question")],
        },
    ]
    result = challenge(req, issues)
    assert result["status"] == "valid", result
    assert decision(p, req, result)["primary_reason"] == "target_mismatch"


def test_source_gap_still_blocks_without_inventing_a_world():
    _, p, req = parents()
    issue = completion_issue(req, [], ["not_used"])
    issue["kind"] = "missing_support"
    issue["materiality"] = {
        "effect": "decisive_source_gap",
        "reason": "No source for a decisive premise.",
        "unsupported_step": "The decisive contract-to-obligation step is unsupported.",
        "evidence_ids": [cite(req, "policy_text")],
    }
    result = challenge(req, [issue])
    assert decision(p, req, result)["primary_reason"] == "decisive_source_gap"


def test_uncertainty_completion_is_checked_and_unknowns_stay_visible():
    _, p, req = parents(uncertainties=True)
    materiality = completion_issue(req, [atom("incorporated", True)], ["invented_rule"])[
        "materiality"
    ]
    result = challenge(req, assessments={"u000": materiality})
    assert result["status"] == "valid", result
    assert result["completion_admission"]["u000"]["status"] == "unproven"
    d = decision(p, req, result)
    assert d["unknown_blocker_ids"] == ["b000"] and d["empirical_answer"] == "no"


@pytest.mark.parametrize("corruption", ["duplicate_issue", "unknown_component", "unknown_citation"])
def test_bad_links_are_invalid_even_when_the_certificate_is_unproven(corruption):
    _, _, req = parents("scotland")
    issues = [completion_issue(req, [], ["invented_rule"])]
    if corruption == "duplicate_issue":
        issues.append(copy.deepcopy(issues[0]))
    elif corruption == "unknown_component":
        issues[0]["affected_component_ids"] = ["foreign"]
    else:
        issues[0]["materiality"]["evidence_ids"] = ["foreign"]
    assert challenge(req, issues)["status"] == "invalid"


def test_strict_bool_and_no_free_text_rule_definitions_in_completions():
    _, _, req = parents()
    issue = completion_issue(req, [atom("incorporated", "true")], ["contractual_obligation"])
    assert challenge(req, [issue])["status"] == "invalid"
    issue = completion_issue(req, [atom("incorporated", True)], ["contractual_obligation"])
    issue["materiality"]["defeating_completion"]["new_rules"] = ["Invented new rule"]
    assert challenge(req, [issue])["status"] == "invalid"


def test_policy_exact_quote_and_rule_domain_are_checked():
    _, _, req = parents()
    spec = copy.deepcopy(req["policy_contract"]["spec"])
    spec["rules"][0]["policy_spans"][0]["quote"] = "Invented policy."
    with pytest.raises(ValueError, match="exact occurrence"):
        F.freeze_policy(req["public"], spec)
    spec = copy.deepcopy(req["policy_contract"]["spec"])
    spec["rules"][0]["policy_spans"] = [span(req["public"], "scenario")]
    with pytest.raises(ValueError, match="wrong domain"):
        F.freeze_policy(req["public"], spec)
    spec = copy.deepcopy(req["policy_contract"]["spec"])
    spec["rules"][0]["conclusion"] = atom("incorporated", True)
    with pytest.raises(ValueError, match="derive only"):
        F.freeze_policy(req["public"], spec)


def test_target_context_citations_cannot_be_policy_rules():
    _, _, req = parents()
    spec = copy.deepcopy(req["policy_contract"]["spec"])
    spec["target"]["context_evidence_ids"] = [cite(req, "policy_text")]
    with pytest.raises(ValueError, match="domain"):
        F.freeze_policy(req["public"], spec)


def test_foreign_policy_and_tampered_request_or_result_are_rejected():
    request, p, req = parents()
    _, _, other = parents("scotland")
    with pytest.raises(ValueError, match="different public"):
        C.prepare_challenge(request, p, other["policy_contract"])
    mutated = copy.deepcopy(req)
    mutated["claim_frame"]["time"] = "Tomorrow"
    mutated = legacy._seal({k: v for k, v in mutated.items() if k != "request_sha256"})
    with pytest.raises(ValueError, match="reconstruction"):
        C.verify_challenge_request(mutated)
    result = challenge(req)
    result["derived_judgments"]["target_alignment"]["status"] = "defective"
    with pytest.raises(ValueError, match="payload changed"):
        decision(p, req, result)


def test_no_silent_upgrade_of_old_wire_requests():
    request, p, req = parents()
    old_request = old.prepare_challenge(request, p)
    with pytest.raises(ValueError, match="reconstruction"):
        C.validate_challenge(old_request, raw({"issues": [], "uncertainty_assessments": {}}))
    assert (
        old.validate_challenge(old_request, raw({"issues": [], "uncertainty_assessments": {}}))[
            "status"
        ]
        == "valid"
    )
    assert (
        C.validate_challenge(req, raw({"issues": [], "uncertainty_assessments": {}}))["status"]
        == "valid"
    )
