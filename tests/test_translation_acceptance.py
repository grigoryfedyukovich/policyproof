"""Acceptance controls: semantic defects are caught; fixtures never qualify a model."""

from __future__ import annotations

import copy
import json
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest
from app.documents.normalization import normalize_document
from app.llm.car_document import whole_policy_document
from app.llm.provider import FixtureStructuredOutputProvider
from app.llm.services import PolicyUnitFormalizationService

from bench import translation_acceptance as acceptance

SUITE = Path(__file__).resolve().parents[1] / "evals/translation_acceptance"


@pytest.fixture
def annotation():
    return acceptance.read(SUITE / "public.json"), acceptance.read(SUITE / "reference.json")


def authored_control(tmp_path, public, reference):
    run = tmp_path / "run"
    acceptance.emit(SUITE / "public.json", run, "current")
    for policy in public["policies"]:
        acceptance.write(run / "car" / policy["id"] / "formalize_car.json", reference["policies"][policy["id"]]["car"])
    outcomes = acceptance.advance(run)
    assert all(r["status"] == "advanced" for r in outcomes)
    for item in public["items"]:
        bundle = run / "items" / item["id"]
        expected = reference["items"][item["id"]]
        for phase in ["scenario", "question"]:
            _, payload = acceptance.arc._split_phase_prompt_file(bundle, phase)
            reply = {"schema_version": "0.2", **{k: payload[k] for k in
                ["translator_id", "policy_model_id", "policy_semantic_hash"]},
                "ambiguities": [], "unsupported_fragments": []}
            if phase == "scenario":
                reply.update(premise=expected["premise"], group_instantiations=[])
                reply["unsupported_fragments"] = [{"text": quote, "reason": "Authored fixture: outside this policy vocabulary."}
                    for quote in expected.get("scenario_unsupported_quotes", [])]
            else:
                reply.update({k: expected[k] for k in ["question_kind", "matched", "conclusion"]})
                if not expected["matched"]:
                    reply["unsupported_fragments"] = [{"text": item["question"],
                        "reason": "Authored fixture: the complete question has no faithful Boolean target."}]
            acceptance.write(bundle / (phase + ".json"), reply)
    acceptance.record(run, "authored_fixture", "authored test control")
    return run


def test_whole_source_preserves_all_sections_and_original_document():
    doc = normalize_document("## First\nYou may inspect.\n\n## Second\nYou must report.", source_name="test")
    original = doc.model_dump()
    assert len(doc.spans) > 1
    whole = whole_policy_document(doc)
    assert whole.spans[0].text == doc.normalized_text
    assert whole.document_id == doc.document_id and doc.model_dump() == original
    assert whole_policy_document(whole) is whole


def test_explicit_live_whole_policy_api_binds_proposal_to_returned_source(annotation):
    public, reference = annotation
    policy = next(p for p in public["policies"] if p["id"] == "section-scope")
    doc = normalize_document(policy["text"], source_name=policy["id"])
    provider = FixtureStructuredOutputProvider([reference["policies"][policy["id"]]["car"]])
    whole, result = PolicyUnitFormalizationService(provider).propose_whole_document(
        document=doc, proposal_id="p", proposer_id="test")
    assert len(whole.spans) == 1 and len(result.parsed.rules) == 2
    assert result.parsed.span_ids == [whole.spans[0].span_id]
    assert result.metadata["atom_calls"] == 1


def test_emit_is_policy_only_and_references_are_not_in_isolated_tasks(tmp_path):
    run = tmp_path / "run"
    acceptance.emit(SUITE / "public.json", run, "current")
    for p in (run / "car").glob("*.zip"):
        with zipfile.ZipFile(p) as z:
            assert sorted(z.namelist()) == ["formalize_car.json", "formalize_car.prompt.txt"]
            body = z.read("formalize_car.prompt.txt").decode().rsplit("INPUT:\n", 1)[1]
            payload = json.loads(body)
            assert set(payload) == {"text", "known_labels"}
            assert "probe_targets" not in body and "question_kind" not in body
    assert not (run / "reference.json").exists()


