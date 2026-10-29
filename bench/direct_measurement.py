#!/usr/bin/env python3
"""Offline shared-policy comparison candidate. Never makes provider calls."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import zipfile
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.translation.decision import PublicInput, Situation, fingerprint, refs  # noqa: E402
from app.translation.direct_policy import (  # noqa: E402
    decide_document,
    primitive_cards,
    source_fitness,
    source_hash,
    validate_policy,
    validate_question,
)
from app.translation.direct_service import (  # noqa: E402
    PROTOCOL,
    align_citations,
    question_request,
    review_request,
    scenario_request,
    source_request,
    validate_review,
)

TERMINAL = {"COMMITTED", "CONDITIONAL", "ABSTAIN", "ERROR"}
FORBIDDEN = {"answers", "answer", "evidences", "expected", "label", "gold", "not_answerable"}


def parse_json(raw):
    def pairs(values):
        result = {}
        for key, value in values:
            if key in result:
                raise ValueError("duplicate JSON key: " + key)
            result[key] = value
        return result

    def invalid_constant(value):
        raise ValueError("non-JSON numeric constant: " + value)

    return json.loads(raw, object_pairs_hook=pairs, parse_constant=invalid_constant)


def read(path):
    return parse_json(Path(path).read_bytes())


def write(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def immutable(path, value):
    path = Path(path)
    if path.exists():
        if read(path) != value:
            raise ValueError("refusing to replace immutable evidence: " + str(path))
    else:
        write(path, value)


def code_fingerprint():
    paths = [Path(__file__), *sorted((ROOT / "backend/app").rglob("*.py"))]
    return fingerprint(
        {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}
    )


def prepare(inputs, out, answer_mode, baseline_freeze=None):
    values = read(inputs)
    if not isinstance(values, list) or not values:
        raise ValueError("input must be a nonempty list of public items")
    docs, items, public = {}, {}, []
    for value in values:
        if FORBIDDEN & value.keys():
            raise ValueError("evaluator fields must be stored outside public inputs")
        item = str(value["id"])
        if not re.fullmatch(r"[A-Za-z0-9_-]+", item) or item in items:
            raise ValueError("item IDs must be unique safe identifiers")
        p = PublicInput.model_validate({k: value[k] for k in PublicInput.model_fields})
        doc = source_hash(p.policy_text)
        docs.setdefault(
            doc,
            {"members": [], "stage": "source", "generation": 0, "repair_used": False, "reviews": 0},
        )["members"].append(item)
        items[item] = {"document": doc, "status": "PENDING", "question_repair_used": False}
        public.append({"id": item, **p.model_dump(mode="json")})
    out.mkdir(parents=True, exist_ok=False)
    immutable(out / "public.json", public)
    state = {
        "protocol": PROTOCOL,
        "code_sha256": code_fingerprint(),
        "answer_mode": answer_mode,
        "public_sha256": fingerprint(public),
        "documents": docs,
        "items": items,
        "tasks": {},
        "budgets": {
            "source_repairs_per_document": 1,
            "question_repairs_per_item": 1,
            "scenario_repairs": 0,
        },
        "acceptance": {
            "qualification": "development comparison; no held-out accuracy claim",
            "require_both": [
                "coverage strictly above September baseline",
                "correct/wrong ratio strictly above September baseline",
            ],
            "baseline_freeze_sha256": hashlib.sha256(Path(baseline_freeze).read_bytes()).hexdigest()
            if baseline_freeze
            else None,
            "conditional_scoring": "separate strict branch scoring; never first-label TP/TN",
        },
    }
    write(out / "state.json", state)
    advance(out)


def load(out):
    state = read(out / "state.json")
    if state["protocol"] != PROTOCOL or state["code_sha256"] != code_fingerprint():
        raise ValueError("run belongs to different source code; use its saved release")
    public = read(out / "public.json")
    if fingerprint(public) != state["public_sha256"]:
        raise ValueError("immutable public inputs changed")
    return state, {
        r["id"]: PublicInput.model_validate({k: r[k] for k in PublicInput.model_fields})
        for r in public
    }


def ensure(out, state, task_id, request):
    tasks = state["tasks"]
    if task_id not in tasks:
        tasks[task_id] = {
            "status": "PENDING",
            "phase": request["phase"],
            "request_sha256": request["request_sha256"],
        }
        immutable(out / "requests" / (task_id + ".json"), request)
        if request["phase"] in {"question", "review", "scenario"}:
            for other_id, other in tasks.items():
                if (
                    other_id != task_id
                    and other["status"] == "ACCEPTED"
                    and other["request_sha256"] == request["request_sha256"]
                ):
                    tasks[task_id].update(other, reused_from=other_id)
                    for directory in ("validated", "validation"):
                        immutable(
                            out / directory / (task_id + ".json"),
                            read(out / directory / (other_id + ".json")),
                        )
                    break
    elif tasks[task_id]["request_sha256"] != request["request_sha256"]:
        raise ValueError("task dependency changed without a new identity")
    return tasks[task_id]


def response(out, state, task_id):
    task = state["tasks"][task_id]
    return read(out / task["receipt"])["response"] if task["status"] != "PENDING" else None


def accept(out, state, task_id, value, alignments=()):
    state["tasks"][task_id]["status"] = "ACCEPTED"
    immutable(out / "validated" / (task_id + ".json"), value.model_dump(mode="json"))
    immutable(
        out / "validation" / (task_id + ".json"),
        {
            "accepted": True,
            "canonical_response_sha256": fingerprint(value),
            "citation_alignments": list(alignments),
        },
    )


def reject(out, state, task_id, error):
    state["tasks"][task_id]["status"] = "REJECTED"
    immutable(out / "validation" / (task_id + ".json"), {"accepted": False, "error": str(error)})


def finish(out, state, item, value):
    row = state["items"][item]
    row["status"] = value["status"]
    row["result"] = f"results/{item}-g{state['documents'][row['document']]['generation']}.json"
    immutable(out / row["result"], {"id": item, **value})


def stop_document(out, state, doc, status, reason):
    doc["stage"] = "done"
    for item in doc["members"]:
        finish(out, state, item, {"status": status, "answer": "abstain", "stop": reason})


def repair_source(doc, previous, diagnostics):
    if doc["repair_used"]:
        return False
    doc.update(stage="source", repair_used=True, previous=previous, diagnostics=diagnostics)
    return True


def advance(out):
    state, public = load(out)
    for doc_id, doc in state["documents"].items():
        text = public[doc["members"][0]].policy_text
        # State transitions are finite; a new model dependency ends this loop.
        for _ in range(12):
            if doc["stage"] == "done":
                break
            if doc["stage"] == "source":
                frame = source_request(
                    text, previous=doc.get("previous"), diagnostics=doc.get("diagnostics")
                )
                tid = f"d_{doc_id[:20]}-source-{int(doc['repair_used'])}"
                task = ensure(out, state, tid, frame)
                raw = response(out, state, tid)
                if task["status"] == "PENDING":
                    break
                try:
                    aligned, alignments = align_citations(raw, text, default_source="policy_text")
                    policy = validate_policy(text, aligned)
                except ValueError as error:
                    reject(out, state, tid, error)
                    if repair_source(doc, raw, [{"kind": "structural", "error": str(error)}]):
                        continue
                    stop_document(out, state, doc, "ERROR", "source_validation_budget_exhausted")
                    break
                accept(out, state, tid, policy, alignments)
                doc.update(policy_task=tid, stage="review")
                continue
            policy = validate_policy(text, read(out / "validated" / (doc["policy_task"] + ".json")))
            if doc["stage"] == "review":
                tid = f"d_{doc_id[:20]}-review-{int(doc['repair_used'])}"
                fitness_path = out / "diagnostics" / (doc["policy_task"] + ".json")
                if not fitness_path.exists():
                    immutable(fitness_path, source_fitness(text, policy))
                task = ensure(
                    out, state, tid, review_request(text, policy, fitness=read(fitness_path))
                )
                if task["status"] == "PENDING":
                    break
                try:
                    aligned, alignments = align_citations(
                        response(out, state, tid), text, default_source="policy_text"
                    )
                    review = validate_review(text, policy, aligned)
                except ValueError as error:
                    reject(out, state, tid, error)
                    stop_document(out, state, doc, "ERROR", "source_review_invalid")
                    break
                accept(out, state, tid, review, alignments)
                if review.findings:
                    diagnostics = [f.model_dump(mode="json") for f in review.findings]
                    if repair_source(doc, policy.model_dump(mode="json"), diagnostics):
                        continue
                    stop_document(out, state, doc, "ABSTAIN", "source_review_budget_exhausted")
                    break
                doc["stage"] = "questions"
                continue
            if doc["stage"] == "questions":
                pending, missing = False, []
                for item in doc["members"]:
                    row = state["items"][item]
                    if row.get("question_task") or row["status"] == "ERROR":
                        if row.get("question_task"):
                            accepted = read(out / "validated" / (row["question_task"] + ".json"))
                            if accepted["status"] == "missing_target":
                                missing.append(
                                    {
                                        "question": public[item].question,
                                        "missing_target": accepted["missing_target"],
                                        "evidence": accepted["evidence"],
                                    }
                                )
                        continue
                    prior = row.get("question_previous")
                    frame = question_request(
                        public[item],
                        policy,
                        state["answer_mode"],
                        previous=prior,
                        diagnostics=row.get("question_diagnostics"),
                    )
                    tid = f"i_{item}-g{doc['generation']}-question-{int(prior is not None)}"
                    task = ensure(out, state, tid, frame)
                    if task["status"] == "PENDING":
                        pending = True
                        continue
                    raw = response(out, state, tid)
                    try:
                        aligned, alignments = align_citations(
                            raw, public[item].question, public=public[item]
                        )
                        question = validate_question(
                            public[item], policy, aligned, answer_mode=state["answer_mode"]
                        )
                    except ValueError as error:
                        reject(out, state, tid, error)
                        if not row["question_repair_used"]:
                            row.update(
                                question_repair_used=True,
                                question_previous=raw,
                                question_diagnostics=[{"error": str(error)}],
                            )
                            pending = True
                        else:
                            finish(
                                out,
                                state,
                                item,
                                {
                                    "status": "ERROR",
                                    "answer": "abstain",
                                    "stop": "question_validation_budget_exhausted",
                                },
                            )
                        continue
                    accept(out, state, tid, question, alignments)
                    row["question_task"] = tid
                    if question.status == "missing_target":
                        missing.append(
                            {
                                "question": public[item].question,
                                "missing_target": question.missing_target.model_dump(mode="json"),
                                "evidence": [c.model_dump() for c in question.evidence],
                            }
                        )
                if pending:
                    # Materialize any established structural repairs in this
                    # advance; no need for an empty extra operator invocation.
                    for item in doc["members"]:
                        row = state["items"][item]
                        if (
                            row.get("question_previous") is not None
                            and not row.get("question_task")
                            and row["status"] != "ERROR"
                        ):
                            tid = f"i_{item}-g{doc['generation']}-question-1"
                            ensure(
                                out,
                                state,
                                tid,
                                question_request(
                                    public[item],
                                    policy,
                                    state["answer_mode"],
                                    previous=row["question_previous"],
                                    diagnostics=row["question_diagnostics"],
                                ),
                            )
                    break
                if missing and not doc["repair_used"]:
                    doc.setdefault("prior_generations", []).append(
                        {
                            "generation": doc["generation"],
                            "policy_task": doc["policy_task"],
                            "questions": {
                                i: state["items"][i].get("question_task") for i in doc["members"]
                            },
                        }
                    )
                    doc["generation"] += 1
                    for item in doc["members"]:
                        row = state["items"][item]
                        row["status"] = "PENDING"
                        for key in (
                            "question_task",
                            "question_previous",
                            "question_diagnostics",
                            "result",
                        ):
                            row.pop(key, None)
                    repair_source(
                        doc,
                        policy.model_dump(mode="json"),
                        [{"kind": "missing_target_batch", "questions": missing}],
                    )
                    continue
                doc["stage"] = "scenarios"
                continue
            if doc["stage"] == "scenarios":
                for item in doc["members"]:
                    row = state["items"][item]
                    if row["status"] in TERMINAL:
                        continue
                    question = validate_question(
                        public[item],
                        policy,
                        read(out / "validated" / (row["question_task"] + ".json")),
                        answer_mode=state["answer_mode"],
                    )
                    if question.status != "supported":
                        finish(
                            out,
                            state,
                            item,
                            decide_document(public[item], policy, question, Situation()),
                        )
                        continue
                    if primitive_cards(policy, refs(question.goal.query)):
                        tid = f"i_{item}-g{doc['generation']}-scenario"
                        task = ensure(
                            out, state, tid, scenario_request(public[item], policy, question)
                        )
                        if task["status"] == "PENDING":
                            continue
                        raw = response(out, state, tid)
                        try:
                            aligned, alignments = align_citations(
                                raw, public[item].scenario, default_source="scenario"
                            )
                            situation = Situation.model_validate(aligned)
                            result = decide_document(public[item], policy, question, situation)
                        except ValueError as error:
                            reject(out, state, tid, error)
                            finish(
                                out,
                                state,
                                item,
                                {
                                    "status": "ERROR",
                                    "answer": "abstain",
                                    "stop": "scenario_validation_failed",
                                    "error": str(error),
                                },
                            )
                            continue
                        accept(out, state, tid, situation, alignments)
                    else:
                        try:
                            result = decide_document(public[item], policy, question, Situation())
                        except ValueError as error:
                            finish(
                                out,
                                state,
                                item,
                                {
                                    "status": "ERROR",
                                    "answer": "abstain",
                                    "stop": "kernel_lowering_failed",
                                    "error": str(error),
                                },
                            )
                            continue
                    finish(out, state, item, result)
                if all(state["items"][i]["status"] in TERMINAL for i in doc["members"]):
                    doc["stage"] = "done"
                break
        else:
            raise RuntimeError("finite transition bound exceeded")
    write(out / "state.json", state)
    return status(out)


def status(out):
    state, _ = load(out)
    report = {
        "documents": len(state["documents"]),
        "items": len(state["items"]),
        "states": dict(Counter(r["status"] for r in state["items"].values())),
        "pending_phases": dict(
            Counter(t["phase"] for t in state["tasks"].values() if t["status"] == "PENDING")
        ),
        "accepted_tasks": sum(t["status"] == "ACCEPTED" for t in state["tasks"].values()),
        "rejected_tasks": sum(t["status"] == "REJECTED" for t in state["tasks"].values()),
        "recorded_replies": len({t["receipt"] for t in state["tasks"].values() if "receipt" in t}),
        "reused_tasks": sum("reused_from" in t for t in state["tasks"].values()),
    }
    write(out / "status.json", report)
    return report


def export_pack(out, archive):
    state, _ = load(out)
    pending = {k: v for k, v in state["tasks"].items() if v["status"] == "PENDING"}
    if not pending:
        raise ValueError("no pending tasks to export")
    archive.parent.mkdir(parents=True, exist_ok=True)
    instructions = """# Filling tasks — direct-policy-v1

