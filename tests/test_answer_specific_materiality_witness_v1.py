"""Real-Z3 materiality is relative to a frozen graph, not free-form answer claims."""

import copy
import json

import pytest
from test_answer_specific_original_target_v343 import citations, raw
from test_answer_specific_original_target_v353 import _custom_bundle, _review_base

from bench import answer_specific_caveat_review_v1 as C
from bench import answer_specific_materiality_witness_v1 as W


@pytest.fixture(scope="module")
def context():
    bundle, prop, _ = _custom_bundle(ordinary=2)
    request = C.prepare_review_request(bundle, prop)
    value = _review_base(request, decision="reject", truth="undetermined")
    value["source_caveat_assessments"] = {
        n["notice_id"]: {
            "role": "explicit_prerequisite",
            "predicate_id": n["code_owned_predicate_id"],
            "predicate_link_evidence_ids": n["policy_evidence_ids"] + n["context_evidence_ids"],
            "role_evidence_ids": n["policy_evidence_ids"],
            "reason": "Preserve the source-defined prerequisite as genuinely unknown.",
        }
        for n in request["source_caveat_presentation"]["notices"]
    }
    native = C.validate_review(bundle, request, raw(value))
    assert native["status"] == "valid", native
    assert all(
        native["review"]["fact_assessments"][f]["status"] == "unknown" for f in ["a000", "a001"]
    )
    return bundle, prop, request, native


def graph(req, *, operator="all_of"):
    return {
        "primitive_fact_ids": ["a000", "a001"],
        "rules": [
            {
                "rule_id": "r000",
                "operator": operator,
                "inputs": ["a000", "a001"],
                "policy_evidence_ids": citations(req, "policy_text"),
            }
        ],
        "target_rule_id": "r000",
        "constraint_rule_ids": [],
        "scope": "exact_frozen_target",
        "scope_reason": "Explicit test registration of a conjunctive target model; not an NLP proof.",
        "policy_evidence_ids": citations(req, "policy_text"),
        "context_evidence_ids": citations(req, "question") + citations(req, "scenario"),
    }


def witness(model):
    return {
        "varied_fact_ids": ["a001"],
        "completions": [
            {"assignments": {"a000": True, "a001": True}, "answer": "yes"},
            {"assignments": {"a000": True, "a001": False}, "answer": "no"},
        ],
    }


def check(context, model, value):
    bundle, prop, req, native = context
    return W.check_witness(
        bundle, prop, model, model["model_sha256"], value, native_review=(req, native)
    )


def test_source_required_unknown_can_flip_in_a_shared_hypothetical_context(context):
    bundle, _, req, _ = context
    model = W.freeze_model(bundle, graph(req))
    result = check(context, model, witness(model))
    assert result["status"] == "valid"
    assert result["fixed_hypothetical_fact_ids"] == ["a000"]
    assert not result["release_authority"] and not result["semantic_truth_verified"]
    assert result["assignments_are_hypothetical"]


@pytest.mark.parametrize(
    "mutation",
    [
        "target",
        "derived",
        "helper",
        "outcome",
        "new_rule",
        "prose",
        "non_boolean",
        "undeclared_change",
        "wrong_answer",
        "missing_assignment",
        "stale_model",
    ],
)
def test_target_outcomes_new_premises_and_false_derivations_cannot_be_assignments(
    context, mutation
):
    bundle, _, req, _ = context
    model = W.freeze_model(bundle, graph(req))
    value = witness(model)
    if mutation in {"target", "derived", "helper", "outcome", "new_rule"}:
        key = {
            "target": "target",
            "derived": "r000",
            "helper": "unreported_helper",
            "outcome": "comment_accepted",
            "new_rule": "email_representative_permission",
        }[mutation]
        value["completions"][0]["assignments"][key] = True
    elif mutation == "prose":
        value["completions"][0]["additional_facts"] = ["The answer is YES."]
    elif mutation == "non_boolean":
        value["completions"][0]["assignments"]["a001"] = "true"
    elif mutation == "undeclared_change":
        value["completions"][1]["assignments"]["a000"] = False
    elif mutation == "wrong_answer":
        value["completions"][0]["assignments"]["a000"] = False
        value["completions"][1]["assignments"]["a000"] = False
    elif mutation == "missing_assignment":
        del value["completions"][1]["assignments"]["a000"]
    else:
        value["model_sha256"] = "0" * 64
    with pytest.raises(ValueError):
        check(context, model, value)


