"""Freeze and score independent formal authors on the original solver-first cohort."""

from __future__ import annotations

import argparse
import csv
import random
import re
import shutil
import tempfile
from collections import Counter
from io import StringIO
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from bench.formula_final_capture import PROTOCOL as CAPTURE
from bench.formula_final_capture import capture, worker_launcher, worker_prompt
from bench.initial_comparison import (
    Run,
    _canonical,
    _decode,
    _environment,
    _native,
    _pin,
    _put,
    _read,
    _sha,
    _tree,
    _write,
)

PROTOCOL = "formal-model-and-majority-v1"
AUTHORS = {"luna": "gpt-6-luna", "sol": "gpt-6.2-sol", "astra": "gpt-6.3-astra"}
SETTINGS = {"reasoning_effort": "low", "timeout_seconds": 300, "turns": 1}
SEED = 20261221
BINARY = {"yes", "no"}
P0_CORRECT = 81
PUBLIC_FIELDS = ("policy_text", "scenario", "question")


def majority(votes):
    votes = tuple(votes)
    if len(votes) != 3 or any(value is not None and value not in BINARY for value in votes):
        raise ValueError("Expected exactly three binary or missing votes")
    return next((answer for answer in ("yes", "no") if votes.count(answer) >= 2), None)


def observed_author(rows, session, expected, effort):
    if not rows or rows[0].get("type") != "session_meta" or rows[0]["payload"].get("id") != session:
        raise ValueError("Unbound native session")
    contexts = [row["payload"] for row in rows if row["type"] == "turn_context"]
    if len(contexts) != 1 or (contexts[0].get("model"), contexts[0].get("effort")) != (
        expected,
        effort,
    ):
        raise ValueError("Observed model or effort differs from author registration")
    return contexts[0]


def global_vote(native):
    if native.get("answer") not in BINARY or len(native.get("candidates", ())) != 1:
        return None
    answer = native["answer"]
    candidate = native["candidates"][0]
    finding = candidate["global"]
    opposite = "no" if answer == "yes" else "yes"
    if (
        candidate["basis"] == "global"
        and finding.get("answer") == answer
        and finding[answer]["status"] == "sat"
        and finding[opposite]["status"] == "unsat"
    ):
        return answer
    return None


def code_pins():
    root = Path(__file__).resolve().parent
    return {
        name: _pin(root / name)
        for name in (
            "formal_model_ensemble.py",
            "formal_model_transport.py",
            "formula_final_capture.py",
            "formula_submission.py",
            "initial_comparison.py",
        )
    }


def prepare(base_dir, archive_dir, out):
    from bench.formal_model_transport import native_binary

    prior = _read(archive_dir / "registration.json")
    base = Run(base_dir, prior["december_registration"])
    if len(base.public) != 106 or set(base.public) != set(prior["order"]):
        raise ValueError("Expected the original 106-case cohort")
    executable = native_binary()
    registration = {
        "protocol": PROTOCOL,
        "capture_protocol": CAPTURE,
        "authors": AUTHORS,
        "settings": SETTINGS,
        "seed": SEED,
        "environment": _environment(),
        "code": code_pins(),
        "base": str(base.root),
        "base_sha256": base.approved,
        "labels_sha256": prior["labels_sha256"],
        "native_executable": str(executable),
        "native_executable_sha256": _pin(executable),
        "cases": sorted(base.public),
        "jobs": {},
        "budget_tokens": 100_000_000,
        "gate": {
            "p0_correct": P0_CORRECT,
            "p0_wrong": 9,
            "p0_exceeded_at": P0_CORRECT + 1,
            "majority_improvement": "strictly more correct and no more wrong than strongest author",
        },
    }
    author_path = Path("author-input.json")
    prompt = worker_prompt(author_path)
    launcher = worker_launcher(Path("instruction.txt"), author_path)
    order = [(case, arm) for case in registration["cases"] for arm in AUTHORS]
    random.Random(SEED).shuffle(order)
    for index, (case, arm) in enumerate(order):
        key = f"f-{index:03d}"
        slot = out / "jobs" / key
        native = _read(archive_dir / "jobs" / case / "request.json")
        base_job = base.generation["jobs"][f"r1-formal-{case}"]
        if native["request_sha256"] != base_job["native_sha256"]:
            raise ValueError(f"Archived request differs from the native issued task: {case}")
        public = {name: native["payload"][name] for name in PUBLIC_FIELDS}
        if any(public[name] != base.public[case][name] for name in PUBLIC_FIELDS):
            raise ValueError(f"Archived request differs from the public inputs: {case}")
        _write(slot / "request.json", native)
        _write(
            slot / author_path,
            {
                "protocol": CAPTURE,
                "request_sha256": native["request_sha256"],
                "prompt": native["prompt"],
                "schema": native["schema"],
                "payload": public,
            },
        )
        _write(
            slot / "submission.json",
            {
                "request_sha256": native["request_sha256"],
                "provider": "Codex native",
                "model": AUTHORS[arm],
                "settings": _canonical(SETTINGS).decode(),
            },
        )
        _put(slot / "instruction.txt", prompt.encode())
        _put(slot / "launcher.txt", launcher.encode())
        registration["jobs"][key] = {
            "case": case,
            "arm": arm,
            "model": AUTHORS[arm],
            "task": base_job["task"],
            "files": {
                name: _pin(slot / name)
                for name in (
                    "request.json",
                    str(author_path),
                    "submission.json",
                    "instruction.txt",
                    "launcher.txt",
                )
            },
        }
    registration["order"] = list(registration["jobs"])
    _write(out / "registration.json", registration)
    return _pin(out / "registration.json")


