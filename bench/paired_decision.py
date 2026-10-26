#!/usr/bin/env python3
"""Fresh same-provider comparison of legacy CAR and source-first decisions.

Both arms use one call per phase, no response cache and no semantic repair.
Offline responses use the same bound requests. Gold is read only by scoring.
"""

# ruff: noqa: E402
from __future__ import annotations

import argparse
import hashlib
import io
import json
import math
import re
import subprocess
import sys
import time
import zipfile
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "backend")]

from app.documents.normalization import normalize_document
from app.llm.benchmark_schemas import _BenchPremiseEnvelope, _BenchQuestionEnvelope
from app.llm.car_document import whole_policy_document
from app.llm.config import LLMConfigurationError, LLMSettings
from app.llm.provider import ProviderCallError
from app.llm.schemas import AtomListEnvelope
from app.translation import construct_service, route_service
from app.translation.decision import PublicInput, decide, fingerprint
from app.translation.decision_service import PROTOCOL, SCHEMAS, request_for, validate_response

from bench import arc_bench as arc
from bench.b0plus_local_eval import runtime_versions, source_files
from bench.summarize_bench_logs import parse_log

ARMS = ("legacy", "source")
LEGACY_SCHEMAS = {
    "formalize_car": AtomListEnvelope,
    "scenario": _BenchPremiseEnvelope,
    "question": _BenchQuestionEnvelope,
}


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(path)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def implementation():
    return {name: sha(ROOT / name) for name in source_files()}


def prepare(
    base: Path, ids: list[str], out: Path, *, split="dev", max_output_tokens=12000, rates=None,
    source_protocol=route_service.PROTOCOL,
):
    from bench.conditionalqa_contract import annotations, unconditional_binary_label

    if out.exists():
        raise ValueError("new experiments require a new output directory")
    if source_protocol not in (PROTOCOL, route_service.PROTOCOL):
        raise ValueError("unsupported source protocol")
    if split not in ("dev", "train") or not ids or len(ids) != len(set(ids)):
        raise ValueError("nonempty unique cohort and dev/train split required")
    if any(not re.fullmatch(r"[A-Za-z0-9_-]+", x) for x in ids):
        raise ValueError("unsafe item id")
    if rates is not None:
        if set(rates) != {"input_per_million", "output_per_million"} or any(
            type(v) not in (int, float) or not math.isfinite(v) or v < 0 for v in rates.values()
        ):
            raise ValueError(
                "rates must contain two finite nonnegative USD rates per million tokens"
            )
    corpus = read(base / f"{split}.json")
    indexed = {r["id"]: r for r in corpus}
    if len(indexed) != len(corpus) or not set(ids) <= indexed.keys():
        raise ValueError("duplicate corpus ids or missing cohort member")
    docs = read(base / "documents.json")
    sources = {d["url"]: d for d in docs}
    labels = {}
    evaluation_annotations = {}
    public = []
    projected = []
    for item in ids:
        r = indexed[item]
        # Binary eligibility is checked before generation; label polarity is
        # never used to select, order, translate or repair an item.
        answer = unconditional_binary_label(r)
        labels[item] = answer
        evaluation_annotations[item] = annotations(r)
        p = {k: r[k] for k in ("id", "url", "scenario", "question")}
        projected.append(p)
        public.append(
            {
                **p,
                "title": sources[r["url"]].get("title", ""),
                "policy_text": "\n".join(sources[r["url"]]["contents"]),
            }
        )
    urls = {p["url"] for p in projected}
    out.mkdir(parents=True)
    write(out / "public.json", public)
    write(out / "evaluation/labels.json", labels)
    write(out / "evaluation/annotations.json", evaluation_annotations)
    write(out / f"public-corpus/{split}.json", projected)
    write(out / "public-corpus/documents.json", [d for d in docs if d["url"] in urls])
    sealed = {str(p.relative_to(out)): sha(p) for p in out.rglob("*.json")}
    manifest = {
        "protocol": "paired-decision-v2",
        "evaluation_contract": "single-unconditional-binary-branch-v1",
        "source_protocol": source_protocol,
        "source_answer_mode": "determinate",
        "source_support_reviews": 0,
        "ids": ids,
        "split": split,
        "max_output_tokens": max_output_tokens,
        "validation_retries": 0,
        "cache_enabled": False,
        "transport_attempts": 1,
        "rates_usd": rates,
        "modes": ["classical", "normal-case"],
        "inputs": sealed,
        "implementation": implementation(),
        "runtime": runtime_versions(),
        "qualification": "development comparison; prior corpus exposure is not erased",
    }
    write(out / "experiment.json", manifest)
    return manifest


