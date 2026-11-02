#!/usr/bin/env python3
"""Independently replay a sealed 0.12.34 grounding journal without editing it.

The historical controller verifies its original contracts first. This auditor
then rebuilds the initial pool and every recorded grounding round from inputs
and raw first receipts. Imported stage-0/stage-1 freezes have only their recorded
hash/cohort checks: their earlier seed-generation work is not regenerated here.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import importlib
import json
import os
import re
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any

PROTOCOL = "policyproof-grounded-replay-v1"
PROFILE = "grounded-034"
ROOT = Path(__file__).resolve().parents[1]
INITIAL_QUALIFICATION = (
    "Unpromoted accumulation diagnostic, not the actual first refinement result"
)
ROUND_QUALIFICATION = "Provisional, source-cited hypothesis refinement; no held-out claim"


class ReplayError(ValueError):
    """An evidence contract or independently recomputed value did not match."""


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _read(path: Path) -> Any:
    def pairs(items: list[tuple[str, Any]]) -> dict[str, Any]:
        result = {}
        for key, value in items:
            if key in result:
                raise ReplayError(f"Duplicate JSON key in {path.name}: {key}")
            result[key] = value
        return result

    def invalid_constant(value: str) -> Any:
        raise ReplayError(f"Non-JSON numeric constant in {path.name}: {value}")

    return json.loads(
        path.read_bytes(), object_pairs_hook=pairs, parse_constant=invalid_constant
    )


def _difference(expected: Any, actual: Any, path: str = "$") -> str:
    if type(expected) is not type(actual):
        return f"{path} (types {type(expected).__name__}/{type(actual).__name__})"
    if isinstance(expected, dict):
        if expected.keys() != actual.keys():
            return f"{path} (dictionary keys)"
        for key in expected:
            if _canonical(expected[key]) != _canonical(actual[key]):
                return _difference(expected[key], actual[key], f"{path}.{key}")
    elif isinstance(expected, list):
        if len(expected) != len(actual):
            return f"{path} (list length)"
        for index, (left, right) in enumerate(zip(expected, actual, strict=True)):
            if _canonical(left) != _canonical(right):
                return _difference(left, right, f"{path}[{index}]")
    return path


def _compare(expected: Any, actual: Any, label: str) -> None:
    if _canonical(expected) != _canonical(actual):
        raise ReplayError(f"{label} differs at {_difference(expected, actual)}")


def _safe_file(root: Path, relative: str) -> Path:
    if not isinstance(relative, str):
        raise ReplayError("Journal paths must be strings")
    path = Path(relative)
    if path.is_absolute() or ".." in path.parts or not path.parts:
        raise ReplayError(f"Unsafe journal path: {relative}")
    resolved = (root / path).resolve()
    if not resolved.is_relative_to(root) or not resolved.is_file():
        raise ReplayError(f"Missing or escaping journal file: {relative}")
    return resolved


def _inventory(root: Path) -> dict[str, Any]:
    if not root.is_dir():
        raise ReplayError(f"Directory does not exist: {root}")
    rows = []
    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            raise ReplayError(f"Symlink is not an immutable input: {path}")
        if path.is_file():
            data = path.read_bytes()
            rows.append(
                {
                    "path": path.relative_to(root).as_posix(),
                    "size": len(data),
                    "sha256": hashlib.sha256(data).hexdigest(),
                }
            )
    return {
        "files": len(rows),
        "sha256": hashlib.sha256(_canonical(rows).encode()).hexdigest(),
    }


def _verify_runtime(runtime: Path) -> dict[str, Any]:
    # Suppress bytecode even when this module is used through its Python API.
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(ROOT / "bench"))
    profiles = importlib.import_module("policyproof_profiles")
    if Path(profiles.__file__).resolve() != ROOT / "bench/policyproof_profiles.py":
        raise ReplayError("Profile verifier came from a different source checkout")
    return profiles.verify_runtime(PROFILE, runtime, repo_root=ROOT)


def _preflight(run: Path) -> None:
    """Check paths before the unmodified legacy verifier follows them."""
    state = _read(run / "state.json")
    _safe_file(run, state["pool"])
    for entry in state["history"]:
        _safe_file(run, entry["path"])
    for task_id, task in state["tasks"].items():
        if not re.fullmatch(r"[A-Za-z0-9_-]+", task_id):
            raise ReplayError("Unsafe task identifier")
        _safe_file(run, f"requests/{task_id}.json")
        if "receipt" in task:
            _safe_file(run, task["receipt"])
            digest = task.get("archive_sha256")
            if not isinstance(digest, str) or not re.fullmatch(r"[a-f0-9]{64}", digest):
                raise ReplayError("Invalid returned-archive digest")
            _safe_file(run, f"returned/{digest}.zip")


def _audit(workflow: Any, run: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Recompute, never advance or repair, an existing sealed run."""
    _preflight(run)
    state, inputs, current_pool = workflow.verify(run)
    completed, maximum = state["round"], state["max_rounds"]
    if (
        type(completed) is not int
        or type(maximum) is not int
        or not 1 <= completed <= maximum
        or not 2 <= maximum <= 5
    ):
        raise ReplayError("Invalid registered refinement budget or completed round")

    history = state["history"]
    imported = []
    generated = []
    for entry in history:
        if type(entry["stage"]) is not int:
            raise ReplayError("Stage ordinals must be integers")
        if entry["stage"] in {0, 1} and not generated:
            imported.append(entry)
        else:
            generated.append(entry)
    if (
        not imported
        or imported[-1]["stage"] != 1
        or not any(entry["stage"] == 0 for entry in imported)
        or [entry["stage"] for entry in generated] != list(range(2, completed + 1))
    ):
        raise ReplayError("Imported first checks and completed grounding stages are inconsistent")

    for task in state["tasks"].values():
        if (
            type(task["round"]) is not int
            or not 2 <= task["round"] <= completed
            or task["status"] not in {"ACCEPTED", "REJECTED"}
            or "receipt" not in task
        ):
            raise ReplayError("Replay requires every issued grounding task to be sealed")
        if set(task) != {
            "item", "round", "status", "request_sha256", "receipt", "archive_sha256"
        }:
            raise ReplayError("Unexpected task metadata in the frozen journal")

    source = workflow.read(run / "inputs.json")
    if len(source) != len(inputs):
        raise ReplayError("Duplicate public item identifiers")
    for row in source:
        if (
            set(row) != {"id", *workflow.PublicInput.model_fields, "candidates"}
            or not re.fullmatch(r"[A-Za-z0-9_-]+", row["id"])
            or len({c["candidate_id"] for c in row["candidates"]}) != len(row["candidates"])
        ):
            raise ReplayError("Public input/candidate contract differs from preparation")
        workflow.PublicInput.model_validate(
            {key: row[key] for key in workflow.PublicInput.model_fields}
        )
    pool = {
        row["id"]: [dict(candidate, active=True) for candidate in row["candidates"]]
        for row in source
    }
    _compare(pool, workflow.read(run / "pools/before-grounding.json"), "Initial pool")
    initial = {
        "qualification": INITIAL_QUALIFICATION,
        "items": [workflow.result_for(item, pool[item]) for item in sorted(pool)],
    }
    _compare(
        initial, workflow.read(run / "initial-pool-diagnostics.json"), "Initial pool diagnostics"
    )

    stages = []
    imported_reports = []
    for entry in imported:
        frozen = workflow.read(_safe_file(run, entry["path"]))
        rows = frozen["items"]
        if len(rows) != len(inputs) or {row["id"] for row in rows} != set(inputs):
            raise ReplayError("Imported stage does not cover the exact public cohort")
        stages.append({**entry, "freeze": frozen})
        imported_reports.append(
            {
                "stage": entry["stage"],
                "label": entry["label"],
                "sha256": entry["sha256"],
                "verification": "recorded hash and complete cohort only; generation not replayed",
            }
        )

    round_reports = []
    accepted_ids = set()
    for entry in generated:
        number = entry["stage"]
        parent_hash = workflow.fingerprint(pool)
        tasks = {
            task_id: task
            for task_id, task in state["tasks"].items()
            if task["round"] == number
        }
        expected_ids = {
            f"i_{item}-ground-r{number}"
            for item, candidates in pool.items()
            if any(candidate.get("active", True) for candidate in candidates)
        }
        if not tasks or set(tasks) != expected_ids:
            raise ReplayError(f"Round {number} task cohort differs from the active hypotheses")
        new_pool = copy.deepcopy(pool)
        errors, changes = {}, {}
        accepted = rejected = 0
        for task_id, task in tasks.items():
            item = task["item"]
            if item not in inputs or task_id != f"i_{item}-ground-r{number}":
                raise ReplayError("Task ID does not match its item and round")
            public = workflow.PublicInput.model_validate(
                {key: inputs[item][key] for key in workflow.PublicInput.model_fields}
            )
            active = [candidate for candidate in pool[item] if candidate.get("active", True)]
            frame = {
                "protocol": workflow.PROTOCOL,
                "phase": "ground_and_check",
                "prompt": workflow.PROMPT,
                "payload": {
                    **public.model_dump(mode="json"),
                    "parent_pool_sha256": parent_hash,
                    "round": number,
                    "candidates": active,
                    "diagnostics": workflow.result_for(item, active),
                },
                "schema": workflow.GroundingRefinementReply.model_json_schema(),
            }
            frame["request_sha256"] = workflow.fingerprint(frame)
            _compare(
                frame,
                workflow.read(run / "requests" / f"{task_id}.json"),
                f"Round {number} request {task_id}",
            )
            if task["request_sha256"] != frame["request_sha256"]:
                raise ReplayError("Recorded task request hash differs from recomputed request")
            envelope = workflow.read(_safe_file(run, task["receipt"]))
            if (
                set(envelope) != {"request_sha256", "provider", "model", "settings", "response"}
                or envelope["request_sha256"] != frame["request_sha256"]
                or not isinstance(envelope["response"], dict)
                or any(
                    not isinstance(envelope.get(key), str) or not envelope[key].strip()
                    for key in ("provider", "model", "settings")
                )
            ):
                raise ReplayError("Raw response envelope is not a bound first-response receipt")
            try:
                updated, log = workflow.apply_updates(
                    public, pool[item], envelope["response"], parent_hash, number
                )
                canonical = workflow.GroundingRefinementReply.model_validate(
                    envelope["response"]
                ).model_dump(mode="json")
            except ValueError as error:
                errors[item] = str(error)
                expected_status = "REJECTED"
                rejected += 1
            else:
                _compare(
                    canonical,
                    workflow.read(run / "validated" / f"{task_id}.json"),
                    f"Round {number} canonical reply {task_id}",
                )
                new_pool[item] = updated
                changes[item] = log
                expected_status = "ACCEPTED"
                accepted += 1
                accepted_ids.add(task_id)
            if task["status"] != expected_status:
                raise ReplayError(f"Round {number} task {task_id} has an incorrect processing status")

        results = []
        for item in sorted(inputs):
            result = workflow.result_for(item, new_pool[item])
            result["refinement_error"] = errors.get(item)
            result["hypothesis_updates"] = changes.get(item, [])
            results.append(result)
        pool_path = f"pools/stage-{number}.json"
        _compare(new_pool, workflow.read(run / pool_path), f"Round {number} pool")
        frozen = {
            "protocol": workflow.PROTOCOL,
            "stage": number,
            "code_sha256": state["code_sha256"],
            "inputs_sha256": state["inputs_sha256"],
            "parent_pool_sha256": parent_hash,
            "pool_sha256": workflow.fingerprint(new_pool),
            "attempts_sha256": workflow.fingerprint(
                {
                    task_id: task
                    for task_id, task in state["tasks"].items()
                    if task["round"] <= number
                }
            ),
            "items": results,
            "qualification": ROUND_QUALIFICATION,
        }
        freeze_path = f"stages/stage-{number}.json"
        expected_history = {
            "stage": number,
            "label": f"After refinement {number}",
            "kind": "grounding_refinement",
            "path": freeze_path,
            "sha256": hashlib.sha256(_safe_file(run, freeze_path).read_bytes()).hexdigest(),
            "new_replies": len(tasks),
        }
        _compare(expected_history, entry, f"Round {number} history entry")
        _compare(
            frozen, workflow.read(run / freeze_path), f"Round {number} frozen results"
        )
        stages.append({**entry, "freeze": frozen})
        round_reports.append(
            {
                "round": number,
                "items": len(results),
                "first_responses": len(tasks),
                "accepted_replies": accepted,
                "rejected_replies": rejected,
                "applied_updates": sum(
                    change.get("applied", False) for item_changes in changes.values()
                    for change in item_changes
                ),
                "answers": dict(Counter(result["answer"] for result in results)),
                "statuses": dict(Counter(result["status"] for result in results)),
                "pool_sha256": workflow.fingerprint(new_pool),
                "frozen_sha256": entry["sha256"],
                "canonical_request_reply_pool_and_result_match": True,
            }
        )
        pool = new_pool

    expected_pool_path = (
        "pools/before-grounding.json" if completed == 1 else f"pools/stage-{completed}.json"
    )
    if state["pool"] != expected_pool_path:
        raise ReplayError("Current pool path is not the final completed stage")
    _compare(pool, current_pool, "Final current pool")
    if workflow.fingerprint(pool) != state["pool_sha256"]:
        raise ReplayError("Final recomputed pool hash differs from state")
    cached = {path.stem for path in (run / "validated").glob("*.json")}
    if cached != accepted_ids:
        raise ReplayError("Canonical reply cache has missing or unrecorded entries")
    return {
        "protocol": PROTOCOL,
        "verified": True,
        "cohort_items": len(inputs),
        "completed_refinement_round": completed,
        "maximum_refinements": maximum,
        "registered_budget_exhausted": completed == maximum,
        "grounding_rounds_reexecuted": len(round_reports),
        "first_responses_reexecuted": sum(row["first_responses"] for row in round_reports),
        "comparison": "exact canonical JSON; no diagnostic fields removed",
        "normalizations": [],
        "initial_pool_and_diagnostics_match": True,
        "imported_history": imported_reports,
        "rounds": round_reports,
        "qualification": (
            "The initial candidate pool and all recorded grounding rounds were reexecuted. "
            "Imported stage-0 and stage-1 freezes were checked for recorded hashes and cohort "
            "only; earlier seed generation/calibration was not regenerated. SAT witness/core "
            "differences also fail this exact replay; matching answer counts alone never pass."
        ),
    }, stages


