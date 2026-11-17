"""Hand-authored complete test policy: annual break differs from summer time off.

This synthetic iff-policy has an explicit target rule. It is not a qualification
or reinterpretation of the historical child-employment case.
"""

import copy

from test_answer_specific_original_target_v343 import (
    answer_payload,
    bind_interpretation,
    citations,
    raw,
    reading,
)
from test_answer_specific_original_target_v353 import _review_base
from test_answer_specific_target_contract_v350 import qualify

from bench import answer_specific_applicability_qualification_v350 as A
from bench import answer_specific_caveat_review_v1 as C
from bench import answer_specific_materiality_witness_v1 as W
from bench import answer_specific_original_target_v353 as P
from bench import answer_specific_reference_v3 as R


def test_explicit_annual_break_rule_has_a_noncircular_primitive_witness():
    public = {
        "id": "c-" + "7" * 24,
        "policy_text": (
            "For this test policy, the proposed summer job is permitted if and only if "
            "the child is at least 15 years old and has a two-week break from all work "
            "during school holidays somewhere in the calendar year. These are the only conditions."
        ),
        "question": "Is this summer schedule permitted under this test policy?",
        "scenario": "The child is 15 and plans to work throughout the summer without weeks off. No facts about other school holidays in the calendar year are reported.",
    }
    tr = R.prepare_target_request(public, protocol=R.TARGET_PROTOCOL_V3)
    target = {
        "yes_means": "This child's proposed summer job schedule is permitted under the supplied test policy.",
        "answer_mode": "permission",
        "quantifier": "individual",
        "time": "The proposed summer and the same calendar year's school holidays.",
        "scope": "The proposed summer schedule under the two stated test-policy conditions.",
        "explicit_conditions": ["The child is 15.", "There are no summer weeks off."],
        "question_evidence_ids": citations(tr, "question"),
        "context_evidence_ids": citations(tr, "scenario"),
    }
    bound = R.validate_target_qualification(
        tr,
        raw(
            {
                "target": target,
                "source_justification": "The complete test policy states exactly two conditions.",
                "policy_evidence_ids": citations(tr, "policy_text"),
                "limitations": [],
            }
        ),
    )
    assert bound["status"] == "valid"
    rows = [reading(tr, fit="preferred_contextual", scope=target["scope"], mode="permission")]
    rows[0]["proposition"] = copy.deepcopy(target)
    ir, interpretation = bind_interpretation(tr, bound, rows, ambiguous=False)
    ar, anchor = qualify(tr, bound)
    source_request = A.prepare_applicability_request(tr, bound, ar, anchor)
    source = A.validate_applicability_qualification(
        tr,
        bound,
        ar,
        anchor,
        source_request,
        raw(
            {
                "ordinary_conditions": [
                    {
                        "description": description,
                        "policy_evidence_ids": citations(tr, "policy_text"),
                        "context_evidence_ids": citations(tr, "scenario"),
                    }
                    for description in [
                        "The child is at least 15.",
                        "The child has a two-week school-holiday break from all work in the calendar year.",
                    ]
                ],
                "exceptions": [],
                "other_conditions": [],
                "rationale": "The iff-policy explicitly fixes the two primitive conditions and their conjunction.",
                "evidence_ids": citations(tr, "policy_text") + citations(tr, "question"),
            }
        ),
    )
    assert source["status"] == "valid"
    bundle = P.prepare_proposal_bundle(
        tr, bound, ir, interpretation, ar, anchor, source_request, source, max_proposals=1
    )
    prop = P.validate_proposal(
        bundle, "original", raw(answer_payload(bundle["requests"]["original"]))
    )
    assert prop["status"] == "valid"
    req = C.prepare_review_request(bundle, prop)
    value = _review_base(req, decision="reject", truth="undetermined")
    value["fact_assessments"]["a000"]["status"] = "established_true"
    value["source_caveat_assessments"] = {
        n["notice_id"]: {
            "role": "explicit_prerequisite",
            "predicate_id": n["code_owned_predicate_id"],
            "predicate_link_evidence_ids": n["policy_evidence_ids"] + n["context_evidence_ids"],
            "role_evidence_ids": n["policy_evidence_ids"],
            "reason": "The explicit iff-rule makes this condition necessary.",
        }
        for n in req["source_caveat_presentation"]["notices"]
    }
    native = C.validate_review(bundle, req, raw(value))
    assert native["status"] == "valid" and native["released_answer"] == "abstain", native
    model = W.freeze_model(
        bundle,
        {
            "primitive_fact_ids": ["a000", "a001"],
            "rules": [
                {
                    "rule_id": "r000",
                    "operator": "all_of",
                    "inputs": ["a000", "a001"],
                    "policy_evidence_ids": citations(tr, "policy_text"),
                }
            ],
            "target_rule_id": "r000",
            "constraint_rule_ids": [],
            "scope": "exact_frozen_target",
            "scope_reason": "The authored test policy explicitly defines permission iff these two conditions.",
            "policy_evidence_ids": citations(tr, "policy_text"),
            "context_evidence_ids": citations(tr, "question") + citations(tr, "scenario"),
        },
    )
    before = copy.deepcopy(native)
    proof = W.check_witness(
        bundle,
        prop,
        model,
        model["model_sha256"],
        {
            "varied_fact_ids": ["a001"],
            "completions": [
                {"assignments": {"a000": True, "a001": True}, "answer": "yes"},
                {"assignments": {"a000": True, "a001": False}, "answer": "no"},
            ],
        },
        native_review=(req, native),
    )
    assert proof["status"] == "valid" and proof["fixed_hypothetical_fact_ids"] == []
    assert native == before and native["review"]["fact_assessments"]["a001"]["status"] == "unknown"
    assert not proof["release_authority"]