def test_correct_authored_workflow_passes_controls_without_qualifying_model(tmp_path, annotation):
    public, reference = annotation
    run = authored_control(tmp_path, public, reference)
    report = acceptance.score(run, SUITE / "reference.json")
    assert report["policy_passes"] == 8, report
    assert report["item_passes"] == 8, report
    assert report["acceptance_passed"]
    assert report["measurement_status"] == "FIXTURE_CONTROL_ONLY"
    assert not report["model_acceptance_passed"]
    paired = acceptance.compare(run / "acceptance.json", run / "acceptance.json")
    assert paired["decision"] == "MEASUREMENT_PENDING"
    assert not paired["ready_for_full_regeneration"]


@pytest.mark.parametrize("pid,defect", [
    ("account-access", "and_to_or"), ("workshop-list", "drop_condition"),
    ("reading-alternatives", "or_to_and"), ("permit-necessity", "invert_relation"),
    ("storage-exception", "drop_exception"), ("section-scope", "drop_scope"),
    ("authority-role", "reverse_actor"), ("authority-role", "drop_unsupported"),
])
def test_semantic_regressions_cannot_hide_behind_exact_citations(annotation, pid, defect):
    public, refs = annotation
    policy = next(p for p in public["policies"] if p["id"] == pid)
    car = copy.deepcopy(refs["policies"][pid]["car"])
    atom = car["atoms"][0]
    if defect in ["and_to_or", "or_to_and"]:
        atom["condition"]["expression"]["op"] = "or" if defect == "and_to_or" else "and"
    elif defect == "drop_condition":
        atom["condition"]["expression"]["args"].pop()
    elif defect == "invert_relation":
        atom["relation"] = "enables"
    elif defect == "drop_exception":
        atom["exceptions"] = []
    elif defect == "drop_scope":
        atom.pop("scope_conditions")
        atom.pop("scope_quote")
    elif defect == "reverse_actor":
        atom["action"]["actor"] = "applicant"
    elif defect == "drop_unsupported":
        car["atoms"].pop()
    result, _ = acceptance.compare_car(policy, refs["policies"][pid], car)
    assert not result["passed"], result


def test_true_is_not_equal_to_an_unconditional_question_target(annotation):
    public, refs = annotation
    policy = next(p for p in public["policies"] if p["id"] == "review-components")
    module, _ = acceptance.compile_car(policy, refs["policies"][policy["id"]]["car"])
    from app.policy_builder.relation_rules import default_action_id
    assert not acceptance.equivalent_expr({"op": "bool", "bool_value": True},
        {"op": "ref", "symbol_id": default_action_id("request a review", "may")}, module)


def test_missing_fills_are_pending_and_cannot_become_abstention_success(tmp_path):
    run = tmp_path / "run"
    acceptance.emit(SUITE / "public.json", run, "current")
    result = acceptance.score(run, SUITE / "reference.json")
    assert result["measurement_status"] == "PENDING" and len(result["missing_fills"]) == 24
    assert not result["acceptance_passed"]


def test_receipts_bind_returned_fills_and_prompts(tmp_path, annotation):
    public, refs = annotation
    run = authored_control(tmp_path, public, refs)
    path = run / "items/account-access-case/scenario.json"
    data = acceptance.read(path)
    data["premise"] = {"op": "bool", "bool_value": True}
    acceptance.write(path, data)
    result = acceptance.score(run, SUITE / "reference.json")
    assert result["measurement_status"] == "PENDING" and not result["acceptance_passed"]
    assert "items/account-access-case/scenario.json" in result["missing_or_stale_receipts"]
    item = next(i for i in result["items"] if i["item"] == "account-access-case")
    assert not item["scenario_passed"]


def test_unsafe_suite_paths_are_rejected(annotation):
    public, _ = annotation
    public["policies"][0]["id"] = "../escape"
    with pytest.raises(ValueError, match="safe local slugs"):
        acceptance.validate_public(public)


