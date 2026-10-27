#!/usr/bin/env python3
"""Frozen parent -> finite source reviews -> exact dependent reuse -> scored child."""

# ruff: noqa: E402
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
import zipfile
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "backend")]

from app.translation import construct_review as review
from app.translation import construct_service
from app.translation.decision import fingerprint

from bench import route_measurement as m

PHASES = {"goal", "goal_repair", "policy", "policy_repair", "policy_review", "scenario"}
read, write, sha = m.read, m.write, m.sha


def snapshot(root):
    return {p.relative_to(root).as_posix(): sha(p) for p in sorted(root.rglob("*")) if p.is_file()}


def prompt_text(request):
    return (
        request["prompt"]
        + "\nINPUT:\n"
        + json.dumps(request["payload"], ensure_ascii=False, indent=2)
        + "\nJSON SCHEMA:\n"
        + json.dumps(request["schema"], indent=2)
        + "\n"
    )


def unique_object(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValueError("duplicate JSON key in returned task archive")
        value[key] = item
    return value


def loads(raw):
    return json.loads(raw, object_pairs_hook=unique_object)


def prepare(parent, parent_source, out, *, review_parent=None, review_parent_source=None):
    parent, parent_source, out = [Path(p).resolve() for p in (parent, parent_source, out)]
    if out.exists() or out.is_relative_to(parent) or out.is_relative_to(parent_source):
        raise ValueError("use a new child directory outside the frozen parent and source")
    if not (parent / "decision-freeze.json").is_file():
        raise ValueError("freeze the complete parent before preparing review")
    program = (
        "import json,sys;from pathlib import Path;"
        "sys.path[:0]=[sys.argv[1],str(Path(sys.argv[1])/'backend')];"
        "from bench import route_measurement as m;print(json.dumps(m.verify(Path(sys.argv[2]))))"
    )
    checked = subprocess.run(
        [sys.executable, "-c", program, str(parent_source), str(parent)],
        cwd=parent_source,
        capture_output=True,
        text=True,
        check=False,
    )
    if checked.returncode:
        raise ValueError("parent verification failed: " + checked.stderr[-2000:])
    old = json.loads(checked.stdout)
    if old["source_protocol"] != construct_service.PROTOCOL or old.get("refinement"):
        raise ValueError("this controller requires a completed first-pass constructs parent")
    if (review_parent is None) != (review_parent_source is None):
        raise ValueError("review replay requires both its original journal and exact source")
    old_review, review_snapshot = None, None
    if review_parent is not None:
        review_parent, review_parent_source = [
            Path(p).resolve() for p in (review_parent, review_parent_source)
        ]
        if out.is_relative_to(review_parent) or out.is_relative_to(review_parent_source):
            raise ValueError(
                "review replay requires a new directory outside its journal and source"
            )
        review_program = program.replace("route_measurement as m", "construct_refinement as m")
        checked_review = subprocess.run(
            [sys.executable, "-c", review_program, str(review_parent_source), str(review_parent)],
            cwd=review_parent_source,
            capture_output=True,
            text=True,
            check=False,
        )
        if checked_review.returncode:
            raise ValueError(
                "original review journal verification failed: " + checked_review.stderr[-2000:]
            )
        old_review = json.loads(checked_review.stdout)
        config = old_review.get("refinement", {})
        if (
            config.get("parent_experiment_id") != old["experiment_id"]
            or config.get("budgets") != review.BUDGETS
            or old_review["ids"] != old["ids"]
            or old_review["answer_mode"] != old["answer_mode"]
        ):
            raise ValueError(
                "review replay must preserve the same frozen parent, cohort, output contract and budgets"
            )
        for name in ("public.json", "evaluation/annotations.json", "evaluation/tracks.json"):
            if sha(review_parent / name) != sha(parent / name):
                raise ValueError("review replay inputs differ from the frozen parent")
        review_snapshot = snapshot(review_parent)
    frozen = snapshot(parent)
    if any(r["status"] == "pending" for r in read(parent / "progress.json")["rows"]):
        raise ValueError("the frozen parent has pending work")
    out.mkdir(parents=True)
    inputs = {}

    def copy(src, name):
        path = out / name
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, path)
        inputs[name] = sha(path)

    for name in ("public.json", "evaluation/annotations.json", "evaluation/tracks.json"):
        copy(parent / name, name)  # Evaluator files are copied opaquely, never parsed here.
    for name in ("run.json", "decision-freeze.json"):
        copy(parent / name, "refinement-inputs/parent-" + name)
    for response in sorted((parent / "items").glob("*/*.response.json")):
        phase = response.name.removesuffix(".response.json")
        if phase in {"goal", "policy", "scenario"}:
            for suffix in ("request.json", "response.json"):
                name = f"items/{response.parent.name}/{phase}.{suffix}"
                copy(parent / name, "refinement-inputs/" + name)
    write(out / "refinement-inputs/parent-checkpoint.json", frozen)
    inputs["refinement-inputs/parent-checkpoint.json"] = sha(
        out / "refinement-inputs/parent-checkpoint.json"
    )
    if old_review is not None:
        for name in ("run.json", "progress.json"):
            copy(review_parent / name, "review-replay-inputs/parent-" + name)
        if (review_parent / "decision-freeze.json").exists():
            copy(
                review_parent / "decision-freeze.json",
                "review-replay-inputs/parent-decision-freeze.json",
            )
        for response in sorted((review_parent / "items").glob("*/*.response.json")):
            phase = response.name.removesuffix(".response.json")
            if phase in PHASES:
                for suffix in ("request.json", "response.json"):
                    name = f"items/{response.parent.name}/{phase}.{suffix}"
                    copy(review_parent / name, "review-replay-inputs/" + name)
        write(out / "review-replay-inputs/parent-checkpoint.json", review_snapshot)
        inputs["review-replay-inputs/parent-checkpoint.json"] = sha(
            out / "review-replay-inputs/parent-checkpoint.json"
        )
        if review_snapshot != snapshot(review_parent):
            raise ValueError("original review journal changed during replay preparation")
    if frozen != snapshot(parent):
        raise ValueError("parent changed during review preparation")
    manifest = {k: v for k, v in old.items() if k not in {"experiment_id", "replay"}}
    manifest.update(
        implementation=m.paired.implementation(),
        runtime=m.paired.runtime_versions(),
        inputs=inputs,
        support_reviews=1,
        validation_retries=1,
        qualification="bounded development review; original attempts and denominators preserved",
        refinement={
            "protocol": review.PROTOCOL,
            "budgets": review.BUDGETS,
            "parent_experiment_id": old["experiment_id"],
            "parent_complete": True,
            "parent_decision_freeze_sha256": sha(parent / "decision-freeze.json"),
            "parent_checkpoint_sha256": fingerprint(frozen),
            "selection": "all cohort items, by public translation validity; no result or label selection",
            "reuse": "unchanged complete request frame and original receipt values only",
        },
    )
    if old_review is not None:
        manifest["refinement"]["compatibility_replay"] = {
            "protocol": "bound-review-replay-v1",
            "review_experiment_id": old_review["experiment_id"],
            "review_manifest_sha256": sha(review_parent / "run.json"),
            "review_checkpoint_sha256": fingerprint(review_snapshot),
            "review_complete": (review_parent / "decision-freeze.json").is_file(),
            "reuse": "unchanged complete request frames and original response values only",
        }
    manifest["experiment_id"] = fingerprint(manifest)
    write(out / "run.json", manifest)
    advance(out)
    return manifest


