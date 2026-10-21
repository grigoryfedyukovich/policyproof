"""Synthetic evidence for Step 3M; never hardcode corpus labels."""
import json
from pathlib import Path

import pytest

from bench.b0plus_step3g_core_review import canonical_sha
from bench.b0plus_step3j_scope_obligations import EvidenceError
from bench.b0plus_step3m_annotation_workflow import (
    assemble, emit_scenario, emit_source, row_name,
)


SCENARIO = "My child looked for jobs through a modelling agency and worked for that agency."
DEFINITION = "A worker is covered if they look for work through a modelling agency."
CORE = "An agency must pay its covered workers."


def row(mode="classical"):
    o = [
        {"obligation_id": "domain_" + mode, "kind": "source_defined_domain_membership",
         "question": "Does the child belong to the source domain?", "source": {
             "fragment_id": "definition_id", "definition": DEFINITION,
             "scenario_text": SCENARIO}},
        {"obligation_id": "actor_" + mode, "kind": "participant_and_actor_binding",
         "question": "Is the agency bound to the child?", "source": {
             "rule_id": "r-001", "quote": CORE, "scenario_text": SCENARIO}},
        {"obligation_id": "source", "kind": "unsupported_fragment_relevance",
         "source": {"fragment_id": "definition_id", "quote": DEFINITION}},
        {"obligation_id": "core", "kind": "core_source_scope_completeness",
         "source": {"rule_id": "r-001", "quote": CORE}},
    ]
    r = {"item": "synthetic", "mode": mode, "obligations": o,
         "original_source_sha256": "same_source", "scenario_sha256": "same_scenario",
         "core_ids": ["r-001"], "release_certified": False,
         "source_applicability_certified": False}
    r["evidence_sha256"] = canonical_sha(r)
    return r


def make_evidence(tmp_path, modes=("classical",)):
    evidence = tmp_path / "frozen_step3j"
    evidence.mkdir()
    (evidence / "scope_obligations.json").write_text(json.dumps([row(m) for m in modes]))
    return evidence


def lit(name, *args):
    return {"atom": {"predicate": name, "args": list(args)}, "positive": True}


def fill_source(root: Path, mode="classical", *, accepted=True):
    path = root / "packs" / f"synthetic__{mode}" / "source.json"
    obj = json.loads(path.read_text())
    obj["semantic_review_status"] = "analyst_annotated"
    obj["entities"] = [{"id": "child", "kind": "person", "scenario_quote": "My child"},
                       {"id": "org", "kind": "organization", "scenario_quote": "a modelling agency"}]
    obj["predicates"] = [
        {"name": "seeks_work_through", "arg_kinds": ["person", "organization"]},
        {"name": "is_worker", "arg_kinds": ["person"]},
        {"name": "works_for", "arg_kinds": ["person", "organization"]},
        {"name": "bound_agency", "arg_kinds": ["organization", "person"]},
    ]
    obj["rules"] = [
        {"source_fragment_id": "definition_id", "source_quote": "look for work through a modelling agency",
         "if_all": [lit("seeks_work_through", "child", "org")],
         "then": lit("is_worker", "child")},
        {"source_rule_id": "r-001", "source_quote": "agency must pay its covered workers",
         "if_all": [lit("works_for", "child", "org")],
         "then": lit("bound_agency", "org", "child")},
    ]
    obj["goals"] = [
        {"obligation_id": "domain_" + mode, "atom": {"predicate": "is_worker", "args": ["child"]}},
        {"obligation_id": "actor_" + mode, "atom": {"predicate": "bound_agency", "args": ["org", "child"]}},
    ]
    if not accepted:
        obj["rules"][0]["source_quote"] = "a completely fabricated legal rule"
    path.write_text(json.dumps(obj))
    return obj


def fill_scenario(root, mode="classical", *, contract_unknown=False):
    path = root / "packs" / f"synthetic__{mode}" / "scenario.json"
    obj = json.loads(path.read_text())
    obj["scenario_review_status"] = "analyst_annotated"
    obj["facts"] = [
        {"literal": lit("works_for", "child", "org"),
         "scenario_quote": "worked for that agency"},
    ]
    if not contract_unknown:
        obj["facts"].append({"literal": lit("seeks_work_through", "child", "org"),
                             "scenario_quote": "looked for jobs through a modelling agency"})
    path.write_text(json.dumps(obj))
    return obj


