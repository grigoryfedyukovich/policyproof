#!/usr/bin/env python3
"""Frozen first-pass route measurement; no semantic review or label feedback."""
# ruff: noqa: E402
from __future__ import annotations

import argparse
import json
import re
import sys
import zipfile
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "backend")]

from app.llm.config import LLMConfigurationError
from app.translation import construct_service, route_service
from app.translation.condition_sources import project_source_answers, units_from_contents
from app.translation.decision import fingerprint

from bench import paired_decision as paired
from bench.conditionalqa_contract import annotations, project, track
from bench.conditionalqa_metrics import score_answers

PROTOCOL = "route-measurement-v1"
TRACKS = ("unconditional_binary", "conditional_binary")
read, write, sha = paired.read, paired.write, paired.sha


def prepare(base, out, ids=None, *, split="dev", max_output_tokens=12000, source_protocol=route_service.PROTOCOL):
    if source_protocol not in {route_service.PROTOCOL, construct_service.PROTOCOL}:
        raise ValueError("unsupported source measurement protocol")
    if out.exists() or split not in {"dev", "train"} or type(max_output_tokens) is not int or max_output_tokens < 1:
        raise ValueError("use a new run, dev/train split and positive token budget")
    corpus = read(base / f"{split}.json")
    projected = project(corpus)  # Validate original annotations before any writes.
    indexed = {r["id"]: r for r in corpus}
    eligible = {i for t in TRACKS for i in projected["tracks"][t]}
    selected = ids if ids is not None else [r["id"] for r in corpus if r["id"] in eligible]
    if (not isinstance(selected, list) or not selected
            or any(not isinstance(i, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", i) for i in selected)
            or len(selected) != len(set(selected))
            or not set(selected) <= eligible):
        raise ValueError("freeze distinct safe IDs from the two original binary tracks")
    documents = read(base / "documents.json")
    by_url = {d["url"]: d for d in documents}
    if len(by_url) != len(documents):
        raise ValueError("duplicate source URL")
    public, evaluation, tracks = [], {}, {t: [] for t in TRACKS}
    for item in selected:
        row = indexed[item]
        contents = by_url[row["url"]]["contents"]
        units = units_from_contents(contents)
        public.append({"id": item, "url": row["url"], "policy_text": "\n".join(contents),
                       "question": row["question"], "scenario": row["scenario"],
                       "source_units": [u.model_dump(mode="json") for u in units]})
        paired.public_input(public[-1])
        evaluation[item] = annotations(row)
        tracks[track(row)].append(item)
    out.mkdir(parents=True)
    for name, value in (("public.json", public), ("evaluation/annotations.json", evaluation),
                        ("evaluation/tracks.json", tracks)):
        write(out / name, value)
    manifest = {"protocol": PROTOCOL, "source_protocol": source_protocol,
                "ids": selected, "split": split, "answer_mode": "conditional",
                "support_reviews": 0, "validation_retries": 0, "max_output_tokens": max_output_tokens,
                "cache_enabled": False, "transport_attempts": 1,
                "text_projection": "residual-source-units-v1",
                "implementation": paired.implementation(), "runtime": paired.runtime_versions(),
                "inputs": {n: sha(out / n) for n in ("public.json", "evaluation/annotations.json", "evaluation/tracks.json")},
                "dataset": {"annotations_sha256": sha(base / f"{split}.json"),
                            "documents_sha256": sha(base / "documents.json"),
                            "original_track_counts": {k: len(v) for k, v in projected["tracks"].items()}},
                "qualification": "fixed development cohort; prior exposure persists; no refinement"}
    manifest["experiment_id"] = fingerprint(manifest)
    write(out / "run.json", manifest)
    return manifest


def verify(out):
    manifest = read(out / "run.json")
    identity = {k: v for k, v in manifest.items() if k != "experiment_id"}
    if manifest.get("protocol") != PROTOCOL or fingerprint(identity) != manifest.get("experiment_id"):
        raise ValueError("run manifest identity changed")
    if manifest["implementation"] != paired.implementation():
        raise ValueError("implementation changed; preserve this run and start a new one")
    if any(sha(out / n) != h for n, h in manifest["inputs"].items()):
        raise ValueError("frozen public/evaluation inputs changed")
    progress = out / "progress.json"
    if progress.exists():
        rows = read(progress)["rows"]
        if [r["id"] for r in rows] != manifest["ids"]:
            raise ValueError("progress cohort changed")
        for row in rows:
            folder = out / "items" / row["id"]
            if sha(folder / "result.json") != row["result_sha256"]:
                raise ValueError("first-pass result changed after its recorded transition")
            for validation in folder.glob("*.import-validation.json"):
                response = validation.with_name(validation.name.replace(".import-validation.json", ".response.json"))
                if sha(response) != read(validation)["response_sha256"]:
                    raise ValueError("imported first-pass response changed before consumption")
            for intake in folder.glob("*.intake.json"):
                phase = intake.name.removesuffix(".intake.json")
                admission = read(intake)
                response, request = folder / f"{phase}.response.json", read(folder / f"{phase}.request.json")
                if (sha(response) != admission["response_sha256"]
                        or request["request_sha256"] != admission["request_sha256"]
                        or fingerprint({k: v for k, v in request.items() if k != "request_sha256"}) != request["request_sha256"]):
                    raise ValueError("bound first-pass request/response changed")
                api = folder / f"{phase}.api.json"
                if api.exists() and read(api) != {"response_sha256": sha(response),
                        "settings_sha256": fingerprint(read(out / "generation-settings.json"))}:
                    raise ValueError("recorded API response/settings binding changed")
            for marker in folder.glob("*.replay.json"):
                phase = marker.name.removesuffix(".replay.json")
                original = out / "replay-inputs/items" / row["id"]
                request = read(folder / f"{phase}.request.json")
                expected = {"parent_experiment_id": manifest.get("replay", {}).get("parent_experiment_id"),
                            "source_response_sha256": sha(original / f"{phase}.response.json"),
                            "request_sha256": request["request_sha256"]}
                if (read(marker) != expected
                        or read(folder / f"{phase}.response.json") != read(original / f"{phase}.response.json")
                        or request != read(original / f"{phase}.request.json")):
                    raise ValueError("code replay changed an original bound request or reply")
    freeze = out / "decision-freeze.json"
    if freeze.exists() and read(freeze) != decision_freeze(out, manifest):
        raise ValueError("frozen first-pass decision artifacts changed")
    return manifest


def decision_freeze(out, manifest):
    settings = out / "generation-settings.json"
    directories = manifest.get("artifact_directories", ["items"])
    if (not isinstance(directories, list) or not directories or "items" not in directories
            or len(set(directories)) != len(directories)
            or not set(directories) <= {"items", "documents", "returns"}):
        raise ValueError("invalid decision artifact directories")
    return {"experiment_id": manifest["experiment_id"], "progress_sha256": sha(out / "progress.json"),
            "artifacts": {p.relative_to(out).as_posix(): sha(p) for p in sorted(
                p for name in directories for p in (out / name).rglob("*") if p.is_file())},
            "generation_settings_sha256": sha(settings) if settings.exists() else None}


def accepted_phases(public, result, *, source_protocol=route_service.PROTOCOL):
    adapter = construct_service if source_protocol == construct_service.PROTOCOL else route_service
    accepted = {}
    for receipt in result.get("receipts", []):
        # The first-pass source adapter stores receipts in dependency order.
        phase = ("goal", "policy", "scenario")[len(accepted)]
        accepted[phase] = adapter.validate_response(phase, public, receipt["response"],
            accepted.get("goal"), accepted.get("policy"), answer_mode="conditional")
    return accepted


def advance(out, provider=None, settings=None):
    manifest = verify(out)
    if manifest.get("refinement"):
        raise ValueError("use bench/construct_refinement.py for this reviewed run")
    if provider is not None:
        if not isinstance(settings, dict) or not settings:
            raise ValueError("live measurement requires recorded generation settings")
        path = out / "generation-settings.json"
        if path.exists() and read(path) != settings:
            raise ValueError("generation settings changed")
        if any(not p.with_name(p.name.replace(".response.json", ".api.json")).exists()
               for p in (out / "items").glob("*/*.response.json")):
            raise ValueError("live measurement cannot adopt offline replies")
        write(path, settings)
    previous = {r["id"]: r for r in read(out / "progress.json")["rows"]} if (out / "progress.json").exists() else {}
    rows = []
    for row in read(out / "public.json"):
        item = row["id"]
        folder = out / "items" / item
        folder.mkdir(parents=True, exist_ok=True)
        if item in previous and previous[item]["status"] != "pending":
            rows.append(previous[item])
            continue  # Terminal first-pass results never regenerate or refine.
        try:
            result = paired.source_item(row, folder, provider, settings, manifest["max_output_tokens"],
                source_protocol=manifest["source_protocol"], answer_mode=manifest["answer_mode"])
            if result["status"] == "completed":
                public = paired.public_input(row)
                if result.get("answer") in {"yes", "no", "conditional"}:
                    accepted = accepted_phases(public, result, source_protocol=manifest["source_protocol"])
                    policy = accepted["policy"]
                    if manifest["source_protocol"] == construct_service.PROTOCOL:
                        policy = construct_service.lower_constructs(public, accepted["goal"], policy).theory
                    projection = project_source_answers(public, accepted["goal"], policy,
                        accepted["scenario"], result, row["source_units"])
                else:
                    projection = {"answers": [], "complete": True, "groups": [], "unmapped": []}
                result["source_projection"] = projection
        except (ValueError, KeyError, OSError) as error:
            result = {"status": "error", "reason": str(error)}
        write(folder / "result.json", result)
        rows.append({"id": item, "status": result["status"], "phase": result.get("phase"),
                     "answer": result.get("answer"), "result_sha256": sha(folder / "result.json")})
    write(out / "progress.json", {"rows": rows})
    verify(out)
    if all(r["status"] != "pending" for r in rows):
        frozen = decision_freeze(out, manifest)
        path = out / "decision-freeze.json"
        if path.exists() and read(path) != frozen:
            raise ValueError("terminal decisions cannot be rewritten")
        if not path.exists():
            write(path, frozen)
    return rows


def export(out, archive):
    manifest = verify(out)
    if manifest.get("refinement"):
        raise ValueError("use bench/construct_refinement.py for this reviewed run")
    if archive.exists():
        raise ValueError("use a new task archive")
    tasks = []
    for row in read(out / "progress.json")["rows"]:
        if row["status"] != "pending":
            continue
        request = read(out / "items" / row["id"] / f"{row['phase']}.request.json")
        tasks.append({"task": f"task-{len(tasks) + 1:04d}-{row['phase']}", "id": row["id"],
                      "phase": row["phase"], "request_sha256": request["request_sha256"]})
    frontier = {"protocol": PROTOCOL, "experiment_id": manifest["experiment_id"], "tasks": tasks}
    archive.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("frontier.json", json.dumps(frontier, indent=2) + "\n")
        kind = "code-replay experiment" if manifest.get("replay") else "first-pass experiment"
        z.writestr("README.txt", f"Independent tasks for this {kind}. Read each prompt.txt and fill response.json's response using its schema. Preserve request_sha256; record the actual model and provider. Use only supplied public text. Return the entire ZIP. No evaluator annotations are included. This is a filling pack, not a repository update.\n")
        for task in tasks:
            folder = out / "items" / task["id"]
            request = read(folder / f"{task['phase']}.request.json")
            prefix = task["task"] + "/"
            z.writestr(prefix + "request.json", json.dumps(request, ensure_ascii=False, indent=2) + "\n")
            z.writestr(prefix + "prompt.txt", request["prompt"] + "\nINPUT:\n" + json.dumps(request["payload"], ensure_ascii=False, indent=2)
                       + "\nJSON SCHEMA:\n" + json.dumps(request["schema"], indent=2) + "\n")
            z.writestr(prefix + "response.json", json.dumps({"request_sha256": task["request_sha256"],
                "model": "", "provider": "", "response": None}, indent=2) + "\n")
    write(out / "frontiers" / (fingerprint(frontier) + ".json"), frontier)
    return {"tasks": len(tasks), "phases": dict(Counter(t["phase"] for t in tasks))}


def import_replies(out, archive):
    manifest = verify(out)
    if manifest.get("refinement"):
        raise ValueError("use bench/construct_refinement.py for this reviewed run")
    adapter = construct_service if manifest["source_protocol"] == construct_service.PROTOCOL else route_service
    indexed = {r["id"]: r for r in read(out / "public.json")}
    progress = {r["id"]: r for r in read(out / "progress.json")["rows"]}
    writes = []
    invalid = []
    with zipfile.ZipFile(archive) as z:
        if len(z.namelist()) != len(set(z.namelist())):
            raise ValueError("duplicate archive member")
        frontier = json.loads(z.read("frontier.json"))
        saved = out / "frontiers" / (fingerprint(frontier) + ".json")
        if not saved.exists() or read(saved) != frontier or frontier["experiment_id"] != manifest["experiment_id"]:
            raise ValueError("task frontier does not belong to this frozen run")
        for task in frontier["tasks"]:
            raw = z.read(task["task"] + "/response.json")
            if len(raw) > 8_000_000:
                raise ValueError("response exceeds the supported bound")
            receipt = json.loads(raw)
            if receipt.get("response") is None:
                continue
            if receipt.get("request_sha256") != task["request_sha256"] or not all(
                    isinstance(receipt.get(k), str) and receipt[k].strip() for k in ("model", "provider")):
                raise ValueError("reply needs its exact request binding and actual model/provider")
            folder = out / "items" / task["id"]
            target = folder / f"{task['phase']}.response.json"
            if target.exists():
                if read(target) != receipt:
                    raise ValueError("reply would replace an existing first-pass response")
                continue
            if progress[task["id"]]["status"] != "pending" or progress[task["id"]]["phase"] != task["phase"]:
                raise ValueError("reply task is no longer the current first-pass dependency")
            public = paired.public_input(indexed[task["id"]])
            accepted = {}
            error = None
            try:
                for phase in ("goal", "policy", "scenario"):
                    response = receipt if phase == task["phase"] else read(folder / f"{phase}.response.json")
                    accepted[phase] = adapter.validate_response(phase, public, response["response"],
                        accepted.get("goal"), accepted.get("policy"), answer_mode=manifest["answer_mode"])
                    if phase == task["phase"]:
                        break
            except (ValueError, KeyError) as failure:
                error = str(failure)
                invalid.append({"id": task["id"], "phase": task["phase"], "reason": error})
            writes.append((target, receipt, error))
    # Verify the batch's identity/provenance first. Preserve INVALID first
    # attempts too: they become terminal errors, never an unrecorded refill.
    for target, receipt, error in writes:
        write(target, receipt)
        write(target.with_name(target.name.replace(".response.json", ".import-validation.json")),
              {"response_sha256": sha(target), "valid": error is None, "error": error})
    return {"imported": len(writes), **({"validation_errors": invalid} if invalid else {})}


def score(out):
    manifest = verify(out)
    if manifest.get("refinement"):
        raise ValueError("use bench/construct_refinement.py to verify and score reviewed runs")
    return _score_verified(out, manifest)


def _score_verified(out, manifest):
    if not (out / "progress.json").exists():
        raise ValueError("pending first-pass tasks must be advanced before scoring")
    progress = read(out / "progress.json")["rows"]
    if any(r["status"] == "pending" for r in progress):
        raise ValueError("pending first-pass tasks are not abstentions; finish before scoring")
    if not (out / "decision-freeze.json").exists():
        raise ValueError("freeze terminal decisions before reading evaluation annotations")
    annotations_by_id = read(out / "evaluation/annotations.json")
    tracks = read(out / "evaluation/tracks.json")
    predictions, details = [], {}
    for row in progress:
        result = read(out / "items" / row["id"] / "result.json")
        predicted = result.get("source_projection", {}).get("answers", [])
        metric = score_answers(predicted, annotations_by_id[row["id"]]["answers"])
        if result["status"] == "error":
            metric = {k: 0.0 for k in metric}
        predictions.append({"id": row["id"], "answers": predicted})
        details[row["id"]] = {"answer": result.get("answer"), "status": result["status"],
            "metrics": metric, "projection_complete": result.get("source_projection", {}).get("complete"),
            "repair_plan": result.get("repair_plan")}
    summary = {}
    for name, ids in tracks.items():
        metrics = list(next(iter(details.values()))["metrics"])
        summary[name] = {"items": len(ids), "metrics": {m: sum(details[i]["metrics"][m] for i in ids) / len(ids)
            if ids else None for m in metrics},
            "outcomes": dict(Counter("ERROR" if details[i]["status"] == "error" else details[i]["answer"] for i in ids)),
            "projection_incomplete": sum(details[i]["projection_complete"] is False for i in ids)}
    counts = {k: 0 for k in ("TP", "TN", "FP", "FN", "ABSTAIN", "CONDITIONAL", "ERROR")}
    for item in tracks["unconditional_binary"]:
        row = details[item]
        answer = row["answer"]
        label = annotations_by_id[item]["answers"][0][0].strip().lower()
        category = ("ERROR" if row["status"] == "error" else "CONDITIONAL" if answer == "conditional" else
                    "ABSTAIN" if answer == "abstain" else ("TP" if label == "yes" else "FP") if answer == "yes" else
                    ("TN" if label == "no" else "FN") if answer == "no" else "ERROR")
        counts[category] += 1
    committed = sum(counts[k] for k in ("TP", "TN", "FP", "FN"))
    n = len(tracks["unconditional_binary"])
    summary["unconditional_binary"]["binary"] = {**counts, "committed": committed,
        "coverage": committed / n if n else None,
        "selective_accuracy": (counts["TP"] + counts["TN"]) / committed if committed else None}
    write(out / "predictions.json", predictions)
    write(out / "evaluation/scoring-references.json", [{"id": i, "answers": annotations_by_id[i]["answers"]}
                                                       for i in manifest["ids"]])
    receipts = [read(p.with_name(p.name.replace(".intake.json", ".response.json")))
                for p in (out / "items").glob("*/*.intake.json")]
    api_count = sum(p.exists() for p in (p.with_name(p.name.replace(".intake.json", ".api.json"))
                                       for p in (out / "items").glob("*/*.intake.json")))
    profiles = sorted({(str(r.get("provider")), str(r.get("model"))) for r in receipts})
    replayed = sum(1 for _ in (out / "items").glob("*/*.replay.json"))
    report = {"protocol": PROTOCOL, "experiment_id": manifest["experiment_id"],
        "qualification": ("bounded development source review; not a fresh first-pass measurement; " if manifest.get("refinement") else
                          "development code replay with reused replies; no fresh model-quality measurement; " if manifest.get("replay") else "first-pass development measurement; no semantic refinement; ")
                         + "text condition metrics are not semantic-fidelity proofs",
        "tracks": summary, "details": details,
        "frozen_decisions": {"freeze_sha256": sha(out / "decision-freeze.json"),
                             "decisions_frozen_before_scoring": True,
                             "progress_sha256": sha(out / "progress.json"), "predictions_sha256": sha(out / "predictions.json"),
                             "scoring_references_sha256": sha(out / "evaluation/scoring-references.json"),
                             "results": {r["id"]: r["result_sha256"] for r in progress}},
        "model_provenance": profiles,
        "generation_provenance": {"mode": "code_replay_with_offline_replies" if replayed else "live" if api_count == len(receipts) and receipts else "offline" if not api_count else "mixed",
                                  "reused_bound_responses": replayed,
                                  "same_reported_model": len(profiles) == 1,
                                  "admitted_responses": len(receipts), "recorded_api_responses": api_count,
                                  "reported_cache_hits": sum(isinstance(r.get("metadata"), dict)
                                                             and r["metadata"].get("cache_hit") is True for r in receipts)}}
    write(out / "scores.json", report)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--action", required=True, choices=("prepare", "advance", "run", "export", "import", "score"))
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--base", type=Path)
    parser.add_argument("--cohort", type=Path)
    parser.add_argument("--split", default="dev", choices=("dev", "train"))
    parser.add_argument("--max-output-tokens", type=int, default=12000)
    parser.add_argument("--archive", type=Path)
    parser.add_argument("--source-protocol", choices=("constructs", "routes"), default="constructs")
    args = parser.parse_args()
    try:
        if args.action == "prepare":
            if args.base is None:
                parser.error("prepare requires original corpus base")
            prepare(args.base, args.out, read(args.cohort) if args.cohort else None,
                    split=args.split, max_output_tokens=args.max_output_tokens,
                    source_protocol=construct_service.PROTOCOL if args.source_protocol == "constructs" else route_service.PROTOCOL)
        if args.action in {"prepare", "advance", "run"}:
            provider = settings = None
            if args.action == "run":
                verify(args.out)
                if (args.out / "decision-freeze.json").exists():
                    print(json.dumps({"status": "already_frozen", "model_calls": 0}))
                    return
                try:
                    provider, settings = paired.live_provider()
                except (ValueError, LLMConfigurationError) as error:
                    write(args.out / "blocked.json", {"status": "not_run", "model_calls": 0, "reason": str(error)})
                    raise ValueError("live generation blocked: " + str(error)) from error
            rows = advance(args.out, provider, settings)
            print(json.dumps(dict(Counter(r["status"] for r in rows))))
        elif args.action in {"export", "import"}:
            if args.archive is None:
                parser.error("export/import requires archive")
            print(json.dumps(export(args.out, args.archive) if args.action == "export" else import_replies(args.out, args.archive)))
        else:
            print(json.dumps(score(args.out)["tracks"], indent=2))
    except (ValueError, KeyError, OSError, zipfile.BadZipFile) as error:
        parser.exit(2, f"route measurement: {error}\n")


if __name__ == "__main__":
    main()