def verify_run(out):
    manifest = read(out / "experiment.json")
    if manifest["implementation"] != implementation():
        raise ValueError("implementation changed; start a new experiment")
    if any(sha(out / n) != v for n, v in manifest["inputs"].items()):
        raise ValueError("sealed experiment inputs changed")
    return manifest


def public_input(row):
    return PublicInput.model_validate({k: row[k] for k in ("policy_text", "question", "scenario")})


def bound_request(folder, phase, request):
    path = folder / f"{phase}.request.json"
    if path.exists() and read(path) != request:
        raise ValueError("request dependency changed: " + phase)
    write(path, request)
    prompt = folder / f"{phase}.prompt.txt"
    # Source tasks need readable standalone prompts too; legacy prompts are
    # already generated by the original pack builder.
    text = (
        request["prompt"]
        + "\n\nINPUT:\n"
        + json.dumps(request["payload"], ensure_ascii=False, indent=2)
        + "\n\nJSON SCHEMA:\n"
        + json.dumps(request["schema"], indent=2)
        + "\n"
    )
    if (folder / "manifest.json").exists():
        return  # Legacy prompt integrity is checked by legacy_request.
    if prompt.exists() and prompt.read_text(encoding="utf-8") != text:
        raise ValueError("readable source prompt changed: " + phase)
    prompt.write_text(text, encoding="utf-8")


def response_for(folder, phase, request, schema, provider, settings, token_limit):
    bound_request(folder, phase, request)
    failure = folder / f"{phase}.error.json"
    path = folder / f"{phase}.response.json"
    if failure.exists():
        raise ValueError("terminal phase error: " + read(failure)["reason"])
    if provider is not None and path.exists():
        provenance = folder / f"{phase}.api.json"
        if not provenance.exists() or read(provenance) != {
            "response_sha256": sha(path),
            "settings_sha256": fingerprint(settings),
        }:
            raise ValueError("live run cannot reuse externally supplied replies")
    if not path.exists() and provider is not None:
        started = time.perf_counter()
        try:
            result = provider.generate(
                schema=schema,
                system_prompt=request["prompt"],
                payload=request["payload"],
                max_output_tokens=token_limit,
            )
        except ProviderCallError as error:
            write(
                failure,
                {
                    "reason": error.reason,
                    "request_sha256": request["request_sha256"],
                    "elapsed_seconds": time.perf_counter() - started,
                },
            )
            raise ValueError("provider failure: " + error.reason) from error
        write(
            path,
            {
                "request_sha256": request["request_sha256"],
                "model": result.model_name,
                "provider": result.provider,
                "settings": settings,
                "usage": result.usage,
                "response_id": result.response_id,
                "metadata": result.metadata,
                "elapsed_seconds": time.perf_counter() - started,
                "response": result.parsed.model_dump(mode="json"),
            },
        )
        write(
            folder / f"{phase}.api.json",
            {"response_sha256": sha(path), "settings_sha256": fingerprint(settings)},
        )
    if not path.exists():
        return None
    receipt = read(path)
    admission = folder / f"{phase}.intake.json"
    digest = sha(path)
    if admission.exists() and read(admission)["response_sha256"] != digest:
        raise ValueError("response changed after intake; start a new experiment")
    write(admission, {"response_sha256": digest, "request_sha256": request["request_sha256"]})
    if receipt.get("request_sha256") != request["request_sha256"]:
        raise ValueError("stale response: " + phase)
    if not all(
        isinstance(receipt.get(k), str) and receipt[k].strip() for k in ("model", "provider")
    ):
        raise ValueError("actual model/provider missing from response receipt")
    schema.model_validate(receipt["response"])
    return receipt


