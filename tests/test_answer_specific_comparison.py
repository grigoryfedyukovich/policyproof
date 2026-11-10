from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from bench import answer_specific_comparison as comparison


def public(case_id: str) -> dict[str, str]:
    return {
        "id": case_id,
        "policy_text": "A covered request is approved. An excluded request is denied.",
        "question": "Is this request approved?",
        "scenario": "The request is covered.",
    }


def registration(run_id: str = "test-run") -> dict[str, object]:
    return {
        "run_id": run_id,
        "requested_model": "offline-test-model",
        "source_snapshot_identity": "fixture-source-v1",
        "max_concurrency": 3,
        "attempt_budget_per_job": 1,
        "tool_allowances": [],
    }


def _catalog(request: dict[str, object]) -> list[dict[str, object]]:
    return request["citation_catalog"]  # type: ignore[return-value]


def _citation_ids(request: dict[str, object], kind: str) -> list[str]:
    return [item["citation_id"] for item in _catalog(request) if item["source"] == kind]


def proposal_payload(request: dict[str, object], answer: str = "yes") -> dict[str, object]:
    question_id = _citation_ids(request, "question")[0]
    scenario_id = _citation_ids(request, "scenario")[0]
    policy_id = _citation_ids(request, "policy_text")[0]
    binary = answer in {"yes", "no"}
    return {
        "answer": answer,
        "interpretation": {
            "yes_means": "The literal request is approved.",
            "mode": "approved_outcome" if binary else "unresolved",
            "scope": "The literal request described in the scenario.",
            "evidence_ids": [question_id, scenario_id],
        },
        "grounds": [
            {
                "kind": "source_rule",
                "claim": "Covered requests are approved.",
                "evidence_ids": [policy_id],
            },
            {
                "kind": "observed_fact",
                "claim": "The scenario says the request is covered.",
                "evidence_ids": [scenario_id],
            },
        ],
        "decisive_ground_indices": [0, 1] if binary else [],
        "rationale": "The source rule and scenario fact determine the result."
        if binary
        else "Support is not decisive.",
        "uncertainties": [],
    }


def baseline_payload(request: dict[str, object], answer: str = "yes") -> dict[str, object]:
    value = copy.deepcopy(request["frozen_proposal"])
    value["answer"] = answer
    if answer == "abstain":
        value["interpretation"]["mode"] = "unresolved"
        value["decisive_ground_indices"] = []
    value["grounds"] = [
        {key: item for key, item in ground.items() if key != "component_id"}
        for ground in value["grounds"]
    ]
    value["uncertainties"] = [
        {key: item for key, item in uncertainty.items() if key != "uncertainty_id"}
        for uncertainty in value["uncertainties"]
    ]
    return value


def challenge_payload(request: dict[str, object], *, defect: bool = False) -> dict[str, object]:
    policy_id = _citation_ids(request, "policy_text")[0]
    component = request["frozen_proposal"]["grounds"][0]["component_id"]
    finding = {
        "finding_id": "f1",
        "affected_component_ids": [component],
        "scopes": ["scenario_derivation", "included_commitment_fidelity"],
        "encoded_claim": "The proposal uses the first source rule as decisive.",
        "source_supported_relation": "The cited source does not support that decisive use.",
        "mismatch": "The decisive support overstates the cited rule.",
        "reason": "The source and encoded commitment differ.",
        "evidence_ids": [policy_id],
    }
    findings = [finding] if defect else []
    links = ["f1"] if defect else []
    return {
        "target_alignment": {
            "status": "supported",
            "reason": "The target matches the literal question.",
            "evidence_ids": [policy_id],
            "finding_ids": [],
            "concern_ids": [],
        },
        "scenario_derivation": {
            "status": "defective" if defect else "supported",
            "reason": "The decisive derivation is defective."
            if defect
            else "The derivation is supported.",
            "evidence_ids": [policy_id],
            "finding_ids": links,
            "concern_ids": [],
        },
        "included_commitment_fidelity": {
            "status": "defective" if defect else "supported",
            "reason": "An included commitment is defective."
            if defect
            else "Included commitments are supported.",
            "evidence_ids": [policy_id],
            "finding_ids": links,
            "concern_ids": [],
        },
        "findings": findings,
        "concerns": [],
        "uncertainty_assessments": [],
        "counterexamples": [],
        "native_binding_assessments": [],
    }