def _worker_checked(runtime: Path, run: Path, annotations: str | None) -> dict[str, Any]:
    _verify_runtime(runtime)
    before = {"runtime": _inventory(runtime), "run": _inventory(run)}
    sys.path[:0] = [str(runtime / "backend"), str(runtime / "bench")]
    workflow = importlib.import_module("proof_refinement_measurement")
    if Path(workflow.__file__).resolve() != runtime / "bench/proof_refinement_measurement.py":
        raise ReplayError("Historical controller did not load from the verified runtime")
    result, stages = _audit(workflow, run)
    after = {"runtime": _inventory(runtime), "run": _inventory(run)}
    _compare(before, after, "Read-only input inventory")
    result["source_and_checkpoint_unchanged"] = True
    result["input_inventory"] = after
    result["bytecode_policy"] = "empty isolated cache prefix; bytecode writes disabled"
    result["annotations_read"] = False
    if annotations is not None:
        # This is deliberately the first evaluator-content access.
        progress = importlib.import_module("solver_first_progress")
        annotation_path = Path(annotations)
        data = workflow.read(annotation_path)
        result["scores"] = progress.measure(stages, data)
        result["annotations_sha256"] = hashlib.sha256(annotation_path.read_bytes()).hexdigest()
        result["annotations_read"] = True
    return result