def test_a_source_supported_independent_disjunction_prevents_a_spurious_flip(context):
    bundle, _, req, _ = context
    model = W.freeze_model(bundle, graph(req, operator="any_of"))
    with pytest.raises(ValueError, match="not derived"):
        check(context, model, witness(model))


def test_redundant_varied_facts_do_not_count_as_a_minimal_witness(context):
    bundle, _, req, _ = context
    model = W.freeze_model(bundle, graph(req))
    value = witness(model)
    value["varied_fact_ids"] = ["a000", "a001"]
    value["completions"][1]["assignments"]["a000"] = False
    with pytest.raises(ValueError, match="nonminimal"):
        check(context, model, value)


@pytest.mark.parametrize(
    "mutation",
    ["cycle", "foreign_input", "new_primitive", "primitive_target", "unused", "foreign_citation"],
)
def test_graph_admission_rejects_forged_or_nonexecuting_source_models(context, mutation):
    bundle, _, req, _ = context
    value = graph(req)
    if mutation == "cycle":
        value["rules"][0]["inputs"] = ["r000"]
    elif mutation == "foreign_input":
        value["rules"][0]["inputs"] = ["target"]
    elif mutation == "new_primitive":
        value["primitive_fact_ids"] = ["comment_accepted"]
        value["rules"][0]["inputs"] = ["comment_accepted"]
    elif mutation == "primitive_target":
        value["target_rule_id"] = "a000"
    elif mutation == "unused":
        value["rules"][0]["inputs"] = ["a000"]
    else:
        value["rules"][0]["policy_evidence_ids"] = ["foreign"]
    with pytest.raises(ValueError):
        W.freeze_model(bundle, value)


def test_resealing_a_changed_graph_does_not_replace_the_trusted_registration(context):
    bundle, _, req, _ = context
    model = W.freeze_model(bundle, graph(req))
    changed = W.freeze_model(bundle, graph(req, operator="any_of"))
    with pytest.raises(ValueError, match="untrusted"):
        W.verify_model(bundle, changed, model["model_sha256"])
    tampered = copy.deepcopy(model)
    tampered["graph"]["rules"][0]["operator"] = "any_of"
    with pytest.raises(ValueError):
        W.verify_model(bundle, tampered, model["model_sha256"])


@pytest.mark.parametrize("fixed", [False, True])
def test_compatible_completions_must_preserve_established_reported_facts(context, fixed):
    bundle, prop, req, nv = context
    wire = json.loads(bytes.fromhex(nv["raw_hex"]))
    identity = "a000" if fixed else "a001"
    wire["fact_assessments"][identity]["status"] = "established_true"
    native = C.validate_review(bundle, req, raw(wire))
    assert native["status"] == "valid"
    model = W.freeze_model(bundle, graph(req))
    value = witness(model)
    if fixed:
        for completion in value["completions"]:
            completion["assignments"]["a000"] = False
    with pytest.raises(ValueError, match="established"):
        check((bundle, prop, req, native), model, value)


def coupled_graph(req):
    value = graph(req)
    policy = citations(req, "policy_text")
    value["rules"] = [
        {"rule_id": name, "operator": op, "inputs": inputs, "policy_evidence_ids": policy}
        for name, op, inputs in [
            ("r000", "all_of", ["a000"]),
            ("r001", "not", ["a000"]),
            ("r002", "not", ["a001"]),
            ("r003", "any_of", ["r001", "a001"]),
            ("r004", "any_of", ["r002", "a000"]),
        ]
    ]
    value["constraint_rule_ids"] = ["r003", "r004"]
    return value


def test_source_constraints_can_require_a_minimal_joint_change(context):
    bundle, _, req, _ = context
    model = W.freeze_model(bundle, coupled_graph(req))
    value = witness(model)
    value["varied_fact_ids"] = ["a000", "a001"]
    value["completions"][1]["assignments"]["a000"] = False
    assert check(context, model, value)["status"] == "valid"


def test_opposite_outcomes_cannot_use_a_world_that_violates_source_constraints(context):
    bundle, _, req, _ = context
    model = W.freeze_model(bundle, coupled_graph(req))
    with pytest.raises(ValueError, match="inconsistent"):
        check(context, model, witness(model))