def load(out, approved):
    path = out / "registration.json"
    if _pin(path) != approved:
        raise ValueError("Run registration changed")
    reg = _read(path)
    if (
        reg["protocol"] != PROTOCOL
        or reg["code"] != code_pins()
        or reg["environment"] != _environment()
        or reg["settings"] != SETTINGS
        or reg["authors"] != AUTHORS
        or set(reg["order"]) != reg["jobs"].keys()
        or len(reg["order"]) != 318
        or len(reg["order"]) != len(set(reg["order"]))
        or {(job["case"], job["arm"]) for job in reg["jobs"].values()}
        != {(case, arm) for case in reg["cases"] for arm in AUTHORS}
        or any(not re.fullmatch(r"f-\d{3}", key) for key in reg["order"])
    ):
        raise ValueError("Experiment settings, code or roster changed")
    return reg


def checked_slot(out, key, job):
    slot = out / "jobs" / key
    if any(_pin(slot / name) != sha for name, sha in job["files"].items()):
        raise ValueError(f"Frozen author inputs changed: {key}")
    return slot


def native_decisions(base, target, responses):
    template = base.root / "native-prepared"
    if _tree(template) != base.registration["native_prepared"]:
        raise ValueError("Frozen solver template changed")
    target.mkdir()
    checkpoint = target / "checkpoint"
    shutil.copytree(template, checkpoint)
    archive = target / "returned.zip"
    with (
        ZipFile(base.root / "issued.zip") as original,
        ZipFile(archive, "x", ZIP_DEFLATED) as packed,
    ):
        for member in original.infolist():
            segments = member.filename.split("/")
            response = (
                responses.get(segments[1])
                if len(segments) == 3 and segments[-1] == "response.json"
                else None
            )
            packed.writestr(member, response if response is not None else original.read(member))
    _native(base.root, checkpoint, "import", "--archive", str(archive))
    action = "freeze" if len(responses) == len(base.public) else "snapshot"
    _native(base.root, checkpoint, action)
    filename = "decision-freeze.json" if action == "freeze" else "snapshot-freeze.json"
    return {row["id"]: row for row in _read(checkpoint / filename)["items"]}


def freeze(out, approved):
    reg = load(out, approved)
    base = Run(Path(reg["base"]), reg["base_sha256"])
    terminals, sessions = {}, set()
    responses = {arm: {} for arm in AUTHORS}
    for key in reg["order"]:
        job = reg["jobs"][key]
        slot = checked_slot(out, key, job)
        terminal = _read(slot / "terminal.json")
        if terminal["registration_sha256"] != approved:
            raise ValueError(f"Terminal belongs to another run: {key}")
        if any(_pin(slot / name) != digest for name, digest in terminal["pins"].items()):
            raise ValueError(f"Terminal evidence changed: {key}")
        session = terminal["session"]
        if session:
            if session in sessions:
                raise ValueError("Native session reused across formal authors")
            sessions.add(session)
        if not terminal["failure"]:
            journal = (slot / "native.jsonl").read_bytes()
            rows, malformed = Run._journal_rows(journal)
            if malformed:
                raise ValueError(f"Malformed admitted journal: {key}")
            observed_author(rows, session, job["model"], SETTINGS["reasoning_effort"])
            receipt = capture(slot, journal)
            if receipt["outcome"] == "candidate":
                responses[job["arm"]][job["task"]] = (slot / "response.json").read_bytes()
        terminals[key] = terminal

    with tempfile.TemporaryDirectory(prefix="ensemble-", dir=out) as scratch:
        native = {
            arm: native_decisions(base, Path(scratch) / arm, arm_responses)
            for arm, arm_responses in responses.items()
        }
        cases = {case: {} for case in reg["cases"]}
        for key, job in reg["jobs"].items():
            terminal = terminals[key]
            failure = terminal["failure"]
            decision = native[job["arm"]][job["case"]]
            if not failure and terminal["outcome"] == "candidate":
                if decision["error"] or decision["status"] == "ERROR":
                    failure = "solver_or_admission_error"
            vote = None if failure or terminal["outcome"] != "candidate" else global_vote(decision)
            cases[job["case"]][job["arm"]] = {
                "slot": key,
                "vote": vote,
                "failure": failure,
                "state": "failed" if failure else "answered" if vote else "abstained",
                "solver": decision,
                "terminal_sha256": _pin(out / "jobs" / key / "terminal.json"),
            }
    for row in cases.values():
        row["majority"] = majority(row[arm]["vote"] for arm in AUTHORS)
    result = {
        "registration_sha256": approved,
        "cases": cases,
        "coverage": sum(row["majority"] is not None for row in cases.values()),
    }
    _write(out / "decision-freeze.json", result)
    return result["coverage"]