def _raw(tmp_path: Path, name: str, value: object, *, literal: bytes | None = None) -> Path:
    path = tmp_path / name
    path.write_bytes(literal if literal is not None else comparison.canonical(value))
    return path


def _capture(
    run: Path,
    tmp_path: Path,
    job_id: str,
    value: object | None = None,
    *,
    outcome: str = "response",
    literal: bytes | None = None,
) -> dict[str, object]:
    request = comparison.read_json(run / "jobs" / job_id / "request.json")
    raw = None
    if outcome == "response":
        raw = _raw(tmp_path, job_id + ".raw", value, literal=literal)
    receipt = {
        "job_id": job_id,
        "request_sha256": request["request_sha256"],
        "attempt_id": "attempt-" + job_id,
        "outcome": outcome,
        "provider": "offline-fixture",
        "model": "offline-fixture",
        "metadata": {},
    }
    return comparison.capture_first_response(run, job_id, raw, receipt)


def _proposal_job(run: Path, case_id: str) -> str:
    manifest = comparison.read_json(run / "run-manifest.json")
    return next(item["proposal_job_id"] for item in manifest["cases"] if item["case_id"] == case_id)


def _followup_jobs(run: Path, case_id: str) -> dict[str, str]:
    followups = comparison.read_json(run / "followups.json")
    return {
        job["arm"]: job_id for job_id, job in followups["jobs"].items() if job["case_id"] == case_id
    }


def _prepare_with_proposals(
    tmp_path: Path,
    case_ids: list[str],
    answers: list[str],
    *,
    run_name: str = "run",
    capture_order: list[int] | None = None,
) -> Path:
    run = tmp_path / run_name
    comparison.prepare_run([public(case_id) for case_id in case_ids], registration(run_name), run)
    order = capture_order or list(range(len(case_ids)))
    for index in order:
        case_id = case_ids[index]
        job_id = _proposal_job(run, case_id)
        request = comparison.read_json(run / "jobs" / job_id / "request.json")
        _capture(run, tmp_path, job_id, proposal_payload(request, answers[index]))
    return run


def _capture_followups(
    run: Path,
    tmp_path: Path,
    case_ids: list[str],
    *,
    challenge_defects: set[str] | None = None,
    baseline_answers: dict[str, str] | None = None,
    reverse: bool = False,
) -> None:
    comparison.prepare_followups(run)
    jobs = []
    for case_id in case_ids:
        for arm, job_id in _followup_jobs(run, case_id).items():
            jobs.append((case_id, arm, job_id))
    if reverse:
        jobs.reverse()
    for case_id, arm, job_id in jobs:
        request = comparison.read_json(run / "jobs" / job_id / "request.json")
        if arm == "candidate":
            value = challenge_payload(request, defect=case_id in (challenge_defects or set()))
        else:
            value = baseline_payload(request, (baseline_answers or {}).get(case_id, "yes"))
        _capture(run, tmp_path, job_id, value)


def test_t25_common_binary_prepares_two_branches_with_identical_proposal_bytes(
    tmp_path: Path,
) -> None:
    run = _prepare_with_proposals(tmp_path, ["case-1"], ["yes"])
    followups = comparison.prepare_followups(run)
    assert len(followups["jobs"]) == 2
    jobs = _followup_jobs(run, "case-1")
    candidate = comparison.read_json(run / "jobs" / jobs["candidate"] / "request.json")
    baseline = comparison.read_json(run / "jobs" / jobs["baseline"] / "request.json")
    assert candidate["proposal_raw_sha256"] == baseline["proposal_raw_sha256"]
    assert candidate["frozen_proposal"] == baseline["frozen_proposal"]