def _worker(runtime: Path, run: Path, annotations: str | None) -> dict[str, Any]:
    # -B prevents writes but still permits reading a valid cached .pyc. An empty
    # prefix ensures the verified historical .py sources are actually executed,
    # including when the private worker is invoked directly.
    with tempfile.TemporaryDirectory(prefix="policyproof-replay-bytecode-") as cache:
        previous_prefix = sys.pycache_prefix
        sys.pycache_prefix = cache
        sys.dont_write_bytecode = True
        try:
            return _worker_checked(runtime, run, annotations)
        finally:
            sys.pycache_prefix = previous_prefix


def run_replay(
    runtime: Path,
    run: Path,
    report: Path,
    *,
    annotations: Path | None = None,
) -> dict[str, Any]:
    """Write one new report after an isolated, read-only, exact historical replay."""
    runtime, run, report = runtime.resolve(), run.resolve(), report.resolve()
    if runtime.is_relative_to(run) or run.is_relative_to(runtime):
        raise ReplayError("Historical runtime and checkpoint must be separate directories")
    if any(report.is_relative_to(root) for root in (runtime, run, ROOT)):
        raise ReplayError("Report must be outside the source, runtime and checkpoint directories")
    if report.exists():
        raise ReplayError("Report already exists; use a new output path")
    if annotations is not None:
        annotations = annotations.resolve()
        if annotations.is_relative_to(run) or annotations.is_relative_to(runtime):
            raise ReplayError("Keep evaluator annotations outside the inputs verified before scoring")
    _verify_runtime(runtime)
    before = {"runtime": _inventory(runtime), "run": _inventory(run)}
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    with tempfile.TemporaryDirectory(prefix="policyproof-replay-launch-") as cache:
        command = [
            sys.executable, "-B", "-X", f"pycache_prefix={cache}",
            str(Path(__file__).resolve()),
            "--_worker", "--runtime", str(runtime), "--run", str(run),
        ]
        if annotations is not None:
            command.extend(["--annotations", str(annotations)])
        completed = subprocess.run(command, text=True, capture_output=True, env=env, check=False)
    after = {"runtime": _inventory(runtime), "run": _inventory(run)}
    _compare(before, after, "Read-only input inventory")
    if completed.returncode:
        raise ReplayError(
            "Historical replay failed: " + (completed.stderr.strip() or completed.stdout.strip())
        )
    result = json.loads(completed.stdout)
    if result.get("verified") is not True or result.get("protocol") != PROTOCOL:
        raise ReplayError("Worker did not return a successful historical replay")
    _compare(after, result["input_inventory"], "Worker input inventory")
    result.update(runtime=str(runtime), run=str(run), runtime_profile=PROFILE)
    report.parent.mkdir(parents=True, exist_ok=True)
    with report.open("x", encoding="utf-8") as stream:
        stream.write(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", type=Path, required=True)
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--report", type=Path)
    parser.add_argument("--annotations", type=Path)
    parser.add_argument("--_worker", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    try:
        if args._worker:
            if args.report is not None:
                raise ReplayError("Worker cannot write a report")
            runtime, run = args.runtime.resolve(), args.run.resolve()
            if args.annotations is not None and any(
                args.annotations.resolve().is_relative_to(root) for root in (runtime, run)
            ):
                raise ReplayError("Keep annotations outside the runtime and checkpoint")
            result = _worker(runtime, run, str(args.annotations) if args.annotations else None)
            print(json.dumps(result, ensure_ascii=False))
        else:
            if args.report is None:
                parser.error("--report is required")
            result = run_replay(
                args.runtime, args.run, args.report, annotations=args.annotations
            )
            print(
                json.dumps(
                    {
                        key: result[key]
                        for key in (
                            "verified", "cohort_items", "grounding_rounds_reexecuted",
                            "first_responses_reexecuted", "annotations_read",
                            "source_and_checkpoint_unchanged",
                        )
                    },
                    indent=2,
                )
            )
    except (ValueError, OSError, KeyError, TypeError) as error:
        print(f"{type(error).__name__}: {error}", file=sys.stderr)
        raise SystemExit(2) from error


if __name__ == "__main__":
    main()
