"""Paired answer-specific proposal/challenge comparison runner.

The runner is deliberately offline with respect to model providers.  It prepares
immutable jobs, captures operator-supplied first responses once, resumes from the
same ledger, collects one terminal row per enrolled case/arm, and loads evaluator
references only in ``score``.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import random
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Literal

from pydantic import Field

from bench import answer_specific_review as review

RUN_FORMAT = "answer-specific-comparison-v1"
RUN_FORMAT_V2 = "answer-specific-comparison-v2"
BASELINE_PROTOCOL = "answer-specific-baseline-v1"
BASELINE_PROTOCOL_V2 = "answer-specific-baseline-v2"
BASELINE_PROMPT = """Independently recheck the complete policy, literal question and literal
scenario, using the frozen first proposal only as a fallible starting point.  Return a fresh
strict AnswerProposal: retain, revise to the opposite polarity, or abstain according to the
source.  Preserve missing facts and exceptions; do not use evaluator labels, prior scores,
other-arm output or operator correctness feedback.  Cite only this request's local citation
handles.  Return exactly one schema-root AnswerProposal JSON object."""

_FORBIDDEN_MODEL_KEYS = {
    "gold",
    "expected_answer",
    "reference",
    "reference_answer",
    "prior_score",
    "evaluator_reason",
    "correctness",
    "operator_correctness",
}


class RunRegistration(review.Record):
    run_id: str = Field(pattern=r"^[A-Za-z0-9_.-]+$")
    requested_model: str = Field(min_length=1)
    source_snapshot_identity: str = Field(min_length=1)
    max_concurrency: int = Field(default=3, ge=1, le=3)
    attempt_budget_per_job: Literal[1] = 1
    tool_allowances: tuple[str, ...] = ()


class DispatchReceipt(review.Record):
    job_id: str = Field(min_length=1)
    request_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    attempt_id: str = Field(min_length=1)
    outcome: Literal["response", "missing", "interrupted"]
    provider: str | None = None
    model: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class ReferenceRow(review.Record):
    id: str = Field(min_length=1)
    reference: Literal["yes", "no", "undetermined", "unresolved"]
    policy_group: str | None = None
    known_dispute: str | None = None


def canonical(value: Any) -> bytes:
    return json.dumps(
        value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")


def digest(value: Any) -> str:
    return hashlib.sha256(canonical(value)).hexdigest()


def bytes_digest(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, value: Any, *, exclusive: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    mode = "xb" if exclusive else "wb"
    with path.open(mode) as stream:
        stream.write(canonical(value))


def file_sha256(path: Path) -> str:
    return bytes_digest(path.read_bytes())


def _safe_run(path: str | Path) -> Path:
    result = Path(path).resolve()
    if not result.is_dir():
        raise ValueError("run directory does not exist")
    return result


def _runner_sha256() -> str:
    return file_sha256(Path(__file__))


def _sealed(body: dict[str, Any], field: str = "manifest_sha256") -> dict[str, Any]:
    value = copy.deepcopy(body)
    value[field] = digest(body)
    return value


def _verify_sealed(value: dict[str, Any], field: str = "manifest_sha256") -> None:
    if value.get(field) != digest({key: item for key, item in value.items() if key != field}):
        raise ValueError(field + " changed")


def _no_evaluator_data(value: Any) -> None:
    if isinstance(value, dict):
        if _FORBIDDEN_MODEL_KEYS & set(value):
            raise ValueError("evaluator-only data cannot enter a model request")
        for item in value.values():
            _no_evaluator_data(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _no_evaluator_data(item)


def _job_id(stage: str, case_id: str) -> str:
    return stage[0] + "-" + digest({"stage": stage, "case_id": case_id})[:20]


def _registration(value: dict[str, Any] | RunRegistration) -> dict[str, Any]:
    result: dict[str, Any] = RunRegistration.model_validate(value).model_dump(mode="json")
    _no_evaluator_data(result)
    return result


def _public_cases(value: Any) -> list[dict[str, Any]]:
    if isinstance(value, dict) and set(value) == {"cases"}:
        value = value["cases"]
    if not isinstance(value, list):
        raise ValueError("public manifest must be a list or {'cases': [...]} object")
    cases = [review.PublicCase.model_validate(item).model_dump(mode="json") for item in value]
    ids = [item["id"] for item in cases]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate public case id")
    return cases


def prepare_run(
    public_cases: Any,
    registration: dict[str, Any] | RunRegistration,
    out_dir: str | Path,
    *,
    proposal_protocol: str = review.PROPOSAL_PROTOCOL,
) -> dict[str, Any]:
    """Create the immutable first-wave proposal ledger."""

    review.proposal_model(proposal_protocol)
    out = Path(out_dir).resolve()
    if out.exists():
        raise ValueError("comparison requires a new output directory")
    cases = _public_cases(public_cases)
    reg = _registration(registration)
    out.mkdir(parents=True)
    write_json(out / "registration.json", reg)
    jobs: dict[str, dict[str, Any]] = {}
    case_rows = []
    for case in cases:
        case_id = case["id"]
        public_path = out / "public" / f"{case_id}.json"
        write_json(public_path, case)
        request = review.prepare_proposal(
            case,
            source_snapshot_identity=reg["source_snapshot_identity"],
            protocol=proposal_protocol,
        )
        _no_evaluator_data(request)
        job_id = _job_id("proposal", case_id)
        job_dir = out / "jobs" / job_id
        write_json(job_dir / "request.json", request)
        job = {
            "job_id": job_id,
            "case_id": case_id,
            "stage": "proposal",
            "arm": "common",
            "request_sha256": request["request_sha256"],
            "request_file_sha256": file_sha256(job_dir / "request.json"),
        }
        jobs[job_id] = job
        case_rows.append(
            {
                "case_id": case_id,
                "public_file_sha256": file_sha256(public_path),
                "proposal_job_id": job_id,
            }
        )
    count = len(cases)
    body = {
        "format": RUN_FORMAT_V2 if proposal_protocol == review.PROPOSAL_PROTOCOL_V2 else RUN_FORMAT,
        "run_id": reg["run_id"],
        "runner_sha256": _runner_sha256(),
        "registration_sha256": file_sha256(out / "registration.json"),
        "case_count": count,
        "cases": case_rows,
        "jobs": jobs,
        "call_budget": {
            "proposal_calls": count,
            "maximum_actual_calls": 3 * count,
            "logical_arm_call_cap": 2 * count,
            "max_concurrency": reg["max_concurrency"],
        },
    }
    if proposal_protocol == review.PROPOSAL_PROTOCOL_V2:
        body["proposal_protocol"] = proposal_protocol
    manifest = _sealed(body)
    write_json(out / "run-manifest.json", manifest)
    return manifest


def _manifest(run: Path) -> dict[str, Any]:
    value: dict[str, Any] = read_json(run / "run-manifest.json")
    _verify_sealed(value)
    if value.get("format") not in {RUN_FORMAT, RUN_FORMAT_V2}:
        raise ValueError("unknown run format")
    if (
        value.get("format") == RUN_FORMAT_V2
        and value.get("proposal_protocol") != review.PROPOSAL_PROTOCOL_V2
    ):
        raise ValueError("run proposal protocol changed")
    if value.get("runner_sha256") != _runner_sha256():
        raise ValueError("runner source changed since preparation")
    if file_sha256(run / "registration.json") != value["registration_sha256"]:
        raise ValueError("registration changed")
    _registration(read_json(run / "registration.json"))
    return value


def _all_jobs(run: Path, manifest: dict[str, Any]) -> dict[str, dict[str, Any]]:
    jobs: dict[str, dict[str, Any]] = copy.deepcopy(manifest["jobs"])
    followup_path = run / "followups.json"
    if followup_path.exists():
        followups = read_json(followup_path)
        _verify_sealed(followups)
        for job_id, job in followups["jobs"].items():
            if job_id in jobs:
                raise ValueError("duplicate job identity across waves")
            jobs[job_id] = job
    return jobs


def _verify_job_request(run: Path, job: dict[str, Any]) -> dict[str, Any]:
    path = run / "jobs" / job["job_id"] / "request.json"
    if file_sha256(path) != job["request_file_sha256"]:
        raise ValueError("job request bytes changed")
    request: dict[str, Any] = read_json(path)
    if request.get("request_sha256") != job["request_sha256"]:
        raise ValueError("job request identity changed")
    _no_evaluator_data(request)
    v2 = _manifest(run)["format"] == RUN_FORMAT_V2
    expected_protocol = {
        "proposal": review.PROPOSAL_PROTOCOL_V2 if v2 else review.PROPOSAL_PROTOCOL,
        "challenge": review.CHALLENGE_PROTOCOL_V2 if v2 else review.CHALLENGE_PROTOCOL,
        "baseline": BASELINE_PROTOCOL_V2 if v2 else BASELINE_PROTOCOL,
    }.get(job["stage"])
    if request.get("protocol") != expected_protocol:
        raise ValueError("job protocol differs from run")
    if job["stage"] == "proposal":
        review.verify_proposal_request(request)
    elif job["stage"] == "challenge":
        review.verify_challenge_request(request)
    elif job["stage"] == "baseline":
        verify_baseline_request(request)
    else:
        raise ValueError("unknown job stage")
    return request


def verify_run(run_dir: str | Path) -> dict[str, Any]:
    run = _safe_run(run_dir)
    manifest = _manifest(run)
    jobs = _all_jobs(run, manifest)
    for case in manifest["cases"]:
        public_path = run / "public" / f"{case['case_id']}.json"
        if file_sha256(public_path) != case["public_file_sha256"]:
            raise ValueError("public case bytes changed")
        review.PublicCase.model_validate(read_json(public_path))
    captures = 0
    responses = 0
    attempts = set()
    for job in jobs.values():
        request = _verify_job_request(run, job)
        capture_path = run / "jobs" / job["job_id"] / "capture.json"
        if not capture_path.exists():
            continue
        captures += 1
        capture = read_json(capture_path)
        _verify_sealed(capture, "capture_sha256")
        if (
            capture["job_id"] != job["job_id"]
            or capture["request_sha256"] != request["request_sha256"]
        ):
            raise ValueError("capture belongs to another job/request")
        receipt = DispatchReceipt.model_validate(capture["dispatch_receipt"])
        if receipt.job_id != job["job_id"] or receipt.request_sha256 != request["request_sha256"]:
            raise ValueError("dispatch receipt binding changed")
        if receipt.attempt_id in attempts:
            raise ValueError("attempt identity reused across jobs")
        attempts.add(receipt.attempt_id)
        raw_path = run / "jobs" / job["job_id"] / "raw.bin"
        if receipt.outcome == "response":
            responses += 1
            if not raw_path.exists() or file_sha256(raw_path) != capture["raw_sha256"]:
                raise ValueError("captured first-response bytes changed")
        elif raw_path.exists():
            raise ValueError("missing/interrupted dispatch unexpectedly has raw bytes")
    followups = None
    if (run / "followups.json").exists():
        followups = read_json(run / "followups.json")
        _verify_sealed(followups)
        if followups["wave1_freeze_sha256"] != file_sha256(run / "wave1-freeze.json"):
            raise ValueError("first-wave freeze changed")
        n = manifest["case_count"]
        k = followups["valid_binary_proposals"]
        if followups["planned_actual_calls"] != n + 2 * k:
            raise ValueError("follow-up call arithmetic changed")
    if (run / "terminal-rows.json").exists():
        terminal = read_json(run / "terminal-rows.json")
        _verify_sealed(terminal)
        if len(terminal["rows"]) != 2 * manifest["case_count"]:
            raise ValueError("terminal denominator rows changed")
    return {
        "status": "valid",
        "case_count": manifest["case_count"],
        "prepared_jobs": len(jobs),
        "dispatch_records": captures,
        "captured_responses": responses,
        "followups_prepared": followups is not None,
    }


def prepare_baseline_request(
    proposal_request: dict[str, Any], bound_proposal: dict[str, Any]
) -> dict[str, Any]:
    review.verify_proposal_request(proposal_request)
    review.verify_proposal_binding(proposal_request, bound_proposal)
    if bound_proposal.get("status") != "valid" or bound_proposal["proposal"]["answer"] not in {
        "yes",
        "no",
    }:
        raise ValueError("baseline recheck requires a valid binary common proposal")
    v2 = proposal_request["protocol"] == review.PROPOSAL_PROTOCOL_V2
    body = {
        "protocol": BASELINE_PROTOCOL_V2 if v2 else BASELINE_PROTOCOL,
        "stage": "baseline",
        "prompt": BASELINE_PROMPT + ("\n" + review.PROPOSAL_PROMPT_V2 if v2 else ""),
        "public": copy.deepcopy(proposal_request["public"]),
        "semantic_target": copy.deepcopy(proposal_request["semantic_target"]),
        "source_snapshot_identity": proposal_request["source_snapshot_identity"],
        "proposal_request_sha256": proposal_request["request_sha256"],
        "proposal_raw_sha256": bound_proposal["raw_sha256"],
        "citation_catalog": copy.deepcopy(proposal_request["citation_catalog"]),
        "citation_catalog_sha256": proposal_request["citation_catalog_sha256"],
        "frozen_proposal": copy.deepcopy(bound_proposal["proposal"]),
        "response_schema": review.proposal_model(proposal_request["protocol"]).model_json_schema(),
    }
    if v2:
        body["proposal_protocol"] = review.PROPOSAL_PROTOCOL_V2
        body["target_input_binding"] = copy.deepcopy(proposal_request["target_input_binding"])
    return review._seal(body)


def verify_baseline_request(request: dict[str, Any]) -> None:
    if request.get("protocol") not in {BASELINE_PROTOCOL, BASELINE_PROTOCOL_V2}:
        raise ValueError("not an answer-specific baseline request")
    try:
        proposal_request = review.prepare_proposal(
            request["public"],
            semantic_target=request["semantic_target"],
            source_snapshot_identity=request["source_snapshot_identity"],
            protocol=review.PROPOSAL_PROTOCOL_V2
            if request["protocol"] == BASELINE_PROTOCOL_V2
            else review.PROPOSAL_PROTOCOL,
        )
        if proposal_request["request_sha256"] != request["proposal_request_sha256"]:
            raise ValueError("baseline proposal parent changed")
        semantic = copy.deepcopy(request["frozen_proposal"])
        semantic["grounds"] = [
            {key: value for key, value in item.items() if key != "component_id"}
            for item in semantic["grounds"]
        ]
        semantic["uncertainties"] = [
            {key: value for key, value in item.items() if key != "uncertainty_id"}
            for item in semantic["uncertainties"]
        ]
        parsed = review.proposal_model(proposal_request["protocol"]).model_validate(semantic)
        review._validate_proposal_semantics(proposal_request, parsed)
        bound = {
            "status": "valid",
            "request_sha256": proposal_request["request_sha256"],
            "citation_catalog_sha256": proposal_request["citation_catalog_sha256"],
            "raw_sha256": request["proposal_raw_sha256"],
            "proposal": review._bound_semantic(parsed),
        }
        rebuilt = prepare_baseline_request(proposal_request, bound)
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError("baseline request is incomplete or foreign") from error
    if rebuilt != request:
        raise ValueError("baseline request binding or reconstruction changed")


def validate_baseline(request: dict[str, Any], raw_bytes: bytes) -> dict[str, Any]:
    verify_baseline_request(request)
    base = {
        "request_sha256": request["request_sha256"],
        "proposal_request_sha256": request["proposal_request_sha256"],
        "proposal_raw_sha256": request["proposal_raw_sha256"],
        "raw_sha256": bytes_digest(raw_bytes) if isinstance(raw_bytes, bytes) else None,
    }
    try:
        value = review._strict_json_object(raw_bytes, "baseline response")
        proposal_request = review.prepare_proposal(
            request["public"],
            semantic_target=request["semantic_target"],
            source_snapshot_identity=request["source_snapshot_identity"],
            protocol=review.PROPOSAL_PROTOCOL_V2
            if request["protocol"] == BASELINE_PROTOCOL_V2
            else review.PROPOSAL_PROTOCOL,
        )
        parsed = review.proposal_model(proposal_request["protocol"]).model_validate(value)
        review._validate_proposal_semantics(proposal_request, parsed)
    except (TypeError, ValueError) as error:
        return {
            **base,
            "status": "invalid",
            "operational_reason": "baseline_invalid",
            "error": str(error),
        }
    return {
        **base,
        "status": "valid",
        "operational_reason": None,
        "proposal": review._bound_semantic(parsed),
    }


def _load_job(run: Path, job_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
    manifest = _manifest(run)
    jobs = _all_jobs(run, manifest)
    if job_id not in jobs:
        raise ValueError("unknown job id")
    job = jobs[job_id]
    return job, _verify_job_request(run, job)


def capture_first_response(
    run_dir: str | Path,
    job_id: str,
    raw_path: str | Path | None,
    dispatch_receipt: dict[str, Any] | DispatchReceipt,
) -> dict[str, Any]:
    """Capture a single operator-recorded first attempt; never overwrite or retry it."""

    run = _safe_run(run_dir)
    job, request = _load_job(run, job_id)
    receipt = DispatchReceipt.model_validate(dispatch_receipt)
    if receipt.job_id != job_id or receipt.request_sha256 != request["request_sha256"]:
        raise ValueError("dispatch receipt belongs to another job/request")
    job_dir = run / "jobs" / job_id
    capture_path = job_dir / "capture.json"
    raw_dest = job_dir / "raw.bin"
    if capture_path.exists() or raw_dest.exists():
        raise ValueError("first response or terminal dispatch outcome is already captured")
    raw_bytes: bytes | None = None
    validation: dict[str, Any]
    if receipt.outcome == "response":
        if raw_path is None:
            raise ValueError("response outcome requires raw bytes")
        raw_bytes = Path(raw_path).read_bytes()
        with raw_dest.open("xb") as stream:
            stream.write(raw_bytes)
        if job["stage"] == "proposal":
            validation = review.validate_proposal(request, raw_bytes)
        elif job["stage"] == "challenge":
            validation = review.validate_challenge(request, raw_bytes)
        else:
            validation = validate_baseline(request, raw_bytes)
        status = "parsed_valid" if validation["status"] == "valid" else "invalid"
    else:
        if raw_path is not None:
            raise ValueError("missing/interrupted dispatch cannot supply replacement raw bytes")
        validation = {
            "status": "missing",
            "operational_reason": job["stage"] + "_missing",
            "request_sha256": request["request_sha256"],
            "raw_sha256": None,
        }
        status = "missing"
    body = {
        "job_id": job_id,
        "case_id": job["case_id"],
        "stage": job["stage"],
        "arm": job["arm"],
        "request_sha256": request["request_sha256"],
        "dispatch_receipt": receipt.model_dump(mode="json"),
        "raw_sha256": None if raw_bytes is None else bytes_digest(raw_bytes),
        "parse_status": status,
        "validation": validation,
    }
    capture = _sealed(body, "capture_sha256")
    write_json(capture_path, capture, exclusive=True)
    return capture


def _capture(run: Path, job_id: str) -> dict[str, Any]:
    path = run / "jobs" / job_id / "capture.json"
    if not path.exists():
        raise ValueError("job has no recorded first attempt")
    value: dict[str, Any] = read_json(path)
    _verify_sealed(value, "capture_sha256")
    return value


def _freeze_wave(run: Path, jobs: list[str], path: Path, label: str) -> dict[str, Any]:
    rows = []
    for job_id in jobs:
        capture = _capture(run, job_id)
        rows.append(
            {
                "job_id": job_id,
                "request_sha256": capture["request_sha256"],
                "capture_sha256": capture["capture_sha256"],
                "raw_sha256": capture["raw_sha256"],
                "parse_status": capture["parse_status"],
            }
        )
    body = {"format": label, "jobs": rows}
    value = _sealed(body, "freeze_sha256")
    if path.exists():
        if read_json(path) != value:
            raise ValueError(label + " already frozen with different state")
    else:
        write_json(path, value, exclusive=True)
    return value


def prepare_followups(run_dir: str | Path) -> dict[str, Any]:
    """Seal wave one, then prepare both branches for the same valid-binary set."""

    run = _safe_run(run_dir)
    manifest = _manifest(run)
    if (run / "followups.json").exists():
        existing: dict[str, Any] = read_json(run / "followups.json")
        _verify_sealed(existing)
        verify_run(run)
        return existing
    proposal_jobs = [case["proposal_job_id"] for case in manifest["cases"]]
    wave1 = _freeze_wave(run, proposal_jobs, run / "wave1-freeze.json", "answer-specific-wave1-v1")
    jobs: dict[str, dict[str, Any]] = {}
    eligible: list[str] = []
    for case in manifest["cases"]:
        case_id = case["case_id"]
        proposal_job = case["proposal_job_id"]
        capture = _capture(run, proposal_job)
        validation = capture["validation"]
        if validation.get("status") != "valid" or validation.get("proposal", {}).get(
            "answer"
        ) not in {"yes", "no"}:
            continue
        eligible.append(case_id)
        proposal_request = read_json(run / "jobs" / proposal_job / "request.json")
        for stage, arm, builder in (
            ("challenge", "candidate", review.prepare_challenge),
            ("baseline", "baseline", prepare_baseline_request),
        ):
            request = builder(proposal_request, validation)
            _no_evaluator_data(request)
            job_id = _job_id(stage, case_id)
            job_dir = run / "jobs" / job_id
            write_json(job_dir / "request.json", request)
            jobs[job_id] = {
                "job_id": job_id,
                "case_id": case_id,
                "stage": stage,
                "arm": arm,
                "request_sha256": request["request_sha256"],
                "request_file_sha256": file_sha256(job_dir / "request.json"),
                "proposal_raw_sha256": validation["raw_sha256"],
            }
    n = manifest["case_count"]
    k = len(eligible)
    body = {
        "format": "answer-specific-followups-v1",
        "wave1_freeze_sha256": file_sha256(run / "wave1-freeze.json"),
        "wave1_freeze_identity": wave1["freeze_sha256"],
        "eligible_case_ids": eligible,
        "valid_binary_proposals": k,
        "jobs": jobs,
        "planned_actual_calls": n + 2 * k,
        "maximum_actual_calls": 3 * n,
        "logical_arm_call_cap": 2 * n,
        "unused_call_slots": 2 * (n - k),
    }
    followups = _sealed(body)
    write_json(run / "followups.json", followups, exclusive=True)
    return followups


def _candidate_row(
    case_id: str, proposal_capture: dict[str, Any], challenge_capture: dict[str, Any] | None
) -> dict[str, Any]:
    proposal = proposal_capture["validation"]
    if proposal.get("status") != "valid":
        decision = review.reduce_answer(proposal)
    elif proposal["proposal"]["answer"] == "abstain":
        decision = review.reduce_answer(proposal)
    elif challenge_capture is None or challenge_capture["validation"].get("status") == "missing":
        decision = review.reduce_answer(proposal, None)
    else:
        decision = review.reduce_answer(proposal, challenge_capture["validation"])
    return {
        "case_id": case_id,
        "arm": "candidate",
        "proposal_answer": proposal.get("proposal", {}).get("answer", "abstain"),
        "answer": decision["empirical_answer"],
        "operational_failure": decision["primary_reason"]
        in {"proposal_invalid", "review_missing", "review_invalid", "integrity_failure"},
        "decision": decision,
    }


def _baseline_row(
    case_id: str, proposal_capture: dict[str, Any], baseline_capture: dict[str, Any] | None
) -> dict[str, Any]:
    proposal = proposal_capture["validation"]
    proposal_answer = proposal.get("proposal", {}).get("answer", "abstain")
    if proposal.get("status") != "valid":
        answer, reason, operational = "abstain", "proposal_invalid", True
    elif proposal_answer == "abstain":
        answer, reason, operational = "abstain", "proposal_abstain", False
    elif baseline_capture is None or baseline_capture["validation"].get("status") == "missing":
        answer, reason, operational = "abstain", "baseline_missing", True
    elif baseline_capture["validation"].get("status") != "valid":
        answer, reason, operational = "abstain", "baseline_invalid", True
    else:
        answer = baseline_capture["validation"]["proposal"]["answer"]
        reason = "baseline_abstain" if answer == "abstain" else "baseline_answer"
        operational = False
    return {
        "case_id": case_id,
        "arm": "baseline",
        "proposal_answer": proposal_answer,
        "answer": answer,
        "operational_failure": operational,
        "decision": {
            "proposed_answer": proposal_answer,
            "empirical_answer": answer,
            "primary_reason": reason,
            "semantic_truth_verified": False,
            "publication_authority": "none",
            "formal_evidence_qualified": False,
        },
    }


def collect_run(run_dir: str | Path) -> list[dict[str, Any]]:
    """Freeze wave two and emit exactly two terminal rows per enrolled case."""

    run = _safe_run(run_dir)
    manifest = _manifest(run)
    followups = prepare_followups(run)
    second_jobs = list(followups["jobs"])
    _freeze_wave(run, second_jobs, run / "wave2-freeze.json", "answer-specific-wave2-v1")
    rows: list[dict[str, Any]] = []
    jobs_by_case: dict[tuple[str, str], str] = {}
    for job_id, job in followups["jobs"].items():
        jobs_by_case[(job["case_id"], job["arm"])] = job_id
    for case in manifest["cases"]:
        case_id = case["case_id"]
        proposal_capture = _capture(run, case["proposal_job_id"])
        challenge_id = jobs_by_case.get((case_id, "candidate"))
        baseline_id = jobs_by_case.get((case_id, "baseline"))
        challenge_capture = None if challenge_id is None else _capture(run, challenge_id)
        baseline_capture = None if baseline_id is None else _capture(run, baseline_id)
        rows.append(_candidate_row(case_id, proposal_capture, challenge_capture))
        rows.append(_baseline_row(case_id, proposal_capture, baseline_capture))
    body = {
        "format": "answer-specific-terminal-rows-v1",
        "run_manifest_sha256": file_sha256(run / "run-manifest.json"),
        "wave1_freeze_sha256": file_sha256(run / "wave1-freeze.json"),
        "wave2_freeze_sha256": file_sha256(run / "wave2-freeze.json"),
        "rows": rows,
    }
    terminal = _sealed(body)
    path = run / "terminal-rows.json"
    if path.exists():
        if read_json(path) != terminal:
            raise ValueError("terminal collection differs from its frozen prior result")
    else:
        write_json(path, terminal, exclusive=True)
    return rows


def _references(value: Any, case_ids: set[str]) -> dict[str, dict[str, Any]]:
    if isinstance(value, dict) and "references" in value:
        value = value["references"]
    if isinstance(value, dict):
        rows = []
        for case_id, item in value.items():
            if isinstance(item, str):
                rows.append({"id": case_id, "reference": item})
            else:
                rows.append({"id": case_id, **item})
    elif isinstance(value, list):
        rows = value
    else:
        raise ValueError("references must be a mapping or list")
    parsed = [ReferenceRow.model_validate(item).model_dump(mode="json") for item in rows]
    result = {item["id"]: item for item in parsed}
    if len(result) != len(parsed) or set(result) != case_ids:
        raise ValueError("reference ids must match the enrolled cohort exactly")
    return result


def _outcome(answer: str, reference: str) -> str:
    if reference == "unresolved":
        return "unscored"
    if reference == "undetermined":
        return "false_categorical" if answer in {"yes", "no"} else "abstain"
    if answer == "abstain":
        return "abstain"
    return "correct" if answer == reference else "wrong"


def _arm_metrics(
    answers: dict[str, dict[str, Any]], references: dict[str, dict[str, Any]]
) -> dict[str, Any]:
    tp = tn = fp = fn = abstain_yes = abstain_no = operational = 0
    false_categorical = semantic_abstain = unresolved = 0
    for case_id, row in answers.items():
        ref = references[case_id]["reference"]
        answer = row["answer"]
        if row.get("operational_failure"):
            operational += 1
        if ref == "yes":
            if answer == "yes":
                tp += 1
            elif answer == "no":
                fn += 1
            else:
                abstain_yes += 1
        elif ref == "no":
            if answer == "no":
                tn += 1
            elif answer == "yes":
                fp += 1
            else:
                abstain_no += 1
        elif ref == "undetermined":
            if answer in {"yes", "no"}:
                false_categorical += 1
            elif not row.get("operational_failure"):
                semantic_abstain += 1
        else:
            unresolved += 1
    binary_total = tp + tn + fp + fn + abstain_yes + abstain_no
    answered = tp + tn + fp + fn
    uncertainty_total = sum(
        1 for item in references.values() if item["reference"] == "undetermined"
    )
    return {
        "tp": tp,
        "tn": tn,
        "fp": fp,
        "fn": fn,
        "abstain_yes": abstain_yes,
        "abstain_no": abstain_no,
        "operational_failures": operational,
        "binary_total": binary_total,
        "answered_coverage": None if binary_total == 0 else answered / binary_total,
        "correct_coverage": None if binary_total == 0 else (tp + tn) / binary_total,
        "selective_error": None if answered == 0 else (fp + fn) / answered,
        "correct_binary": tp + tn,
        "wrong_binary": fp + fn,
        "uncertainty_total": uncertainty_total,
        "false_categorical": None if uncertainty_total == 0 else false_categorical,
        "clean_semantic_abstentions": None if uncertainty_total == 0 else semantic_abstain,
        "unresolved_reference_rows": unresolved,
    }


def _proposal_rows(run: Path, manifest: dict[str, Any]) -> dict[str, dict[str, Any]]:
    result = {}
    for case in manifest["cases"]:
        capture = _capture(run, case["proposal_job_id"])
        validation = capture["validation"]
        if validation.get("status") == "valid":
            answer = validation["proposal"]["answer"]
            reason = "proposal_abstain" if answer == "abstain" else "proposal_answer"
            operational = False
        else:
            answer = "abstain"
            reason = (
                "proposal_invalid" if validation.get("status") == "invalid" else "proposal_missing"
            )
            operational = True
        result[case["case_id"]] = {
            "case_id": case["case_id"],
            "answer": answer,
            "primary_reason": reason,
            "operational_failure": operational,
        }
    return result


def _transitions(
    proposals: dict[str, dict[str, Any]],
    final: dict[str, dict[str, Any]],
    references: dict[str, dict[str, Any]],
) -> tuple[dict[str, int], dict[str, int]]:
    transitions: Counter[str] = Counter()
    retention: Counter[str] = Counter()
    for case_id, proposal in proposals.items():
        ref = references[case_id]["reference"]
        before = _outcome(proposal["answer"], ref)
        after = _outcome(final[case_id]["answer"], ref)
        transitions[before + "_to_" + after] += 1
        if before == "correct":
            retention["raw_correct_retained" if after == "correct" else "raw_correct_rejected"] += 1
        if before == "wrong":
            retention["raw_wrong_retained" if after == "wrong" else "raw_wrong_rejected"] += 1
    return dict(sorted(transitions.items())), dict(sorted(retention.items()))


def _bootstrap(
    candidate: dict[str, dict[str, Any]],
    baseline: dict[str, dict[str, Any]],
    references: dict[str, dict[str, Any]],
) -> dict[str, Any] | None:
    binary_ids = [
        case_id for case_id, item in references.items() if item["reference"] in {"yes", "no"}
    ]
    if not binary_ids:
        return None
    groups: dict[str, list[str]] = defaultdict(list)
    for case_id in binary_ids:
        group = references[case_id].get("policy_group") or case_id
        groups[group].append(case_id)
    names = sorted(groups)
    rng = random.Random("answer-specific-e1-2026-11-09")
    samples: dict[str, list[float]] = {
        "correct_difference": [],
        "wrong_difference": [],
        "coverage_difference": [],
    }
    for _ in range(10_000):
        selected = [rng.choice(names) for _ in names]
        ids = [case_id for group in selected for case_id in groups[group]]
        c_correct = b_correct = c_wrong = b_wrong = c_answered = b_answered = 0
        for case_id in ids:
            ref = references[case_id]["reference"]
            for label, rows in (("c", candidate), ("b", baseline)):
                answer = rows[case_id]["answer"]
                outcome = _outcome(answer, ref)
                if label == "c":
                    c_correct += outcome == "correct"
                    c_wrong += outcome == "wrong"
                    c_answered += answer in {"yes", "no"}
                else:
                    b_correct += outcome == "correct"
                    b_wrong += outcome == "wrong"
                    b_answered += answer in {"yes", "no"}
        denom = len(ids)
        samples["correct_difference"].append((c_correct - b_correct) / denom)
        samples["wrong_difference"].append((c_wrong - b_wrong) / denom)
        samples["coverage_difference"].append((c_answered - b_answered) / denom)

    def interval(values: list[float]) -> list[float]:
        ordered = sorted(values)
        return [ordered[249], ordered[9749]]

    return {
        "draws": 10_000,
        "seed": "answer-specific-e1-2026-11-09",
        "cluster_count": len(names),
        "interval_95": {name: interval(values) for name, values in samples.items()},
    }


def _development_decision(candidate: dict[str, Any], baseline: dict[str, Any]) -> str:
    ca, cb = candidate["correct_binary"], baseline["correct_binary"]
    wa, wb = candidate["wrong_binary"], baseline["wrong_binary"]
    fa, fb = candidate["false_categorical"], baseline["false_categorical"]
    f_nonworse = fa is None or fb is None or fa <= fb
    f_reverse_nonworse = fa is None or fb is None or fb <= fa
    if ca >= cb and wa <= wb and f_nonworse and (ca > cb or wa < wb):
        return "candidate_advances"
    if cb >= ca and wb <= wa and f_reverse_nonworse and (cb > ca or wb < wa):
        return "baseline_dominates"
    if ca == cb and wa == wb:
        return "binary_tie"
    return "tradeoff"


def score_run(run_dir: str | Path, evaluator_reference_path: str | Path) -> dict[str, Any]:
    """Load evaluator-only references after collection and score P/A/B separately."""

    run = _safe_run(run_dir)
    manifest = _manifest(run)
    rows = collect_run(run)
    refs = _references(
        read_json(Path(evaluator_reference_path)), {case["case_id"] for case in manifest["cases"]}
    )
    proposals = _proposal_rows(run, manifest)
    candidate = {row["case_id"]: row for row in rows if row["arm"] == "candidate"}
    baseline = {row["case_id"]: row for row in rows if row["arm"] == "baseline"}
    proposal_metrics = _arm_metrics(proposals, refs)
    candidate_metrics = _arm_metrics(candidate, refs)
    baseline_metrics = _arm_metrics(baseline, refs)
    candidate_transitions, candidate_retention = _transitions(proposals, candidate, refs)
    baseline_transitions, baseline_retention = _transitions(proposals, baseline, refs)
    followups = read_json(run / "followups.json")
    all_jobs = _all_jobs(run, manifest)
    dispatched = captured = missing = 0
    for job_id in all_jobs:
        path = run / "jobs" / job_id / "capture.json"
        if not path.exists():
            continue
        dispatched += 1
        capture = read_json(path)
        outcome = capture["dispatch_receipt"]["outcome"]
        if outcome == "response":
            captured += 1
        else:
            missing += 1
    n = manifest["case_count"]
    k = followups["valid_binary_proposals"]
    call_accounting = {
        "enrolled_cases": n,
        "valid_binary_common_proposals": k,
        "maximum_actual_calls": 3 * n,
        "planned_actual_calls": n + 2 * k,
        "logical_candidate_call_cap": 2 * n,
        "logical_baseline_call_cap": 2 * n,
        "logical_candidate_calls_planned": n + k,
        "logical_baseline_calls_planned": n + k,
        "unused_call_slots": 2 * (n - k),
        "dispatched_attempts_recorded": dispatched,
        "captured_responses": captured,
        "missing_or_interrupted_attempts": missing,
    }
    scores = {
        "format": "answer-specific-scores-v1",
        "case_count": n,
        "arms": {
            "proposal": proposal_metrics,
            "candidate": {
                **candidate_metrics,
                "transitions": candidate_transitions,
                **candidate_retention,
            },
            "baseline": {
                **baseline_metrics,
                "transitions": baseline_transitions,
                **baseline_retention,
            },
        },
        "development_decision": _development_decision(candidate_metrics, baseline_metrics),
        "call_accounting": call_accounting,
        "paired_policy_cluster_bootstrap": _bootstrap(candidate, baseline, refs),
        "semantic_truth_verified": False,
        "publication_authority": "none",
    }
    # Scores are evaluator artifacts and intentionally are not part of request/run
    # verification.  Repeated scoring with unchanged frozen inputs is idempotent.
    return scores


def _cli_json(path: Path) -> Any:
    return read_json(path)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("prepare")
    p.add_argument("--public-manifest", required=True, type=Path)
    p.add_argument("--registration", required=True, type=Path)
    p.add_argument("--out", required=True, type=Path)
    p.add_argument(
        "--proposal-protocol",
        choices=[review.PROPOSAL_PROTOCOL, review.PROPOSAL_PROTOCOL_V2],
        default=review.PROPOSAL_PROTOCOL,
    )
    p = sub.add_parser("capture")
    p.add_argument("--run", required=True, type=Path)
    p.add_argument("--job-id", required=True)
    p.add_argument("--raw", type=Path)
    p.add_argument("--dispatch-receipt", required=True, type=Path)
    p = sub.add_parser("prepare-followups")
    p.add_argument("--run", required=True, type=Path)
    p = sub.add_parser("collect")
    p.add_argument("--run", required=True, type=Path)
    p = sub.add_parser("score")
    p.add_argument("--run", required=True, type=Path)
    p.add_argument("--references", required=True, type=Path)
    p = sub.add_parser("verify")
    p.add_argument("--run", required=True, type=Path)
    args = parser.parse_args()
    result: dict[str, Any] | list[dict[str, Any]]
    try:
        if args.command == "prepare":
            result = prepare_run(
                _cli_json(args.public_manifest),
                _cli_json(args.registration),
                args.out,
                proposal_protocol=args.proposal_protocol,
            )
        elif args.command == "capture":
            result = capture_first_response(
                args.run, args.job_id, args.raw, _cli_json(args.dispatch_receipt)
            )
        elif args.command == "prepare-followups":
            result = prepare_followups(args.run)
        elif args.command == "collect":
            result = collect_run(args.run)
        elif args.command == "score":
            result = score_run(args.run, args.references)
        else:
            result = verify_run(args.run)
    except (KeyError, OSError, TypeError, ValueError) as error:
        parser.exit(2, "error: " + str(error) + "\n")
    print(canonical(result).decode("utf-8"))


if __name__ == "__main__":
    main()
