"""Step 3L independent actor binding vs. source domain regression fixtures."""
from __future__ import annotations
import copy
import json
import pytest

from bench.b0plus_step3g_core_review import canonical_sha
from bench.b0plus_step3j_scope_obligations import EvidenceError
from bench.b0plus_step3k_domain_bridge import template
from bench.b0plus_step3l_role_scope import audit_one, run


def row():
    s = "My daughter signed up with an agency and worked two jobs for them."
    o = [
        {"obligation_id":"actor", "kind":"participant_and_actor_binding", "source": {"scenario_text":s}},
        {"obligation_id":"domain", "kind":"source_defined_domain_membership", "source": {"scenario_text":s}},
        {"obligation_id":"fragment", "kind":"unsupported_fragment_relevance", "source": {
            "fragment_id":"frag", "quote":"An agency worker may be someone with a contract and temporary work."}},
        {"obligation_id":"core", "kind":"core_source_scope_completeness", "source": {
            "rule_id":"r-001", "quote":"The agency must pay its worker."}},
    ]
    r = {"item":"synthetic", "mode":"classical", "obligations":o,
         "source_applicability_certified":False,"release_certified":False}
    r["evidence_sha256"] = canonical_sha(r)
    return r


def a(pred, *args): return {"predicate":pred,"args":list(args)}
def lit(pred, *args): return {"atom":a(pred,*args),"positive":True}


def review(r):
    t = template(r)
    t["semantic_review_status"]="analyst_annotated"
    t["entities"] = [
        {"id":"child","kind":"person","scenario_quote":"My daughter"},
        {"id":"agency","kind":"organization","scenario_quote":"an agency"},
    ]
    t["predicates"] = [
        {"name":"has_contract","arg_kinds":["person"]},
        {"name":"is_worker","arg_kinds":["person"]},
        {"name":"signed_up_with","arg_kinds":["person","organization"]},
        {"name":"bound_payee","arg_kinds":["organization","person"]},
    ]
    t["facts"]=[{"literal":lit("signed_up_with","child","agency"),
                 "scenario_quote":"signed up with an agency"}]
    t["rules"]=[
        {"source_fragment_id":"frag", "source_quote":"agency worker may be someone with a contract",
         "if_all":[lit("has_contract","child")],"then":lit("is_worker","child")},
        {"source_rule_id":"r-001", "source_quote":"agency must pay its worker",
         "if_all":[lit("signed_up_with","child","agency")],
         "then":lit("bound_payee","agency","child")},
    ]
    t["goals"]=[{"obligation_id":"actor","atom":a("bound_payee","agency","child")},
                {"obligation_id":"domain","atom":a("is_worker","child")}]
    return t


def test_binding_not_substituted_by_unary_membership():
    r=row(); t=review(r)
    t["goals"][0]["atom"]=a("is_worker","child")
    with pytest.raises(EvidenceError,match="at least two distinct"):
        audit_one(r,t)


def test_actor_goal_distinct_and_typed():
    r=row(); t=review(r)
    t["goals"][0]["atom"]=a("signed_up_with","child","agency")
    result=audit_one(r,t)
    assert result["participant_binding_goals"][0]["status"]=="annotated_positive"
    assert result["domain_membership_goals"][0]["status"]=="missing_prerequisite"
    assert not result["release_certified"]


def test_core_rule_source_anchor_enables_role_binding_but_not_membership():
    r=row(); t=review(r); result=audit_one(r,t)
    assert result["participant_binding_goals"][0]["status"]=="annotated_positive"
    assert result["domain_membership_goals"][0]["status"]=="missing_prerequisite"
    missing=result["domain_membership_goals"][0]["candidate_missing_premises"]
    assert any(x["predicate"]=="has_contract" for m in missing for x in m["missing_premises"])
    assert not result["source_applicability_certified"]


def test_unknown_contract_not_inferred_from_signup():
    r=row(); t=review(r)
    assert all(x["literal"]["atom"]["predicate"] != "has_contract" for x in t["facts"])
    result=audit_one(r,t)
    assert not result["all_role_goals_annotation_entailed"]


def test_unbound_spoofed_core_rule_rejected():
    r=row(); t=review(r);t["rules"][1]["source_rule_id"]="r-999"
    with pytest.raises(EvidenceError,match="replay-bound core"):
        audit_one(r,t)


