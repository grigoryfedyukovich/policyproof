#!/usr/bin/env python3
"""Bounded source-decision repair, with atomic sessions and isolated offline packs.

Initial drafts are public translations, not benchmark answers. Scores/labels are
not accepted. A changed target or policy rebuilds dependencies before promotion.
"""

# ruff: noqa: E402
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import tempfile
import zipfile
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "backend")]

from app.llm.provider import ProviderCallError
from app.refinement.controller import Budget, RefinementStopped
from app.translation.decision import DecisionSymbol, Goal, PublicInput, fingerprint
from app.translation.decision_refinement import DecisionRefinement, Generation, Snapshot
from app.translation.decision_service import PROTOCOL, SCHEMAS, request_for, validate_response

from bench.b0plus_local_eval import source_files


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, name = tempfile.mkstemp(prefix=".source-", dir=path.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            stream.write(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def implementation():
    return {name: sha(ROOT / name) for name in source_files()}


def verify(out):
    manifest = read(out / "run.json")
    if manifest["implementation"] != implementation():
        raise ValueError("implementation changed; prepare a separate repair run")
    if manifest["public_sha256"] != sha(out / "public.json"):
        raise ValueError("repair public inputs changed")
    for admission in (out / "requests").rglob("*.intake.json"):
        response = admission.with_name(admission.name.replace(".intake.json", ".json"))
        if not response.exists() or sha(response) != read(admission)["response_sha256"]:
            raise ValueError("source repair reply changed after intake")
    return manifest


@contextmanager
def edit(out):
    lock = out / ".source-refinement-lock"
    try:
        lock.mkdir()
    except FileExistsError as error:
        raise ValueError(
            "repair run is locked; check the prior process before removing its lock"
        ) from error
    try:
        yield
    finally:
        lock.rmdir()


def bind_baseline(public, generation, requests, receipts):
    """Reuse a draft only with its original, intact public-input dependencies."""
    for phase, request in requests.items():
        receipt = receipts[phase]
        if request.get("protocol") not in {None, PROTOCOL}:
            raise ValueError("unsupported baseline source protocol")
        if (
            request.get("phase") != phase
            or fingerprint({k: v for k, v in request.items() if k != "request_sha256"})
            != request.get("request_sha256")
            or receipt.get("request_sha256") != request.get("request_sha256")
        ):
            raise ValueError("baseline request/receipt binding mismatch")
        if not all(
            isinstance(receipt.get(k), str) and receipt[k].strip() for k in ("model", "provider")
        ):
            raise ValueError("baseline filling model/provider missing")
        if request.get("protocol") == PROTOCOL:
            SCHEMAS[phase].model_validate(receipt["response"])
            if request != request_for(phase, public, generation.goal, generation.policy):
                raise ValueError("baseline v2 request dependencies changed")
        payload = request["payload"]
        if phase in {"goal", "policy"} and payload.get("policy_text") != public.policy_text:
            raise ValueError("baseline policy input changed")
        if phase == "goal":
            if payload.get("question") != public.question or (
                "scenario" in payload and payload["scenario"] != public.scenario
            ):
                raise ValueError("baseline goal input changed")
        elif phase == "policy":
            bound_goal = Goal.model_validate(payload["goal"])
            if any(
                getattr(bound_goal, k) != getattr(generation.goal, k)
                for k in ("symbols", "query", "question_evidence", "interpretation")
            ):
                raise ValueError("baseline policy goal dependency changed")
        elif payload.get("scenario") != public.scenario or tuple(
            DecisionSymbol.model_validate(s) for s in payload["symbols"]
        ) != (*generation.goal.symbols, *generation.policy.symbols):
            raise ValueError("baseline scenario/vocabulary dependency changed")


def prepare(public_path, baseline, out, budget=None, max_output_tokens=12000):
    if out.exists() or max_output_tokens < 1:
        raise ValueError("new repair runs need a new output directory and positive output cap")
    rows = read(public_path)
    if not isinstance(rows, list) or not rows:
        raise ValueError("nonempty public input list required")
    sessions = {}
    projected = []
    initial_hashes = {}
    budget = budget or Budget()
    for row in rows:
        if set(row) - {"id", "policy_text", "question", "scenario", "url", "title"}:
            raise ValueError("repair input contains fields outside the public contract")
        item = row["id"]
        if (
            not isinstance(item, str)
            or not re.fullmatch(r"[A-Za-z0-9_-]+", item)
            or item in sessions
        ):
            raise ValueError("unique safe item ids required")
        public = PublicInput.model_validate(
            {k: row[k] for k in ("policy_text", "question", "scenario")}
        )
        phases = {}
        requests = {}
        receipts = {}
        for phase in ("goal", "policy", "scenario"):
            path = baseline / item / (phase + ".response.json")
            receipt = read(path)
            admission = path.with_name(phase + ".intake.json")
            if admission.exists() and read(admission)["response_sha256"] != sha(path):
                raise ValueError("baseline receipt changed after intake")
            phases[phase] = receipt["response"]
            receipts[phase] = receipt
            requests[phase] = read(path.with_name(phase + ".request.json"))
            initial_hashes[item + "/" + path.name] = sha(path)
        accepted = {}
        for phase in ("goal", "policy", "scenario"):
            accepted[phase] = validate_response(
                phase,
                public,
                phases[phase],
                accepted.get("goal"),
                accepted.get("policy"),
                legacy=requests[phase].get("protocol") is None,
            )
        generation = Generation.model_validate(accepted)
        bind_baseline(public, generation, requests, receipts)
        sessions[item] = DecisionRefinement.start(public, generation, budget)
        projected.append({"id": item, **public.model_dump(mode="json")})
    out.mkdir(parents=True)
    write(out / "public.json", projected)
    write(
        out / "run.json",
        {
            "protocol": "source-refinement-v1",
            "ids": list(sessions),
            "public_sha256": sha(out / "public.json"),
            "implementation": implementation(),
            "budget": budget.model_dump(),
            "max_output_tokens": max_output_tokens,
            "baseline_receipt_hashes": initial_hashes,
            "measurement": "adaptive post-baseline source repair; no accuracy claim",
        },
    )
    for item, session in sessions.items():
        write(out / "sessions" / (item + ".json"), session.snapshot.model_dump(mode="json"))
    return advance(out)


def load(out, item, manifest):
    session = DecisionRefinement(Snapshot.model_validate(read(out / "sessions" / (item + ".json"))))
    public = next(row for row in read(out / "public.json") if row["id"] == item)
    if session.snapshot.public.model_dump(mode="json") != {
        k: v for k, v in public.items() if k != "id"
    }:
        raise ValueError("session inputs differ from sealed public input")
    if session.snapshot.controller.budget.model_dump() != manifest["budget"]:
        raise ValueError("repair budget changed after initialization")
    return session


def cache_request(out, item, request):
    if (
        fingerprint({k: v for k, v in request.items() if k != "request_sha256"})
        != request["request_sha256"]
    ):
        raise ValueError("request digest mismatch")
    path = out / "requests" / item / (request["request_sha256"] + ".request.json")
    record = {"item": item, "request": request}
    if path.exists() and read(path) != record:
        raise ValueError("issued source request changed")
    write(path, record)


def advance(out, provider=None):
    manifest = verify(out)
    progress = []
    with edit(out):
        for item in manifest["ids"]:
            session = load(out, item, manifest)
            while True:
                request = session.next_request()
                write(out / "sessions" / (item + ".json"), session.snapshot.model_dump(mode="json"))
                if request is None:
                    break
                cache_request(out, item, request)
                response_path = (
                    out / "requests" / item / (request["request_sha256"] + ".response.json")
                )
                if not response_path.exists() and provider is not None:
                    try:
                        generated = provider.generate(
                            schema=SCHEMAS[request["phase"]],
                            system_prompt=request["prompt"],
                            payload=request["payload"],
                            max_output_tokens=manifest["max_output_tokens"],
                        )
                    except ProviderCallError as error:
                        session.reject(request["phase"], "provider_error:" + error.reason)
                        write(
                            out / "sessions" / (item + ".json"),
                            session.snapshot.model_dump(mode="json"),
                        )
                        request = None
                        break
                    write(
                        response_path,
                        {
                            "request_sha256": request["request_sha256"],
                            "provider": generated.provider,
                            "model": generated.model_name,
                            "settings": None,
                            "response": generated.parsed.model_dump(mode="json"),
                            "usage": generated.usage,
                            "response_id": generated.response_id,
                            "metadata": generated.metadata,
                        },
                    )
                if not response_path.exists():
                    break
                admission = response_path.with_suffix(".intake.json")
                digest = sha(response_path)
                if admission.exists() and read(admission)["response_sha256"] != digest:
                    raise ValueError("source repair reply changed after intake")
                receipt = read(response_path)
                try:
                    session.submit(receipt)
                except (ValueError, KeyError, RefinementStopped):
                    write(
                        out / "sessions" / (item + ".json"),
                        session.snapshot.model_dump(mode="json"),
                    )
                    raise
                write(admission, {"response_sha256": digest})
            result = session.result()
            result.update(
                status="error" if session.snapshot.failure else "pending" if request else "stopped",
                stop_reason=session.snapshot.controller.stop_reason,
                error=session.snapshot.failure,
                requests_issued=len(session.snapshot.controller.requests),
                phase=request["phase"] if request else None,
            )
            write(out / "results" / (item + ".json"), result)
            progress.append(
                {
                    "id": item,
                    "status": result["status"],
                    "answer": result["answer"],
                    "phase": result["phase"],
                    "stop_reason": result["stop_reason"],
                }
            )
        write(out / "progress.json", {"rows": progress})
    return progress


def prompt_text(request):
    return (
        request["prompt"]
        + "\n\nINPUT:\n"
        + json.dumps(request["payload"], ensure_ascii=False, indent=2)
        + "\n\nJSON SCHEMA:\n"
        + json.dumps(request["schema"], indent=2)
        + "\n"
    )


def export(out, destination):
    manifest = verify(out)
    if destination.exists():
        raise ValueError("archive already exists")
    with edit(out):
        tasks = {}
        for item in manifest["ids"]:
            session = load(out, item, manifest)
            request = session.next_request()
            write(out / "sessions" / (item + ".json"), session.snapshot.model_dump(mode="json"))
            if request is not None:
                cache_request(out, item, request)
                task = "task_" + fingerprint([item, request["request_sha256"]])[:20]
                tasks[task] = {
                    "item": item,
                    "request_sha256": request["request_sha256"],
                    "phase": request["phase"],
                }
        public = {
            "protocol": "source-refinement-frontier-v1",
            "run_sha256": sha(out / "run.json"),
            "tasks": {
                task: {k: v for k, v in binding.items() if k != "item"}
                for task, binding in tasks.items()
            },
        }
        destination.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(destination, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("frontier.json", json.dumps(public, indent=2) + "\n")
            z.writestr(
                "README.md",
                "One task folder per independent filling session. Read its prompt/schema, fill response.json and record the actual model/provider/settings. Return this archive. These are source-owned repairs; no labels or desired answers are included.\n",
            )
            for task, binding in tasks.items():
                request = read(
                    out
                    / "requests"
                    / binding["item"]
                    / (binding["request_sha256"] + ".request.json")
                )["request"]
                z.writestr(task + "/prompt.txt", prompt_text(request))
                z.writestr(
                    task + "/response.json",
                    json.dumps(
                        {
                            "request_sha256": request["request_sha256"],
                            "model": "",
                            "provider": "",
                            "settings": None,
                            "response": None,
                        },
                        indent=2,
                    )
                    + "\n",
                )
        write(out / "frontiers" / (sha(destination) + ".json"), {"public": public, "tasks": tasks})
    return {"tasks": len(tasks), "archive": str(destination)}


def import_replies(out, archive):
    manifest = verify(out)
    with edit(out), zipfile.ZipFile(archive) as z:
        public = json.loads(z.read("frontier.json"))
        maps = [read(p) for p in (out / "frontiers").glob("*.json") if read(p)["public"] == public]
        if not maps or any(m != maps[0] for m in maps):
            raise ValueError("unregistered source repair frontier")
        tasks = maps[0]["tasks"]
        expected = {"README.md", "frontier.json"} | {
            t + "/" + n for t in tasks for n in ("prompt.txt", "response.json")
        }
        if len(z.namelist()) != len(set(z.namelist())) or set(z.namelist()) != expected:
            raise ValueError("unexpected or duplicate archive entry")
        writes = []
        for task, binding in tasks.items():
            request = read(
                out / "requests" / binding["item"] / (binding["request_sha256"] + ".request.json")
            )["request"]
            if z.read(task + "/prompt.txt") != prompt_text(request).encode():
                raise ValueError("source repair prompt changed")
            receipt = json.loads(z.read(task + "/response.json"))
            if receipt.get("response") is None:
                continue
            path = (
                out / "requests" / binding["item"] / (binding["request_sha256"] + ".response.json")
            )
            if path.exists():
                if read(path) != receipt:
                    raise ValueError("cannot overwrite an existing source repair reply")
                continue
            session = load(out, binding["item"], manifest)
            current = session.next_request()
            if current != request:
                raise ValueError("repair frontier belongs to a stale generation")
            # Preflight every supplied reply on an isolated in-memory snapshot
            # before writing any. Acceptance never checks the resulting answer.
            session.submit(receipt)
            writes.append((path, receipt))
        for path, receipt in writes:
            write(path, receipt)
    return {"imported_responses": len(writes)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--action", choices=("prepare", "advance", "export", "import", "run"), required=True
    )
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--public", type=Path)
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--archive", type=Path)
    parser.add_argument("--total", type=int)
    parser.add_argument("--per-owner", type=int)
    parser.add_argument("--max-output-tokens", type=int)
    args = parser.parse_args()
    out = args.out.resolve()
    try:
        if args.action != "prepare":
            manifest = verify(out)
            if (
                (args.total is not None and args.total != manifest["budget"]["total"])
                or (
                    args.per_owner is not None and args.per_owner != manifest["budget"]["per_owner"]
                )
                or (
                    args.max_output_tokens is not None
                    and args.max_output_tokens != manifest["max_output_tokens"]
                )
            ):
                raise ValueError("repair budget and output cap are immutable; prepare a new run")
        if args.action == "prepare":
            if args.public is None or args.baseline is None:
                parser.error("prepare requires public input and original source baseline")
            result = prepare(
                args.public,
                args.baseline,
                out,
                Budget(
                    total=args.total if args.total is not None else 6,
                    per_owner=args.per_owner if args.per_owner is not None else 2,
                ),
                args.max_output_tokens if args.max_output_tokens is not None else 12000,
            )
        elif args.action in {"export", "import"}:
            if args.archive is None:
                parser.error("export/import requires archive")
            result = (
                export(out, args.archive)
                if args.action == "export"
                else import_replies(out, args.archive)
            )
        else:
            provider = None
            if args.action == "run":
                from app.llm.openai_provider import create_structured_output_provider_from_env

                provider = create_structured_output_provider_from_env()
                if provider is None:
                    raise ValueError("no configured provider; repair generation has not run")
            result = advance(out, provider)
        print(json.dumps(result, ensure_ascii=False))
        return int(isinstance(result, list) and any(row.get("status") == "error" for row in result))
    except (ValueError, KeyError, OSError, RefinementStopped) as error:
        parser.exit(2, f"source refinement: {error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