def source_item(row, folder, provider, settings, limit, *, source_protocol=route_service.PROTOCOL,
                answer_mode="determinate"):
    public = public_input(row)
    accepted = {}
    receipts = []
    adapter = construct_service if source_protocol == construct_service.PROTOCOL else route_service
    routed = source_protocol in {route_service.PROTOCOL, construct_service.PROTOCOL}
    schemas = adapter.SCHEMAS if routed else SCHEMAS
    requester = adapter.request_for if routed else request_for
    validator = adapter.validate_response if routed else validate_response
    options = {"answer_mode": answer_mode} if routed else {}
    for phase in ("goal", "policy", "scenario"):
        req = requester(phase, public, accepted.get("goal"), accepted.get("policy"), **options)
        receipt = response_for(folder, phase, req, schemas[phase], provider, settings, limit)
        if receipt is None:
            return {"status": "pending", "phase": phase}
        accepted[phase] = validator(
            phase, public, receipt["response"], accepted.get("goal"), accepted.get("policy"), **options
        )
        receipts.append(receipt)
        if routed and phase == "policy":
            preflight = adapter.support_preflight(public, accepted["goal"], accepted["policy"])
            if not preflight["ready_for_scenario"]:
                # First-pass measurement never enters semantic refinement.
                # Structural abstention is terminal and is scored as abstention.
                return {**adapter.review_result(preflight, receipts), "status": "completed"}
    decider = adapter.decide_routes if routed else decide
    return {
        **decider(public, accepted["goal"], accepted["policy"], accepted["scenario"]),
        "status": "completed",
        "receipts": receipts,
    }


def legacy_request(folder, phase):
    arc._verify_prompt_hash(folder, phase, arc._load_manifest(folder))
    prompt, payload = arc._split_phase_prompt_file(folder, phase)
    request = {
        "phase": phase,
        "prompt": prompt,
        "payload": payload,
        "schema": LEGACY_SCHEMAS[phase].model_json_schema(),
    }
    return {**request, "request_sha256": fingerprint(request)}


def legacy_item(row, folder, out, manifest, provider, settings, limit):
    log = io.StringIO()
    with redirect_stdout(log):
        if not (folder / "manifest.json").exists():
            arc.emit_formalize_bundle(
                folder,
                item_id=row["id"],
                document_title=row["title"],
                document_url=row["url"],
                evidence_text=row["policy_text"],
                formalize_mode="car_monolithic",
                proposal_id="paired-" + fingerprint(public_input(row))[:20],
            )
        receipt = response_for(
            folder,
            "formalize_car",
            legacy_request(folder, "formalize_car"),
            AtomListEnvelope,
            provider,
            settings,
            limit,
        )
        if receipt is None:
            return {"status": "pending", "phase": "formalize_car"}
        write(folder / "formalize_car.json", receipt["response"])
        doc = whole_policy_document(normalize_document(row["policy_text"], source_name=row["url"]))
        arc.advance_frontier_bundle(
            folder,
            item_id=row["id"],
            formalize_mode="car_monolithic",
            scenario_text=row["scenario"],
            question_text=row["question"],
            proposal_id=arc._load_manifest(folder)["proposal_id"],
            document_id=doc.document_id,
            span_id=doc.spans[0].span_id,
            norm_doc=doc,
            car_preflight="report",
        )
        pending = []
        for phase in ("scenario", "question"):
            req = legacy_request(folder, phase)
            receipt = response_for(
                folder, phase, req, LEGACY_SCHEMAS[phase], provider, settings, limit
            )
            if receipt is None:
                pending.append(phase)
                continue
            response = receipt["response"]
            if response["schema_version"] != "0.2" or any(
                response[k] != req["payload"][k]
                for k in ("translator_id", "policy_model_id", "policy_semantic_hash")
            ):
                raise ValueError("legacy phase identity mismatch")
            write(folder / f"{phase}.json", response)
    (folder / "composition.log").write_text(log.getvalue(), encoding="utf-8")
    if pending:
        return {"status": "pending", "phase": "+".join(pending)}
    decisions = {}
    for mode in manifest["modes"]:
        runtime = folder / "verify" / mode
        runtime.mkdir(parents=True, exist_ok=True)
        command = [
            sys.executable,
            str(Path(__file__).resolve()),
            "--action",
            "worker",
            "--out",
            str(out),
            "--item",
            row["id"],
            "--mode",
            mode,
        ]
        process = subprocess.run(command, cwd=runtime, capture_output=True, text=True, timeout=60)
        text = process.stdout + process.stderr
        (runtime / "consume.log").write_text(text, encoding="utf-8")
        record = parse_log(row["id"] + ".log", text, len(text.encode()), process.returncode)
        if process.returncode or record.status != "completed_log":
            raise ValueError("legacy verification process failed; see consume.log")
        decisions[mode] = {
            "answer": {"PASS": "yes", "FAIL": "no", "DEFERRED": "abstain"}.get(
                record.verdict, "abstain"
            ),
            "finding": record.finding,
            "target_status": record.target_status,
        }
    return {"status": "completed", "decisions": decisions}


