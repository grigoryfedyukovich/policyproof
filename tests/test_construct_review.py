"""Review all source units, preserve negative constraints, and stop finite repairs."""

import copy

import pytest
from app.llm.provider import FixtureStructuredOutputProvider
from app.translation import construct_review as review
from app.translation import construct_service as service
from app.translation.construct_diagnostics import diagnose_goal, diagnose_policy
from app.translation.decision import fingerprint

from bench.construct_controls import fixture
from bench.construct_review_controls import approved_review, envelope, seeds

OBSERVED = {"registered": True, "age": 20, "local": True, "active": True, "suspended": False}


def test_an_existing_yes_must_wait_for_source_completeness_review():
    public, goal, policy, scenario = fixture(OBSERVED)
    assert service.decide_routes(public, goal, policy, scenario)["answer"] == "yes"
    requests = []

    def take(name, request):
        requests.append((name, request))

    result = review.run_reviewed(public, take, seeds=seeds(public, goal, policy, scenario))
    assert result["status"] == "pending" and result["phase"] == "policy_review"
    assert [n for n, _ in requests] == ["policy_review"]
    assert "scenario" not in requests[0][1]["payload"]
    assert "answer" not in requests[0][1]["payload"]


def test_approved_review_reuses_exact_scenario_and_makes_the_same_proof():
    public, goal, policy, scenario = fixture(OBSERVED)
    calls = []

    def take(name, request):
        calls.append(name)
        return envelope(request, approved_review(policy))

    result = review.run_reviewed(public, take, seeds=seeds(public, goal, policy, scenario))
    assert result["answer"] == "yes" and result["status"] == "completed"
    assert calls == ["policy_review"]
    assert [
        e["phase"]
        for e in result["refinement"]["events"]
        if e["origin"] == "identical_parent_request"
    ] == ["goal", "policy", "scenario"]


@pytest.mark.parametrize(
    "defect",
    [
        "missing_unit",
        "duplicate_unit",
        "invented_unit",
        "wrong_owner",
        "missing_role",
        "wrong_candidate",
        "excluded_executable",
        "unresolved_finding",
        "identical_revision",
    ],
)
def test_incomplete_or_unbound_review_cannot_approve_a_proof(defect):
    public, goal, policy, scenario = fixture(OBSERVED)
    raw = approved_review(policy).model_dump(mode="json")
    if defect == "missing_unit":
        raw["assessments"].pop()
    elif defect == "duplicate_unit":
        raw["assessments"].append(copy.deepcopy(raw["assessments"][0]))
    elif defect == "invented_unit":
        raw["assessments"][0]["unit_ids"] = ["u9999"]
    elif defect == "wrong_owner":
        raw["assessments"][1]["owner_ids"] = ["fact:invented"]
    elif defect == "missing_role":
        raw["assessments"][2]["roles"].remove("exception")
    elif defect == "wrong_candidate":
        raw["candidate_sha256"] = "0" * 64
    elif defect == "excluded_executable":
        raw["assessments"][1].update(relevance="excluded", owner_ids=[], exclusion_basis="action")
    else:
        raw["findings"] = [
            {
                "kind": "omitted_condition",
                "unit_ids": ["u0004"],
                "reason": "This necessary constraint needs an explicit correction.",
                "resolved": defect != "unresolved_finding",
            }
        ]
        if defect == "identical_revision":
            raw.update(outcome="revised", policy=policy.model_dump(mode="json"))
    result = review.run_reviewed(
        public, lambda name, req: envelope(req, raw), seeds=seeds(public, goal, policy, scenario)
    )
    assert result["status"] == "error" and result["answer"] == "abstain"
    assert result["refinement"]["attempts"]["policy_review"] == 1


def test_a_repaired_omitted_constraint_invalidates_grounding_and_reverses_a_bad_yes():
    public, goal, faithful, scenario = fixture({**OBSERVED, "active": False})
    raw = faithful.model_dump(mode="json")
    raw["requirements"] = []
    raw["symbols"] = [s for s in raw["symbols"] if s["symbol_id"] != "active"]
    raw["facts"] = [f for f in raw["facts"] if f["symbol_id"] != "active"]
    raw["units"][3].update(
        disposition="irrelevant", bindings=[], reason="Wrongly excluded necessary condition."
    )
    weak = service.validate_response("policy", public, raw, goal)
    weak_scenario = scenario.model_copy(
        update={
            "observations": tuple(
                o for o in scenario.observations if "active" not in str(o.assertion)
            )
        }
    )
    assert service.decide_routes(public, goal, weak, weak_scenario)["answer"] == "yes"
    parent = seeds(public, goal, weak, weak_scenario)
    corrected = approved_review(faithful).model_dump(mode="json")
    corrected.update(
        candidate_sha256=fingerprint(weak),
        outcome="revised",
        policy=faithful.model_dump(mode="json"),
        findings=[
            {
                "kind": "omitted_condition",
                "unit_ids": ["u0004"],
                "reason": "The source's active-pass condition constrains the full permission decision.",
                "resolved": True,
            }
        ],
    )
    requests = []

    def waiting(name, request):
        requests.append(name)
        return envelope(request, corrected) if name == "policy_review" else None

    result = review.run_reviewed(public, waiting, seeds=parent)
    assert result["phase"] == "scenario" and requests == ["policy_review", "scenario"]

    def complete(name, request):
        return envelope(request, corrected if name == "policy_review" else scenario)

    result = review.run_reviewed(public, complete, seeds=parent)
    assert result["answer"] == "no"
    assert not any(
        e["phase"] == "scenario" and e["origin"] == "identical_parent_request"
        for e in result["refinement"]["events"]
    )