def verify(out):
    manifest = m.verify(out)
    config = manifest.get("refinement", {})
    if config.get("protocol") != review.PROTOCOL or config.get("budgets") != review.BUDGETS:
        raise ValueError("review algorithm or budget changed")
    for row in read(out / "progress.json")["rows"] if (out / "progress.json").exists() else []:
        folder = out / "items" / row["id"]
        result = read(folder / "result.json")
        for path in folder.glob("*.request.json"):
            phase = path.name.removesuffix(".request.json")
            request = read(path)
            if phase not in PHASES or request.get("phase") != phase:
                raise ValueError("unknown request phase in review journal")
            if (
                fingerprint({k: v for k, v in request.items() if k != "request_sha256"})
                != request["request_sha256"]
            ):
                raise ValueError("review request changed")
        if row["status"] == "pending":
            pending = read(folder / (row["phase"] + ".request.json"))
            if pending["request_sha256"] != result.get("request_sha256"):
                raise ValueError("pending dependency changed after its recorded transition")
        for response in folder.glob("*.response.json"):
            phase = response.name.removesuffix(".response.json")
            if phase not in PHASES:
                raise ValueError("unknown response phase in review journal")
            request = read(folder / (phase + ".request.json"))
            if (
                fingerprint({k: v for k, v in request.items() if k != "request_sha256"})
                != request["request_sha256"]
            ):
                raise ValueError("review request changed")
            review.validate_envelope(request, read(response))
            marker = folder / (phase + ".intake.json")
            if not marker.exists() or read(marker) != {
                "request_sha256": request["request_sha256"],
                "response_sha256": sha(response),
            }:
                raise ValueError("review response lacks its immutable admission binding")
        for marker in folder.glob("*.review-reuse.json"):
            phase = marker.name.removesuffix(".review-reuse.json")
            original = out / "review-replay-inputs/items" / row["id"]
            request = read(folder / (phase + ".request.json"))
            expected = {
                "review_experiment_id": config.get("compatibility_replay", {}).get(
                    "review_experiment_id"
                ),
                "request_sha256": request["request_sha256"],
                "source_response_sha256": sha(original / (phase + ".response.json")),
            }
            if (
                read(marker) != expected
                or request != read(original / (phase + ".request.json"))
                or read(folder / (phase + ".response.json"))
                != read(original / (phase + ".response.json"))
            ):
                raise ValueError("review replay changed a bound request or original reply")
        if result.get("answer") in {"yes", "no", "conditional"}:
            gate = result.get("refinement", {}).get("source_review")
            if not gate or gate.get("outcome") not in {"approved", "revised"}:
                raise ValueError("a source decision requires a completed completeness review")
            request = read(folder / "policy_review.request.json")
            receipt = read(folder / "policy_review.response.json")
            if gate["request_sha256"] != request["request_sha256"] or gate[
                "review_sha256"
            ] != fingerprint(review.PolicyReview.model_validate(receipt["response"])):
                raise ValueError("decision review gate does not bind the received review")
    return manifest


