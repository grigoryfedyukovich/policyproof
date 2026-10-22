"""Independent authored translations through the actual CLI; no model accuracy claim."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
from app.policy_builder.relation_rules import default_condition_id

ROOT = Path(__file__).resolve().parents[1]


def execute(base, bundle, flag, *extra, success=True):
    result = subprocess.run(
        [sys.executable, str(ROOT / "bench/arc_bench.py"), "--base", str(base),
         "--split", "train", "--item", "train-17", "--formalize-mode", "car_monolithic",
         "--trace-dir", str(base.parent / "traces"), flag, str(bundle), *extra],
        cwd=ROOT, capture_output=True, text=True, timeout=30,
    )
    output = result.stdout + result.stderr
    assert (result.returncode == 0) == success, output[-4000:]
    return output


def seed(tmp_path, policy, car, *, question, scenario="INPUT_SCENARIO_PRIVATE_MARKER", gold="yes"):
    base, bundle = tmp_path / "corpus", tmp_path / "bundle"
    base.mkdir()
    url = "https://synthetic.invalid/pilot"
    (base / "documents.json").write_text(json.dumps([{"url": url, "title": "Pilot", "contents": [policy]}]))
    (base / "train.json").write_text(json.dumps([{"id": "train-17", "url": url,
        "scenario": scenario, "question": question, "answers": [[gold]]}]))
    execute(base, bundle, "--emit-bundle")
    (bundle / "formalize_car.json").write_text(json.dumps({"atoms": car}))
    return base, bundle


def payload(bundle, phase):
    return json.loads((bundle / f"{phase}.prompt.txt").read_text().rsplit("INPUT:\n", 1)[1])


def fill_phase2(bundle, *, premise, kind="YES_NO_PERMISSION", matched=True, family_index=0):
    sc, q = payload(bundle, "scenario"), payload(bundle, "question")
    identity = {key: sc[key] for key in ("translator_id", "policy_model_id", "policy_semantic_hash")}
    identity["schema_version"] = "0.2"
    (bundle / "scenario.json").write_text(json.dumps({**identity, "premise": premise,
        "group_instantiations": [], "ambiguities": [], "unsupported_fragments": []}))
    query_kind = "obligation" if kind == "YES_NO_OBLIGATION" else "permission"
    target = q["outcome_modal_families"][family_index]["query_symbols"][query_kind]
    conclusion = {"op": "ref", "symbol_id": target} if matched else {"op": "bool", "bool_value": False}
    (bundle / "question.json").write_text(json.dumps({**identity, "question_kind": kind,
        "matched": matched, "conclusion": conclusion, "ambiguities": [], "unsupported_fragments": []}))


@pytest.mark.parametrize("heading,fact,action,modality", [
    ("Certified laboratory operators", "certified laboratory operator", "start the centrifuge", "may"),
    ("Permanent employees", "permanent employee", "request a sabbatical", "may"),
    ("Active permit holders", "active permit holder", "renew the certificate", "must"),
    ("Verified subscribers", "verified subscriber", "download the ledger", "may"),
])
def test_source_scoped_pilot_requires_the_stated_condition(tmp_path, heading, fact, action, modality):
    quote = f"You {modality} {action}."
    car = {"kind": "mixed", "condition": {"expression": {"op": "bool", "bool_value": True}},
           "action": {"label": action, "modality": modality}, "relation": "enables",
           "source_quote": quote, "scope_conditions": [{"label": fact}], "scope_quote": heading}
    base, bundle = seed(tmp_path, heading + "\n" + quote, [car], question=f"{'Must' if modality == 'must' else 'May'} I {action}?")
    execute(base, bundle, "--advance-bundle", "--car-preflight", "strict")
    qprompt = (bundle / "question.prompt.txt").read_text()
    assert "CAR SOURCE QUOTE" in qprompt
    assert "INPUT_SCENARIO_PRIVATE_MARKER" not in qprompt
    assert "INPUT_SCENARIO_PRIVATE_MARKER" not in (bundle / "formalize_car.prompt.txt").read_text()
    kind = "YES_NO_OBLIGATION" if modality == "must" else "YES_NO_PERMISSION"
    fill_phase2(bundle, premise={"op": "bool", "bool_value": True}, kind=kind)
    assert "Score           : ABSTAIN" in execute(base, bundle, "--consume-bundle")
    fill_phase2(bundle, premise={"op": "ref", "symbol_id": default_condition_id(fact)}, kind=kind)
    assert "Score           : TP" in execute(base, bundle, "--consume-bundle")


def test_preflight_reports_unaccounted_passive_text_without_claiming_semantic_omission(tmp_path):
    first = "You may inspect the compressor."
    missing = "After a replacement, the inspection record must be renewed."
    car = {"condition": {"expression": {"op": "bool", "bool_value": True}},
           "action": {"label": "inspect the compressor", "modality": "may"},
           "relation": "enables", "source_quote": first}
    base, bundle = seed(tmp_path, first + "\n" + missing, [car], question="Is renewal mandatory?")
    execute(base, bundle, "--advance-bundle", "--car-preflight", "strict")
    review = json.loads((bundle / "car_preflight.json").read_text())
    assert review["source_review_required"]
    assert any(i["code"] == "normative_citation_gap" for i in review["issues"])
    assert review["citation_errors"] == 0
    assert (bundle / "formalize_car.json").read_text() == json.dumps({"atoms": [car]})
    fixed = {"condition": {"label": "compressor replaced"},
             "action": {"label": "renew the inspection record", "modality": "must"},
             "relation": "enables", "source_quote": missing}
    (bundle / "formalize_car.json").write_text(json.dumps({"atoms": [car, fixed]}))
    execute(base, bundle, "--advance-bundle", "--car-preflight", "strict")
    assert any("renew_the_inspection_record" in c for c in payload(bundle, "question")["outcome_candidates"])
    fill_phase2(bundle, premise={"op": "ref", "symbol_id": default_condition_id("compressor replaced")},
                kind="YES_NO_OBLIGATION", family_index=1)
    assert "Score           : TP" in execute(base, bundle, "--consume-bundle")


def test_unmatched_question_remains_unknown_despite_new_guidance(tmp_path):
    source = "You may archive the public ledger."
    car = {"condition": {"expression": {"op": "bool", "bool_value": True}},
           "action": {"label": "archive the public ledger", "modality": "may"},
           "relation": "enables", "source_quote": source}
    base, bundle = seed(tmp_path, source, [car], question="May I disclose the confidential ledger?")
    execute(base, bundle, "--advance-bundle", "--car-preflight", "strict")
    fill_phase2(bundle, premise={"op": "bool", "bool_value": True}, matched=False)
    output = execute(base, bundle, "--consume-bundle")
    assert "Score           : ABSTAIN" in output
    assert "question_matched" in output
    assert "Target status   : NO_TARGET" in output
    assert "PHASE 3 — Verify" not in output
    assert "Finding         :" not in output


def test_explicit_prohibition_still_proves_no_permission(tmp_path):
    source = "You must not disclose the confidential ledger."
    car = {"condition": {"expression": {"op": "bool", "bool_value": True}},
           "action": {"label": "disclose the confidential ledger", "modality": "must_not"},
           "relation": "enables", "source_quote": source}
    base, bundle = seed(tmp_path, source, [car], question="May I disclose the confidential ledger?", gold="no")
    execute(base, bundle, "--advance-bundle", "--car-preflight", "strict")
    fill_phase2(bundle, premise={"op": "bool", "bool_value": True})
    output = execute(base, bundle, "--consume-bundle")
    assert "Finding         : INVALID" in output
    assert "Score           : TN" in output


@pytest.mark.parametrize("kind,status", [("OTHER", "UNSUPPORTED_QUESTION_FORM"),
                                         ("YES_NO_PERMISSION", "NO_TARGET")])
def test_unmatched_placeholders_are_completed_abstentions_without_solver_findings(tmp_path, kind, status):
    from bench.summarize_bench_logs import parse_log
    source = "You may inspect the ledger."
    car = {"condition": {"expression": {"op": "bool", "bool_value": True}},
           "action": {"label": "inspect the ledger", "modality": "may"},
           "relation": "enables", "source_quote": source}
    base, bundle = seed(tmp_path, source, [car], question="Which records are available?")
    execute(base, bundle, "--advance-bundle")
    fill_phase2(bundle, premise={"op": "bool", "bool_value": True}, matched=False, kind=kind)
    output = execute(base, bundle, "--consume-bundle")
    row = parse_log("train-17.log", output, len(output.encode()), 0)
    assert row.status == "completed_log" and row.score == "ABSTAIN"
    assert row.target_status == status and not row.solver_reached and not row.finding
    assert json.loads((bundle / "manifest.json").read_text())["target_resolution"]["status"] == status