@pytest.mark.parametrize("kind", ["invalid", "abstain"])
def test_t26_invalid_or_abstaining_proposal_has_two_terminal_abstentions_without_followups(
    tmp_path: Path, kind: str
) -> None:
    run = tmp_path / kind
    comparison.prepare_run([public("case-1")], registration(kind), run)
    job_id = _proposal_job(run, "case-1")
    request = comparison.read_json(run / "jobs" / job_id / "request.json")
    if kind == "invalid":
        _capture(run, tmp_path, job_id, literal=b"not-json")
    else:
        _capture(run, tmp_path, job_id, proposal_payload(request, "abstain"))
    followups = comparison.prepare_followups(run)
    rows = comparison.collect_run(run)
    assert followups["jobs"] == {}
    assert followups["planned_actual_calls"] == 1
    assert [row["answer"] for row in rows] == ["abstain", "abstain"]


def test_t27_missing_candidate_does_not_fall_back_to_valid_baseline(tmp_path: Path) -> None:
    run = _prepare_with_proposals(tmp_path, ["case-1"], ["yes"])
    comparison.prepare_followups(run)
    jobs = _followup_jobs(run, "case-1")
    _capture(run, tmp_path, jobs["candidate"], outcome="missing")
    baseline_request = comparison.read_json(run / "jobs" / jobs["baseline"] / "request.json")
    _capture(run, tmp_path, jobs["baseline"], baseline_payload(baseline_request, "no"))
    rows = {row["arm"]: row for row in comparison.collect_run(run)}
    assert rows["candidate"]["answer"] == "abstain"
    assert rows["candidate"]["decision"]["primary_reason"] == "review_missing"
    assert rows["baseline"]["answer"] == "no"


def test_t28_first_capture_is_append_only_and_cannot_be_retried(tmp_path: Path) -> None:
    run = _prepare_with_proposals(tmp_path, ["case-1"], ["yes"])
    job_id = _proposal_job(run, "case-1")
    request = comparison.read_json(run / "jobs" / job_id / "request.json")
    raw = _raw(tmp_path, "second.raw", proposal_payload(request, "yes"))
    receipt = {
        "job_id": job_id,
        "request_sha256": request["request_sha256"],
        "attempt_id": "second-attempt",
        "outcome": "response",
    }
    original = (run / "jobs" / job_id / "raw.bin").read_bytes()
    with pytest.raises(ValueError, match="already captured"):
        comparison.capture_first_response(run, job_id, raw, receipt)
    assert (run / "jobs" / job_id / "raw.bin").read_bytes() == original
    assert comparison.verify_run(run)["dispatch_records"] == 1


def test_t29_builder_rejects_evaluator_extras_and_requests_have_no_labels(tmp_path: Path) -> None:
    bad_registration = {**registration(), "reference": "yes"}
    with pytest.raises(ValidationError):
        comparison.RunRegistration.model_validate(bad_registration)
    bad_public = {**public("case-1"), "expected_answer": "yes"}
    with pytest.raises(ValidationError):
        comparison.prepare_run([bad_public], registration(), tmp_path / "bad-public")
    run = tmp_path / "clean"
    comparison.prepare_run([public("case-1")], registration("clean"), run)
    request_bytes = (run / "jobs" / _proposal_job(run, "case-1") / "request.json").read_bytes()
    for forbidden in (b'"reference"', b'"expected_answer"', b'"prior_score"', b'"correctness"'):
        assert forbidden not in request_bytes


def test_t30_scorer_counts_raw_correct_rejected_and_raw_wrong_retained(tmp_path: Path) -> None:
    case_ids = ["raw-correct", "raw-wrong"]
    run = _prepare_with_proposals(tmp_path, case_ids, ["yes", "yes"])
    _capture_followups(run, tmp_path, case_ids, challenge_defects={"raw-correct"})
    comparison.collect_run(run)
    references = tmp_path / "references.json"
    references.write_text(json.dumps({"raw-correct": "yes", "raw-wrong": "no"}), encoding="utf-8")
    scores = comparison.score_run(run, references)
    assert scores["arms"]["candidate"]["raw_correct_rejected"] == 1
    assert scores["arms"]["candidate"]["raw_wrong_retained"] == 1


