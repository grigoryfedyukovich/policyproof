#!/usr/bin/env python3
"""Shared source documents, bounded assembly and the existing frozen score contract."""

# ruff: noqa: E402
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import zipfile
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "backend")]

from app.llm.provider import ProviderCallError
from app.translation import obligation_service as service
from app.translation.condition_sources import units_from_contents
from app.translation.decision import PublicInput, fingerprint
from app.translation.obligation_compiler import assemble, validate_catalog

from bench import route_measurement as m
from bench.construct_refinement import loads, prompt_text, snapshot

read, write, sha = m.read, m.write, m.sha
DOCUMENT_PHASES = {"source_obligations", "source_repair"}
ITEM_PHASES = {"assembly", "assembly_repair", "scenario"}
ARTIFACTS = ["items", "documents", "returns"]


def engine_for(manifest):
    if manifest.get("source_protocol") == service.PROTOCOL:
        return service
    from app.translation import clause_plan_service, source_program_service

    if manifest.get("source_protocol") == clause_plan_service.PROTOCOL:
        return clause_plan_service
    if manifest.get("source_protocol") == source_program_service.PROTOCOL:
        return source_program_service
    raise ValueError("unsupported source-planning protocol")


def item_contract(engine):
    if engine is service:
        return (
            "assembly",
            "assembly_repair",
            "source_obligations",
            "assembly_sha256",
            engine.assembly_request,
            assemble,
        )
    return (
        engine.ITEM_PHASE,
        engine.REPAIR_PHASE,
        engine.TRACE_KEY,
        engine.PROPOSAL_HASH,
        engine.item_request,
        engine.compile_plan,
    )


def repair_request(engine, *args):
    return (engine._repair if engine is service else engine.repair_request)(*args)


def item_source(engine, document):
    return engine.item_source(document) if hasattr(engine, "item_source") else document["catalog"]


def document_index(public):
    index = {}
    for row in public:
        frame = service.source_request(row["policy_text"])
        key = frame["request_sha256"]
        entry = index.setdefault(
            key, {"source_sha256": frame["payload"]["source_sha256"], "items": []}
        )
        entry["items"].append(row["id"])
    return dict(sorted(index.items()))