def seeds_for(out, item):
    folder = out / "refinement-inputs/items" / item
    return {
        phase: {
            "request": read(folder / (phase + ".request.json")),
            "receipt": read(folder / (phase + ".response.json")),
        }
        for phase in ("goal", "policy", "scenario")
        if (folder / (phase + ".response.json")).exists()
    }


def advance(out):
    out = Path(out)
    manifest = verify(out)
    previous = (
        {r["id"]: r for r in read(out / "progress.json")["rows"]}
        if (out / "progress.json").exists()
        else {}
    )
    rows = []
    for public_row in read(out / "public.json"):
        item = public_row["id"]
        if item in previous and previous[item]["status"] != "pending":
            rows.append(previous[item])
            continue
        folder = out / "items" / item
        folder.mkdir(parents=True, exist_ok=True)

        def take(name, request, folder=folder):
            path = folder / (name + ".request.json")
            if path.exists() and read(path) != request:
                raise ValueError("review dependency request changed; preserve this run")
            if not path.exists():
                write(path, request)
            response = folder / (name + ".response.json")
            return read(response) if response.exists() else None

        result = review.run_reviewed(
            m.paired.public_input(public_row),
            take,
            seeds=seeds_for(out, item),
            answer_mode=manifest["answer_mode"],
            projection_units=public_row["source_units"],
        )
        write(folder / "result.json", result)
        rows.append(
            {
                "id": item,
                "status": result["status"],
                "phase": result.get("phase"),
                "answer": result.get("answer"),
                "result_sha256": sha(folder / "result.json"),
            }
        )
    write(out / "progress.json", {"rows": rows})
    verify(out)
    if all(r["status"] != "pending" for r in rows):
        frozen = m.decision_freeze(out, manifest)
        path = out / "decision-freeze.json"
        if path.exists() and read(path) != frozen:
            raise ValueError("terminal review decisions cannot be rewritten")
        if not path.exists():
            write(path, frozen)
    return rows