def advance(out, provider=None, settings=None):
    manifest = verify_run(out)
    rows = read(out / "public.json")
    results = []
    for i, row in enumerate(rows):
        # Counterbalance which architecture gets first access to the provider.
        order = ARMS if i % 2 == 0 else tuple(reversed(ARMS))
        for arm in order:
            folder = out / arm / row["id"]
            folder.mkdir(parents=True, exist_ok=True)
            try:
                result = (
                    source_item(row, folder, provider, settings, manifest["max_output_tokens"],
                                source_protocol=manifest["source_protocol"])
                    if arm == "source"
                    else legacy_item(
                        row,
                        folder,
                        out,
                        manifest,
                        provider,
                        settings,
                        manifest["max_output_tokens"],
                    )
                )
            except (ValueError, OSError, KeyError, subprocess.TimeoutExpired) as error:
                result = {"status": "error", "reason": str(error)}
            write(folder / "result.json", result)
            results.append(
                {
                    "id": row["id"],
                    "arm": arm,
                    "status": result["status"],
                    "phase": result.get("phase"),
                    "reason": result.get("reason"),
                    "result_sha256": sha(folder / "result.json"),
                }
            )
    write(out / "progress.json", {"rows": results})
    verify_run(out)
    return results


def score(out):
    manifest = verify_run(out)
    progress = {(r["arm"], r["id"]): r for r in read(out / "progress.json")["rows"]}
    for arm in ARMS:
        for item in manifest["ids"]:
            folder = out / arm / item
            if sha(folder / "result.json") != progress[arm, item]["result_sha256"]:
                raise ValueError("decision output changed after verification")
            for admission in folder.glob("*.intake.json"):
                response = folder / admission.name.replace(".intake.json", ".response.json")
                if sha(response) != read(admission)["response_sha256"]:
                    raise ValueError("response changed after intake")
    states = {
        arm: {item: read(out / arm / item / "result.json") for item in manifest["ids"]}
        for arm in ARMS
    }
    if any(r["status"] == "pending" for a in states.values() for r in a.values()):
        raise ValueError("both arms must finish before scoring; pending work is not an abstention")
    # This is the only generation/evaluation function that opens label content.
    labels = read(out / "evaluation/labels.json")
    comparisons = {}
    for mode in manifest["modes"]:
        scores = {}
        for arm in ARMS:
            counts = {k: 0 for k in ("TP", "TN", "FP", "FN", "ABSTAIN", "ERROR")}
            for item, result in states[arm].items():
                answer = (
                    result.get("answer")
                    if arm == "source"
                    else result.get("decisions", {}).get(mode, {}).get("answer")
                )
                category = (
                    "ERROR"
                    if result["status"] != "completed"
                    else "ABSTAIN"
                    if answer == "abstain"
                    else ("TP" if labels[item] == "yes" else "FP")
                    if answer == "yes"
                    else ("TN" if labels[item] == "no" else "FN")
                    if answer == "no"
                    else "ERROR"
                )
                counts[category] += 1
            committed = sum(counts[k] for k in ("TP", "TN", "FP", "FN"))
            scores[arm] = {
                **counts,
                "expected": len(labels),
                "committed": committed,
                "coverage": committed / len(labels),
                "selective_accuracy": (counts["TP"] + counts["TN"]) / committed
                if committed
                else None,
            }
        comparisons[mode] = scores
    receipts = [
        read(p)
        for arm in ARMS
        for item in manifest["ids"]
        for p in (out / arm / item).glob("*.response.json")
    ]
    models = {(r.get("provider"), r.get("model")) for r in receipts}
    configs = {fingerprint(r.get("settings")) for r in receipts}
    known = all(isinstance(r.get("settings"), dict) and r["settings"] for r in receipts)
    fresh = all(r.get("metadata", {}).get("cache_hit") is not True for r in receipts)
    qualification = {
        "evaluation_contract": manifest.get("evaluation_contract", "legacy-first-branch-projection"),
        "source_protocol": manifest["source_protocol"],
        "same_reported_model": len(models) == 1,
        "same_recorded_settings": known and len(configs) == 1,
        "no_reported_cache_hits": fresh,
        "source_mode": "one classical result compared to each legacy mode",
    }
    api_paths = [
        p.with_name(p.name.replace(".response.json", ".api.json"))
        for arm in ARMS
        for item in manifest["ids"]
        for p in (out / arm / item).glob("*.response.json")
    ]
    is_live = (
        (out / "generation-settings.json").exists()
        and bool(api_paths)
        and all(p.exists() for p in api_paths)
    )
    qualification["provider_generation_recorded_for_all_responses"] = is_live
    result = {
        "comparisons": comparisons,
        "qualification": qualification,
        "measurement": "provider-driven run; inspect errors"
        if is_live
        else "offline fills; inspect provenance",
        "usage": usage_summary(out, manifest),
        "models": sorted([list(m) for m in models]),
    }
    write(out / "comparison.json", result)
    return result