def _initialize(
    public,
    out,
    *,
    inherited=None,
    inputs=None,
    answer_mode="conditional",
    max_output_tokens=24000,
    engine=service,
    document_seeds=None,
):
    if (
        out.exists()
        or answer_mode not in {"conditional", "determinate"}
        or type(max_output_tokens) is not int
        or max_output_tokens < 1
    ):
        raise ValueError("use a new directory, valid answer mode and positive token bound")
    ids = [r["id"] for r in public]
    if (
        not ids
        or len(set(ids)) != len(ids)
        or any(not isinstance(i, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", i) for i in ids)
    ):
        raise ValueError("cohort IDs must be distinct safe path components")
    for row in public:
        m.paired.public_input(row)
    index = document_index(public)
    out.mkdir(parents=True)
    write(out / "public.json", public)
    write(out / "document-index.json", index)
    sealed = {n: sha(out / n) for n in ["public.json", "document-index.json"]}
    for name, original in (inputs or {}).items():
        path = out / name
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(original, path)
        sealed[name] = sha(path)
    parent = inherited or {}
    manifest = {
        k: v
        for k, v in parent.items()
        if k
        not in {
            "experiment_id",
            "inputs",
            "implementation",
            "refinement",
            "replay",
            "artifact_directories",
        }
    }
    manifest.update(
        protocol=m.PROTOCOL,
        source_protocol=engine.PROTOCOL,
        ids=ids,
        answer_mode=answer_mode,
        max_output_tokens=max_output_tokens,
        support_reviews=0,
        validation_retries=1,
        cache_enabled=False,
        transport_attempts=1,
        text_projection="residual-source-units-v1",
        implementation=m.paired.implementation(),
        runtime=m.paired.runtime_versions(),
        inputs=sealed,
        artifact_directories=ARTIFACTS,
        evaluation_enabled="evaluation/annotations.json" in sealed,
        qualification="source-obligation development child; source extraction is a model proposal",
        refinement={
            "protocol": engine.PROTOCOL,
            "budgets": engine.BUDGETS,
            "parent_experiment_id": parent.get("experiment_id"),
            "selection": "all frozen cohort items; document sharing uses only complete public request identity",
            "document_sharing": "source bytes, prompt, schema and protocol; no question or previous answer",
            "reuse": "identical complete scenario requests and original receipt values only",
        },
    )
    manifest["experiment_id"] = fingerprint(manifest)
    if document_seeds:
        manifest["refinement"]["catalog_reuse"] = {
            "documents": sorted(document_seeds),
            "origin": "verified frozen parent; unchanged complete request and original immutable journal",
        }
        manifest["experiment_id"] = fingerprint(
            {k: v for k, v in manifest.items() if k != "experiment_id"}
        )
    write(out / "run.json", manifest)
    if document_seeds:
        by_id = {r["id"]: r for r in public}
        rows = []
        for key, entry in index.items():
            folder = out / "documents" / key
            if key in document_seeds and not document_seeds[key].get("catalog_only"):
                result = read(folder / "result.json")
            else:

                def pending(phase, frame, folder=folder):
                    _bind(folder, frame)
                    path = folder / (phase + ".response.json")
                    return read(path) if path.exists() else None

                result = engine.run_document(by_id[entry["items"][0]]["policy_text"], pending)
                write(folder / "result.json", result)
            rows.append(_row(key, folder / "result.json", result))
        write(out / "documents-progress.json", {"rows": rows})
    advance(out)
    return manifest


def prepare_public(
    rows,
    out,
    *,
    answer_mode="conditional",
    max_output_tokens=24000,
    engine=service,
    sealed_inputs=None,
):
    public = []
    for row in rows:
        if set(row) != {"id", "policy_text", "question", "scenario"}:
            raise ValueError("standalone input must contain only id/policy_text/question/scenario")
        value = PublicInput.model_validate({k: v for k, v in row.items() if k != "id"})
        public.append(
            {
                "id": row["id"],
                **value.model_dump(mode="json"),
                "source_units": [
                    u.model_dump(mode="json")
                    for u in units_from_contents(value.policy_text.split("\n"))
                ],
            }
        )
    return _initialize(
        public,
        Path(out),
        answer_mode=answer_mode,
        max_output_tokens=max_output_tokens,
        engine=engine,
        inputs=sealed_inputs,
    )


def prepare(
    parent, parent_source, out, *, max_output_tokens=24000, engine=service, reuse_catalogs=False
):
    parent, parent_source, out = [Path(p).resolve() for p in (parent, parent_source, out)]
    if out.exists() or out.is_relative_to(parent) or out.is_relative_to(parent_source):
        raise ValueError("use a new child outside its parent and exact source")
    if not (parent / "decision-freeze.json").exists():
        raise ValueError("finish and freeze the parent first")
    parent_protocol = read(parent / "run.json").get("refinement", {}).get("protocol")
    parent_module = {
        None: "route_measurement",
        "construct-review-v1": "construct_refinement",
        service.PROTOCOL: "obligation_measurement",
        "clause-plans-v1": "obligation_measurement",
        "source-programs-v1": "obligation_measurement",
    }.get(parent_protocol)
    if parent_module is None:
        raise ValueError("unsupported frozen parent protocol")
    program = (
        "import json,sys;from pathlib import Path;sys.path[:0]=[sys.argv[1],str(Path(sys.argv[1])/'backend')];"
        f"from bench import {parent_module} as c;print(json.dumps(c.verify(Path(sys.argv[2]))))"
    )
    checked = subprocess.run(
        [sys.executable, "-c", program, str(parent_source), str(parent)],
        cwd=parent_source,
        text=True,
        capture_output=True,
        check=False,
    )
    if checked.returncode:
        raise ValueError(
            "parent verification with its exact source failed: " + checked.stderr[-2000:]
        )
    old = json.loads(checked.stdout)
    if any(r["status"] == "pending" for r in read(parent / "progress.json")["rows"]):
        raise ValueError("parent has pending items")
    inventory = snapshot(parent)
    inputs = (
        {n: parent / n for n in ["evaluation/annotations.json", "evaluation/tracks.json"]}
        if old.get("evaluation_enabled", True)
        else {}
    )
    inputs.update(
        {
            "baseline-inputs/parent-run.json": parent / "run.json",
            "baseline-inputs/parent-decision-freeze.json": parent / "decision-freeze.json",
        }
    )
    document_seeds = {}
    if reuse_catalogs and (parent / "documents-progress.json").exists():
        public = read(parent / "public.json")
        index = document_index(public)
        for row in read(parent / "documents-progress.json")["rows"]:
            key = row["id"]
            if key not in index or row["status"] != "completed":
                continue
            folder = parent / "documents" / key
            original = read(folder / "source_obligations.request.json")
            source = next(p["policy_text"] for p in public if p["id"] == index[key]["items"][0])
            if original != engine.source_request(source):
                continue
            validate_catalog(source, read(folder / "result.json")["catalog"])
            catalog_only = hasattr(engine, "program_request") and (
                not (folder / "source_program.request.json").exists()
                or read(folder / "source_program.request.json")
                != engine.program_request(source, read(folder / "result.json")["catalog"])
            )
            for path in sorted(folder.iterdir()):
                if path.is_file():
                    if catalog_only and not path.name.startswith(
                        ("source_obligations.", "source_repair.", "catalog-generation-settings.")
                    ):
                        inputs[f"baseline-inputs/documents/{key}/{path.name}"] = path
                    else:
                        inputs[f"documents/{key}/{path.name}"] = path
            if any(folder.glob("*.api.json")):
                inputs[f"documents/{key}/catalog-generation-settings.json"] = (
                    parent / "generation-settings.json"
                )
            document_seeds[key] = {**row, **({"catalog_only": True} if catalog_only else {})}
    # Copy original scenario frames opaquely, irrespective of labels/outcomes.
    for item in old["ids"]:
        for prefix in ["items", "refinement-inputs/items"]:
            folder = parent / prefix / item
            if (folder / "scenario.response.json").exists():
                for suffix in ["request.json", "response.json"]:
                    name = "scenario." + suffix
                    inputs[f"scenario-seeds/items/{item}/{name}"] = folder / name
                break
    # This snapshot is an input, not a rewritten parent manifest.
    checkpoint = out.parent / (out.name + ".parent-checkpoint.json")
    if checkpoint.exists():
        raise ValueError("parent checkpoint path already exists")
    write(checkpoint, inventory)
    try:
        inputs["baseline-inputs/parent-checkpoint.json"] = checkpoint
        result = _initialize(
            read(parent / "public.json"),
            out,
            inherited=old,
            inputs=inputs,
            answer_mode=old["answer_mode"],
            max_output_tokens=max_output_tokens,
            engine=engine,
            document_seeds=document_seeds,
        )
    finally:
        checkpoint.unlink()
    if snapshot(parent) != inventory:
        raise ValueError("frozen parent changed during preparation")
    return result


def _journal(folder, allowed, out):
    for path in folder.glob("*.request.json"):
        frame = read(path)
        phase = path.name.removesuffix(".request.json")
        if (
            phase not in allowed
            or frame.get("phase") != phase
            or fingerprint({k: v for k, v in frame.items() if k != "request_sha256"})
            != frame.get("request_sha256")
        ):
            raise ValueError("source-obligation request identity changed")
    for path in folder.glob("*.response.json"):
        phase = path.name.removesuffix(".response.json")
        if phase not in allowed:
            raise ValueError("unknown source-obligation response phase")
        frame = read(folder / (phase + ".request.json"))
        service.validate_envelope(frame, read(path))
        marker = folder / (phase + ".intake.json")
        if not marker.exists() or read(marker) != {
            "request_sha256": frame["request_sha256"],
            "response_sha256": sha(path),
        }:
            raise ValueError("source-obligation reply changed after admission")
        validation = folder / (phase + ".import-validation.json")
        if validation.exists() and read(validation)["response_sha256"] != sha(path):
            raise ValueError("schema-admission record changed")
        automatic = folder / (phase + ".automatic.json")
        if automatic.exists() and (
            read(path) != service.empty_grounding(frame)
            or read(automatic) != {"response_sha256": sha(path)}
        ):
            raise ValueError("deterministic empty grounding changed")
        api = folder / (phase + ".api.json")
        settings_path = folder / "catalog-generation-settings.json"
        if phase not in {"source_obligations", "source_repair"}:
            settings_path = out / "generation-settings.json"
        if not settings_path.exists():
            settings_path = out / "generation-settings.json"
        if api.exists() and read(api) != {
            "response_sha256": sha(path),
            "settings_sha256": fingerprint(read(settings_path)),
        }:
            raise ValueError("API response/settings binding changed")


def _row(key, path, result):
    return {
        "id": key,
        "status": result["status"],
        "phase": result.get("phase"),
        "answer": result.get("answer"),
        "result_sha256": sha(path),
    }


def verify(out):
    out = Path(out)
    manifest = m.verify(out)
    engine = engine_for(manifest)
    first_phase, second_phase, trace_key, proposal_hash, make_request, compile_response = (
        item_contract(engine)
    )
    config = manifest.get("refinement", {})
    if (
        manifest.get("source_protocol") != engine.PROTOCOL
        or config.get("protocol") != engine.PROTOCOL
        or config.get("budgets") != engine.BUDGETS
        or manifest.get("artifact_directories") != ARTIFACTS
    ):
        raise ValueError("source-obligation algorithm or budget changed")
    public = read(out / "public.json")
    index = read(out / "document-index.json")
    if document_index(public) != index:
        raise ValueError("shared source index changed")
    by_id = {r["id"]: r for r in public}
    documents = (
        read(out / "documents-progress.json")["rows"]
        if (out / "documents-progress.json").exists()
        else []
    )
    if documents and [r["id"] for r in documents] != list(index):
        raise ValueError("source document cohort changed")
    for row in documents:
        folder = out / "documents" / row["id"]
        result = read(folder / "result.json")
        if row != _row(row["id"], folder / "result.json", result):
            raise ValueError("source extraction result changed after transition")
        _journal(folder, getattr(engine, "DOCUMENT_PHASES", DOCUMENT_PHASES), out)
        expected = service.source_request(by_id[index[row["id"]]["items"][0]]["policy_text"])
        if read(folder / "source_obligations.request.json") != expected:
            raise ValueError("shared source request acquired question-specific inputs")
        if row["status"] == "pending":
            pending = read(folder / (row["phase"] + ".request.json"))
            if result["request_sha256"] != pending["request_sha256"]:
                raise ValueError("pending source extraction dependency changed")
        repair_path = folder / "source_repair.request.json"
        if repair_path.exists():
            saved_repair = read(repair_path)
            raw = read(folder / "source_obligations.response.json")["response"]
            try:
                validate_catalog(expected["payload"]["policy_text"], raw)
            except ValueError:
                # The original error text is immutable input to this request;
                # dependency integrity does not regenerate versioned parser wording.
                repaired = service._repair(
                    expected, raw, saved_repair["payload"]["structural_diagnostics"]["reason"]
                )
            else:
                raise ValueError("unjustified source repair")
            if read(repair_path) != repaired:
                raise ValueError(
                    "source repair changed its original invalid proposal or diagnostics"
                )
        if result["status"] == "completed":
            catalog = validate_catalog(expected["payload"]["policy_text"], result["catalog"])
            phase = (
                "source_repair"
                if (folder / "source_repair.response.json").exists()
                else "source_obligations"
            )
            original = validate_catalog(
                expected["payload"]["policy_text"],
                read(folder / (phase + ".response.json"))["response"],
            )
            if catalog != original or result["catalog_sha256"] != fingerprint(catalog):
                raise ValueError("accepted source catalog differs from its immutable reply")
        if hasattr(engine, "verify_document"):
            engine.verify_document(expected["payload"]["policy_text"], folder, result)
    doc_results = {r["id"]: read(out / "documents" / r["id"] / "result.json") for r in documents}
    for row in read(out / "progress.json")["rows"] if (out / "progress.json").exists() else []:
        folder = out / "items" / row["id"]
        result = read(folder / "result.json")
        _journal(folder, {first_phase, second_phase, "scenario"}, out)
        document = doc_results[result["source_document"]]
        assembly_path = folder / (first_phase + ".request.json")
        if assembly_path.exists():
            expected = make_request(
                m.paired.public_input(by_id[row["id"]]),
                item_source(engine, document),
                answer_mode=manifest["answer_mode"],
            )
            if read(assembly_path) != expected:
                raise ValueError("assembly acquired changed source, question or context")
        repair_path = folder / (second_phase + ".request.json")
        if repair_path.exists():
            if not assembly_path.exists():
                raise ValueError("assembly repair has no original request")
            saved_repair = read(repair_path)
            raw = read(folder / (first_phase + ".response.json"))["response"]
            try:
                compile_response(
                    m.paired.public_input(by_id[row["id"]]),
                    item_source(engine, document),
                    raw,
                    answer_mode=manifest["answer_mode"],
                )
            except ValueError:
                repaired = repair_request(
                    engine,
                    expected,
                    raw,
                    saved_repair["payload"]["structural_diagnostics"]["reason"],
                )
            else:
                raise ValueError("unjustified assembly repair")
            if read(repair_path) != repaired:
                raise ValueError(
                    "assembly repair changed its original invalid proposal or diagnostics"
                )
        if row["status"] == "pending":
            dependency = result["dependency"]
            frame = read(out / dependency)
            if (
                frame["request_sha256"] != result["request_sha256"]
                or frame["phase"] != row["phase"]
            ):
                raise ValueError("pending source-obligation dependency changed")
        if result.get("answer") in {"yes", "no", "conditional"} or (
            engine is not service and result.get(trace_key, {}).get(proposal_hash)
        ):
            phase = (
                second_phase
                if (folder / (second_phase + ".response.json")).exists()
                else first_phase
            )
            proposal = engine.schema_for(first_phase).model_validate(
                read(folder / (phase + ".response.json"))["response"]
            )
            trace = result[trace_key]
            if trace["catalog_sha256"] != document["catalog_sha256"] or trace[
                proposal_hash
            ] != fingerprint(proposal):
                raise ValueError("decision lacks its source-catalog/assembly binding")
            _, goal, policy = compile_response(
                m.paired.public_input(by_id[row["id"]]),
                item_source(engine, document),
                proposal,
                answer_mode=manifest["answer_mode"],
            )
            if engine is not service:
                if trace["compiled_policy_sha256"] != fingerprint(policy):
                    raise ValueError("compiled clause-plan policy changed")
                scenario_path = folder / "scenario.request.json"
                scenario_options = (
                    {"document": item_source(engine, document)}
                    if hasattr(engine, "item_source")
                    else {}
                )
                if scenario_path.exists() and read(scenario_path) != engine.scenario_request(
                    m.paired.public_input(by_id[row["id"]]),
                    goal,
                    policy,
                    proposal,
                    answer_mode=manifest["answer_mode"],
                    **scenario_options,
                ):
                    raise ValueError("primitive observation request changed")
                if hasattr(engine, "compilation_trace"):
                    expected_trace = engine.compilation_trace(
                        m.paired.public_input(by_id[row["id"]]),
                        item_source(engine, document),
                        proposal,
                        answer_mode=manifest["answer_mode"],
                    )
                    if any(trace.get(k) != v for k, v in expected_trace.items()):
                        raise ValueError("source-program dependency ledger changed")
        marker = folder / "scenario.reused.json"
        if marker.exists():
            seed = out / "scenario-seeds/items" / row["id"]
            if (
                read(folder / "scenario.request.json") != read(seed / "scenario.request.json")
                or read(folder / "scenario.response.json") != read(seed / "scenario.response.json")
                or read(marker) != {"source_response_sha256": sha(seed / "scenario.response.json")}
            ):
                raise ValueError("reused scenario request or original receipt changed")
    for path in (out / "returns").glob("*.zip"):
        if path.stem != sha(path):
            raise ValueError("raw return archive changed")
    return manifest


def _bind(folder, frame):
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / (frame["phase"] + ".request.json")
    if path.exists() and read(path) != frame:
        raise ValueError("dependency changed; preserve this run")
    if not path.exists():
        write(path, frame)


def _admit(folder, frame, receipt):
    service.validate_envelope(frame, receipt)
    path = folder / (frame["phase"] + ".response.json")
    if path.exists():
        if read(path) != receipt:
            raise ValueError("a first submitted attempt cannot be replaced")
        return
    write(path, receipt)
    write(
        folder / (frame["phase"] + ".intake.json"),
        {"request_sha256": frame["request_sha256"], "response_sha256": sha(path)},
    )
    error = None
    try:
        engine_for(read(folder.parents[1] / "run.json")).schema_for(frame["phase"]).model_validate(
            receipt["response"]
        )
    except ValueError as failure:
        error = str(failure)
    write(
        folder / (frame["phase"] + ".import-validation.json"),
        {
            "response_sha256": sha(path),
            "valid": error is None,
            "error": error,
            "scope": "schema; context is checked during advance",
        },
    )


def advance(out, provider=None, settings=None):
    out = Path(out)
    manifest = verify(out)
    engine = engine_for(manifest)
    trace_key = item_contract(engine)[2]
    if (out / "decision-freeze.json").exists():
        return read(out / "progress.json")["rows"]
    if provider is not None:
        if not isinstance(settings, dict) or not settings:
            raise ValueError("live generation requires recorded public settings")
        path = out / "generation-settings.json"
        if path.exists() and read(path) != settings:
            raise ValueError("generation settings changed")
        for path in [
            *(out / "items").glob("*/*.response.json"),
            *(out / "documents").glob("*/*.response.json"),
        ]:
            relative = path.relative_to(out).as_posix()
            reused_catalog = (
                path.parent.parent == out / "documents"
                and path.parent.name
                in manifest.get("refinement", {}).get("catalog_reuse", {}).get("documents", [])
                and manifest["inputs"].get(relative) == sha(path)
            )
            if (
                not any(
                    path.with_name(path.name.replace(".response.json", suffix)).exists()
                    for suffix in [".api.json", ".automatic.json", ".reused.json"]
                )
                and not reused_catalog
            ):
                raise ValueError("live generation cannot adopt offline replies")
        write(out / "generation-settings.json", settings)

    def taker(folder):
        def take(phase, frame):
            _bind(folder, frame)
            path = folder / (phase + ".response.json")
            failure = folder / (phase + ".error.json")
            if failure.exists():
                raise ValueError("terminal provider error: " + read(failure)["reason"])
            if not path.exists() and provider is not None:
                try:
                    value = provider.generate(
                        schema=engine.schema_for(phase),
                        system_prompt=frame["prompt"],
                        payload=frame["payload"],
                        max_output_tokens=manifest["max_output_tokens"],
                    )
                except ProviderCallError as error:
                    write(
                        failure, {"request_sha256": frame["request_sha256"], "reason": str(error)}
                    )
                    raise ValueError("provider failure: " + str(error)) from error
                _admit(
                    folder,
                    frame,
                    {
                        "request_sha256": frame["request_sha256"],
                        "provider": value.provider,
                        "model": value.model_name,
                        "usage": value.usage,
                        "response_id": value.response_id,
                        "response": value.parsed.model_dump(mode="json"),
                    },
                )
                write(
                    folder / (phase + ".api.json"),
                    {"response_sha256": sha(path), "settings_sha256": fingerprint(settings)},
                )
            return read(path) if path.exists() else None

        return take

    public = read(out / "public.json")
    by_id = {r["id"]: r for r in public}
    index = read(out / "document-index.json")
    previous_docs = (
        {r["id"]: r for r in read(out / "documents-progress.json")["rows"]}
        if (out / "documents-progress.json").exists()
        else {}
    )
    documents = []
    for key, entry in index.items():
        if key in previous_docs and previous_docs[key]["status"] != "pending":
            documents.append(previous_docs[key])
            continue
        folder = out / "documents" / key
        result = engine.run_document(by_id[entry["items"][0]]["policy_text"], taker(folder))
        write(folder / "result.json", result)
        documents.append(_row(key, folder / "result.json", result))
    write(out / "documents-progress.json", {"rows": documents})
    doc_results = {r["id"]: read(out / "documents" / r["id"] / "result.json") for r in documents}
    item_documents = {item: key for key, entry in index.items() for item in entry["items"]}
    previous = (
        {r["id"]: r for r in read(out / "progress.json")["rows"]}
        if (out / "progress.json").exists()
        else {}
    )
    rows = []
    for public_row in public:
        item = public_row["id"]
        if item in previous and previous[item]["status"] != "pending":
            rows.append(previous[item])
            continue
        folder = out / "items" / item
        doc_id = item_documents[item]
        document = doc_results[doc_id]
        if document["status"] != "completed":
            result = {k: v for k, v in document.items() if k != "events"}
            if result["status"] == "pending":
                result["dependency"] = f"documents/{doc_id}/{result['phase']}.request.json"
        else:
            seed_folder = out / "scenario-seeds/items" / item
            seed = (
                {
                    "request": read(seed_folder / "scenario.request.json"),
                    "receipt": read(seed_folder / "scenario.response.json"),
                }
                if (seed_folder / "scenario.response.json").exists()
                else None
            )
            result = engine.run_item(
                m.paired.public_input(public_row),
                item_source(engine, document),
                taker(folder),
                scenario_seed=seed,
                answer_mode=manifest["answer_mode"],
                projection_units=public_row["source_units"],
            )
            if result["status"] == "pending":
                result["dependency"] = f"items/{item}/{result['phase']}.request.json"
            trace = result[trace_key]
            automatic = trace.get("automatic_grounding")
            if automatic:
                frame, receipt = automatic["request"], automatic["receipt"]
                _bind(folder, frame)
                _admit(folder, frame, receipt)
                write(
                    folder / "scenario.automatic.json",
                    {"response_sha256": sha(folder / "scenario.response.json")},
                )
            elif any(e["origin"] == "identical_parent_request" for e in trace["events"]):
                _bind(folder, seed["request"])
                _admit(folder, seed["request"], seed["receipt"])
                write(
                    folder / "scenario.reused.json",
                    {"source_response_sha256": sha(seed_folder / "scenario.response.json")},
                )
        result["source_document"] = doc_id
        write(folder / "result.json", result)
        rows.append(_row(item, folder / "result.json", result))
    write(out / "progress.json", {"rows": rows})
    verify(out)
    if all(r["status"] != "pending" for r in rows):
        write(out / "decision-freeze.json", m.decision_freeze(out, manifest))
    return rows


def frontier(out):
    manifest = verify(out)
    engine = engine_for(manifest)
    phases = set(item_contract(engine)[:2]) | {"scenario"}
    tasks = []
    for section in ["documents", "items"]:
        progress = out / ("documents-progress.json" if section == "documents" else "progress.json")
        for row in read(progress)["rows"]:
            if row["status"] == "pending" and (section == "documents" or row["phase"] in phases):
                folder = f"{section}/{row['id']}"
                frame = read(out / folder / (row["phase"] + ".request.json"))
                tasks.append(
                    {
                        "task": f"task-{len(tasks) + 1:04d}-{row['phase']}",
                        "id": row["id"],
                        "section": section,
                        "phase": row["phase"],
                        "request_sha256": frame["request_sha256"],
                        "folder": folder,
                    }
                )
    return {
        "protocol": engine.PROTOCOL,
        "experiment_id": manifest["experiment_id"],
        "tasks": tasks,
    }


def export(out, archive):
    out, archive = Path(out), Path(archive)
    current = frontier(out)
    if archive.exists():
        raise ValueError("use a new filling archive")
    archive.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("frontier.json", json.dumps(current, indent=2) + "\n")
        z.writestr(
            "README.txt",
            "Fill each independent prompt.txt into response.json. Preserve requests/prompts and request_sha256. Record the actual provider/model. Only supplied public inputs are permitted. Return the whole ZIP. This is a filling pack, not a repository update.\n",
        )
        if current["protocol"] != service.PROTOCOL:
            from app.translation.clause_pack_validation import VALIDATION_README

            z.writestr("VALIDATE.txt", VALIDATION_README)
        for task in current["tasks"]:
            frame = read(out / task["folder"] / (task["phase"] + ".request.json"))
            prefix = task["task"] + "/"
            z.writestr(
                prefix + "request.json", json.dumps(frame, ensure_ascii=False, indent=2) + "\n"
            )
            z.writestr(prefix + "prompt.txt", prompt_text(frame))
            z.writestr(
                prefix + "response.json",
                json.dumps(
                    {
                        "request_sha256": frame["request_sha256"],
                        "provider": "",
                        "model": "",
                        "response": None,
                    },
                    indent=2,
                )
                + "\n",
            )
    write(out / "frontiers" / (fingerprint(current) + ".json"), current)
    return {
        "tasks": len(current["tasks"]),
        "phases": dict(Counter(t["phase"] for t in current["tasks"])),
    }


def validate_archive(out, archive, *, manifest=None):
    """Contextual checks and operator authority without changing the run."""
    from app.translation.clause_pack_validation import read_pack, validate_pack

    out, archive = Path(out), Path(archive)
    manifest = manifest or verify(out)
    if engine_for(manifest) is service:
        raise ValueError("public contextual validation requires a clause-plan run")
    current, entries = read_pack(archive)
    saved = out / "frontiers" / (fingerprint(current) + ".json")
    if (
        current["experiment_id"] != manifest["experiment_id"]
        or not saved.exists()
        or read(saved) != current
    ):
        raise ValueError("task frontier is not an exported dependency of this experiment")
    pending = set()
    for section, name in [("documents", "documents-progress.json"), ("items", "progress.json")]:
        for row in read(out / name)["rows"]:
            if row["status"] == "pending":
                pending.add((section, row["id"], row["phase"]))
    for task, frame, receipt in entries:
        folder = out / task["folder"]
        if read(folder / (task["phase"] + ".request.json")) != frame:
            raise ValueError("returned request differs from its immutable operator frame")
        if receipt.get("response") is None:
            continue
        destination = folder / (task["phase"] + ".response.json")
        if destination.exists():
            if read(destination) != receipt:
                raise ValueError("a submitted attempt cannot be replaced")
        elif (task["section"], task["id"], task["phase"]) not in pending:
            raise ValueError("task is not the current dependency")
    report = validate_pack(archive)
    report.update(operator_binding_verified=True, archive_sha256=sha(archive))
    return report


def import_replies(out, archive):
    out, archive = Path(out), Path(archive)
    manifest = verify(out)
    engine = engine_for(manifest)
    if (out / "decision-freeze.json").exists():
        raise ValueError("completed decisions are frozen; no further imports")
    context_report = (
        validate_archive(out, archive, manifest=manifest) if engine is not service else None
    )
    writes, errors = [], []
    with zipfile.ZipFile(archive) as z:
        if len(z.namelist()) != len(set(z.namelist())) or z.testzip() is not None:
            raise ValueError("duplicate or corrupt task archive")
        current = loads(z.read("frontier.json"))
        saved = out / "frontiers" / (fingerprint(current) + ".json")
        if not saved.exists() or read(saved) != current:
            raise ValueError("task frontier is not an exported dependency of this experiment")
        expected = {"frontier.json", "README.txt"}
        if engine is not service:
            expected.add("VALIDATE.txt")
        active = {
            (t["section"], t["id"], t["phase"], t["request_sha256"]) for t in frontier(out)["tasks"]
        }
        for task in current["tasks"]:
            prefix = task["task"] + "/"
            expected |= {prefix + name for name in ["request.json", "prompt.txt", "response.json"]}
            folder = out / task["folder"]
            frame = read(folder / (task["phase"] + ".request.json"))
            if loads(z.read(prefix + "request.json")) != frame or z.read(
                prefix + "prompt.txt"
            ).decode() != prompt_text(frame):
                raise ValueError("returned public request or prompt changed")
            raw = z.read(prefix + "response.json")
            if len(raw) > 8_000_000:
                raise ValueError("response exceeds the supported bound")
            receipt = loads(raw)
            if receipt.get("response") is None:
                continue
            service.validate_envelope(frame, receipt)
            target = folder / (task["phase"] + ".response.json")
            if target.exists():
                if read(target) != receipt:
                    raise ValueError("a submitted attempt cannot be replaced")
                continue
            if (task["section"], task["id"], task["phase"], task["request_sha256"]) not in active:
                raise ValueError("task is not the current dependency")
            try:
                engine.schema_for(task["phase"]).model_validate(receipt["response"])
            except ValueError as failure:
                errors.append({"id": task["id"], "phase": task["phase"], "reason": str(failure)})
            writes.append((folder, frame, receipt))
        if set(z.namelist()) != expected:
            raise ValueError("unexpected or missing task archive members")
    destination = out / "returns" / (sha(archive) + ".zip")
    if not destination.exists():
        destination.parent.mkdir(exist_ok=True)
        shutil.copy2(archive, destination)
    if context_report is not None:
        write(out / "returns" / (sha(archive) + ".context-validation.json"), context_report)
    for folder, frame, receipt in writes:
        _admit(folder, frame, receipt)
    return {"imported": len(writes), "schema_errors": errors}


def score(out):
    out = Path(out)
    manifest = verify(out)
    engine = engine_for(manifest)
    if not manifest["evaluation_enabled"]:
        raise ValueError("standalone public input has no evaluation annotations")
    result = m._score_verified(out, manifest)
    result["qualification"] = (
        "bounded source-obligation development experiment; extracted meaning is a model proposal; not a held-out quality claim"
    )
    paths = [
        *(out / "documents").glob("*/*.response.json"),
        *(out / "items").glob("*/*.response.json"),
    ]
    result["model_provenance"] = sorted({(read(p)["provider"], read(p)["model"]) for p in paths})
    result["generation_provenance"] = {
        "mode": {
            "source-obligations-v1": "source_obligations_with_shared_documents",
            "clause-plans-v1": "typed_clause_plans_with_shared_documents",
            "source-programs-v1": "shared_source_programs_with_question_bindings",
        }[engine.PROTOCOL],
        "distinct_documents": len(read(out / "document-index.json")),
        "admitted_phase_receipts": len(paths),
        "reused_scenario_receipts": len(list((out / "items").glob("*/scenario.reused.json"))),
        "deterministic_empty_groundings": len(
            list((out / "items").glob("*/scenario.automatic.json"))
        ),
        "recorded_api_responses": sum(
            p.with_name(p.name.replace(".response.json", ".api.json")).exists() for p in paths
        ),
        "profiles_are_self_reported_for_offline_receipts": True,
    }
    result["refinement"] = manifest["refinement"]
    write(out / "scores.json", result)
    return result


def main(*, default_protocol=service.PROTOCOL):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--action",
        choices=["prepare", "advance", "run", "export", "import", "validate", "score"],
        required=True,
    )
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--parent", type=Path)
    parser.add_argument("--parent-source", type=Path)
    parser.add_argument("--input", type=Path)
    parser.add_argument("--archive", type=Path)
    parser.add_argument(
        "--protocol",
        choices=[service.PROTOCOL, "clause-plans-v1", "source-programs-v1"],
        default=default_protocol,
    )
    parser.add_argument("--report", type=Path)
    parser.add_argument("--max-output-tokens", type=int, default=24000)
    args = parser.parse_args()
    try:
        engine = engine_for({"source_protocol": args.protocol})
        if (
            args.action != "prepare"
            and read(args.out / "run.json")["source_protocol"] != engine.PROTOCOL
        ):
            parser.error("output belongs to another source-planning protocol")
        if args.action == "prepare":
            if args.input:
                if args.parent or args.parent_source:
                    parser.error("choose public input or a frozen parent")
                raw = read(args.input)
                value = prepare_public(
                    raw if isinstance(raw, list) else [raw],
                    args.out,
                    max_output_tokens=args.max_output_tokens,
                    engine=engine,
                )
            else:
                if not args.parent or not args.parent_source:
                    parser.error("prepare requires a frozen parent and its exact source")
                value = prepare(
                    args.parent,
                    args.parent_source,
                    args.out,
                    max_output_tokens=args.max_output_tokens,
                    engine=engine,
                    reuse_catalogs=engine is not service,
                )
            value = {
                "experiment_id": value["experiment_id"],
                "tasks": len(frontier(args.out)["tasks"]),
            }
        elif args.action in {"advance", "run"}:
            provider, settings = m.paired.live_provider() if args.action == "run" else (None, None)
            value = dict(Counter(r["status"] for r in advance(args.out, provider, settings)))
        elif args.action in {"export", "import", "validate"}:
            if not args.archive:
                parser.error("export/import requires --archive")
            value = (
                validate_archive(args.out, args.archive)
                if args.action == "validate"
                else (
                    export(args.out, args.archive)
                    if args.action == "export"
                    else import_replies(args.out, args.archive)
                )
            )
        else:
            value = score(args.out)["tracks"]
        if args.report:
            if (
                args.action != "validate"
                or args.report.resolve().is_relative_to(args.out.resolve())
                or args.report.resolve() == args.archive.resolve()
            ):
                parser.error(
                    "validation report must be outside the immutable run and input archive"
                )
            write(args.report, value)
        print(json.dumps(value, indent=2))
        return int(args.action == "validate" and not value["ready_for_intake"])
    except (ValueError, KeyError, OSError, zipfile.BadZipFile) as error:
        parser.exit(2, "source obligations: " + str(error) + "\n")


if __name__ == "__main__":
    raise SystemExit(main())