def test_cli_emits_blind_tasks_and_returns_nonzero_for_pending_measurement(tmp_path):
    run = tmp_path / "cli-run"
    cmd = [sys.executable, str(acceptance.ROOT / "bench/translation_acceptance.py")]
    emit = subprocess.run(cmd + ["emit", "--public", str(SUITE / "public.json"),
        "--output", str(run)], cwd=tmp_path, capture_output=True, text=True, timeout=30)
    assert emit.returncode == 0, emit.stderr
    assert json.loads(emit.stdout)["measurement"] == "PENDING"
    scored = subprocess.run(cmd + ["score", "--run", str(run), "--reference", str(SUITE / "reference.json")],
        cwd=tmp_path, capture_output=True, text=True, timeout=30)
    assert scored.returncode == 2
    assert acceptance.read(run / "acceptance.json")["measurement_status"] == "PENDING"


def test_boolean_part_cannot_pass_multipart_question_annotation(tmp_path, annotation):
    public, refs = annotation
    run = authored_control(tmp_path, public, refs)
    bundle = run / "items/review-components-case"
    reply = acceptance.read(bundle / "question.json")
    from app.policy_builder.relation_rules import default_action_id
    reply.update(question_kind="YES_NO_PERMISSION", matched=True,
        conclusion={"op": "ref", "symbol_id": default_action_id("request a review", "may")},
        unsupported_fragments=[])
    acceptance.write(bundle / "question.json", reply)
    acceptance.record(run, "authored_fixture", "fixture")
    result = acceptance.score(run, SUITE / "reference.json")
    assert not result["acceptance_passed"]
    item = next(r for r in result["items"] if r["item"] == "review-components-case")
    assert not item["question_passed"]


def test_pair_comparison_requires_complete_model_outputs_and_no_regressions(tmp_path, annotation):
    public, refs = annotation
    run = authored_control(tmp_path, public, refs)
    reference = acceptance.score(run, SUITE / "reference.json")
    # Synthetic reports test the comparator only; they are not a model measurement.
    after = copy.deepcopy(reference)
    after.update(measurement_status="MODEL_OUTPUTS_MEASURED", model_acceptance_passed=True)
    before = copy.deepcopy(after)
    before["policies"][0]["passed"] = False
    acceptance.write(tmp_path / "before.json", before)
    acceptance.write(tmp_path / "after.json", after)
    result = acceptance.compare(tmp_path / "before.json", tmp_path / "after.json")
    assert result["decision"] == "MEASURED_DEVELOPMENT_GAIN"
    after["items"][0]["passed"] = False
    after["model_acceptance_passed"] = False
    acceptance.write(tmp_path / "after.json", after)
    assert acceptance.compare(tmp_path / "before.json", tmp_path / "after.json")["decision"] == "REGRESSION"


def test_car_stage_can_be_checked_before_dependent_fills(tmp_path, annotation):
    public, refs = annotation
    run = authored_control(tmp_path, public, refs)
    for p in (run / "items").glob("*/scenario.json"):
        p.unlink()
    result = acceptance.score(run, SUITE / "reference.json", stage="car")
    assert result["stage"] == "car" and result["acceptance_passed"]
    assert result["policy_passes"] == 8 and not result["items"]
    assert not result["model_acceptance_passed"]


@pytest.mark.parametrize("item_id", ["authority-role-case", "review-components-case"])
def test_unrepresentable_scenario_text_must_be_retained_without_asserting_it(tmp_path, annotation, item_id):
    public, refs = annotation
    run = authored_control(tmp_path, public, refs)
    bundle = run / "items" / item_id
    policy = next(p for p in public["policies"] if p["id"] == item_id.removesuffix("-case"))
    module, _ = acceptance.compile_car(policy, refs["policies"][policy["id"]]["car"])
    expected = refs["items"][item_id]
    assert acceptance.check_phase(bundle, "scenario", expected, module)
    reply = acceptance.read(bundle / "scenario.json")
    reply["unsupported_fragments"] = []
    acceptance.write(bundle / "scenario.json", reply)
    assert not acceptance.check_phase(bundle, "scenario", expected, module)