def export_frontier(out, destination):
    """One task per independent session; no evaluator or sibling inputs."""
    manifest = verify_run(out)
    tasks = {}
    for arm in ARMS:
        for item in manifest["ids"]:
            folder = out / arm / item
            for path in sorted(folder.glob("*.request.json")):
                phase = path.name.removesuffix(".request.json")
                if (folder / f"{phase}.response.json").exists() or (
                    folder / f"{phase}.error.json"
                ).exists():
                    continue
                request = read(path)
                task = (
                    "task_"
                    + fingerprint({"arm": arm, "item": item, "request": request["request_sha256"]})[
                        :20
                    ]
                )
                tasks[task] = {
                    "arm": arm,
                    "item": item,
                    "phase": phase,
                    "request_sha256": request["request_sha256"],
                }
    if destination.exists():
        raise ValueError("frontier archive already exists")
    destination.parent.mkdir(parents=True, exist_ok=True)
    mapping = {
        "protocol": "paired-frontier-v1",
        "experiment_sha256": sha(out / "experiment.json"),
        "tasks": tasks,
    }
    # Only opaque task ids and hashes are shipped; arm/item binding stays local.
    public_manifest = {
        "protocol": mapping["protocol"],
        "experiment_sha256": mapping["experiment_sha256"],
        "tasks": {
            t: {"phase": v["phase"], "request_sha256": v["request_sha256"]}
            for t, v in tasks.items()
        },
    }
    with zipfile.ZipFile(destination, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("frontier.json", json.dumps(public_manifest, indent=2) + "\n")
        archive.writestr(
            "README.md",
            "Each task folder is one independent filling session. Read its prompt and schema, fill its response JSON, and record the actual model/provider/settings. Do not open sibling tasks in that session. Return this archive with filled response files. No benchmark labels are included.\n",
        )
        for task, binding in tasks.items():
            folder = out / binding["arm"] / binding["item"]
            phase = binding["phase"]
            request = read(folder / f"{phase}.request.json")
            prompt = (
                request["prompt"]
                + "\n\nINPUT:\n"
                + json.dumps(request["payload"], ensure_ascii=False, indent=2)
                + "\n\nJSON SCHEMA:\n"
                + json.dumps(request["schema"], indent=2)
                + "\n"
            )
            archive.writestr(task + "/prompt.txt", prompt)
            archive.writestr(
                task + "/response.json",
                json.dumps(
                    {
                        "request_sha256": binding["request_sha256"],
                        "model": "",
                        "provider": "",
                        "settings": None,
                        "response": None,
                    },
                    indent=2,
                )
                + "\n",
            )
    write(out / "frontiers" / (sha(destination) + ".json"), {**mapping, "public": public_manifest})
    return {"tasks": len(tasks), "archive": str(destination)}


def import_replies(out, archive_path):
    manifest = verify_run(out)
    with zipfile.ZipFile(archive_path) as archive:
        if len(archive.namelist()) != len(set(archive.namelist())):
            raise ValueError("duplicate archive member")
        public = json.loads(archive.read("frontier.json"))
        candidates = [read(p) for p in (out / "frontiers").glob("*.json")]
        mapping = next((m for m in candidates if m["public"] == public), None)
        if mapping is None:
            raise ValueError("frontier is not bound to this experiment")
        writes = []
        for task, binding in mapping["tasks"].items():
            data = json.loads(archive.read(task + "/response.json"))
            if data.get("response") is None:
                continue
            if data.get("request_sha256") != binding["request_sha256"]:
                raise ValueError("response request mismatch")
            if not all(
                isinstance(data.get(k), str) and data[k].strip() for k in ("model", "provider")
            ):
                raise ValueError("actual model/provider missing")
            folder = out / binding["arm"] / binding["item"]
            phase = binding["phase"]
            source_schemas = route_service.SCHEMAS if manifest["source_protocol"] == route_service.PROTOCOL else SCHEMAS
            schema = LEGACY_SCHEMAS[phase] if binding["arm"] == "legacy" else source_schemas[phase]
            schema.model_validate(data["response"])
            target = folder / f"{phase}.response.json"
            if target.exists() and read(target) != data:
                raise ValueError("reply would overwrite an existing response")
            writes.append((target, data))
    for target, data in writes:
        write(target, data)
    return {"imported_responses": len(writes)}


def usage_summary(out, manifest):
    summaries = {}
    for arm in ARMS:
        receipts = [
            read(p) for item in manifest["ids"] for p in (out / arm / item).glob("*.response.json")
        ]
        inputs = []
        outputs = []
        for r in receipts:
            u = r.get("usage") or {}
            inputs.append(u.get("input_tokens", u.get("prompt_tokens")))
            outputs.append(u.get("output_tokens", u.get("completion_tokens")))
        complete = bool(receipts) and all(type(n) is int and n >= 0 for n in inputs + outputs)
        times = [r.get("elapsed_seconds") for r in receipts]
        times_complete = bool(receipts) and all(
            type(n) in (int, float) and math.isfinite(n) and n >= 0 for n in times
        )
        rates = manifest.get("rates_usd")
        cost = (
            (sum(inputs) * rates["input_per_million"] + sum(outputs) * rates["output_per_million"])
            / 1_000_000
            if complete and rates is not None
            else None
        )
        summaries[arm] = {
            "responses": len(receipts),
            "input_tokens": sum(inputs) if complete else None,
            "output_tokens": sum(outputs) if complete else None,
            "elapsed_seconds": sum(times) if times_complete else None,
            "provider_errors": sum(
                1 for item in manifest["ids"] for _ in (out / arm / item).glob("*.error.json")
            ),
            "cost_usd": cost,
            "cost_note": "flat-rate estimate from supplied rates; excludes caching discounts and failed-call charges"
            if cost is not None
            else "rates or complete token usage unavailable; unknown is not zero",
        }
    return summaries


def live_provider():
    from app.llm.openai_provider import create_openai_provider

    from bench.paired_provider import matched_transport

    settings = LLMSettings.from_env()
    if not settings.enabled:
        raise ValueError("no configured provider; live comparison has not run")
    settings = settings.model_copy(update={"cache_enabled": False, "max_attempts": 1})
    if settings.provider == "gemini":
        from app.llm.gemini_provider import create_gemini_provider

        provider = create_gemini_provider(settings)
    elif settings.provider == "ollama":
        from app.llm.ollama_provider import create_ollama_provider

        provider = create_ollama_provider(settings)
    else:
        provider = create_openai_provider(settings)
    public = {
        k: getattr(settings, k)
        for k in (
            "provider",
            "model",
            "api_mode",
            "timeout_seconds",
            "max_attempts",
            "reasoning_effort",
            "temperature",
            "top_p",
            "num_predict",
            "cache_enabled",
        )
    }
    public["endpoint_sha256"] = fingerprint(settings.base_url or "provider-default")
    public["vertex_ai"] = settings.vertex_ai
    public["vertex_location"] = settings.vertex_location
    public["vertex_project_sha256"] = fingerprint(settings.vertex_project)
    public["runtime"] = runtime_versions()
    public["output_contract"] = "JSON object with local schema validation; no uncapped gateway fallback"
    return matched_transport(provider), public


def worker(out, item, mode):
    manifest = read(out / "experiment.json")
    runtime = out / "legacy" / item / "verify" / mode
    arc._REPO_ROOT = runtime  # Isolate experiment persistence from repository files.
    sys.argv = [
        "arc_bench.py",
        "--base",
        str(out / "public-corpus"),
        "--split",
        manifest["split"],
        "--item",
        item,
        "--formalize-mode",
        "car_monolithic",
        "--exception-default",
        mode,
        "--consume-bundle",
        str(out / "legacy" / item),
        "--trace-dir",
        str(runtime / "traces"),
    ]
    arc.main()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--action",
        required=True,
        choices=("prepare", "advance", "run", "score", "export", "import", "worker"),
    )
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--base", type=Path)
    parser.add_argument(
        "--cohort", type=Path, help="JSON list of explicit ids, fixed before generation"
    )
    parser.add_argument("--split", choices=("dev", "train"), default="dev")
    parser.add_argument("--max-output-tokens", type=int, default=12000)
    parser.add_argument("--source-protocol", choices=("routes", "legacy"), default="routes",
                        help="Source arm for a new experiment; sealed in its manifest")
    parser.add_argument("--item")
    parser.add_argument("--mode", choices=("classical", "normal-case"))
    parser.add_argument(
        "--archive", type=Path, help="Frontier export path or returned reply archive"
    )
    parser.add_argument(
        "--rates", type=Path, help="Optional JSON: input_per_million/output_per_million in USD"
    )
    args = parser.parse_args()
    out = args.out.resolve()
    if args.action == "worker":
        worker(out, args.item, args.mode)
        return 0
    try:
        if args.action in ("export", "import"):
            if args.archive is None:
                parser.error("export/import requires archive")
            result = (
                export_frontier(out, args.archive)
                if args.action == "export"
                else import_replies(out, args.archive)
            )
            print(json.dumps(result))
            return 0
        if args.action == "prepare":
            if args.base is None or args.cohort is None or args.max_output_tokens < 1:
                parser.error("prepare requires base, cohort and positive token limit")
            prepare(
                args.base,
                read(args.cohort),
                out,
                split=args.split,
                max_output_tokens=args.max_output_tokens,
                rates=read(args.rates) if args.rates else None,
                source_protocol=route_service.PROTOCOL if args.source_protocol == "routes" else PROTOCOL,
            )
        if args.action in ("prepare", "advance", "run"):
            provider = settings = None
            if args.action == "run":
                verify_run(out)
                try:
                    provider, settings = live_provider()
                except (ValueError, LLMConfigurationError) as error:
                    write(
                        out / "blocked.json",
                        {"status": "not_run", "reason": str(error), "model_calls": 0},
                    )
                    raise
                path = out / "generation-settings.json"
                if path.exists() and read(path) != settings:
                    raise ValueError("generation settings changed; start a new experiment")
                write(path, settings)
            rows = advance(out, provider, settings)
            print(
                json.dumps(
                    {
                        s: sum(r["status"] == s for r in rows)
                        for s in ("completed", "pending", "error")
                    }
                )
            )
            if args.action == "run" and not any(r["status"] == "pending" for r in rows):
                print(json.dumps(score(out), indent=2))
            return int(any(r["status"] == "error" for r in rows))
        print(json.dumps(score(out), indent=2))
        return 0
    except (ValueError, OSError, KeyError, LLMConfigurationError) as error:
        parser.exit(2, f"paired comparison: {error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