NOT FOR COMMIT. Fill each tasks/*/response.json from its unchanged request.json.
Preserve every request and its request_sha256. Never use evaluator annotations.
Record the actual filling provider/interface and model; if the exact serving
model or settings are unavailable, explicitly say 'not exposed' / 'not recorded'.
Do not copy the model name from an earlier task or use an invented model name.
Set response to the complete object required by that request's schema.
Keep the FIRST reply even if invalid. Do not fix it in place or run self-retries;
the operator will validate it and issue a separately bound repair when allowed.
Return the entire ZIP. No source code or operator/evaluator checkpoint is needed.
Source reviews require independent comparison with the complete source. A valid
proof or exact citation alone does not establish English completeness.
"""
    with zipfile.ZipFile(archive, "x", zipfile.ZIP_DEFLATED) as z:
        z.writestr("README.md", instructions)
        z.writestr("manifest.json", json.dumps({"protocol": PROTOCOL, "tasks": pending}, indent=2))
        for tid, task in sorted(pending.items()):
            z.writestr(
                f"tasks/{tid}/request.json", (out / "requests" / (tid + ".json")).read_bytes()
            )
            z.writestr(
                f"tasks/{tid}/response.json",
                json.dumps(
                    {
                        "request_sha256": task["request_sha256"],
                        "provider": "",
                        "model": "",
                        "settings": "",
                        "response": None,
                    },
                    indent=2,
                ),
            )
    return {
        "archive": str(archive),
        "tasks": len(pending),
        "phases": dict(Counter(t["phase"] for t in pending.values())),
    }


def import_pack(out, archive):
    state, _ = load(out)
    raw_archive = Path(archive).read_bytes()
    digest = hashlib.sha256(raw_archive).hexdigest()
    target = out / "returned" / (digest + ".zip")
    target.parent.mkdir(exist_ok=True)
    if not target.exists():
        target.write_bytes(raw_archive)
    prepared = []
    with zipfile.ZipFile(archive) as z:
        if len(z.namelist()) != len(set(z.namelist())):
            raise ValueError("archive has duplicate member paths")
        if sum(i.file_size for i in z.infolist()) > 200_000_000:
            raise ValueError("returned pack exceeds 200 MB uncompressed limit")
        for name in z.namelist():
            if not name.startswith("tasks/") or not name.endswith("/response.json"):
                continue
            tid = name.split("/")[1]
            if name != f"tasks/{tid}/response.json" or tid not in state["tasks"]:
                raise ValueError("unknown task identity")
            envelope = parse_json(z.read(name))
            if envelope.get("response") is None:
                continue
            task = state["tasks"][tid]
            frame = read(out / "requests" / (tid + ".json"))
            if parse_json(z.read(f"tasks/{tid}/request.json")) != frame:
                raise ValueError("returned request/prompt/schema was changed")
            if envelope.get("request_sha256") != task["request_sha256"]:
                raise ValueError("reply is bound to a different request")
            if not isinstance(envelope.get("response"), dict) or any(
                not isinstance(envelope.get(k), str) or not envelope[k].strip()
                for k in ("provider", "model", "settings")
            ):
                raise ValueError(
                    "reply needs an object response and actual provider/model/settings metadata"
                )
            receipt = f"receipts/{tid}.json"
            if task["status"] != "PENDING":
                if read(out / task["receipt"]) != envelope:
                    raise ValueError("first reply already recorded; no overwrite or silent refill")
                continue
            prepared.append((tid, receipt, envelope))
    # Validate the entire intake before recording any task mutation. The raw
    # submitted archive is preserved even for a rejected intake.
    for tid, receipt, envelope in prepared:
        immutable(out / receipt, envelope)
        state["tasks"][tid].update(status="RETURNED", receipt=receipt, archive_sha256=digest)
    write(out / "state.json", state)
    return {"imported": len(prepared), "returned_archive_sha256": digest}


def freeze(out):
    state, _ = load(out)
    if any(r["status"] not in TERMINAL for r in state["items"].values()):
        raise ValueError("all items must be terminal before the decision freeze")
    rows = [read(out / row["result"]) for _, row in sorted(state["items"].items())]
    value = {
        "protocol": PROTOCOL,
        "code_sha256": state["code_sha256"],
        "public_sha256": state["public_sha256"],
        "items": rows,
        "attempts_sha256": fingerprint(state["tasks"]),
        "acceptance": state["acceptance"],
    }
    immutable(out / "decision-freeze.json", value)
    return {"items": len(rows), "freeze_sha256": fingerprint(value)}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--action",
        required=True,
        choices=("prepare", "advance", "status", "export", "import", "freeze"),
    )
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--input", type=Path)
    p.add_argument("--archive", type=Path)
    p.add_argument("--baseline-freeze", type=Path)
    p.add_argument("--answer-mode", choices=("determinate", "conditional"), default="conditional")
    args = p.parse_args()
    if args.action == "prepare" and args.input is None:
        p.error("prepare requires --input")
    if args.action in {"export", "import"} and args.archive is None:
        p.error("export/import requires --archive")
    if args.action == "prepare":
        prepare(args.input, args.out, args.answer_mode, args.baseline_freeze)
        result = status(args.out)
    elif args.action in ("export", "import"):
        result = (export_pack if args.action == "export" else import_pack)(args.out, args.archive)
    else:
        result = {"advance": advance, "status": status, "freeze": freeze}[args.action](args.out)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