def test_core_source_quote_spoof_rejected():
    r=row(); t=review(r);t["rules"][1]["source_quote"]="The agency may fire its worker."
    with pytest.raises(EvidenceError,match="quote missing"):
        audit_one(r,t)


def test_duplicate_anchor_keys_rejected():
    r=row(); t=review(r);t["rules"][1]["source_fragment_id"]="frag"
    with pytest.raises(EvidenceError,match="exactly one"):
        audit_one(r,t)


def test_distinct_actor_relation_requires_two_entities():
    r=row(); t=review(r);t["goals"][0]["atom"]={"predicate":"bound_payee","args":["agency","agency"]}
    with pytest.raises(EvidenceError,match="two distinct"):
        audit_one(r,t)


def test_all_annotation_entailment_not_release():
    r=row(); t=review(r)
    t["facts"].append({"literal":lit("has_contract","child"),"scenario_quote":"signed up with an agency"})
    res=audit_one(r,t)
    assert res["all_role_goals_annotation_entailed"]
    assert res["source_applicability_certified"] is False
    assert res["release_certified"] is False


def test_stale_evidence_bound_to_digest():
    r=row(); t=review(r); t["step3j_evidence_sha256"]="0"*64
    with pytest.raises(EvidenceError,match="stale"):
        audit_one(r,t)


def test_file_runner_preserves_input_and_generates_empty_templates(tmp_path):
    r=row(); root=tmp_path/"evidence";root.mkdir(); txt=json.dumps([r]); (root/"scope_obligations.json").write_text(txt)
    out=tmp_path/"analysis"
    records=run(root,out)
    assert (root/"scope_obligations.json").read_text()==txt
    assert records[0]["release_certified"] is False
    assert (out/"review_templates/synthetic__classical.json").is_file()


def test_actor_binding_as_bare_scenario_fact_not_core_anchored():
    r=row(); t=review(r)
    t["goals"][0]["atom"] = a("signed_up_with", "child", "agency")
    t["facts"].append({"literal":lit("has_contract","child"),"scenario_quote":"signed up with an agency"})
    res=audit_one(r,t)
    assert res["participant_binding_goals"][0]["status"]=="annotated_positive"
    assert res["participant_binding_goals"][0]["core_clause_anchored"] is False
    assert res["all_role_goals_annotation_entailed"] is False


def test_domain_membership_as_bare_scenario_fact_not_definition_anchored():
    r=row(); t=review(r)
    t["facts"].append({"literal":lit("is_worker","child"),"scenario_quote":"worked two jobs"})
    res=audit_one(r,t)
    assert res["domain_membership_goals"][0]["status"]=="annotated_positive"
    assert res["domain_membership_goals"][0]["source_definition_anchored"] is False
    assert res["all_role_goals_annotation_entailed"] is False


def test_explicit_review_directory_requires_complete_review_set(tmp_path):
    r=row(); root=tmp_path/"evidence"; root.mkdir()
    (root/"scope_obligations.json").write_text(json.dumps([r]))
    reviews=tmp_path/"reviews"; reviews.mkdir()
    with pytest.raises(EvidenceError,match="exactly every"):
        run(root,tmp_path/"analysis",reviews)


def test_cannot_overwrite_review_directory(tmp_path):
    r=row(); root=tmp_path/"evidence"; root.mkdir()
    (root/"scope_obligations.json").write_text(json.dumps([r]))
    reviews=tmp_path/"reviews"; reviews.mkdir()
    (reviews/"synthetic__classical.json").write_text(json.dumps(template(r)))
    with pytest.raises(EvidenceError,match="cannot overwrite"):
        run(root,reviews,reviews)


def test_multistep_actor_chain_retains_replay_core_source_anchor():
    r=row(); t=review(r)
    t["predicates"].append({"name":"eligible_payee","arg_kinds":["organization","person"]})
    t["rules"][1]["then"] = lit("eligible_payee","agency","child")
    t["rules"].append({
        "source_fragment_id":"frag", "source_quote":"agency worker may be someone with a contract",
        "if_all":[lit("eligible_payee","agency","child")],
        "then":lit("bound_payee","agency","child"),
    })
    res=audit_one(r,t)
    goal=res["participant_binding_goals"][0]
    assert goal["status"]=="annotated_positive"
    assert goal["core_clause_anchored"] is True
    assert "source_rule_1" in goal["positive_evidence"]
