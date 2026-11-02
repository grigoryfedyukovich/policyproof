#!/usr/bin/env python3
"""Reexecute a frozen solver-first run on a temporary copy, without evaluator access.

The registered native controller checks source, inputs and raw first receipts.
Its advance operation then recomputes results on a copy only. Request frames are
also reconstructed from the original public inputs and seeds. Every diagnostic,
including SAT witnesses and cores, must match exactly. No model is called and
neither the original checkpoint nor its source runtime is modified.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PROTOCOL = "policyproof-solver-first-replay-v1"
DEFAULT_PROFILE = "grounded-034"
FREEZE_QUALIFICATION = (
    "Provisional formula experiment; never a strict source-faithfulness measurement"
)


class ReplayError(ValueError):
    """A frozen run differs from its recorded inputs or native reexecution."""


def _canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _read(path: Path) -> Any:
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ReplayError(f"Duplicate JSON key in {path.name}: {key}")
            result[key] = value
        return result

    def invalid(value):
        raise ReplayError(f"Non-JSON numeric constant in {path.name}: {value}")

    return json.loads(path.read_bytes(), object_pairs_hook=pairs, parse_constant=invalid)


def _compare(expected: Any, actual: Any, label: str) -> None:
    if _canonical(expected) != _canonical(actual):
        raise ReplayError(f"{label} differs; exact canonical JSON comparison failed")


def _path(path: Path) -> Path:
    path = Path(os.path.abspath(path))
    if any(part.is_symlink() for part in (path, *path.parents)):
        raise ReplayError(f"Symlink paths are not accepted: {path}")
    return path


def _inventory(root: Path) -> dict[str, Any]:
    if not root.is_dir():
        raise ReplayError(f"Directory does not exist: {root}")
    rows = []
    for path in sorted(root.rglob("*")):
        if path.is_symlink() or not (path.is_dir() or path.is_file()):
            raise ReplayError(f"Non-regular immutable input: {path}")
        if path.is_file():
            data = path.read_bytes()
            rows.append(
                {
                    "path": path.relative_to(root).as_posix(),
                    "size": len(data),
                    "sha256": hashlib.sha256(data).hexdigest(),
                }
            )
    return {"files": len(rows), "sha256": hashlib.sha256(_canonical(rows).encode()).hexdigest()}


def _safe_file(root: Path, relative: str) -> Path:
    if not isinstance(relative, str):
        raise ReplayError("Journal paths must be strings")
    part = Path(relative)
    if part.is_absolute() or ".." in part.parts or not part.parts:
        raise ReplayError(f"Unsafe journal path: {relative}")
    path = _path(root / part)
    if not path.is_relative_to(root) or not path.is_file():
        raise ReplayError(f"Missing or escaping journal file: {relative}")
    return path


def _preflight(run: Path, snapshot: bool) -> tuple[dict[str, Any], dict[str, Any]]:
    state = _read(run / "state.json")
    freeze = _read(run / ("snapshot-freeze.json" if snapshot else "decision-freeze.json"))
    for item, entry in state["items"].items():
        if not isinstance(item, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", item):
            raise ReplayError("Unsafe item identifier")
        _safe_file(run, f"diagnostics/{item}.json")
        if "task" in entry and entry["task"] != f"i_{item}-sat-calibration-0":
            raise ReplayError("Item points to a different native task")
    for tid, task in state["tasks"].items():
        item = task["item"]
        if item not in state["items"] or tid != f"i_{item}-sat-calibration-0":
            raise ReplayError("Native task ID does not match its item")
        if state["items"][item].get("task") != tid or task["phase"] != "sat_calibration":
            raise ReplayError("Task is not the item's issued calibration")
        _safe_file(run, f"requests/{tid}.json")
        expected = {"phase", "item", "request_sha256", "status"}
        if "receipt" in task:
            expected |= {"receipt", "archive_sha256"}
            if task["receipt"] != f"receipts/{tid}.json":
                raise ReplayError("Unexpected canonical receipt path")
            _safe_file(run, task["receipt"])
            digest = task["archive_sha256"]
            if not isinstance(digest, str) or not re.fullmatch(r"[a-f0-9]{64}", digest):
                raise ReplayError("Invalid returned archive digest")
            _safe_file(run, f"returned/{digest}.zip")
            if task["status"] not in {"ACCEPTED", "REJECTED"}:
                raise ReplayError("Frozen first response has not been processed")
        elif not snapshot or task["status"] != "PENDING":
            raise ReplayError("Final replay requires every issued first response")
        if set(task) != expected:
            raise ReplayError("Unexpected task fields in native journal")
    request_ids = {p.stem for p in (run / "requests").glob("*.json")}
    if request_ids != set(state["tasks"]):
        raise ReplayError("Request files differ from the task journal")
    return state, freeze


def _audit(workflow: Any, run: Path, snapshot: bool) -> dict[str, Any]:
    recorded_state, frozen = _preflight(run, snapshot)
    state, inputs = workflow.load(run)
    _compare(recorded_state, state, "Strictly parsed state")
    workflow.verify_receipts(run, state)
    if (
        frozen.get("protocol") != workflow.PROTOCOL
        or frozen.get("code_sha256") != state["code_sha256"]
        or frozen.get("inputs_sha256") != state["inputs_sha256"]
        or frozen.get("attempts_sha256") != workflow.fingerprint(state["tasks"])
        or frozen.get("snapshot") is not snapshot
    ):
        raise ReplayError("Freeze differs from source, inputs, attempts or selected snapshot")
    if (
        len(frozen["items"]) != len(inputs)
        or {row["id"] for row in frozen["items"]} != set(inputs)
        or state.get("budget") != {"calibration_replies_per_item": 1}
    ):
        raise ReplayError("Frozen cohort or registered native budget differs")
    expected_cache = {tid for tid, task in state["tasks"].items() if task["status"] == "ACCEPTED"}
    actual_cache = {p.stem for p in (run / "validated").glob("*.json")}
    if actual_cache != expected_cache:
        raise ReplayError("Canonical response cache has missing or unrecorded entries")
    for row in frozen["items"]:
        item = row["id"]
        _compare(row, _read(run / "diagnostics" / f"{item}.json"), f"Frozen diagnostic {item}")
        if any(row[key] != state["items"][item][key] for key in ("status", "answer", "calibrated")):
            raise ReplayError(f"Frozen result differs from item state: {item}")
    for _tid, task in state["tasks"].items():
        if "receipt" not in task:
            continue
        envelope = _read(run / task["receipt"])
        if (
            set(envelope) != {"request_sha256", "provider", "model", "settings", "response"}
            or envelope["request_sha256"] != task["request_sha256"]
            or not isinstance(envelope["response"], dict)
            or any(
                not isinstance(envelope[key], str) or not envelope[key].strip()
                for key in ("provider", "model", "settings")
            )
        ):
            raise ReplayError("First response envelope is not bound to its issued request")

    with tempfile.TemporaryDirectory(prefix="policyproof-solver-copy-") as temporary:
        temporary = Path(temporary)
        copied = temporary / "run"
        shutil.copytree(run, copied)
        workflow.advance(copied)  # The original run is never advanced or repaired.
        recomputed_state, _ = workflow.load(copied)
        _compare(state, recomputed_state, "Recomputed task/item state")
        recomputed = [_read(copied / "diagnostics" / f"{item}.json") for item in sorted(inputs)]
        _compare(frozen["items"], recomputed, "Recomputed frozen diagnostics")
        _compare(
            _read(run / "status.json"), _read(copied / "status.json"), "Recomputed status summary"
        )
        for tid in sorted(expected_cache):
            _compare(
                _read(run / "validated" / f"{tid}.json"),
                _read(copied / "validated" / f"{tid}.json"),
                f"Recomputed canonical response {tid}",
            )
        expected_freeze = {
            "protocol": workflow.PROTOCOL,
            "code_sha256": recomputed_state["code_sha256"],
            "inputs_sha256": recomputed_state["inputs_sha256"],
            "attempts_sha256": workflow.fingerprint(recomputed_state["tasks"]),
            "snapshot": snapshot,
            "qualification": FREEZE_QUALIFICATION,
            "items": recomputed,
        }
        _compare(frozen, expected_freeze, "Recomputed complete freeze")

        # Native prepare/export reconstructs what the model was actually asked,
        # including seed diagnostics. A rehashed but invented request must fail.
        prepared = temporary / "prepared"
        workflow.prepare(run / "inputs.json", prepared)
        if state["tasks"]:
            workflow.export_pack(prepared, temporary / "issued.zip", scope="all")
            for tid in state["tasks"]:
                _compare(
                    _read(run / "requests" / f"{tid}.json"),
                    _read(prepared / "requests" / f"{tid}.json"),
                    f"Reconstructed native request {tid}",
                )
    return {
        "protocol": PROTOCOL,
        "verified": True,
        "cohort_items": len(inputs),
        "snapshot": snapshot,
        "first_responses_reexecuted": sum("receipt" in task for task in state["tasks"].values()),
        "accepted_replies": len(expected_cache),
        "rejected_replies": sum(task["status"] == "REJECTED" for task in state["tasks"].values()),
        "pending_tasks": sum("receipt" not in task for task in state["tasks"].values()),
        "requests_reconstructed": len(state["tasks"]),
        "answers": dict(Counter(row["answer"] for row in frozen["items"])),
        "statuses": dict(Counter(row["status"] for row in frozen["items"])),
        "frozen_sha256": hashlib.sha256(
            (run / ("snapshot-freeze.json" if snapshot else "decision-freeze.json")).read_bytes()
        ).hexdigest(),
        "comparison": "exact canonical JSON; no diagnostic fields removed",
        "normalizations": [],
        "annotations_read": False,
        "model_calls": 0,
        "qualification": (
            "Native formulas, requests, first responses, diagnostics and frozen decisions were "
            "reexecuted on a temporary copy. No fresh model generation or source-faithfulness "
            "certification is claimed. SAT witness/core differences fail this exact replay."
        ),
    }


def _worker(runtime: Path, run: Path, profile: str, snapshot: bool) -> dict[str, Any]:
    # -B alone still reads valid .pyc files. A new empty prefix also prevents
    # substituted cached code from bypassing verified .py source inventories.
    with tempfile.TemporaryDirectory(prefix="policyproof-solver-bytecode-") as cache:
        sys.pycache_prefix = cache
        sys.dont_write_bytecode = True
        sys.path.insert(0, str(ROOT / "bench"))
        profiles = importlib.import_module("policyproof_profiles")
        if Path(profiles.__file__).resolve() != ROOT / "bench/policyproof_profiles.py":
            raise ReplayError("Profile verifier came from a different source checkout")
        verified = profiles.verify_runtime(profile, runtime, repo_root=ROOT)
        if "bench/solver_first_measurement.py" not in verified["commands"].values():
            raise ReplayError("Selected profile does not expose the native solver-first controller")
        before = {"runtime": _inventory(runtime), "run": _inventory(run)}
        sys.path[:0] = [str(runtime / "backend"), str(runtime / "bench")]
        workflow = importlib.import_module("solver_first_measurement")
        if Path(workflow.__file__).resolve() != runtime / "bench/solver_first_measurement.py":
            raise ReplayError("Native controller did not load from the verified source runtime")
        result = _audit(workflow, run, snapshot)
        after = {"runtime": _inventory(runtime), "run": _inventory(run)}
        _compare(before, after, "Read-only source/checkpoint inventory")
        result.update(
            input_inventory=after,
            source_and_checkpoint_unchanged=True,
            runtime_source_inventory_sha256=verified["inventory_sha256"],
            bytecode_policy="empty isolated cache prefix; bytecode writes disabled",
        )
        return result


def run_replay(
    runtime: Path,
    run: Path,
    report: Path,
    *,
    profile: str = DEFAULT_PROFILE,
    snapshot: bool = False,
) -> dict[str, Any]:
    """Write an exclusive new report after isolated, read-only native reexecution."""
    runtime, run, report = map(_path, (runtime, run, report))
    if runtime.is_relative_to(run) or run.is_relative_to(runtime):
        raise ReplayError("Runtime and checkpoint must be separate directories")
    if any(report.is_relative_to(root) for root in (ROOT, runtime, run)):
        raise ReplayError("Report must be outside the source, runtime and checkpoint")
    if report.exists():
        raise ReplayError("Report already exists; choose a new output path")
    before = {"runtime": _inventory(runtime), "run": _inventory(run)}
    with tempfile.TemporaryDirectory(prefix="policyproof-solver-launch-") as cache:
        command = [
            sys.executable,
            "-B",
            "-X",
            f"pycache_prefix={cache}",
            str(Path(__file__).resolve()),
            "--_worker",
            "--runtime",
            str(runtime),
            "--run",
            str(run),
            "--profile",
            profile,
        ]
        if snapshot:
            command.append("--snapshot")
        completed = subprocess.run(
            command,
            text=True,
            capture_output=True,
            check=False,
            env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"),
        )
    after = {"runtime": _inventory(runtime), "run": _inventory(run)}
    _compare(before, after, "Read-only source/checkpoint inventory")
    if completed.returncode:
        raise ReplayError(
            "Solver-first replay failed: " + (completed.stderr.strip() or completed.stdout.strip())
        )
    result = json.loads(completed.stdout)
    if result.get("verified") is not True or result.get("protocol") != PROTOCOL:
        raise ReplayError("Worker did not return a successful solver-first replay")
    _compare(after, result["input_inventory"], "Worker input inventory")
    result.update(runtime=str(runtime), run=str(run), runtime_profile=profile)
    report.parent.mkdir(parents=True, exist_ok=True)
    with report.open("x", encoding="utf-8") as stream:
        stream.write(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", required=True, type=Path)
    parser.add_argument("--run", required=True, type=Path)
    parser.add_argument("--report", type=Path)
    parser.add_argument("--profile", default=DEFAULT_PROFILE)
    parser.add_argument("--snapshot", action="store_true")
    parser.add_argument("--_worker", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    try:
        if args._worker:
            if args.report is not None:
                raise ReplayError("Worker cannot write a report")
            result = _worker(_path(args.runtime), _path(args.run), args.profile, args.snapshot)
            print(json.dumps(result, ensure_ascii=False))
        else:
            if args.report is None:
                parser.error("--report is required")
            result = run_replay(
                args.runtime, args.run, args.report, profile=args.profile, snapshot=args.snapshot
            )
            print(
                json.dumps(
                    {
                        key: result[key]
                        for key in (
                            "verified",
                            "cohort_items",
                            "first_responses_reexecuted",
                            "requests_reconstructed",
                            "annotations_read",
                            "source_and_checkpoint_unchanged",
                        )
                    },
                    indent=2,
                )
            )
    except (ValueError, OSError, KeyError, TypeError) as exc:
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        raise SystemExit(2) from exc


if __name__ == "__main__":
    main()
