"""Actual offline repair orchestration and persistence, using explicit controls."""

import json
import zipfile

import pytest
from app.dsl.ast import Expr
from app.llm.provider import ProviderCallError
from app.translation.decision import (
    Citation,
    DecisionSymbol,
    Goal,
    Observation,
    PublicInput,
    Situation,
    SourceRule,
    Theory,
    fingerprint,
)

from bench import source_refinement as cli


def control(tmp_path, *, goal_issue=False, count=1):
    public = PublicInput(
        policy_text="Certified visitors may enter.",
        question="May I enter?",
        scenario="I am certified.",
    )

    def cite(text):
        return Citation(start=0, end=len(text), quote=text)

    def symbol(name, kind="fact"):
        return DecisionSymbol(
            symbol_id=name, kind=kind, actor="visitor", object="archive", description=name
        )

    goal = Goal(
        symbols=(symbol("enter", "permission"),),
        query=Expr.ref("enter"),
        interpretation="Permission to enter.",
        question_evidence=(cite(public.question),),
    )
    policy = Theory(
        symbols=(symbol("certified"),),
        rules=(
            SourceRule(
                rule_id="grant",
                relation="sufficient",
                condition=Expr.ref("certified"),
                head=Expr.ref("enter"),
                evidence=(cite(public.policy_text),),
                interpretation="Explicit grant.",
            ),
        ),
    )
    scenario = Situation(
        observations=(
            Observation(
                assertion=Expr.ref("certified"),
                evidence=(cite(public.scenario),),
                interpretation="Explicit certificate.",
            ),
        )
    )
    responses = {"goal": goal, "policy": policy, "scenario": scenario}
    rows = []
    baseline = tmp_path / "baseline"
    for i in range(count):
        item = "case-" + str(i)
        rows.append({"id": item, **public.model_dump(mode="json")})
        for phase, value in responses.items():
            raw = value.model_dump(mode="json")
            if (phase == "goal" and goal_issue) or (phase == "scenario" and not goal_issue):
                raw["issues"] = ["Historical warning requiring ownership review."]
            if phase == "goal":
                payload = {"policy_text": public.policy_text, "question": public.question}
            elif phase == "policy":
                payload = {
                    "policy_text": public.policy_text,
                    "goal": cli.read(baseline / item / "goal.response.json")["response"],
                }
            else:
                payload = {
                    "scenario": public.scenario,
                    "symbols": [
                        s.model_dump(mode="json") for s in (*goal.symbols, *policy.symbols)
                    ],
                }
            # Explicit legacy-shaped control requests, not a live generation.
            request = {
                "phase": phase,
                "prompt": "Legacy fixture",
                "payload": payload,
                "schema": type(value).model_json_schema(),
            }
            request["request_sha256"] = fingerprint(request)
            cli.write(baseline / item / (phase + ".request.json"), request)
            cli.write(
                baseline / item / (phase + ".response.json"),
                {
                    "request_sha256": request["request_sha256"],
                    "model": "control",
                    "provider": "fixture",
                    "response": raw,
                },
            )
    public_file = tmp_path / "public.json"
    cli.write(public_file, rows)
    out = tmp_path / "run"
    cli.prepare(public_file, baseline, out)
    return out, responses


def fill(pack, target, response_for):
    with zipfile.ZipFile(pack) as z:
        contents = {n: z.read(n) for n in z.namelist()}
    public = json.loads(contents["frontier.json"])
    for task, binding in public["tasks"].items():
        response = response_for(task, binding)
        receipt = json.loads(contents[task + "/response.json"])
        receipt.update(
            model="control",
            provider="fixture",
            settings=None,
            response=response.model_dump(mode="json"),
        )
        contents[task + "/response.json"] = json.dumps(receipt).encode()
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in contents.items():
            z.writestr(name, data)
    return public


def test_three_round_goal_repair_survives_restart_and_uses_one_owner_attempt(tmp_path):
    out, responses = control(tmp_path, goal_issue=True)
    first_base = cli.read(out / "sessions/case-0.json")["generation"]
    for index, phase in enumerate(("goal", "policy", "scenario")):
        pack = tmp_path / f"round-{index}.zip"
        assert cli.export(out, pack)["tasks"] == 1
        filled = tmp_path / f"filled-{index}.zip"
        public = fill(pack, filled, lambda task, binding: responses[binding["phase"]])
        assert {r["phase"] for r in public["tasks"].values()} == {phase}
        assert cli.import_replies(out, filled) == {"imported_responses": 1}
        cli.advance(out)
        state = cli.read(out / "sessions/case-0.json")
        if phase != "scenario":
            assert state["generation"] == first_base
    assert state["controller"]["stop_reason"] == "verified"
    assert len(state["controller"]["requests"]) == 1
    assert len(state["history"]) == 2
    assert cli.read(out / "results/case-0.json")["answer"] == "yes"
    assert cli.import_replies(out, filled) == {"imported_responses": 0}


def test_reexported_identical_frontier_and_blank_templates_are_idempotent(tmp_path):
    out, responses = control(tmp_path)
    a, b = tmp_path / "a.zip", tmp_path / "b.zip"
    cli.export(out, a)
    cli.export(out, b)
    assert cli.import_replies(out, a) == {"imported_responses": 0}
    filled = tmp_path / "filled.zip"
    fill(b, filled, lambda task, binding: responses["scenario"])
    assert cli.import_replies(out, filled) == {"imported_responses": 1}
    cli.advance(out)
    assert cli.read(out / "progress.json")["rows"][0]["status"] == "stopped"


