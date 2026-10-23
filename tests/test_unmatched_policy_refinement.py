"""An absent typed target must not bypass the existing policy repair owner."""
import importlib.util
import json
from pathlib import Path

import pytest

from app.translation.targets import TargetStatus


@pytest.fixture
def arc():
    path = Path(__file__).resolve().parents[1] / "bench/arc_bench.py"
    spec = importlib.util.spec_from_file_location("arc_unmatched_policy", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def bundle(tmp_path, arc, text):
    arc._save_manifest(tmp_path, {"phases": {}})
    (tmp_path / "formalize_car.json").write_text(json.dumps({"atoms": [
        {"unsupported": {"text": text, "reason": "not parsed"}},
    ]}))
    return tmp_path


def run(arc, path, text, **kwargs):
    values = dict(proposal_id="source", target_status=TargetStatus.NO_TARGET,
        policy_text=text, policy_fragments=[{"text": text, "reason": "not parsed"}],
        question_text="May I submit a renewal request?", candidate_ids=[], blocking_ambiguity=False)
    values.update(kwargs)
    return arc.refine_unmatched_target(path, **values)


def test_missing_conditional_sink_gets_policy_only_repair_without_a_solver(arc, tmp_path, monkeypatch):
    text = "If your permit expires soon, you can submit a renewal request."
    path = bundle(tmp_path, arc, text)
    import app.verifier.verification as verifier
    monkeypatch.setattr(verifier, "verify_claim", lambda **kw: pytest.fail("placeholder reached verifier"))
    original = (path / "formalize_car.json").read_bytes()
    written = run(arc, path, text)
    assert written == {"refine_car"}
    assert (path / "formalize_car.json").read_bytes() == original
    _, payload = arc._split_phase_prompt_file(path, "refine_car")
    assert payload["policy_text"] == text
    assert payload["refine_targets"][0]["text"] == text
    assert not {"question", "scenario", "conclusion", "gold", "answers"} & payload.keys()
    assert "May I submit" not in (path / "refine_car.prompt.txt").read_text()
    assert not (path / "refine_question.json").exists()
    assert arc._load_manifest(path)["unmatched_target_refinement"]["verifier_ran"] is False


def test_policy_review_precedes_a_plausible_existing_question_candidate(arc, tmp_path, monkeypatch):
    text = "You can submit a renewal request only if the permit is current."
    path = bundle(tmp_path, arc, text)
    monkeypatch.setattr(arc, "write_direct_phase2_refine_bundle", lambda *a, **kw: pytest.fail("question owner bypassed policy"))
    assert run(arc, path, text, candidate_ids=["may_submit_renewal_request"]) == {"refine_car"}


def test_unbound_policy_text_cannot_route_car_and_question_fallback_remains(arc, tmp_path, monkeypatch):
    text = "You can submit a renewal request."
    path = bundle(tmp_path, arc, text)
    calls = []
    monkeypatch.setattr(arc, "write_direct_phase2_refine_bundle", lambda *a, **kw: calls.append(kw))
    assert run(arc, path, text, policy_text="Different source.", candidate_ids=["may_submit_renewal_request"]) == {"refine_question"}
    assert len(calls) == 1 and calls[0]["verifier_ran"] is False
    assert not (path / "refine_car.json").exists()


@pytest.mark.parametrize("status", [TargetStatus.UNSUPPORTED_QUESTION_FORM, TargetStatus.MATCHED, TargetStatus.DIAGNOSTIC_ONLY])
def test_other_target_states_do_not_create_missing_policy_repairs(arc, tmp_path, status):
    text = "You can submit a renewal request."
    path = bundle(tmp_path, arc, text)
    assert run(arc, path, text, target_status=status) == set()
    assert not (path / "refine_car.json").exists()


def test_topic_only_source_and_nonblocking_note_do_not_authorize_any_retry(arc, tmp_path):
    text = "The agency will provide information about permits."
    path = bundle(tmp_path, arc, text)
    assert run(arc, path, text) == set()
    assert not (path / "refine_car.json").exists()
    assert not (path / "refine_question.json").exists()


def test_blocking_question_ambiguity_keeps_question_local_path(arc, tmp_path, monkeypatch):
    text = "Different source."
    path = bundle(tmp_path, arc, text)
    calls = []
    monkeypatch.setattr(arc, "write_direct_phase2_refine_bundle", lambda *a, **kw: calls.append(kw))
    assert run(arc, path, text, blocking_ambiguity=True) == {"refine_question"}
    assert len(calls) == 1


def test_stopped_policy_budget_does_not_spill_into_question_retry(arc, tmp_path, monkeypatch):
    from app.refinement.controller import Reason

    text = "You can submit a renewal request."
    path = bundle(tmp_path, arc, text)
    def stop(*args, **kwargs):
        raise arc.RefinementStopped(Reason.EXHAUSTED)
    monkeypatch.setattr(arc, "maybe_write_refine_bundle", stop)
    monkeypatch.setattr(arc, "write_direct_phase2_refine_bundle", lambda *a, **kw: pytest.fail("budget bypass"))
    assert run(arc, path, text, candidate_ids=["may_submit_renewal_request"]) == set()


def test_policy_repair_retains_initial_extraction_eligibility_force_contract(arc):
    prompt = arc.build_refine_car_prompt()
    assert "is not itself a definite grant" in prompt
    assert "another source-backed definite clause establishes the permission" in prompt
    assert "ALL its source-backed conditions" in prompt
    assert "necessary eligibility criteria alone does not establish" in prompt
    assert "commonly expresses a defeasible may" not in prompt


def test_policy_repair_exposes_live_boolean_schema_and_correct_source_offsets(arc):
    from app.llm.schemas import AtomListEnvelope
    prompt = arc.build_refine_car_prompt()
    schema = json.loads(prompt.split("OUTPUT JSON SCHEMA (generated from the live AtomListEnvelope; authoritative):\n", 1)[1])
    assert schema == AtomListEnvelope.model_json_schema()
    assert 'Compound condition: {"expression"' in prompt
    assert 'condition_logic ("all" or "any")' in prompt
    assert "offsets into INPUT.policy_text" in prompt
    assert "offsets into INPUT.text" not in prompt