def test_diagnostics_cannot_replace_a_stated_scenario_fact(tmp_path, annotation):
    public, refs = annotation
    run = authored_control(tmp_path, public, refs)
    bundle = run / "items/authority-role-case"
    policy = next(p for p in public["policies"] if p["id"] == "authority-role")
    module, _ = acceptance.compile_car(policy, refs["policies"][policy["id"]]["car"])
    reply = acceptance.read(bundle / "scenario.json")
    reply["premise"] = {"op": "bool", "bool_value": True}
    acceptance.write(bundle / "scenario.json", reply)
    assert not acceptance.check_phase(bundle, "scenario", refs["items"]["authority-role-case"], module)


@pytest.mark.parametrize("diagnostic", [
    {"text": "I am the authority.", "reason": "Invented source quote"},
    {"text": "I am the applicant.", "reason": ""},
    {"text": "My request is approved.", "reason": "Incorrectly discards an expressible fact"},
    {"reason": "A diagnostic without a quoted fragment is incomplete"},
])
def test_invalid_scenario_diagnostic_cannot_pass(tmp_path, annotation, diagnostic):
    public, refs = annotation
    run = authored_control(tmp_path, public, refs)
    bundle = run / "items/authority-role-case"
    policy = next(p for p in public["policies"] if p["id"] == "authority-role")
    module, _ = acceptance.compile_car(policy, refs["policies"][policy["id"]]["car"])
    reply = acceptance.read(bundle / "scenario.json")
    reply["unsupported_fragments"] = [diagnostic]
    acceptance.write(bundle / "scenario.json", reply)
    assert not acceptance.check_phase(bundle, "scenario", refs["items"]["authority-role-case"], module)


def test_blocking_ambiguity_can_explain_unmatched_question_but_cannot_commit_it(tmp_path, annotation):
    public, refs = annotation
    run = authored_control(tmp_path, public, refs)
    bundle = run / "items/authority-role-case"
    policy = next(p for p in public["policies"] if p["id"] == "authority-role")
    module, _ = acceptance.compile_car(policy, refs["policies"][policy["id"]]["car"])
    expected = refs["items"]["authority-role-case"]
    reply = acceptance.read(bundle / "question.json")
    reply["unsupported_fragments"] = []
    reply["ambiguities"] = [{"text": "I", "reason": "The available permission belongs to the authority.", "blocking": True}]
    acceptance.write(bundle / "question.json", reply)
    assert acceptance.check_phase(bundle, "question", expected, module)
    reply["matched"] = True
    acceptance.write(bundle / "question.json", reply)
    assert not acceptance.check_phase(bundle, "question", {**expected, "matched": True}, module)
    reply["matched"] = False
    reply["ambiguities"][0]["text"] = "Invented role statement"
    acceptance.write(bundle / "question.json", reply)
    assert not acceptance.check_phase(bundle, "question", expected, module)


def test_previous_and_current_profiles_keep_separate_prompt_contracts(tmp_path, annotation):
    public, refs = annotation
    run = tmp_path / "previous"
    acceptance.emit(SUITE / "public.json", run, "previous")
    for policy in public["policies"]:
        acceptance.write(run / "car" / policy["id"] / "formalize_car.json", refs["policies"][policy["id"]]["car"])
    assert all(r["status"] == "advanced" for r in acceptance.advance(run))
    previous = (run / "items/review-components-case/question.prompt.txt").read_text()
    assert "ALL requested answer components" not in previous
    assert "ALL requested answer components" in acceptance.arc.build_question_prompt(has_groups=False)


def test_multisection_policy_uses_complete_source_through_actual_cli(tmp_path, annotation):
    from app.policy_builder.relation_rules import default_condition_id
    from test_frontend_pilot import execute, fill_phase2, seed

    public, refs = annotation
    policy = next(p for p in public["policies"] if p["id"] == "section-scope")
    base, bundle = seed(tmp_path, policy["text"], refs["policies"][policy["id"]]["car"]["atoms"],
        question="May I activate the press?", scenario="I am the operator and I am licensed.")
    execute(base, bundle, "--advance-bundle", "--car-preflight", "strict")
    assert "read_the_safety_guide" in (bundle / "question.prompt.txt").read_text()
    fill_phase2(bundle, premise={"op": "ref", "symbol_id": default_condition_id("operator licensed")})
    assert "Score           : TP" in execute(base, bundle, "--consume-bundle")