def test_two_stage_review_and_typed_checker(tmp_path):
    e = make_evidence(tmp_path, ("classical", "normal-case"))
    root = tmp_path / "staged"; out = tmp_path / "results"
    assert emit_source(e, root) == 2
    for mode in ("classical", "normal-case"):
        fill_source(root, mode)
    assert emit_scenario(e, root) == 2
    for mode in ("classical", "normal-case"):
        fill_scenario(root, mode)
    results = assemble(e, root, out)
    assert len(results) == 2
    assert all(r["all_role_goals_annotation_entailed"] for r in results)
    assert all(r["release_certified"] is False for r in results)
    assert all(r["source_applicability_certified"] is False for r in results)
    assert (out / "step3l_checked" / "role_scope_summary.md").exists()
    assert (e / "scope_obligations.json").exists()


def test_source_review_does_not_infer_scenario_facts(tmp_path):
    e = make_evidence(tmp_path); root = tmp_path / "staged"
    emit_source(e, root); fill_source(root)
    emit_scenario(e, root)
    out = tmp_path / "assembled"
    rows = assemble(e, root, out)
    assert not rows[0]["all_role_goals_annotation_entailed"]
    assert not rows[0]["release_certified"]


def test_missing_source_prerequisite_remains_unknown(tmp_path):
    e = make_evidence(tmp_path); root = tmp_path / "staged"
    emit_source(e, root); fill_source(root)
    emit_scenario(e, root); fill_scenario(root, contract_unknown=True)
    rows = assemble(e, root, tmp_path / "out")
    assert rows[0]["domain_goal_statuses"] == ["missing_prerequisite"]
    assert rows[0]["actor_goal_statuses"] == ["annotated_positive"]
    assert rows[0]["release_certified"] is False


def test_forged_source_rule_rejected_before_scenario_phase(tmp_path):
    e = make_evidence(tmp_path); root = tmp_path / "staged"
    emit_source(e, root); fill_source(root, accepted=False)
    with pytest.raises(EvidenceError, match="quote missing"):
        emit_scenario(e, root)


def test_stale_source_facts_binding_rejected(tmp_path):
    e = make_evidence(tmp_path); root = tmp_path / "staged"
    emit_source(e, root); fill_source(root); emit_scenario(e, root)
    fill_scenario(root)
    p = root / "packs" / "synthetic__classical" / "source.json"
    s = json.loads(p.read_text());s["limitations"] = "edited after scenario stage";p.write_text(json.dumps(s))
    with pytest.raises(EvidenceError, match="stale source"):
        assemble(e, root, tmp_path / "out")


def test_scenario_quote_must_be_verbatim(tmp_path):
    e = make_evidence(tmp_path); root = tmp_path / "staged"
    emit_source(e, root);fill_source(root);emit_scenario(e, root);fill_scenario(root)
    p = root / "packs" / "synthetic__classical" / "scenario.json"
    s = json.loads(p.read_text());s["facts"][0]["scenario_quote"] = "some invented contract";p.write_text(json.dumps(s))
    with pytest.raises(EvidenceError, match="quote missing"):
        assemble(e, root, tmp_path / "out")


def test_cross_mode_annotations_must_agree(tmp_path):
    e = make_evidence(tmp_path, ("classical", "normal-case"));root = tmp_path / "staged"
    emit_source(e, root)
    for mode in ("classical", "normal-case"):fill_source(root, mode)
    emit_scenario(e, root)
    fill_scenario(root, "classical")
    fill_scenario(root, "normal-case", contract_unknown=True)
    with pytest.raises(EvidenceError, match="divergent"):
        assemble(e, root, tmp_path / "out")


def test_no_overwrite_of_review_work(tmp_path):
    e = make_evidence(tmp_path);root = tmp_path / "staged"
    emit_source(e, root)
    with pytest.raises(EvidenceError, match="never overwrite"):
        emit_source(e, root)
    with pytest.raises(EvidenceError, match="separate"):
        emit_source(e, e)


def test_source_stage_rejects_partial_json_shapes(tmp_path):
    e = make_evidence(tmp_path);root = tmp_path / "staged"
    emit_source(e, root)
    p = root / "packs" / "synthetic__classical" / "source.json"
    s = json.loads(p.read_text());s["facts"] = [];p.write_text(json.dumps(s))
    with pytest.raises(EvidenceError, match="incorrect fields"):
        emit_scenario(e, root)


def test_diagnostics_never_consider_gold_labels(tmp_path):
    e = make_evidence(tmp_path);root = tmp_path / "staged"
    emit_source(e, root)
    prompt=(root/"packs"/"synthetic__classical"/"source.prompt.txt").read_text()
    assert "benchmark gold" not in prompt.lower()
    assert "definition_id" in prompt and "r-001" in prompt
    assert "release" in prompt.lower()