def export(out, archive):
    manifest = verify(out)
    if archive.exists():
        raise ValueError("use a new task archive")
    tasks = []
    for row in read(out / "progress.json")["rows"]:
        if row["status"] == "pending":
            request = read(out / "items" / row["id"] / (row["phase"] + ".request.json"))
            tasks.append(
                {
                    "task": f"task-{len(tasks) + 1:04d}-{row['phase']}",
                    "id": row["id"],
                    "phase": row["phase"],
                    "request_sha256": request["request_sha256"],
                }
            )
    frontier = {
        "protocol": review.PROTOCOL,
        "experiment_id": manifest["experiment_id"],
        "tasks": tasks,
    }
    archive.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("frontier.json", json.dumps(frontier, indent=2) + "\n")
        z.writestr(
            "README.txt",
            "Independent bounded-review tasks. Read each prompt.txt and fill response.json using its schema. Preserve request_sha256, requests and prompts. Record the actual provider and model. Use only supplied public inputs. No evaluator data or earlier answers are included. Return the whole ZIP. This is a filling pack, not a repository update.\n",
        )
        for task in tasks:
            request = read(out / "items" / task["id"] / (task["phase"] + ".request.json"))
            prefix = task["task"] + "/"
            z.writestr(
                prefix + "request.json", json.dumps(request, ensure_ascii=False, indent=2) + "\n"
            )
            z.writestr(prefix + "prompt.txt", prompt_text(request))
            z.writestr(
                prefix + "response.json",
                json.dumps(
                    {
                        "request_sha256": task["request_sha256"],
                        "model": "",
                        "provider": "",
                        "response": None,
                    },
                    indent=2,
                )
                + "\n",
            )
    write(out / "frontiers" / (fingerprint(frontier) + ".json"), frontier)
    return {"tasks": len(tasks), "phases": dict(Counter(t["phase"] for t in tasks))}


def schema_for(phase):
    return review.schema_for(phase)


def import_replies(out, archive):
    manifest = verify(out)
    current = {r["id"]: r for r in read(out / "progress.json")["rows"]}
    writes, errors = [], []
    with zipfile.ZipFile(archive) as z:
        if len(z.namelist()) != len(set(z.namelist())) or z.testzip() is not None:
            raise ValueError("invalid or duplicate task archive entries")
        frontier = loads(z.read("frontier.json"))
        saved = out / "frontiers" / (fingerprint(frontier) + ".json")
        if (
            not saved.exists()
            or read(saved) != frontier
            or frontier["experiment_id"] != manifest["experiment_id"]
        ):
            raise ValueError("review frontier does not belong to this frozen child")
        expected_names = {"frontier.json", "README.txt"}
        for task in frontier["tasks"]:
            expected_names |= {
                task["task"] + "/" + name
                for name in ("request.json", "prompt.txt", "response.json")
            }
        if set(z.namelist()) != expected_names:
            raise ValueError("unexpected or missing task archive members")
        for task in frontier["tasks"]:
            folder = out / "items" / task["id"]
            name, prefix = task["phase"], task["task"] + "/"
            request = read(folder / (name + ".request.json"))
            if request["request_sha256"] != task["request_sha256"]:
                raise ValueError("task request no longer matches its exported frontier")
            if loads(z.read(prefix + "request.json")) != request or z.read(
                prefix + "prompt.txt"
            ).decode() != prompt_text(request):
                raise ValueError("returned review request or prompt changed")
            raw = z.read(prefix + "response.json")
            if len(raw) > 8_000_000:
                raise ValueError("response exceeds the supported bound")
            receipt = loads(raw)
            if receipt.get("response") is None:
                continue
            review.validate_envelope(request, receipt)
            target = folder / (name + ".response.json")
            if target.exists():
                if read(target) != receipt:
                    raise ValueError("a submitted review attempt cannot be replaced")
                continue
            if current[task["id"]]["status"] != "pending" or current[task["id"]]["phase"] != name:
                raise ValueError("task is no longer the current review dependency")
            error = None
            try:
                schema_for(name).model_validate(receipt["response"])
            except ValueError as failure:
                error = str(failure)
                errors.append({"id": task["id"], "phase": name, "reason": error})
            writes.append((target, request, receipt, error))
    for target, request, receipt, error in writes:
        write(target, receipt)
        write(
            target.with_name(target.name.replace(".response.json", ".intake.json")),
            {"request_sha256": request["request_sha256"], "response_sha256": sha(target)},
        )
        write(
            target.with_name(target.name.replace(".response.json", ".import-validation.json")),
            {
                "response_sha256": sha(target),
                "valid": error is None,
                "error": error,
                "scope": "schema; full runtime validation occurs during advance",
            },
        )
    return {"imported": len(writes), "schema_errors": errors}