def test_import_preflights_entire_bundle_before_writing_any_reply(tmp_path):
    out, responses = control(tmp_path, count=2)
    pack, filled = tmp_path / "pack.zip", tmp_path / "filled.zip"
    cli.export(out, pack)
    before = {p.name: p.read_bytes() for p in (out / "sessions").glob("*.json")}
    number = 0

    def proposal(task, binding):
        nonlocal number
        number += 1
        if number == 1:
            return responses["scenario"]
        observation = (
            responses["scenario"]
            .observations[0]
            .model_copy(update={"assertion": Expr.ref("enter")})
        )
        return Situation(observations=(observation,))

    fill(pack, filled, proposal)
    with pytest.raises(ValueError, match="not policy conclusions"):
        cli.import_replies(out, filled)
    assert not list((out / "requests").rglob("*.response.json"))
    assert {p.name: p.read_bytes() for p in (out / "sessions").glob("*.json")} == before


def test_admitted_receipt_input_edits_and_budget_edits_are_detected(tmp_path):
    out, responses = control(tmp_path)
    pack, filled = tmp_path / "pack.zip", tmp_path / "filled.zip"
    cli.export(out, pack)
    fill(pack, filled, lambda task, binding: responses["scenario"])
    cli.import_replies(out, filled)
    cli.advance(out)
    receipt = next((out / "requests").rglob("*.response.json"))
    raw = receipt.read_bytes()
    receipt.write_text(receipt.read_text() + " ")
    with pytest.raises(ValueError, match="after intake"):
        cli.advance(out)
    receipt.write_bytes(raw)
    state = cli.read(out / "sessions/case-0.json")
    state["controller"]["budget"]["total"] += 1
    cli.write(out / "sessions/case-0.json", state)
    with pytest.raises(ValueError, match="budget changed"):
        cli.advance(out)


def test_source_only_policy_repair_payload_has_no_scenario_or_result(tmp_path):
    out, _ = control(tmp_path, goal_issue=True)
    # Check the ordinary dependent policy request after the goal repair.
    session = cli.load(out, "case-0", cli.verify(out))
    request = session.next_request()
    clean = session.snapshot.generation.goal.model_copy(update={"issues": ()})
    session.submit(
        {
            "request_sha256": request["request_sha256"],
            "model": "control",
            "provider": "fixture",
            "response": clean.model_dump(mode="json"),
        }
    )
    request = session.next_request()
    assert request["phase"] == "policy"
    assert set(request["payload"]) == {"policy_text", "goal"}
    assert not {"bindings", "issues", "diagnostics"} & request["payload"]["goal"].keys()


def test_transport_failure_is_error_and_is_not_retried_on_resume(tmp_path):
    out, _ = control(tmp_path)

    class Broken:
        calls = 0

        def generate(self, **kwargs):
            self.calls += 1
            raise ProviderCallError("control outage", reason="transport_error")

    provider = Broken()
    result = cli.advance(out, provider)
    assert result[0]["status"] == "error"
    assert provider.calls == 1
    assert cli.advance(out, provider)[0]["status"] == "error"
    assert provider.calls == 1


def test_answer_fields_are_rejected_before_any_run_is_created(tmp_path):
    public = tmp_path / "public.json"
    cli.write(
        public,
        [
            {
                "id": "case",
                "policy_text": "policy",
                "question": "question",
                "scenario": "scenario",
                "answers": [["yes"]],
            }
        ],
    )
    with pytest.raises(ValueError, match="public contract"):
        cli.prepare(public, tmp_path / "absent", tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_lock_and_source_changes_are_refused(tmp_path, monkeypatch):
    out, _ = control(tmp_path)
    lock = out / ".source-refinement-lock"
    lock.mkdir()
    with pytest.raises(ValueError, match="locked"):
        cli.advance(out)
    lock.rmdir()
    monkeypatch.setattr(cli, "implementation", lambda: {})
    with pytest.raises(ValueError, match="implementation changed"):
        cli.advance(out)


@pytest.mark.parametrize(
    "field,addition",
    [("scenario", " I am not certified."), ("policy_text", " Only escorted visitors may enter.")],
)
def test_stale_initial_inputs_are_rejected_even_when_old_quotations_still_match(
    tmp_path, field, addition
):
    control(tmp_path)
    rows = cli.read(tmp_path / "public.json")
    rows[0][field] += addition
    cli.write(tmp_path / "changed-public.json", rows)
    with pytest.raises(ValueError, match="baseline .*input changed|baseline scenario"):
        cli.prepare(
            tmp_path / "changed-public.json", tmp_path / "baseline", tmp_path / "changed-run"
        )
    assert not (tmp_path / "changed-run").exists()


def test_old_baseline_can_reuse_a_unique_quote_alignment_without_changing_its_raw_receipt(tmp_path):
    control(tmp_path)
    path = tmp_path / "baseline/case-0/scenario.response.json"
    receipt = cli.read(path)
    receipt["response"]["observations"][0]["evidence"][0].update(start=1, end=3)
    cli.write(path, receipt)
    raw = path.read_bytes()
    out = tmp_path / "aligned-run"
    cli.prepare(tmp_path / "public.json", tmp_path / "baseline", out)
    state = cli.read(out / "sessions/case-0.json")
    assert state["generation"]["scenario"]["observations"][0]["evidence"][0]["start"] == 0
    assert path.read_bytes() == raw
