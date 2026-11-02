#!/usr/bin/env python3
"""Replay a completed fresh grounded campaign against a separately pinned source.

No model or evaluator is invoked. Every issued native pack must match the
recorded pack before its exact returned ZIP can be reused. Native outcomes,
requests, canonical formulas, SAT diagnostics, pools and state are compared
without dropping witnesses, cores or warnings. Only the external source_path
fields used to import the already replayed stage-0/1 freezes are relocated.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import zipfile
from collections import Counter
from pathlib import Path
from typing import Any

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bench import fresh_grounded_campaign as campaign

ROOT = Path(__file__).resolve().parents[1]
PROTOCOL = "policyproof-fresh-grounded-pair-v1"
SOURCE_FORMAT = "policyproof-original-grounded-source-v1"
FINGERPRINTS = {
    "solver_first": "ac9b325eed36bcf5aae54c806687ab99ce5eef19b86c43c4b31beef25a431702",
    "grounded": "bf6ee1891bcc3986a14bcaa5f516b88a4c26e40e1830f88f3a3e7f5e6c2b47cf",
}


class PairError(ValueError):
    """The requested replay cannot satisfy its immutable-input contracts."""


class PairDifference(PairError):
    """An exact comparison failed; the structured detail belongs in the report."""

    def __init__(self, label: str, detail: dict):
        super().__init__(label)
        self.detail = {"check": label, **detail}


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _canonical(value: Any) -> bytes:
    return json.dumps(
        value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    ).encode()


def _read(path: Path) -> Any:
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise PairError(f"Duplicate JSON key in {path.name}: {key}")
            result[key] = value
        return result

    def bad_constant(value):
        raise PairError(f"Non-JSON numeric constant: {value}")

    return json.loads(path.read_bytes(), object_pairs_hook=pairs, parse_constant=bad_constant)


def _safe(path: Path) -> Path:
    path = Path(path).absolute()
    if any(part.is_symlink() for part in (path, *path.parents)):
        raise PairError(f"Symlink path is not permitted: {path}")
    return path.resolve()


def _inside(root: Path, relative: str) -> Path:
    if (
        not isinstance(relative, str)
        or not relative
        or "\\" in relative
        or Path(relative).is_absolute()
        or any(part in {"", ".", ".."} for part in relative.split("/"))
    ):
        raise PairError(f"Unsafe relative path: {relative!r}")
    result = _safe(root / relative)
    if not result.is_relative_to(root):
        raise PairError(f"Path escapes its input root: {relative}")
    return result


def _write(path: Path, data: bytes) -> None:
    _safe(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as stream:
        stream.write(data)


def _json(path: Path, value: Any) -> None:
    _write(
        path,
        (
            json.dumps(value, sort_keys=True, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
        ).encode(),
    )


def _files(root: Path) -> dict[str, Path]:
    if not root.is_dir():
        raise PairError(f"Input directory does not exist: {root}")
    result = {}
    for path in sorted(root.rglob("*")):
        _safe(path)
        if path.is_file():
            result[path.relative_to(root).as_posix()] = path
    return result


def _inventory(root: Path) -> dict[str, dict]:
    return {
        name: {"sha256": _sha(path.read_bytes()), "size": path.stat().st_size}
        for name, path in _files(root).items()
    }


def _inventory_summary(value: dict) -> dict:
    return {
        "sha256": _sha(_canonical(value)),
        "files": len(value),
        "bytes": sum(row["size"] for row in value.values()),
    }


def verify_source(runtime: Path, manifest: Path) -> dict:
    """Check every declared source byte and reject unregistered executable files."""
    runtime, manifest = _safe(runtime), _safe(manifest)
    if manifest.is_relative_to(runtime):
        raise PairError("The source manifest must be outside its runtime")
    record = _read(manifest)
    if record.get("format") != SOURCE_FORMAT or not isinstance(record.get("files"), dict):
        raise PairError("Unsupported original source inventory")
    actual = _inventory(runtime)
    if not record["files"]:
        raise PairError("The source inventory is empty")
    for name, expected in record["files"].items():
        _inside(runtime, name)
        if (
            not isinstance(expected, dict)
            or not re.fullmatch(r"[a-f0-9]{64}", str(expected.get("sha256", "")))
            or type(expected.get("size")) is not int
        ):
            raise PairError(f"Invalid source inventory entry: {name}")
        if actual.get(name) != {key: expected[key] for key in ("sha256", "size")}:
            raise PairError(f"Original source bytes changed: {name}")
    extra = set(actual) - record["files"].keys()
    if any("__pycache__" not in Path(name).parts or not name.endswith(".pyc") for name in extra):
        raise PairError(f"Unregistered source files: {sorted(extra)}")
    # Existing bytecode is recorded but never read: every native invocation
    # receives a newly created empty cache prefix and -B.
    return actual


def _difference(left: Any, right: Any, path: str = "$") -> str:
    if type(left) is not type(right):
        return path + " (type)"
    if isinstance(left, dict):
        if left.keys() != right.keys():
            return path + " (keys)"
        for key in left:
            if _canonical(left[key]) != _canonical(right[key]):
                return _difference(left[key], right[key], path + "." + key)
    elif isinstance(left, list):
        if len(left) != len(right):
            return path + " (length)"
        for index, (a, b) in enumerate(zip(left, right, strict=True)):
            if _canonical(a) != _canonical(b):
                return _difference(a, b, f"{path}[{index}]")
    return path


def _equal(left: Any, right: Any, label: str) -> None:
    if _canonical(left) != _canonical(right):
        raise PairDifference(
            label,
            {
                "first_difference": _difference(left, right),
                "recorded_sha256": _sha(_canonical(left)),
                "replayed_sha256": _sha(_canonical(right)),
            },
        )


def _bytes_equal(left: bytes, right: bytes, label: str) -> None:
    if left != right:
        raise PairDifference(label, {"recorded_sha256": _sha(left), "replayed_sha256": _sha(right)})


def _zip_members(path: Path) -> dict[str, bytes]:
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        if (
            len(names) != len(set(names))
            or sum(i.file_size for i in archive.infolist()) > 200_000_000
        ):
            raise PairError("Duplicate ZIP members or oversized pack")
        for name in names:
            if (
                not name
                or name.endswith("/")
                or Path(name).is_absolute()
                or "\\" in name
                or any(part in {"", ".", ".."} for part in name.split("/"))
            ):
                raise PairError(f"Unsafe pack member: {name}")
        return {name: archive.read(name) for name in names}


def compare_issued(recorded: Path, replayed: Path, returned: Path) -> dict:
    """Require complete request/guide/template identity before any response reuse."""
    left, right, replies = (_zip_members(path) for path in (recorded, replayed, returned))
    _equal(sorted(left), sorted(right), "Issued pack membership")
    _equal(sorted(left), sorted(replies), "Returned pack membership")
    for name, data in left.items():
        _bytes_equal(data, right[name], "Issued member " + name)
        if not name.endswith("/response.json"):
            _bytes_equal(data, replies[name], "Returned protected member " + name)
    return {
        "members": len(left),
        "requests": sum(name.endswith("/request.json") for name in left),
        "nonresponse_members": sum(not name.endswith("/response.json") for name in left),
        "all_issued_member_bytes_identical": True,
        "returned_protected_member_bytes_identical": True,
        "returned_zip_sha256": _sha(returned.read_bytes()),
    }


def _native(
    runtime: Path, out: Path, name: str, arguments: list[str], *, script: str | None
) -> Any:
    receipt = out / "receipts" / (name + ".json")
    if receipt.exists():
        raise PairError(
            "Native receipt already exists; replay never resumes or overwrites an attempt"
        )
    env = dict(os.environ, POLICYPROOF_LLM_PROVIDER="disabled", PYTHONDONTWRITEBYTECODE="1")
    with tempfile.TemporaryDirectory(prefix="policyproof-pair-bytecode-") as cache:
        command = [sys.executable, "-I", "-B", "-X", f"pycache_prefix={cache}"]
        if script is None:
            command += ["-c", arguments[0], str(runtime)]
        else:
            command += [str(runtime / "bench" / script), *arguments]
        process = subprocess.run(
            command, cwd=out, env=env, capture_output=True, text=True, check=False
        )
    _json(
        receipt,
        {
            "command": command,
            "returncode": process.returncode,
            "stdout": process.stdout,
            "stderr": process.stderr,
            "bytecode_policy": "new empty cache prefix, isolated Python and -B",
        },
    )
    if process.returncode:
        raise PairError(f"Native operation {name} failed; see {receipt}")
    try:
        return json.loads(process.stdout)
    except ValueError as error:
        raise PairError(f"Native operation {name} did not return JSON; see {receipt}") from error


def _fingerprints(runtime: Path, out: Path) -> dict:
    code = (
        "import json,sys;from pathlib import Path;root=Path(sys.argv[1]);"
        "sys.path[:0]=[str(root/'backend'),str(root/'bench')];"
        "import solver_first_measurement as s;import proof_refinement_measurement as g;"
        "print(json.dumps({'solver_first':s.code_fingerprint(),'grounded':g.code_fingerprint()}))"
    )
    result = _native(runtime, out, "source-fingerprints", [code], script=None)
    _equal(FINGERPRINTS, result, "Native historical code fingerprints")
    return result


def _run_relative(number: int) -> str:
    return "runs/" + ("initial" if number == 0 else "calibration" if number == 1 else "grounded")


def _stage_relative(number: int) -> str:
    return f"stages/stage-{number}-" + (
        "initial" if number == 0 else "calibration" if number == 1 else "grounded"
    )


def _candidates(out: Path, number: int) -> dict[str, list[dict]]:
    run = out / _run_relative(number)
    state = _read(run / "state.json")
    result = {item: [] for item in state["items"]}
    for task_id, task in state["tasks"].items():
        if task["status"] == "ACCEPTED":
            result[task["item"]].append(
                {
                    "candidate_id": f"stage{number}--{task_id}",
                    "formula": _read(_inside(run, f"validated/{task_id}.json")),
                    "origin": {
                        "records": [
                            {
                                "stage": number,
                                "task_id": task_id,
                                "request_sha256": task["request_sha256"],
                                "receipt_sha256": _sha(_inside(run, task["receipt"]).read_bytes()),
                            }
                        ]
                    },
                }
            )
    return result


def _pool(out: Path, mode: str) -> dict[str, list[dict]]:
    first, calibrated = _candidates(out, 0), _candidates(out, 1)
    result = {}
    for item in first:
        candidates = first[item] + calibrated[item]
        if mode == "latest":
            result[item] = candidates[-1:]
        elif mode == "all":
            unique = {}
            for candidate in candidates:
                key = _sha(_canonical(candidate["formula"]))
                if key in unique:
                    unique[key]["origin"]["records"].extend(candidate["origin"]["records"])
                else:
                    unique[key] = copy.deepcopy(candidate)
            result[item] = list(unique.values())
        else:
            raise PairError("Unknown registered candidate-pool mode")
    return result


def _compare_native(recorded: Path, out: Path, number: int, closed: dict | None) -> dict:
    prefix = _run_relative(number) + "/"
    if closed is None:
        expected = _files(recorded / _run_relative(number))
    else:
        expected = {
            name.removeprefix(prefix): _inside(recorded, name)
            for name in closed["sealed_files"]
            if name.startswith(prefix)
        }
        snapshot = _inside(recorded, _stage_relative(number) + "/native-state.json")
        expected["state.json"] = snapshot
    actual = _files(out / _run_relative(number))
    _equal(sorted(expected), sorted(actual), f"Stage {number} native file inventory")
    kinds = Counter()
    for name in sorted(expected):
        if name.endswith(".json"):
            _equal(_read(expected[name]), _read(actual[name]), f"Stage {number} native {name}")
            kinds["canonical_json"] += 1
        else:
            _bytes_equal(
                expected[name].read_bytes(),
                actual[name].read_bytes(),
                f"Stage {number} native {name}",
            )
            kinds["exact_bytes"] += 1
    return {
        "files": len(expected),
        **dict(kinds),
        "all_identical": True,
        "diagnostic_normalizations": [],
    }


def _replay_stage(
    runtime: Path,
    recorded: Path,
    out: Path,
    number: int,
    registration: dict,
    rows: list[dict],
    *,
    terminal: dict | None = None,
) -> dict:
    stage_name = _stage_relative(number)
    stage = out / ("terminal-replay" if terminal is not None else stage_name)
    stage.mkdir(parents=True, exist_ok=False)
    closed = None if terminal is not None else _read(recorded / stage_name / "closed.json")
    issued = None if terminal is not None else _read(recorded / stage_name / "export.json")
    run = out / _run_relative(number)
    script = "solver_first_measurement.py" if number < 2 else "proof_refinement_measurement.py"

    def execute(action, extra=()):
        return _native(
            runtime,
            out,
            f"stage-{number}-{action}",
            ["--action", action, "--out", str(run), *extra],
            script=script,
        )

    relocations = []
    if number == 0:
        source = out / "public-inputs.json"
        _write(source, (recorded / "public-inputs.json").read_bytes())
        execute("prepare", ["--input", str(source)])
    elif number == 1:
        candidates = _candidates(out, 0)
        expected = [{**row, "candidates": candidates[row["id"]]} for row in rows]
        source = out / "inputs/calibration.json"
        _equal(
            _read(recorded / "inputs/calibration.json"), expected, "Canonical initial seed choices"
        )
        _write(source, (recorded / "inputs/calibration.json").read_bytes())
        execute("prepare", ["--input", str(source)])
    elif number == 2:
        candidates = _pool(out, registration["pool"])
        expected = [{**row, "candidates": candidates[row["id"]]} for row in rows]
        source = out / "inputs/grounding.json"
        _equal(
            _read(recorded / "inputs/grounding.json"), expected, "Canonical grounding pool choices"
        )
        _write(source, (recorded / "inputs/grounding.json").read_bytes())
        history = _read(recorded / "inputs/history.json")
        if len(history) != 2 or [entry["stage"] for entry in history] != [0, 1]:
            raise PairError("The campaign must import actual initial and calibration freezes")
        for entry in history:
            n = entry["stage"]
            previous = _read(recorded / _stage_relative(n) / "closed.json")
            old = _inside(recorded, previous["freeze_path"])
            new = out / _run_relative(n) / "decision-freeze.json"
            if (
                not isinstance(entry["source_path"], str)
                or not Path(entry["source_path"]).is_absolute()
                or entry["sha256"] != previous["freeze_sha256"]
                or entry["new_replies"] != previous["responses"]
            ):
                raise PairError(
                    "Recorded imported history does not bind its actual completed stage"
                )
            _bytes_equal(old.read_bytes(), new.read_bytes(), f"Stage {n} imported freeze bytes")
            relocations.append(
                {
                    "stage": n,
                    "field": "source_path",
                    "recorded": entry["source_path"],
                    "current_recorded_freeze": str(old),
                    "replayed": str(new),
                    "freeze_sha256": _sha(new.read_bytes()),
                }
            )
            entry["source_path"] = str(new)
        history_path = out / "inputs/history.json"
        _json(history_path, history)
        execute(
            "prepare",
            [
                "--input",
                str(source),
                "--history",
                str(history_path),
                "--max-rounds",
                str(registration["max_rounds"]),
            ],
        )

    if terminal is not None:
        state = _read(run / "state.json")
        pool = _read(_inside(run, state["pool"]))
        active = sum(
            candidate.get("active", True)
            for candidates in pool.values()
            for candidate in candidates
        )
        _equal(0, active, "Terminal active hypothesis count")
        _equal(
            {"reason": "no-active-hypotheses", "last_completed_stage": number - 1},
            terminal,
            "Native no-active termination metadata",
        )
        _equal(number - 1, state["round"], "Terminal completed native round")
        if any(task["round"] >= number for task in state["tasks"].values()):
            raise PairError("A no-active termination cannot contain an issued next round")
        if (run / f"stages/stage-{number}.json").exists():
            raise PairError("A no-active termination cannot create a new frozen round")
        execute("verify")
        _write(stage / "native-state.json", (run / "state.json").read_bytes())
        comparison = _compare_native(recorded, out, number, None)
        result = {
            **terminal,
            "equivalent": True,
            "next_stage_not_issued": number,
            "active_hypotheses": active,
            "new_replies": 0,
            "new_stage_freeze": False,
            "native_comparison": comparison,
            "history_source_path_relocations": relocations,
        }
        _json(stage / "parity.json", result)
        return result

    exported = stage / "issued.zip"
    execute("export", ["--archive", str(exported), *(["--scope", "all"] if number < 2 else [])])
    returned_record = _read(recorded / stage_name / "returned.json")
    returned = _inside(recorded, returned_record["path"])
    if _sha(returned.read_bytes()) != returned_record["sha256"]:
        raise PairError("Recorded returned ZIP changed")
    pack = compare_issued(_inside(recorded, issued["issued_path"]), exported, returned)
    if pack["requests"] != len(issued["tasks"]):
        raise PairError("Request cohort changed")
    members = _zip_members(returned)
    captured = _read(recorded / stage_name / "captured.json")
    _equal(sorted(issued["tasks"]), sorted(captured["responses"]), "Captured first-response cohort")
    for task_id, response in captured["responses"].items():
        _bytes_equal(
            _inside(recorded, response["path"]).read_bytes(),
            members[f"tasks/{task_id}/response.json"],
            "First-response bytes " + task_id,
        )
    copied = stage / "returned.zip"
    _write(copied, returned.read_bytes())
    execute("import", ["--archive", str(copied)])
    execute("advance")
    execute("freeze" if number < 2 else "verify")
    _write(stage / "native-state.json", (run / "state.json").read_bytes())
    comparison = _compare_native(recorded, out, number, closed)
    state = _read(run / "state.json")
    task_counts = Counter(state["tasks"][task_id]["status"] for task_id in issued["tasks"])
    _equal(
        {"ACCEPTED": closed["accepted_responses"], "REJECTED": closed["rejected_responses"]},
        {key: task_counts[key] for key in ("ACCEPTED", "REJECTED")},
        "First-response acceptance counts",
    )
    frozen = _read(run / ("decision-freeze.json" if number < 2 else f"stages/stage-{number}.json"))
    result = {
        "stage": number,
        "kind": closed["kind"],
        "equivalent": True,
        "items": len(frozen["items"]),
        "requests_compared": pack["requests"],
        "first_responses_replayed": len(issued["tasks"]),
        "accepted_responses": task_counts["ACCEPTED"],
        "rejected_responses": task_counts["REJECTED"],
        "answers": dict(sorted(Counter(item["answer"] for item in frozen["items"]).items())),
        "states": dict(sorted(Counter(item["status"] for item in frozen["items"]).items())),
        "issued_pack_comparison": pack,
        "native_comparison": comparison,
        "history_source_path_relocations": relocations,
    }
    _json(stage / "parity.json", result)
    return result


def run_pair(
    recorded: Path,
    original_runtime: Path,
    source_manifest: Path,
    out: Path,
    report: Path,
    *,
    repo_root: Path = ROOT,
) -> dict:
    """Create one new original-source replay and an external parity report."""
    recorded, runtime, manifest, out, report, repo_root = map(
        _safe, (recorded, original_runtime, source_manifest, out, report, repo_root)
    )
    for left, right in (
        (recorded, runtime),
        (out, recorded),
        (out, runtime),
        (out, repo_root),
        (runtime, repo_root),
    ):
        if left.is_relative_to(right) or right.is_relative_to(left):
            raise PairError("Source, recorded campaign and new replay directories must be separate")
    if any(report.is_relative_to(root) for root in (recorded, runtime, out, repo_root)):
        raise PairError("Parity report must be outside source and data directories")
    if out.exists() or report.exists():
        raise PairError("Replay output or report already exists; choose new paths")
    status = campaign.status(recorded, repo_root=repo_root)
    terminal = status["stopped"]
    closed_count = len(status["closed_stages"])
    if not status["complete"] and terminal is None:
        raise PairError(
            "Only a fully sealed completed or no-active terminal campaign can be paired"
        )
    if terminal is not None:
        if (
            status["complete"]
            or status["pending"] is not None
            or closed_count < 2
            or closed_count > status["maximum_refinements"]
        ):
            raise PairError("Inconsistent terminal campaign boundary")
        _equal(
            {"reason": "no-active-hypotheses", "last_completed_stage": closed_count - 1},
            terminal,
            "Recorded no-active terminal boundary",
        )
    registration = _read(recorded / "registration.json")
    rows = _read(recorded / "public-inputs.json")
    before = {
        "original_runtime": verify_source(runtime, manifest),
        "recorded_campaign": _inventory(recorded),
    }
    manifest_bytes = manifest.read_bytes()
    operator_sources = {
        str(Path(__file__).resolve()): _sha(Path(__file__).read_bytes()),
        str(Path(campaign.__file__).resolve()): _sha(Path(campaign.__file__).read_bytes()),
    }
    for number in range(closed_count):
        snapshot = _inside(recorded, _stage_relative(number) + "/native-state.json")
        if not snapshot.is_file():
            raise PairError(
                "Per-stage native state snapshots are required for an exact paired replay"
            )
    out.mkdir(parents=True, exist_ok=False)
    _json(out / "control/input-inventories.json", before)
    _write(out / "control/original-source-manifest.json", manifest_bytes)
    result = {
        "protocol": PROTOCOL,
        "equivalent": False,
        "annotations_read": False,
        "model_calls": 0,
        "recorded_campaign": str(recorded),
        "original_runtime": str(runtime),
        "replay": str(out),
        "source_manifest_sha256": _sha(manifest_bytes),
        "campaign_registration_sha256": _sha((recorded / "registration.json").read_bytes()),
        "operator_sources": operator_sources,
        "items": len(rows),
        "registered_refinements": registration["max_rounds"],
        "pool": registration["pool"],
        "stages": [],
        "terminal": None,
        "errors": [],
        "comparison": "Exact canonical native JSON and exact non-JSON bytes; no diagnostic fields removed",
        "diagnostic_normalizations": [],
        "zip_container_policy": "Issued ZIP member bytes must match; container timestamps are not compared. Returned ZIP bytes are reused unchanged.",
        "qualification": "Paired deterministic replay of recorded first responses; no independent model rerun and no historical-peak accuracy claim",
    }
    try:
        result["native_code_fingerprints"] = _fingerprints(runtime, out)
        for number in range(closed_count):
            result["stages"].append(
                _replay_stage(runtime, recorded, out, number, registration, rows)
            )
        if terminal is not None:
            result["terminal"] = _replay_stage(
                runtime, recorded, out, closed_count, registration, rows, terminal=terminal
            )
        result["equivalent"] = True
    except (ValueError, OSError, KeyError, TypeError, zipfile.BadZipFile) as error:
        result["errors"].append(
            error.detail
            if isinstance(error, PairDifference)
            else {"type": type(error).__name__, "message": str(error)}
        )
    try:
        after = {
            "original_runtime": verify_source(runtime, manifest),
            "recorded_campaign": _inventory(recorded),
        }
        _equal(before, after, "Read-only original source and recorded campaign inventories")
        _bytes_equal(manifest_bytes, manifest.read_bytes(), "External source manifest bytes")
        _equal(
            operator_sources,
            {name: _sha(Path(name).read_bytes()) for name in operator_sources},
            "Pair operator source bytes",
        )
        result["inputs_unchanged"] = True
    except (ValueError, OSError) as error:
        result["equivalent"] = False
        result["inputs_unchanged"] = False
        result["errors"].append(
            error.detail
            if isinstance(error, PairDifference)
            else {"type": type(error).__name__, "message": str(error)}
        )
    result["input_inventories"] = {key: _inventory_summary(value) for key, value in before.items()}
    result["totals"] = {
        "scope": "Matched-stage totals; attempted or unmatched stages retain separate native receipts",
        "stages_attempted": len(list((out / "stages").glob("stage-*"))),
        "native_stages_completed": len(list((out / "stages").glob("stage-*/native-state.json"))),
        "native_invocations": len(list((out / "receipts").glob("*.json"))),
        "stages_replayed": len(result["stages"]),
        "initial_generations_replayed": int(bool(result["stages"])),
        "refinements_replayed": max(0, len(result["stages"]) - 1),
        "requests_compared": sum(stage["requests_compared"] for stage in result["stages"]),
        "first_responses_replayed": sum(
            stage["first_responses_replayed"] for stage in result["stages"]
        ),
        "accepted_responses": sum(stage["accepted_responses"] for stage in result["stages"]),
        "rejected_responses": sum(stage["rejected_responses"] for stage in result["stages"]),
        "native_file_comparisons": sum(
            stage["native_comparison"]["files"] for stage in result["stages"]
        ),
    }
    _json(report, result)
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--campaign", required=True, type=Path)
    parser.add_argument("--original-runtime", required=True, type=Path)
    parser.add_argument("--source-manifest", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--report", required=True, type=Path)
    args = parser.parse_args()
    try:
        result = run_pair(
            args.campaign, args.original_runtime, args.source_manifest, args.out, args.report
        )
    except (ValueError, OSError, KeyError, zipfile.BadZipFile) as error:
        parser.exit(2, f"error: {error}\n")
    print(json.dumps({key: result[key] for key in ("equivalent", "totals", "errors")}, indent=2))
    return 0 if result["equivalent"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