def score(out):
    manifest = verify(out)
    result = m._score_verified(out, manifest)
    events = [
        event
        for row in read(out / "progress.json")["rows"]
        for event in read(out / "items" / row["id"] / "result.json")["refinement"]["events"]
    ]
    result["model_provenance"] = sorted({(e["provider"], e["model"]) for e in events})
    replayed_reviews = sum(1 for _ in (out / "items").glob("*/*.review-reuse.json"))
    result["generation_provenance"] = {
        "mode": "bounded_review_with_offline_replies",
        "new_bound_replies": sum(e["origin"] == "new_bound_reply" for e in events)
        - replayed_reviews,
        "reused_bound_replies": sum(e["origin"] == "identical_parent_request" for e in events)
        + replayed_reviews,
        "reused_review_replies": replayed_reviews,
        "recorded_api_responses": 0,
        "reported_model_profiles_are_self_reported": True,
    }
    result["refinement"] = manifest["refinement"]
    write(out / "scores.json", result)
    return result


def replay_reviews(out):
    """Explicitly re-index only identical original requests onto the child frontier."""
    manifest = verify(out)
    lineage = manifest["refinement"].get("compatibility_replay")
    if lineage is None:
        raise ValueError("no sealed original review journal was supplied")
    reused = Counter()
    with tempfile.TemporaryDirectory(prefix="policyproof-review-replay-") as temporary:
        temporary = Path(temporary)
        for wave in range(len(PHASES)):
            empty, filled = temporary / f"empty-{wave}.zip", temporary / f"filled-{wave}.zip"
            export(out, empty)
            admissions, replacements = [], {}
            with (
                zipfile.ZipFile(empty) as z,
                zipfile.ZipFile(filled, "w", zipfile.ZIP_DEFLATED) as target,
            ):
                for task in loads(z.read("frontier.json"))["tasks"]:
                    phase = task["phase"]
                    original = out / "review-replay-inputs/items" / task["id"]
                    response = original / (phase + ".response.json")
                    current = out / "items" / task["id"]
                    if not response.exists() or read(original / (phase + ".request.json")) != read(
                        current / (phase + ".request.json")
                    ):
                        continue
                    replacements[task["task"] + "/response.json"] = response.read_bytes()
                    admissions.append((task, original, current))
                for name in z.namelist():
                    target.writestr(name, replacements.get(name, z.read(name)))
            if not admissions:
                break
            imported = import_replies(out, filled)
            if imported["imported"] != len(admissions):
                raise ValueError("unexpected review replay admission count")
            for task, original, current in admissions:
                phase = task["phase"]
                write(
                    current / (phase + ".review-reuse.json"),
                    {
                        "review_experiment_id": lineage["review_experiment_id"],
                        "request_sha256": task["request_sha256"],
                        "source_response_sha256": sha(original / (phase + ".response.json")),
                    },
                )
                reused[phase] += 1
            advance(out)
    verify(out)
    return {
        "reused_replies": dict(reused),
        "new_external_model_calls": 0,
        "original_review_experiment_id": lineage["review_experiment_id"],
        "experiment_id": manifest["experiment_id"],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--action", choices=("prepare", "advance", "export", "import", "score"), required=True
    )
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--parent", type=Path)
    parser.add_argument("--parent-source", type=Path)
    parser.add_argument("--review-parent", type=Path)
    parser.add_argument("--review-parent-source", type=Path)
    parser.add_argument("--archive", type=Path)
    args = parser.parse_args()
    try:
        if args.action == "prepare":
            if args.parent is None or args.parent_source is None:
                parser.error("prepare requires --parent and its exact --parent-source")
            value = {
                "experiment_id": prepare(
                    args.parent,
                    args.parent_source,
                    args.out,
                    review_parent=args.review_parent,
                    review_parent_source=args.review_parent_source,
                )["experiment_id"]
            }
            if args.review_parent is not None:
                value.update(replay_reviews(args.out))
        elif args.action == "advance":
            value = dict(
                Counter(
                    r["status"] + ":" + str(r.get("phase") or r.get("answer"))
                    for r in advance(args.out)
                )
            )
        elif args.action in {"export", "import"}:
            if args.archive is None:
                parser.error("export/import requires --archive")
            value = (
                export(args.out, args.archive)
                if args.action == "export"
                else import_replies(args.out, args.archive)
            )
        else:
            value = score(args.out)["tracks"]
        print(json.dumps(value, indent=2))
    except (ValueError, KeyError, OSError, zipfile.BadZipFile) as error:
        parser.exit(2, f"construct refinement: {error}\n")


if __name__ == "__main__":
    main()