def score(out, approved, labels, decision_pin):
    reg = load(out, approved)
    frozen_path = out / "decision-freeze.json"
    raw = frozen_path.read_bytes()
    if _sha(raw) != decision_pin:
        raise ValueError("Decision freeze differs from the supplied seal")
    frozen = _decode(raw)
    if frozen["registration_sha256"] != approved or set(frozen["cases"]) != set(reg["cases"]):
        raise ValueError("Decisions belong to a different registration")
    raw_labels = labels.read_bytes()
    if _sha(raw_labels) != reg["labels_sha256"]:
        raise ValueError("Label file differs from registration")
    rows = list(csv.DictReader(StringIO(raw_labels.decode(), newline="")))
    truth = {row["case_id"]: row["benchmark_label"] for row in rows}
    if (
        len(rows) != len(truth)
        or truth.keys() != frozen["cases"].keys()
        or not set(truth.values()) <= BINARY
    ):
        raise ValueError("Expected one binary label per case")
    counts = {key: Counter() for key in (*AUTHORS, "majority")}
    costs = {key: Counter() for key in AUTHORS}
    gains_losses = {key: Counter() for key in AUTHORS}
    outcome_patterns, vote_pattern = Counter(), Counter()
    results = {}
    for case, row in frozen["cases"].items():
        votes = {arm: row[arm]["vote"] for arm in AUTHORS} | {"majority": row["majority"]}
        categories = {}
        for arm, vote in votes.items():
            if arm != "majority":
                slot = out / "jobs" / row[arm]["slot"]
                if _pin(slot / "terminal.json") != row[arm]["terminal_sha256"]:
                    raise ValueError("Terminal receipt differs from the decision freeze")
                terminal = _read(slot / "terminal.json")
                costs[arm].update(terminal["usage"])
                costs[arm].update(
                    {
                        "elapsed_ms": terminal["elapsed_ms"],
                        "metered_attempts": int(bool(terminal["usage"])),
                    }
                )
            state = (
                "correct"
                if vote == truth[case]
                else "wrong"
                if vote
                else (row[arm]["state"] if arm in AUTHORS else "withheld")
            )
            categories[arm] = state
            counts[arm][state] += 1
        outcome_patterns[
            ",".join(arm for arm in AUTHORS if categories[arm] == "correct") or "none"
        ] += 1
        vote_pattern["/".join(votes[arm] or "missing" for arm in AUTHORS)] += 1
        for arm in AUTHORS:
            gains_losses[arm][f"{categories[arm]}->{categories['majority']}"] += 1
        results[case] = {"votes": votes, "outcomes": categories}
    winner = max(AUTHORS, key=lambda arm: (counts[arm]["correct"], -counts[arm]["wrong"]))
    improvement = (
        counts["majority"]["correct"] > counts[winner]["correct"]
        and counts["majority"]["wrong"] <= counts[winner]["wrong"]
    )
    result = {
        "registration_sha256": approved,
        "decision_sha256": decision_pin,
        "strongest_author": winner,
        "majority_improves_on_strongest": improvement,
        "historical_p0_correct": P0_CORRECT,
        "majority_exceeds_p0": counts["majority"]["correct"] > P0_CORRECT,
        "counts": {key: dict(tally) for key, tally in counts.items()},
        "costs": {key: dict(tally) for key, tally in costs.items()},
        "transitions_vs_majority": {key: dict(tally) for key, tally in gains_losses.items()},
        "complementary_correct_patterns": dict(outcome_patterns),
        "vote_patterns": dict(vote_pattern),
        "cases": results,
    }
    _write(out / "scores.json", result)
    return {key: value for key, value in result.items() if key != "cases"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    prep = sub.add_parser("prepare")
    for key in ("base", "archive", "out"):
        prep.add_argument(key, type=Path)
    for action in ("launch", "freeze", "score"):
        command = sub.add_parser(action)
        command.add_argument("out", type=Path)
        command.add_argument("registration")
        if action == "launch":
            command.add_argument("--workers", type=int, default=3)
        if action == "score":
            command.add_argument("decision_sha256")
            command.add_argument("labels", type=Path)
    args = parser.parse_args()
    if args.action == "prepare":
        print(prepare(args.base, args.archive, args.out.absolute()))
    elif args.action == "launch":
        from bench.formal_model_transport import launch

        launch(args.out.absolute(), args.registration, args.workers)
    elif args.action == "freeze":
        print(
            {
                "coverage": freeze(args.out.absolute(), args.registration),
                "decision_sha256": _pin(args.out / "decision-freeze.json"),
            }
        )
    else:
        print(score(args.out.absolute(), args.registration, args.labels, args.decision_sha256))


if __name__ == "__main__":
    main()