def test_procedural_instruction_cannot_certify_an_eligibility_grant():
    public, goal, policy, _ = fixture(OBSERVED)
    g = goal.model_dump(mode="json")
    g["symbols"][0]["kind"] = "eligibility"
    g["contract"]["targets"][0]["level"] = "eligibility"
    goal = service.validate_response("goal", public, g)
    p = policy.model_dump(mode="json")
    for kind in ["routes", "requirements", "exhaustive"]:
        p[kind][0]["target"]["level"] = "eligibility"
    policy = service.validate_response("policy", public, p, goal)
    raw = approved_review(policy).model_dump(mode="json")
    raw["assessments"][2]["roles"].append("procedure")
    with pytest.raises(ValueError, match="procedural"):
        review.validate_review(public, goal, policy, raw)


def test_missing_observations_become_conditions_without_scenario_rewrite():
    public, goal, policy, scenario = fixture({"registered": True})
    result = review.run_reviewed(
        public,
        lambda name, req: envelope(req, approved_review(policy)),
        seeds=seeds(public, goal, policy, scenario),
    )
    assert result["answer"] == "conditional"
    assert not any(
        e["phase"] == "scenario" and e["origin"] == "new_bound_reply"
        for e in result["refinement"]["events"]
    )


def test_invalid_goal_gets_exact_diagnostics_and_only_one_repair():
    public, goal, policy, scenario = fixture(OBSERVED)
    parent = seeds(public, goal, policy, scenario)
    raw = copy.deepcopy(parent["goal"]["receipt"]["response"])
    raw["contract"]["targets"][0]["level"] = "possible_route"
    parent["goal"]["receipt"]["response"] = raw
    diagnostic = diagnose_goal(public, raw)
    assert diagnostic["issues"][0]["expected_symbol_kind_for_current_contract"] == "eligibility"
    calls = []

    def take(name, request):
        calls.append(name)
        assert "structural_diagnostics" in request["payload"]
        return envelope(request, raw)

    result = review.run_reviewed(public, take, seeds=parent)
    assert result["stop_code"] == "no_progress" and calls == ["goal_repair"]
    assert result["repair_plan"]["owner"] == "goal"


def test_policy_structural_diagnostics_name_the_actual_units_and_fact_partition():
    public, goal, policy, _ = fixture()
    raw = policy.model_dump(mode="json")
    raw["units"][0]["disposition"] = "unsupported"
    raw["units"][0]["bindings"] = [{"kind": "fact", "owner_id": "fact:active"}]
    raw["facts"] = [f for f in raw["facts"] if f["symbol_id"] != "registered"]
    result = diagnose_policy(public, goal, raw)
    assert not result["valid"] and result["fact_partition"]["missing_cards"] == ["registered"]
    mismatch = next(
        x for x in result["inventory"]["issues"] if x["code"] == "evidence_unit_mismatch"
    )
    assert mismatch["unit_id"] == "u0001" and mismatch["expected_unit_ids"] == ["u0004"]
    assert mismatch["owner_id"] == "fact:active"
    assert (
        service.validate_response("policy", public, policy.model_dump(mode="json"), goal) == policy
    )


def test_unsupported_review_stops_before_scenario_and_preserves_the_owner():
    public, goal, policy, scenario = fixture(OBSERVED)
    raw = {
        "candidate_sha256": fingerprint(policy),
        "outcome": "unsupported",
        "findings": [
            {
                "kind": "unsupported_meaning",
                "unit_ids": ["u0003"],
                "reason": "This clause requires semantics outside the supported language.",
                "resolved": False,
            }
        ],
        "summary": "The source meaning cannot be preserved under this policy representation.",
    }
    result = review.run_reviewed(
        public, lambda name, req: envelope(req, raw), seeds=seeds(public, goal, policy, scenario)
    )
    assert result["answer"] == "abstain" and result["stop_code"] == "unsupported"
    assert result["repair_plan"]["owner"] == "policy"


def test_live_path_requires_the_same_review_between_policy_and_grounding():
    public, goal, policy, scenario = fixture(OBSERVED)
    provider = FixtureStructuredOutputProvider([goal, policy, approved_review(policy), scenario])
    result = review.run_live(public, provider)
    assert result["answer"] == "yes"
    assert [r["phase"] for r in result["receipts"]] == [
        "goal",
        "policy",
        "policy_review",
        "scenario",
    ]


def test_explicit_reviewed_path_emits_review_before_grounding_and_binds_answer_mode(
    tmp_path, monkeypatch
):
    import json
    import sys

    from bench.source_decision import main

    public, goal, policy, _ = fixture(OBSERVED)
    source = tmp_path / "public.json"
    source.write_text(json.dumps({"id": "example", **public.model_dump(mode="json")}))
    out = tmp_path / "run"
    args = ["source_decision", "--input", str(source), "--out", str(out), "--action", "prepare", "--protocol", "constructs-reviewed"]
    for phase, proposal in [("goal", goal), ("policy", policy)]:
        monkeypatch.setattr(sys, "argv", args)
        assert main() == 0
        request = json.loads((out / "example" / (phase + ".request.json")).read_text())
        (out / "example" / (phase + ".response.json")).write_text(
            json.dumps(envelope(request, proposal))
        )
    monkeypatch.setattr(sys, "argv", args)
    assert main() == 0
    assert (out / "example/policy_review.request.json").exists()
    assert not (out / "example/scenario.request.json").exists()
    before = {p.relative_to(out).as_posix(): p.read_bytes() for p in out.rglob("*") if p.is_file()}
    monkeypatch.setattr(sys, "argv", [*args, "--answer-mode", "determinate"])
    with pytest.raises(SystemExit) as raised:
        main()
    assert raised.value.code == 2
    assert {
        p.relative_to(out).as_posix(): p.read_bytes() for p in out.rglob("*") if p.is_file()
    } == before
