"""Step 3K: synthetic typed domain bridge checks; no gold labels or releases."""
import copy
import json

import pytest

from bench.b0plus_step3g_core_review import canonical_sha
from bench.b0plus_step3k_domain_bridge import (
    EvidenceError, load_step3j, review_one, run, template,
)


def bound_row():
    row = {
        "item": "synthetic", "mode": "classical", "source_applicability_certified": False,
        "release_certified": False,
        "obligations": [
            {"obligation_id": "a", "kind": "participant_and_actor_binding",
             "source": {"scenario_text": "My daughter signed up with a modelling agency and took temporary jobs."}},
            {"obligation_id": "b", "kind": "source_defined_domain_membership",
             "source": {"scenario_text": "My daughter signed up with a modelling agency and took temporary jobs."}},
            {"obligation_id": "c", "kind": "unsupported_fragment_relevance",
             "source": {"fragment_id": "f1", "quote": "A person is an agency worker if they have a contract and work temporarily. Workers with permanent work are excluded."}},
        ],
    }
    row["evidence_sha256"] = canonical_sha(row)
    return row


def atom(pred, subject="worker"):
    return {"predicate": pred, "args": [subject]}


def lit(pred, positive=True):
    return {"atom": atom(pred), "positive": positive}


def annotated(row, *, with_contract=True, negative_exclusion=False):
    t = template(row)
    t["semantic_review_status"] = "analyst_annotated"
    t["entities"] = [{"id":"worker", "kind":"person", "scenario_quote":"My daughter"}]
    t["predicates"] = [{"name":p,"arg_kinds":["person"]} for p in
                       ("contract", "temporary_work", "agency_worker", "permanent_work")]
    t["facts"] = [{"literal":lit("temporary_work"), "scenario_quote":"temporary jobs"}]
    if with_contract:
        # This synthetic fixture tests the annotation checker, not whether the
        # scenario semantically supports a contract fact.
        t["facts"].append({"literal":lit("contract"), "scenario_quote":"signed up"})
    if negative_exclusion:
        t["facts"].append({"literal":lit("permanent_work"), "scenario_quote":"temporary jobs"})
    t["rules"] = [{
        "source_fragment_id":"f1",
        "source_quote":"agency worker if they have a contract and work temporarily",
        "if_all":[lit("contract"),lit("temporary_work")],
        "then":lit("agency_worker"),
    }, {
        "source_fragment_id":"f1", "source_quote":"Workers with permanent work are excluded",
        "if_all":[lit("permanent_work")],
        "then":lit("agency_worker",False),
    }]
    t["goals"] = [{"obligation_id":g["obligation_id"], "atom":atom("agency_worker")}
                   for g in t["goals"]]
    return t


def result(row, a):
    return review_one(row, a)


def test_positive_domain_chain_is_annotated_not_source_certified():
    r = result(bound_row(), annotated(bound_row()))
    assert {g["status"] for g in r["goals"]} == {"annotated_positive"}
    assert all(g["positive_evidence"] for g in r["goals"])
    assert not r["source_applicability_certified"] and not r["release_certified"]


def test_missing_contract_never_infers_membership_from_similar_words():
    row = bound_row()
    r = result(row, annotated(row, with_contract=False))
    assert {g["status"] for g in r["goals"]} == {"missing_prerequisite"}
    assert all(any(m["predicate"] == "contract" for rule in g["candidate_missing_premises"]
                   for m in rule["missing_premises"]) for g in r["goals"])


def test_negative_domain_exclusion_is_explicit_and_conflicts_fail_closed():
    row = bound_row()
    r = result(row, annotated(row, with_contract=False, negative_exclusion=True))
    assert {g["status"] for g in r["goals"]} == {"annotated_negative"}
    r = result(row, annotated(row, with_contract=True, negative_exclusion=True))
    assert {g["status"] for g in r["goals"]} == {"conflict"}
    assert not r["release_certified"]


def test_empty_template_is_not_a_positive_proof():
    row = bound_row()
    assert {g["status"] for g in result(row, template(row))["goals"]} == {"not_annotated"}


def test_wrong_actor_predicate_type_fails():
    row = bound_row(); t = annotated(row)
    t["entities"][0]["kind"] = "organization"
    with pytest.raises(EvidenceError, match="ill-typed"):
        result(row, t)


def test_unanchored_scenario_quote_and_source_quote_fail():
    row = bound_row(); t = annotated(row)
    t["facts"][0]["scenario_quote"] = "not an exact quote"
    with pytest.raises(EvidenceError, match="quote missing"):
        result(row, t)
    t = annotated(row)
    t["rules"][0]["source_quote"] = "no such source clause"
    with pytest.raises(EvidenceError, match="quote missing"):
        result(row, t)


def test_digest_stale_or_wrong_obligation_rejected():
    row = bound_row(); t = annotated(row)
    t["step3j_evidence_sha256"] = "0"*64
    with pytest.raises(EvidenceError, match="stale"):
        result(row, t)
    t = annotated(row)
    t["goals"][0]["obligation_id"] = "wrong"
    with pytest.raises(EvidenceError, match="enumerate every"):
        result(row, t)
    row["obligations"][0]["obligation_id"] = "changed"
    with pytest.raises(EvidenceError, match="altered"):
        result(row, annotated(bound_row()))


def test_typing_disallows_cross_person_identity():
    row = bound_row(); t = annotated(row)
    t["entities"].append({"id":"agency","kind":"organization","scenario_quote":"modelling agency"})
    t["rules"][0]["then"]["atom"]["args"] = ["agency"]
    with pytest.raises(EvidenceError, match="ill-typed"):
        result(row, t)


def test_no_unconditional_domain_membership_assertions():
    row = bound_row(); t=annotated(row)
    t["rules"][0]["if_all"] = []
    with pytest.raises(EvidenceError, match="unconditional"):
        result(row,t)


def test_run_writes_templates_without_mutating_evidence(tmp_path):
    row = bound_row()
    d=tmp_path/"step3j"; d.mkdir()
    src=json.dumps([row]); (d/"scope_obligations.json").write_text(src)
    out=tmp_path/"results"
    results=run(d,out)
    assert (d/"scope_obligations.json").read_text() == src
    assert len(results)==1 and results[0]["release_certified"] is False
    assert (out/"review_templates"/"synthetic__classical.json").exists()
    assert 'False' in (out/"domain_bridge_frontier.csv").read_text()


def test_duplicate_step3j_modes_and_unreleased_gate_enforced(tmp_path):
    row=bound_row(); d=tmp_path/"s"; d.mkdir()
    (d/"scope_obligations.json").write_text(json.dumps([row,row]))
    with pytest.raises(EvidenceError, match="duplicate"):
        load_step3j(d)
    bad=copy.deepcopy(row); bad["release_certified"] = True
    bad["evidence_sha256"] = canonical_sha({k:v for k,v in bad.items() if k!="evidence_sha256"})
    (d/"scope_obligations.json").write_text(json.dumps([bad]))
    with pytest.raises(EvidenceError, match="unreleased"):
        load_step3j(d)
