"""Synthetic policy workflows through actual emit/advance/refine/apply CLI paths.

Fills are explicit fixtures, not model output or corpus-label-driven repair.
"""

from __future__ import annotations

import json
import subprocess
import sys
from functools import partial
from pathlib import Path

import pytest
from app.documents.normalization import normalize_document
from app.dsl.ast import Expr
from app.policy_builder.relation_rules import default_action_id, default_condition_id

from bench import arc_bench as arc
from bench.refinement_runtime import RefinementRuntime

ROOT = Path(__file__).resolve().parents[1]


def execute(base, bundle, flag, *extra, success=True):
    result = subprocess.run(
        [
            sys.executable,
            str(ROOT / "bench/arc_bench.py"),
            "--base",
            str(base),
            "--split",
            "train",
            "--item",
            "train-17",
            "--formalize-mode",
            "car_monolithic",
            flag,
            str(bundle),
            *extra,
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=30,
    )
    if success:
        assert result.returncode == 0, result.stdout[-3000:] + result.stderr
    else:
        assert result.returncode != 0
    return result.stdout + result.stderr


def seed(
    tmp_path,
    action="operate instrument",
    *,
    two_conditions=False,
    omit_fact=False,
    other_actor=False,
):
    base, bundle = tmp_path / "corpus", tmp_path / "bundle"
    base.mkdir()
    condition = "completed safety training"
    clause = (
        "completed safety training and obtained a current licence" if two_conditions else condition
    )
    policy = f"If you have {clause}, you may {action}."
    if other_actor:
        policy = f"The librarian may {action}."
    scenario = "I have completed safety training."
    question = f"May I {action}?"
    url = "https://synthetic.invalid/policy"
    (base / "documents.json").write_text(
        json.dumps([{"url": url, "title": "Synthetic policy", "contents": [policy]}])
    )
    # This label is only for the evaluator. It is not used to construct repairs.
    (base / "train.json").write_text(
        json.dumps(
            [
                {
                    "id": "train-17",
                    "url": url,
                    "scenario": scenario,
                    "question": question,
                    "answers": [["yes"]],
                }
            ]
        )
    )
    execute(base, bundle, "--emit-bundle")
    car = {
        "atoms": [
            {
                "condition": {"label": condition},
                "action": {"label": action, "modality": "may"},
                "relation": "enables",
                "source_quote": policy,
            }
        ]
    }
    if other_actor:
        car["atoms"][0]["condition"] = {"expression": {"op": "bool", "bool_value": True}}
        car["atoms"][0]["action"].update(actor="other", actor_label="librarian")
    (bundle / "formalize_car.json").write_text(json.dumps(car))
    execute(base, bundle, "--advance-bundle")
    premise = (
        Expr.boolean(True)
        if omit_fact or other_actor
        else Expr.ref(default_condition_id(condition))
    )
    fill_phase2(bundle, premise, action)
    return base, bundle, policy, scenario, question, car, premise


def fill_phase2(bundle, premise, action, *, refinement=False):
    for phase in ("scenario", "question"):
        prompt_phase = f"refine_{phase}" if refinement else phase
        _, payload = arc._split_phase_prompt_file(bundle, prompt_phase)
        result = {
            key: payload[key]
            for key in ("translator_id", "policy_model_id", "policy_semantic_hash")
        }
        result.update(schema_version="0.2", ambiguities=[], unsupported_fragments=[])
        if phase == "scenario":
            result.update(
                premise=premise.model_dump(mode="json", exclude_none=True), group_instantiations=[]
            )
        else:
            result.update(
                question_kind="YES_NO",
                matched=True,
                conclusion=Expr.ref(
                    next(sid for sid in payload["outcome_candidates"] if sid.startswith("may_"))
                ).model_dump(mode="json", exclude_none=True),
            )
        (bundle / f"{prompt_phase}.json").write_text(json.dumps(result))


def issue_car(case, monkeypatch):
    _, bundle, policy, scenario, question, car, _ = case
    norm_doc = normalize_document(policy, source_name="https://synthetic.invalid/policy")
    meta = json.loads((bundle / "manifest.json").read_text())
    validator = partial(
        arc._validate_refinement_candidate,
        norm_doc=norm_doc,
        span_id=norm_doc.spans[0].span_id,
        proposal_id=meta["proposal_id"],
        document_id=norm_doc.document_id,
        source_text=policy,
    )
    runtime = RefinementRuntime(
        bundle,
        policy=policy,
        scenario=scenario,
        question=question,
        semantic_view=arc._refinement_semantic_view,
        split_prompt=arc._split_phase_prompt_file,
        validate_generation=validator,
    )
    with monkeypatch.context() as patch:
        patch.setattr(arc, "_ACTIVE_REFINEMENT_RUNTIME", runtime)
        arc.write_refine_bundle(
            bundle,
            existing_atoms_payload=car,
            targets=[
                {
                    "target_type": "unsupported_fragment",
                    "text": policy,
                    "reason": "Retain both explicit source conditions.",
                }
            ],
            proposal_id=meta["proposal_id"],
            policy_text=policy,
        )
    return runtime


@pytest.mark.parametrize(
    "action",
    [
        "enter archive",
        "operate instrument",
        "release shipment",
        "access payroll",
        "renew laboratory permit",
    ],
)
def test_source_supported_car_repair_is_accepted_even_when_it_removes_a_yes(
    tmp_path, monkeypatch, action
):
    case = seed(tmp_path, action, two_conditions=True)
    base, bundle, policy, _, _, car, premise = case
    before = execute(base, bundle, "--consume-bundle")
    assert "PASS  verdict: yes" in before
    issue_car(case, monkeypatch)
    revised = json.loads(json.dumps(car))
    revised["atoms"][0].pop("condition")
    revised["atoms"][0]["conditions"] = [
        {"label": "completed safety training"},
        {"label": "obtained a current licence"},
    ]
    revised["atoms"][0]["condition_logic"] = "all"
    (bundle / "refine_car.json").write_text(json.dumps(revised))
    preview = execute(base, bundle, "--apply-refine-car")
    assert "CAR refinement previewed" in preview
    assert json.loads((bundle / "formalize_car.json").read_text()) == car
    fill_phase2(bundle, premise, action, refinement=True)
    after = execute(base, bundle, "--apply-refine-all")
    assert "DEFERRED  verdict: abstain" in after
    assert "SATISFIABLE_BUT_NOT_ENTAILED" in after
    state = json.loads((bundle / ".refinement_controller.json").read_text())
    assert state["requests"][0]["status"] == "accepted"
    assert len(state["seen_generations"]) == 2
    assert [r["kind"] for r in state["requests"]].count("refine_car") == 1
    # Rebuilt translations are dependencies, not extra targeted review attempts.
    assert not any(r["kind"] in {"refine_scenario", "refine_question"} for r in state["requests"])


def test_unquoted_car_repair_is_rejected_before_live_preview_mutation(tmp_path, monkeypatch):
    case = seed(tmp_path, two_conditions=True)
    base, bundle, _, _, _, car, _ = case
    issue_car(case, monkeypatch)
    revised = json.loads(json.dumps(car))
    revised["atoms"][0]["condition"]["label"] = "obtained a current licence"
    revised["atoms"][0]["source_quote"] = "Invented policy statement."
    (bundle / "refine_car.json").write_text(json.dumps(revised))
    output = execute(base, bundle, "--apply-refine-car", success=False)
    assert "exact source_quote" in output
    assert json.loads((bundle / "formalize_car.json").read_text()) == car
    assert not (bundle / ".refinement_preview").exists()
    assert (
        json.loads((bundle / ".refinement_controller.json").read_text())["stop_reason"]
        == "rejected"
    )


def test_changed_source_context_cannot_reuse_pending_controller_work(tmp_path):
    base, bundle, *_ = seed(tmp_path)
    execute(base, bundle, "--refine-bundle", "--core-check-all")
    rows = json.loads((base / "train.json").read_text())
    rows[0]["scenario"] = "I have not completed safety training."
    (base / "train.json").write_text(json.dumps(rows))
    output = execute(base, bundle, "--refine-bundle", success=False)
    assert "source changed" in output


def test_noop_is_persisted_and_the_cli_stops_reissuing_it(tmp_path, monkeypatch):
    case = seed(tmp_path)
    base, bundle, _, _, _, car, _ = case
    issue_car(case, monkeypatch)
    (bundle / "refine_car.json").write_text(json.dumps(car))
    execute(base, bundle, "--apply-refine-car")
    state = json.loads((bundle / ".refinement_controller.json").read_text())
    assert state["stop_reason"] == "no_progress"
    count = len(state["requests"])
    output = execute(base, bundle, "--refine-bundle", "--core-check-all")
    assert "Refinement controller stopped: no_progress" in output
    assert (
        len(json.loads((bundle / ".refinement_controller.json").read_text())["requests"]) == count
    )
    assert json.loads((bundle / "formalize_car.json").read_text()) == car


def test_cli_budget_zero_suppresses_work_without_suppressing_the_ordinary_verdict(tmp_path):
    base, bundle, *_ = seed(tmp_path)
    output = execute(
        base, bundle, "--refine-bundle", "--core-check-all", "--refinement-max-attempts", "0"
    )
    assert "Refinement controller stopped: exhausted" in output
    assert "PASS  verdict: yes" in output
    state = json.loads((bundle / ".refinement_controller.json").read_text())
    assert not state["requests"]
    assert not (bundle / "core_check.prompt.txt").exists()


def test_an_unmatched_false_placeholder_is_not_a_negative_answer(tmp_path):
    base, bundle, *_ = seed(tmp_path)
    payload = json.loads((bundle / "question.json").read_text())
    payload.update(
        matched=False, conclusion=Expr.boolean(False).model_dump(mode="json", exclude_none=True)
    )
    (bundle / "question.json").write_text(json.dumps(payload))
    output = execute(base, bundle, "--refine-bundle")
    assert "DEFERRED  verdict: abstain" in output
    assert "Score           : TN" not in output
    state = json.loads((bundle / ".refinement_controller.json").read_text())
    assert state["stop_reason"] == "no_target" or any(
        r["owner"] == "question" for r in state["requests"]
    )


def test_contradictory_explicit_premises_remain_an_inconsistency(tmp_path):
    base, bundle, *_ = seed(tmp_path)
    payload = json.loads((bundle / "scenario.json").read_text())
    fact = Expr.ref(default_condition_id("completed safety training"))
    payload["premise"] = Expr(op="and", args=(fact, Expr(op="not", arg=fact))).model_dump(
        mode="json", exclude_none=True
    )
    (bundle / "scenario.json").write_text(json.dumps(payload))
    output = execute(base, bundle, "--refine-bundle")
    assert "IMPOSSIBLE_PREMISES" in output
    assert "DEFERRED  verdict: abstain" in output
    state = json.loads((bundle / ".refinement_controller.json").read_text())
    assert state["stop_reason"] == "inconsistent_premises"


def test_actor_reversal_cannot_release_a_model_relative_permission(tmp_path):
    base, bundle, *_ = seed(tmp_path, action="enter archive", other_actor=True)
    output = execute(base, bundle, "--refine-bundle")
    assert "actor_mismatch" in output
    assert "DEFERRED  verdict: abstain" in output
    assert "PASS  verdict: yes" not in output


def test_contradictory_repair_is_rejected_before_commit(tmp_path, monkeypatch):
    case = seed(tmp_path)
    base, bundle, _, _, _, _, premise = case
    runtime = issue_car(case, monkeypatch)
    meta = json.loads((bundle / "manifest.json").read_text())
    with monkeypatch.context() as patch:
        patch.setattr(arc, "_ACTIVE_REFINEMENT_RUNTIME", runtime)
        arc.write_direct_phase2_refine_bundle(
            bundle,
            phase="scenario",
            diagnostics=[{"reason": "Review the explicit safety-training fact."}],
            proposal_id=meta["proposal_id"],
        )
    original = (bundle / "scenario.json").read_bytes()
    revised = json.loads(original)
    revised["premise"] = Expr(op="and", args=(premise, Expr(op="not", arg=premise))).model_dump(
        mode="json", exclude_none=True
    )
    (bundle / "refine_scenario.json").write_text(json.dumps(revised))
    output = execute(base, bundle, "--apply-refine-all", success=False)
    assert "consistency was not established" in output
    assert (bundle / "scenario.json").read_bytes() == original
    assert (
        json.loads((bundle / ".refinement_controller.json").read_text())["stop_reason"]
        == "rejected"
    )


@pytest.mark.parametrize("action", ["enter archive", "release shipment", "operate printer"])
def test_unstated_exception_does_not_become_an_observed_negative(action):
    from app.dsl.ast import Claim, PolicyModule
    from app.policy_builder.relation_rules import compose_envelope_from_atoms
    from app.verifier.verification import verify_claim

    source = f"If registered, you may {action} unless suspended."
    envelope = compose_envelope_from_atoms(
        [
            {
                "condition": {"label": "registered"},
                "action": {"label": action, "modality": "may"},
                "relation": "enables",
                "exceptions": [{"label": "suspended"}],
                "source_quote": source,
            }
        ],
        proposal_id="synthetic",
        document_id="source",
        span_id="s",
        source_text=source,
    )
    module = PolicyModule(
        module_id="synthetic", declarations=envelope["declarations"], rules=envelope["rules"]
    )
    registered, suspended = (
        Expr.ref(default_condition_id(label)) for label in ("registered", "suspended")
    )
    for exception, expected in (
        (None, "SATISFIABLE_BUT_NOT_ENTAILED"),
        (suspended, "SATISFIABLE_BUT_NOT_ENTAILED"),
        (Expr(op="not", arg=suspended), "VALID"),
    ):
        premise = registered if exception is None else Expr(op="and", args=(registered, exception))
        finding = verify_claim(
            module=module,
            claim=Claim(
                claim_id="c",
                source_text="synthetic",
                premise=premise,
                conclusion=Expr.ref(default_action_id(action, "may")),
            ),
        )
        assert finding.finding.value == expected
