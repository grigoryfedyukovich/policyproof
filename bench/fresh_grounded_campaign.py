#!/usr/bin/env python3
"""Offline fresh generation plus bounded native grounded-034 refinements.

No model, model API, scorer, annotations, or evaluator is invoked. Initialize a
new campaign, export its current stage, and have an isolated worker write each
job's complete response.json envelope exactly once. Collect only after every
issued job has returned. The first bytes are archived, including invalid replies.

Stage 0 is a real completed empty-seed solver-first generation, not an empty
snapshot. Stage 1 is a separate seeded solver-first calibration. Their exact
completed freezes become the native grounded controller's actual stages 0 and 1;
rounds 2 through max_rounds follow without changing historical source or prompts.
Thus the default is one initial generation and three refinements. The initial
generation reuses the native prompt, which calls its slot a calibration.

Every native operation runs in a verified, isolated profile subprocess. Closed
stage files and first responses are pinned by hashes. The all pool keeps distinct
validated formulas from both earlier stages; latest selects the latest valid
formula per item. Both modes preserve every attempt and all earlier files.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import re
import sys
import zipfile
from contextlib import contextmanager
from pathlib import Path
from typing import Any

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bench import policyproof_profiles as profiles
from bench import solver_first_replay

ROOT = Path(__file__).resolve().parents[1]
PROFILE = "grounded-034"
FORMAT = "policyproof-fresh-grounded-campaign-v1"
PUBLIC_FIELDS = {"id", "policy_text", "question", "scenario", "candidates"}
ENVELOPE_FIELDS = {"request_sha256", "provider", "model", "settings", "response"}
OPERATOR_SOURCES = {
    "fresh_grounded_campaign.py",
    "policyproof_profiles.py",
    "solver_first_replay.py",
}


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _canonical(value: Any) -> bytes:
    return json.dumps(
        value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")


def _decode(data: bytes) -> Any:
    def pairs(values):
        result = {}
        for key, value in values:
            if key in result:
                raise ValueError(f"Duplicate JSON key: {key}")
            result[key] = value
        return result

    def invalid_constant(value):
        raise ValueError(f"Invalid JSON constant: {value}")

    return json.loads(data, object_pairs_hook=pairs, parse_constant=invalid_constant)


def _read(path: Path) -> Any:
    return _decode(path.read_bytes())


def _no_symlinks(path: Path) -> None:
    for item in (path, *path.parents):
        if item.is_symlink():
            raise ValueError(f"Symlink paths are not accepted: {item}")


def _path(out: Path, relative: str) -> Path:
    if (
        not isinstance(relative, str)
        or not relative
        or "\\" in relative
        or Path(relative).is_absolute()
        or any(part in {".", ".."} for part in relative.split("/"))
    ):
        raise ValueError(f"Unsafe campaign path: {relative!r}")
    path = out / relative
    _no_symlinks(path)
    return path


def _immutable(path: Path, data: bytes) -> None:
    _no_symlinks(path)
    if path.exists():
        if not path.is_file() or path.read_bytes() != data:
            raise ValueError(f"Immutable campaign file changed: {path}")
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as stream:
        stream.write(data)


def _json(path: Path, value: Any) -> None:
    _immutable(
        path,
        (
            json.dumps(value, sort_keys=True, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
        ).encode(),
    )


def _check_hash(out: Path, relative: str, expected: str) -> None:
    path = _path(out, relative)
    if not path.is_file() or _sha(path.read_bytes()) != expected:
        raise ValueError(f"Registered campaign bytes changed: {relative}")


def _public(rows: Any) -> list[dict]:
    if not isinstance(rows, list) or not rows:
        raise ValueError("A nonempty public cohort is required")
    ids = set()
    for row in rows:
        if not isinstance(row, dict) or set(row) != PUBLIC_FIELDS:
            raise ValueError("Only exact public input fields and empty candidates are allowed")
        item = row["id"]
        if not isinstance(item, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", item) or item in ids:
            raise ValueError("Unique safe item IDs required")
        ids.add(item)
        if row["candidates"] != []:
            raise ValueError("A fresh initial generation requires empty candidates for every item")
        for key in ("policy_text", "question", "scenario"):
            if not isinstance(row[key], str) or (key != "scenario" and not row[key]):
                raise ValueError(f"Invalid public {key} for {item}")
    return rows


def _stage_name(number: int) -> str:
    return f"stage-{number}-" + (
        "initial" if number == 0 else "calibration" if number == 1 else "grounded"
    )


def _stage(out: Path, number: int) -> Path:
    return _path(out, "stages/" + _stage_name(number))


def _run_path(out: Path, number: int) -> Path:
    return _path(
        out, "runs/" + ("initial" if number == 0 else "calibration" if number == 1 else "grounded")
    )


def _kind(number: int) -> str:
    return (
        "initial_generation"
        if number == 0
        else "calibration"
        if number == 1
        else "grounding_refinement"
    )


@contextmanager
def _lock(out: Path):
    path = _path(out, "campaign.lock")
    try:
        stream = path.open("x", encoding="utf-8")
    except FileExistsError as error:
        raise ValueError(
            "Campaign is busy or has an interrupted operation; inspect campaign.lock"
        ) from error
    try:
        with stream:
            stream.write(
                "Exclusive campaign operation; do not run another mutation concurrently.\n"
            )
        yield
    finally:
        path.unlink()


def initialize(
    inputs: Path,
    out: Path,
    *,
    max_rounds: int = 3,
    pool: str = "all",
    repo_root: Path = ROOT,
) -> dict:
    """Preregister public inputs, exact source identity, and the complete budget."""
    inputs, out, repo_root = (
        Path(inputs).absolute(),
        Path(out).absolute(),
        Path(repo_root).absolute(),
    )
    _no_symlinks(inputs)
    _no_symlinks(out)
    if out.exists():
        raise ValueError(f"Campaign output already exists: {out}")
    if out.resolve().is_relative_to(repo_root.resolve()):
        raise ValueError("Campaign output must be outside the source checkout")
    if isinstance(max_rounds, bool) or not isinstance(max_rounds, int) or not 2 <= max_rounds <= 5:
        raise ValueError("max_rounds must be an integer from 2 through 5")
    if pool not in {"all", "latest"}:
        raise ValueError("pool must be all or latest")
    raw = inputs.read_bytes()
    rows = _public(_decode(raw))
    info = profiles.profile_info(PROFILE, repo_root=repo_root)
    registration = {
        "format": FORMAT,
        "profile_id": PROFILE,
        "profile_inventory_sha256": info["inventory_sha256"],
        "profile_definition_sha256": info["profile_definition_sha256"],
        "source_manifests": info["source_manifests"],
        "operator_sources": {
            name: _sha((repo_root / "bench" / name).read_bytes())
            for name in sorted(OPERATOR_SOURCES)
        },
        "inputs_path": "public-inputs.json",
        "inputs_sha256": _sha(raw),
        "inputs_fingerprint": _sha(_canonical(rows)),
        "items": sorted(row["id"] for row in rows),
        "max_rounds": max_rounds,
        "pool": pool,
        "scope": "all",
        "sat_timeout": "unchanged native default (500 ms per probe)",
        "first_responses": "one immutable complete envelope per issued task; no repairs or retries",
        "model_reuse": "no response cache; every issued task receives its own first response",
        "pre_grounding_gate": "Independent read-only native replay of the actual stage 0 and 1 checkpoints must pass before grounded prepare",
        "qualification": "Fresh development experiment, not replay of an unavailable historical peak",
        "stages": [
            {"stage": n, "name": _stage_name(n), "kind": _kind(n), "refinement_number": n}
            for n in range(max_rounds + 1)
        ],
        "initial_prompt_note": "Stage 0 uses the unchanged native solver-first calibration prompt with empty seeds",
    }
    out.mkdir(parents=True, exist_ok=False)
    _immutable(out / "public-inputs.json", raw)
    profiles.materialize(PROFILE, out / "runtime", repo_root=repo_root)
    _json(out / "registration.json", registration)
    return status(out, repo_root=repo_root)


def _verify(out: Path, repo_root: Path) -> tuple[dict, list[dict], list[dict]]:
    _no_symlinks(out)
    for path in out.rglob("*"):
        if path.is_symlink():
            raise ValueError(f"Symlink in campaign: {path}")
    registration = _read(out / "registration.json")
    if registration.get("format") != FORMAT or registration.get("profile_id") != PROFILE:
        raise ValueError("Not a supported fresh grounded campaign")
    if set(registration["operator_sources"]) != OPERATOR_SOURCES:
        raise ValueError("Operator source inventory changed")
    for name, expected in registration["operator_sources"].items():
        if _sha((repo_root / "bench" / name).read_bytes()) != expected:
            raise ValueError(f"Registered operator source changed: {name}")
    verified = profiles.verify_runtime(PROFILE, out / "runtime", repo_root=repo_root)
    if verified["inventory_sha256"] != registration["profile_inventory_sha256"]:
        raise ValueError("Campaign runtime differs from its registered profile")
    _check_hash(out, registration["inputs_path"], registration["inputs_sha256"])
    rows = _public(_read(_path(out, registration["inputs_path"])))
    if (
        sorted(row["id"] for row in rows) != registration["items"]
        or _sha(_canonical(rows)) != registration["inputs_fingerprint"]
    ):
        raise ValueError("Public cohort differs from registration")
    closed = []
    gap = False
    for number in range(registration["max_rounds"] + 1):
        stage = _stage(out, number)
        exported = stage / "export.json"
        if exported.exists():
            value = _read(exported)
            if value["stage"] != number or value["registration_sha256"] != _sha(
                (out / "registration.json").read_bytes()
            ):
                raise ValueError("Export registration or stage changed")
            expected_predecessors = {
                str(n): _sha((_stage(out, n) / "closed.json").read_bytes()) for n in range(number)
            }
            if value["predecessors"] != expected_predecessors:
                raise ValueError("A completed predecessor stage changed")
            _check_hash(out, value["issued_path"], value["issued_sha256"])
            for task in value["tasks"].values():
                _check_hash(out, task["request_path"], task["request_bytes_sha256"])
        captured = stage / "captured.json"
        if captured.exists():
            for value in _read(captured)["responses"].values():
                _check_hash(out, value["path"], value["sha256"])
                _check_hash(out, value["worker_path"], value["sha256"])
        returned = stage / "returned.json"
        if returned.exists():
            value = _read(returned)
            _check_hash(out, value["path"], value["sha256"])
        closure = stage / "closed.json"
        if closure.exists():
            if gap:
                raise ValueError("Completed campaign stages must be contiguous")
            value = _read(closure)
            if value["stage"] != number:
                raise ValueError("Closed stage identity changed")
            for relative, expected in value["sealed_files"].items():
                _check_hash(out, relative, expected)
            closed.append(value)
        else:
            gap = True
    for number in (0, 1):
        binding = out / "audits" / f"stage-{number}-binding.json"
        if binding.exists():
            audit = _read(binding)
            if audit["closed_sha256"] != _sha((_stage(out, number) / "closed.json").read_bytes()):
                raise ValueError("Independently replayed predecessor stage changed")
            _check_hash(out, audit["report_path"], audit["report_sha256"])
    return registration, rows, closed


def _execute(out: Path, repo_root: Path, number: int, action: str, extra: list[str] = ()) -> None:
    command = "solver-first" if number < 2 else "controller"
    native_args = ["--action", action, "--out", str(_run_path(out, number)), *extra]
    name = _stage_name(number) + "-" + action
    plan = out / "receipts" / (name + "-operation.json")
    _json(plan, {"command": command, "native_args": native_args})
    receipt = out / "receipts" / (name + ".json")
    if receipt.exists():
        existing = _read(receipt)
        if existing.get("returncode") != 0 or existing.get("command") != command:
            raise ValueError(
                f"An earlier native operation failed; first evidence retained: {receipt}"
            )
        return
    code = profiles.run_profile(
        PROFILE, out / "runtime", native_args, command=command, receipt=receipt, repo_root=repo_root
    )
    if code:
        raise ValueError(f"Native {name} failed with exit code {code}; see {receipt}")


def _formula_candidates(out: Path, stage_number: int) -> dict[str, list[dict]]:
    run = _run_path(out, stage_number)
    state = _read(run / "state.json")
    result = {item: [] for item in state["items"]}
    for task_id, task in state["tasks"].items():
        if task["status"] != "ACCEPTED":
            continue
        formula = _read(run / "validated" / (task_id + ".json"))
        result[task["item"]].append(
            {
                "candidate_id": f"stage{stage_number}--{task_id}",
                "formula": formula,
                "origin": {
                    "records": [
                        {
                            "stage": stage_number,
                            "task_id": task_id,
                            "request_sha256": task["request_sha256"],
                            "receipt_sha256": _sha((run / task["receipt"]).read_bytes()),
                        }
                    ]
                },
            }
        )
    return result


def _pool(out: Path, mode: str) -> dict[str, list[dict]]:
    initial = _formula_candidates(out, 0)
    calibrated = _formula_candidates(out, 1)
    result = {}
    for item in initial:
        all_candidates = initial[item] + calibrated[item]
        if mode == "latest":
            result[item] = all_candidates[-1:]
            continue
        unique = {}
        for candidate in all_candidates:
            key = _sha(_canonical(candidate["formula"]))
            if key in unique:
                unique[key]["origin"]["records"].extend(candidate["origin"]["records"])
            else:
                unique[key] = copy.deepcopy(candidate)
        result[item] = list(unique.values())
    return result


def _grounding_gate(out: Path) -> None:
    """Recompute both actual predecessor stages before accepting their history."""
    for number in (0, 1):
        report = out / "audits" / f"stage-{number}-solver-first-replay.json"
        binding = out / "audits" / f"stage-{number}-binding.json"
        closed_sha = _sha((_stage(out, number) / "closed.json").read_bytes())
        if binding.exists():
            value = _read(binding)
            if value["closed_sha256"] != closed_sha:
                raise ValueError("Independently replayed predecessor stage changed")
            _check_hash(out, value["report_path"], value["report_sha256"])
            continue
        # An orphan report is not silently trusted or overwritten after interruption.
        result = solver_first_replay.run_replay(
            out / "runtime", _run_path(out, number), report, profile=PROFILE
        )
        if result.get("verified") is not True:
            raise ValueError("Independent solver-first replay did not verify the predecessor")
        _json(
            binding,
            {
                "stage": number,
                "closed_sha256": closed_sha,
                "report_path": report.relative_to(out).as_posix(),
                "report_sha256": _sha(report.read_bytes()),
            },
        )


def _prepare(out: Path, repo_root: Path, number: int, registration: dict, rows: list[dict]) -> None:
    if number == 0:
        _execute(out, repo_root, number, "prepare", ["--input", str(out / "public-inputs.json")])
    elif number == 1:
        candidates = _formula_candidates(out, 0)
        inputs = out / "inputs/calibration.json"
        _json(inputs, [{**row, "candidates": candidates[row["id"]]} for row in rows])
        _execute(out, repo_root, number, "prepare", ["--input", str(inputs)])
    elif number == 2:
        _grounding_gate(out)
        candidates = _pool(out, registration["pool"])
        inputs, history_path = out / "inputs/grounding.json", out / "inputs/history.json"
        _json(inputs, [{**row, "candidates": candidates[row["id"]]} for row in rows])
        history = []
        for n in (0, 1):
            closed = _read(_stage(out, n) / "closed.json")
            history.append(
                {
                    "stage": n,
                    "kind": _kind(n),
                    "label": "Initial fresh generation"
                    if n == 0
                    else "After refinement 1 (calibration)",
                    "new_replies": closed["responses"],
                    "source_path": str(_path(out, closed["freeze_path"])),
                    "sha256": closed["freeze_sha256"],
                }
            )
        _json(history_path, history)
        _execute(
            out,
            repo_root,
            number,
            "prepare",
            [
                "--input",
                str(inputs),
                "--history",
                str(history_path),
                "--max-rounds",
                str(registration["max_rounds"]),
            ],
        )


def export(out: Path, *, repo_root: Path = ROOT) -> dict:
    """Export one next stage, or return its already issued immutable job index."""
    out, repo_root = Path(out).absolute(), Path(repo_root).absolute()
    with _lock(out):
        registration, rows, closed = _verify(out, repo_root)
        number = len(closed)
        if number > registration["max_rounds"]:
            raise ValueError("Campaign completed its registered refinement budget")
        stage = _stage(out, number)
        if (stage / "export.json").exists():
            return _read(stage / "export.json")
        if (out / "terminal.json").exists():
            raise ValueError(
                "Campaign stopped with no active hypotheses; no synthetic rounds are created"
            )
        _prepare(out, repo_root, number, registration, rows)
        if number >= 2:
            state = _read(_run_path(out, number) / "state.json")
            current = _read(_run_path(out, number) / state["pool"])
            if not any(
                c.get("active", True) for candidates in current.values() for c in candidates
            ):
                _json(
                    out / "terminal.json",
                    {"reason": "no-active-hypotheses", "last_completed_stage": number - 1},
                )
                return {
                    "stopped": True,
                    "reason": "no-active-hypotheses",
                    "last_completed_stage": number - 1,
                }
        archive = stage / "issued.zip"
        _execute(
            out,
            repo_root,
            number,
            "export",
            ["--archive", str(archive), *(["--scope", "all"] if number < 2 else [])],
        )
        tasks = {}
        with zipfile.ZipFile(archive) as pack:
            manifest = _decode(pack.read("manifest.json"))
            for task_id, task in manifest["tasks"].items():
                if not re.fullmatch(r"[A-Za-z0-9_-]+", task_id):
                    raise ValueError("Unsafe native task ID")
                raw = pack.read(f"tasks/{task_id}/request.json")
                frame = _decode(raw)
                if frame["request_sha256"] != task["request_sha256"]:
                    raise ValueError("Native frame and task request bindings differ")
                directory = "jobs/" + _stage_name(number) + "/" + task_id
                request_path = directory + "/request.json"
                _immutable(_path(out, request_path), raw)
                tasks[task_id] = {
                    "item": task["item"],
                    "request_path": request_path,
                    "response_path": directory + "/response.json",
                    "request_sha256": task["request_sha256"],
                    "request_bytes_sha256": _sha(raw),
                }
        item_ids = [task["item"] for task in tasks.values()]
        if len(item_ids) != len(set(item_ids)) or not set(item_ids) <= set(registration["items"]):
            raise ValueError("Native export changed the public cohort")
        if number < 2 and set(item_ids) != set(registration["items"]):
            raise ValueError("Every public item must receive its initial and calibration request")
        value = {
            "stage": number,
            "kind": _kind(number),
            "registration_sha256": _sha((out / "registration.json").read_bytes()),
            "predecessors": {
                str(n): _sha((_stage(out, n) / "closed.json").read_bytes()) for n in range(number)
            },
            "issued_path": archive.relative_to(out).as_posix(),
            "issued_sha256": _sha(archive.read_bytes()),
            "export_id": manifest["export_id"],
            "tasks": tasks,
        }
        _json(stage / "export.json", value)
        return value


def _capture(out: Path, number: int, issued: dict) -> dict:
    stage = _stage(out, number)
    record = stage / "captured.json"
    if record.exists():
        return _read(record)
    missing = [
        task_id
        for task_id, task in issued["tasks"].items()
        if not _path(out, task["response_path"]).is_file()
    ]
    if missing:
        raise ValueError(
            f"All issued tasks must return before collection; missing {len(missing)}: {missing[:5]}"
        )
    responses = {}
    errors = {}
    for task_id, task in issued["tasks"].items():
        raw = _path(out, task["response_path"]).read_bytes()
        saved = stage / "first-responses" / (task_id + ".json")
        _immutable(saved, raw)
        responses[task_id] = {
            "path": saved.relative_to(out).as_posix(),
            "worker_path": task["response_path"],
            "sha256": _sha(raw),
        }
        try:
            envelope = _decode(raw)
            if not isinstance(envelope, dict) or set(envelope) != ENVELOPE_FIELDS:
                raise ValueError("A complete native response envelope is required")
            if envelope["request_sha256"] != task["request_sha256"]:
                raise ValueError("Response is bound to a different request")
            if not isinstance(envelope["response"], dict) or any(
                not isinstance(envelope[key], str) or not envelope[key].strip()
                for key in ("provider", "model", "settings")
            ):
                raise ValueError("Object response and nonempty actual metadata are required")
        except (ValueError, TypeError, UnicodeError) as error:
            errors[task_id] = str(error)
    value = {"stage": number, "responses": responses, "transport_errors": errors}
    _json(record, value)
    return value


def _returned(out: Path, number: int, issued: dict, captured: dict) -> Path:
    stage = _stage(out, number)
    returned = stage / "returned.zip"
    record = stage / "returned.json"
    if record.exists():
        value = _read(record)
        _check_hash(out, value["path"], value["sha256"])
        return returned
    if returned.exists():
        raise ValueError("Unregistered returned archive exists; inspect interrupted collection")
    with zipfile.ZipFile(_path(out, issued["issued_path"])) as original:
        with zipfile.ZipFile(returned, "x", zipfile.ZIP_DEFLATED) as packed:
            for member in original.infolist():
                data = original.read(member.filename)
                if member.filename.endswith("/response.json"):
                    task_id = member.filename.split("/")[1]
                    data = _path(out, captured["responses"][task_id]["path"]).read_bytes()
                packed.writestr(member, data)
    _json(
        record,
        {"path": returned.relative_to(out).as_posix(), "sha256": _sha(returned.read_bytes())},
    )
    return returned


def _seal(out: Path, number: int, max_rounds: int) -> dict[str, str]:
    paths = []
    for directory in (
        _stage(out, number),
        _run_path(out, number),
        out / "jobs" / _stage_name(number),
    ):
        paths.extend(path for path in directory.rglob("*") if path.is_file())
    paths.extend((out / "receipts").glob(_stage_name(number) + "-*.json"))
    if number > 0:
        paths.append(out / ("inputs/calibration.json" if number == 1 else "inputs/grounding.json"))
    if number >= 2:
        paths.append(out / "inputs/history.json")
        paths.extend((out / "audits").glob("*.json"))
    sealed = {}
    for path in sorted(set(paths)):
        _no_symlinks(path)
        if path == _stage(out, number) / "closed.json":
            continue
        if number >= 2 and number < max_rounds and path == _run_path(out, number) / "state.json":
            continue  # The native grounded journal appends the next round to this state.
        sealed[path.relative_to(out).as_posix()] = _sha(path.read_bytes())
    return sealed


def collect(out: Path, *, repo_root: Path = ROOT) -> dict:
    """Archive all first bytes, execute native validation/SAT, and close one stage."""
    out, repo_root = Path(out).absolute(), Path(repo_root).absolute()
    with _lock(out):
        registration, _, closed = _verify(out, repo_root)
        number = len(closed)
        if number > registration["max_rounds"]:
            raise ValueError("Campaign already completed; first replies cannot be overwritten")
        stage = _stage(out, number)
        if not (stage / "export.json").exists():
            raise ValueError("Export the next stage before collecting responses")
        issued = _read(stage / "export.json")
        captured = _capture(out, number, issued)
        returned = _returned(out, number, issued, captured)
        if captured["transport_errors"]:
            raise ValueError(
                "First response transport errors retained; no repair or replacement: "
                + json.dumps(captured["transport_errors"], sort_keys=True)
            )
        _execute(out, repo_root, number, "import", ["--archive", str(returned)])
        _execute(out, repo_root, number, "advance")
        _execute(out, repo_root, number, "freeze" if number < 2 else "verify")
        run = _run_path(out, number)
        _immutable(stage / "native-state.json", (run / "state.json").read_bytes())
        frozen = run / ("decision-freeze.json" if number < 2 else f"stages/stage-{number}.json")
        value, state = _read(frozen), _read(run / "state.json")
        if sorted(row["id"] for row in value["items"]) != registration["items"]:
            raise ValueError("Frozen output cohort differs from registration")
        current_tasks = [state["tasks"][task_id] for task_id in issued["tasks"]]
        result = {
            "stage": number,
            "kind": _kind(number),
            "refinement_number": number,
            "freeze_path": frozen.relative_to(out).as_posix(),
            "freeze_sha256": _sha(frozen.read_bytes()),
            "responses": len(captured["responses"]),
            "accepted_responses": sum(task["status"] == "ACCEPTED" for task in current_tasks),
            "rejected_responses": sum(task["status"] == "REJECTED" for task in current_tasks),
            "sealed_files": _seal(out, number, registration["max_rounds"]),
        }
        if result["accepted_responses"] + result["rejected_responses"] != result["responses"]:
            raise ValueError("Native stage did not classify every submitted first response")
        _json(stage / "closed.json", result)
        return {key: value for key, value in result.items() if key != "sealed_files"}


def status(out: Path, *, repo_root: Path = ROOT) -> dict:
    """Read and verify campaign progress without invoking a model or evaluator."""
    out, repo_root = Path(out).absolute(), Path(repo_root).absolute()
    registration, _, closed = _verify(out, repo_root)
    number = len(closed)
    complete = number > registration["max_rounds"]
    pending = None
    if not complete and (_stage(out, number) / "export.json").exists():
        issued = _read(_stage(out, number) / "export.json")
        pending = {
            "stage": number,
            "kind": _kind(number),
            "tasks": len(issued["tasks"]),
            "response_files_present": sum(
                _path(out, task["response_path"]).is_file() for task in issued["tasks"].values()
            ),
            "export_record": str(_stage(out, number) / "export.json"),
        }
        captured = _stage(out, number) / "captured.json"
        if captured.exists():
            pending["transport_errors"] = _read(captured)["transport_errors"]
    return {
        "format": FORMAT,
        "out": str(out),
        "items": len(registration["items"]),
        "pool": registration["pool"],
        "maximum_refinements": registration["max_rounds"],
        "initial_generation_completed": bool(closed),
        "refinements_completed": max(0, len(closed) - 1),
        "complete": complete,
        "stopped": _read(out / "terminal.json") if (out / "terminal.json").exists() else None,
        "closed_stages": [
            {k: v for k, v in entry.items() if k != "sealed_files"} for entry in closed
        ],
        "pending": pending,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    init = commands.add_parser("init", help="Register inputs, source, pool and refinement budget")
    init.add_argument("--inputs", required=True, type=Path)
    init.add_argument("--out", required=True, type=Path)
    init.add_argument("--max-rounds", type=int, default=3)
    init.add_argument("--pool", choices=("all", "latest"), default="all")
    for name in ("export", "collect", "status"):
        command = commands.add_parser(name)
        command.add_argument("--out", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        if args.action == "init":
            result = initialize(args.inputs, args.out, max_rounds=args.max_rounds, pool=args.pool)
        else:
            result = {"export": export, "collect": collect, "status": status}[args.action](args.out)
    except (ValueError, OSError, KeyError, zipfile.BadZipFile) as error:
        parser.exit(2, f"error: {error}\n")
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