def test_t31_sixty_seven_enrolled_cases_always_emit_sixty_seven_rows_per_arm(
    tmp_path: Path,
) -> None:
    case_ids = [f"case-{i:02d}" for i in range(67)]
    run = _prepare_with_proposals(tmp_path, case_ids, ["abstain"] * 67)
    rows = comparison.collect_run(run)
    assert len(rows) == 134
    assert sum(row["arm"] == "candidate" for row in rows) == 67
    assert sum(row["arm"] == "baseline" for row in rows) == 67


def test_t32_sixty_seven_binary_proposals_have_201_actual_and_134_logical_caps(
    tmp_path: Path,
) -> None:
    case_ids = [f"case-{i:02d}" for i in range(67)]
    run = _prepare_with_proposals(tmp_path, case_ids, ["yes"] * 67)
    followups = comparison.prepare_followups(run)
    manifest = comparison.read_json(run / "run-manifest.json")
    assert followups["planned_actual_calls"] == 201
    assert followups["maximum_actual_calls"] == 201
    assert followups["logical_arm_call_cap"] == 134
    assert manifest["call_budget"]["maximum_actual_calls"] == 201
    assert manifest["call_budget"]["logical_arm_call_cap"] == 134


def test_t33_abstaining_common_proposals_disclose_unused_slots(tmp_path: Path) -> None:
    case_ids = [f"case-{i:02d}" for i in range(67)]
    answers = ["yes"] * 42 + ["abstain"] * 25
    run = _prepare_with_proposals(tmp_path, case_ids, answers)
    followups = comparison.prepare_followups(run)
    assert followups["valid_binary_proposals"] == 42
    assert followups["planned_actual_calls"] == 67 + 2 * 42
    assert followups["unused_call_slots"] == 2 * 25


def test_t34_processing_order_does_not_change_collection_or_scoring(tmp_path: Path) -> None:
    case_ids = ["case-a", "case-b", "case-c"]
    answers = ["yes", "yes", "abstain"]
    run_a = _prepare_with_proposals(tmp_path, case_ids, answers, run_name="run-a")
    _capture_followups(run_a, tmp_path, case_ids, challenge_defects={"case-b"})
    rows_a = comparison.collect_run(run_a)

    run_b = _prepare_with_proposals(
        tmp_path, case_ids, answers, run_name="run-b", capture_order=[2, 1, 0]
    )
    _capture_followups(run_b, tmp_path, case_ids, challenge_defects={"case-b"}, reverse=True)
    rows_b = comparison.collect_run(run_b)
    assert rows_a == rows_b

    refs = tmp_path / "refs.json"
    refs.write_text(
        json.dumps({"case-a": "yes", "case-b": "yes", "case-c": "no"}), encoding="utf-8"
    )
    scores_a = comparison.score_run(run_a, refs)
    scores_b = comparison.score_run(run_b, refs)
    for key in (
        "arms",
        "development_decision",
        "call_accounting",
        "paired_policy_cluster_bootstrap",
    ):
        assert scores_a[key] == scores_b[key]


def test_t35_undetermined_binary_is_false_categorical_and_unresolved_is_unscored(
    tmp_path: Path,
) -> None:
    case_ids = ["uncertain", "unresolved"]
    run = _prepare_with_proposals(tmp_path, case_ids, ["yes", "abstain"])
    comparison.prepare_followups(run)
    jobs = _followup_jobs(run, "uncertain")
    candidate_request = comparison.read_json(run / "jobs" / jobs["candidate"] / "request.json")
    baseline_request = comparison.read_json(run / "jobs" / jobs["baseline"] / "request.json")
    _capture(run, tmp_path, jobs["candidate"], challenge_payload(candidate_request))
    _capture(run, tmp_path, jobs["baseline"], baseline_payload(baseline_request, "yes"))
    comparison.collect_run(run)
    refs = tmp_path / "refs35.json"
    refs.write_text(
        json.dumps({"uncertain": "undetermined", "unresolved": "unresolved"}),
        encoding="utf-8",
    )
    scores = comparison.score_run(run, refs)
    candidate = scores["arms"]["candidate"]
    assert candidate["false_categorical"] == 1
    assert candidate["unresolved_reference_rows"] == 1
    assert candidate["clean_semantic_abstentions"] == 0
