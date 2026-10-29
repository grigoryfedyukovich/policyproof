#!/usr/bin/env python3
"""Offline v2 refinement: collect review AND question demands before semantic repair."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import zipfile
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT / "bench")]

import direct_measurement as journal  # noqa: E402
from app.translation.decision import PublicInput, Situation, fingerprint, refs  # noqa: E402
from app.translation.direct_policy import (  # noqa: E402
    QuestionProposal,
    decide_document,
    primitive_cards,
    source_fitness,
    validate_policy,
    validate_question,
)
from app.translation.direct_service import (  # noqa: E402
    align_citations,
    question_request,
    review_request,
    scenario_request,
    source_request,
    validate_review,
)
from app.translation.refinement import (  # noqa: E402
    RepairAgenda,
    SourceRevision,
    make_agenda,
    revision_request,
    revision_review_request,
    validate_revision,
)

read, write, immutable = journal.read, journal.write, journal.immutable
TERMINAL = journal.TERMINAL
PROTOCOL = "direct-refinement-v2"


def code_fingerprint():
    paths = [Path(__file__), Path(journal.__file__), *sorted((ROOT / "backend/app").rglob("*.py"))]
    return fingerprint(
        {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}
    )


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


def configure(state):
    state.update(protocol=PROTOCOL, code_sha256=code_fingerprint())
    state.setdefault("task_namespace", "v2")
    state["budgets"] = {
        "structural_source_corrections_per_document": 1,
        "semantic_agendas_per_document": 1,
        "structural_question_corrections_per_item_across_generations": 1,
        "scenario_corrections": 0,
    }
    for doc in state["documents"].values():
        doc.update(structural_used=False, semantic_used=False, generation=0)


def prepare(inputs, out, answer_mode, baseline_freeze=None):
    # The v1 initializer owns public-field refusal and exact source grouping.
    # It creates only initial source requests; no response has been consumed.
    journal.prepare(inputs, out, answer_mode, baseline_freeze)
    state = read(out / "state.json")
    configure(state)
    for doc_id, doc in state["documents"].items():
        doc["initial_task"] = f"d_{doc_id[:20]}-source-0"
        state["tasks"][doc["initial_task"]]["document"] = doc_id
    write(out / "state.json", state)
    return advance(out)


def verify_parent(parent):
    frozen = read(parent / "decision-freeze.json")
    state, public = read(parent / "state.json"), read(parent / "public.json")
    ids = {r["id"] for r in public}
    rows = {r["id"]: r for r in frozen["items"]}
    if len(rows) != len(frozen["items"]) or set(rows) != ids or set(state["items"]) != ids:
        raise ValueError("parent freeze does not cover its exact public cohort")
    if (
        frozen["public_sha256"] != fingerprint(public)
        or state["public_sha256"] != frozen["public_sha256"]
        or state["code_sha256"] != frozen["code_sha256"]
        or fingerprint(state["tasks"]) != frozen["attempts_sha256"]
    ):
        raise ValueError("parent freeze or attempt journal changed")
    for item, row in state["items"].items():
        if row["status"] not in TERMINAL or read(parent / row["result"]) != rows[item]:
            raise ValueError("parent results differ from its completed freeze")
    for tid, task in state["tasks"].items():
        if task["status"] not in {"ACCEPTED", "REJECTED", "CANCELLED"}:
            raise ValueError("parent still has unfinished task attempts")
        frame = read(parent / "requests" / (tid + ".json"))
        digest = fingerprint({k: v for k, v in frame.items() if k != "request_sha256"})
        if frame["request_sha256"] != digest or task["request_sha256"] != digest:
            raise ValueError("parent request changed")
        if "receipt" in task:
            envelope = read(parent / task["receipt"])
            archive = parent / "returned" / (task["archive_sha256"] + ".zip")
            if (
                envelope["request_sha256"] != digest
                or hashlib.sha256(archive.read_bytes()).hexdigest() != task["archive_sha256"]
            ):
                raise ValueError("parent receipt/archive binding changed")
            receipt_id = Path(task["receipt"]).stem
            with zipfile.ZipFile(archive) as submitted:
                if (
                    journal.parse_json(submitted.read(f"tasks/{receipt_id}/response.json"))
                    != envelope
                    or journal.parse_json(submitted.read(f"tasks/{receipt_id}/request.json"))
                    != frame
                ):
                    raise ValueError("parent receipt differs from its original submitted archive")
        if task["status"] == "ACCEPTED":
            value = read(parent / "validated" / (tid + ".json"))
            report = read(parent / "validation" / (tid + ".json"))
            if fingerprint(value) != report["canonical_response_sha256"]:
                raise ValueError("parent validated response changed")
    return state, public


def seed(parent, out):
    """Explicit child experiment, not a reset or continuation of the frozen parent.

    Keep all first replies, failures and the parent freeze. Only identical complete
    request hashes may replay an inherited reply. No evaluator file is consulted.
    """
    state, public_rows = verify_parent(parent)
    public = {r["id"]: r for r in public_rows}
    selected = {}
    for doc_id, doc in state["documents"].items():
        tid = doc["policy_task"]
        receipt_task = (
            doc.get("policy_origin_task", doc.get("revision_task", tid))
            if tid not in state["tasks"]
            else tid
        )
        if state["tasks"][receipt_task]["status"] != "ACCEPTED":
            raise ValueError("seed requires an accepted source model for every document")
        policy = validate_policy(
            public[doc["members"][0]]["policy_text"],
            read(parent / "validated" / (tid + ".json")),
        )
        if receipt_task != tid:
            revision = SourceRevision.model_validate(
                read(parent / "validated" / (receipt_task + ".json"))
            )
            if revision.policy != policy:
                raise ValueError("seed policy differs from its validated revision")
        selected[doc_id] = (tid, fingerprint(policy), receipt_task)
    shutil.copytree(parent, out)
    parent_digest = hashlib.sha256((parent / "decision-freeze.json").read_bytes()).hexdigest()
    history = out / "history" / parent_digest
    history.mkdir(parents=True, exist_ok=True)
    immutable(history / "seed-parent-state.json", state)
    immutable(history / "seed-parent-freeze.json", read(parent / "decision-freeze.json"))
    (out / "decision-freeze.json").unlink()
    state["lineage"] = {
        "parent_freeze_sha256": parent_digest,
        "parent_protocol": state["protocol"],
        "parent_code_sha256": state["code_sha256"],
        "inherited_reply_receipts": sorted(
            {t["receipt"] for t in state["tasks"].values() if "receipt" in t}
        ),
        "selected_source_models": {
            k: {"task_id": v[0], "policy_sha256": v[1], "origin_task": v[2]}
            for k, v in selected.items()
        },
        "qualification": "Adaptive child experiment; inherited attempts are retained, not fresh generation.",
    }
    for task in state["tasks"].values():
        task["lineage_only"] = True
    state["items"] = {
        item: {"document": row["document"], "status": "PENDING", "question_repair_used": False}
        for item, row in state["items"].items()
    }
    state["documents"] = {
        doc_id: {
            "members": doc["members"],
            "stage": "collect",
            "policy_task": selected[doc_id][0],
            "policy_origin_task": selected[doc_id][2],
        }
        for doc_id, doc in state["documents"].items()
    }
    configure(state)
    state["task_namespace"] = "v2_" + parent_digest[:20]
    write(out / "state.json", state)
    return advance(out)


def ensure(out, state, doc_id, tid, frame):
    fresh = tid not in state["tasks"]
    task = journal.ensure(out, state, tid, frame)
    if fresh:
        task.pop("lineage_only", None)
        task["document"] = doc_id
        if task["status"] == "PENDING":
            # Re-evaluate the identical FIRST raw reply even if the parent code
            # rejected it. Preserve that rejection in history; do not refill.
            for old_id, old in state["tasks"].items():
                if (
                    old_id != tid
                    and old.get("lineage_only")
                    and "receipt" in old
                    and old["request_sha256"] == frame["request_sha256"]
                ):
                    task.update(
                        status="RETURNED",
                        receipt=old["receipt"],
                        archive_sha256=old["archive_sha256"],
                        replayed_from=old_id,
                    )
                    break
    return task


def raw(out, task):
    return read(out / task["receipt"])["response"]


def finish(out, state, item, result):
    row = state["items"][item]
    row.update(
        status=result["status"],
        result=f"results/{state['task_namespace']}/{item}-g{state['documents'][row['document']]['generation']}.json",
    )
    immutable(out / row["result"], {"id": item, **result})


def stop(out, state, doc_id, status, reason):
    doc = state["documents"][doc_id]
    doc["stage"] = "done"
    for item in doc["members"]:
        if state["items"][item]["status"] not in TERMINAL:
            finish(out, state, item, {"status": status, "answer": "abstain", "stop": reason})
    for task in state["tasks"].values():
        if (
            task.get("document") == doc_id
            and not task.get("lineage_only")
            and task["status"] == "PENDING"
        ):
            task.update(status="CANCELLED", cancellation=reason)


def bind_question(out, state, doc_id, item, public, policy):
    row, doc = state["items"][item], state["documents"][doc_id]
    if row["status"] == "ERROR" or row.get("question_task"):
        return True
    for _ in range(2):
        previous = row.get("question_previous")
        tid = f"{state['task_namespace']}-i_{item}-g{doc['generation']}-question-{int(previous is not None)}"
        task = ensure(
            out,
            state,
            doc_id,
            tid,
            question_request(
                public[item],
                policy,
                state["answer_mode"],
                previous=previous,
                diagnostics=row.get("question_diagnostics"),
            ),
        )
        if task["status"] == "PENDING":
            return False
        try:
            aligned, changes = align_citations(
                raw(out, task), public[item].question, public=public[item]
            )
            value = validate_question(
                public[item], policy, aligned, answer_mode=state["answer_mode"]
            )
        except ValueError as error:
            journal.reject(out, state, tid, error)
            if row["question_repair_used"]:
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
                return True
            row.update(
                question_repair_used=True,
                question_previous=raw(out, task),
                question_diagnostics=[{"error": str(error)}],
            )
            continue
        journal.accept(out, state, tid, value, changes)
        row["question_task"] = tid
        return True
    raise RuntimeError("question transition bound exceeded")


def fitness(out, tid, text, policy):
    path = out / "diagnostics" / (tid + ".json")
    if not path.exists():
        immutable(path, source_fitness(text, policy))
    return read(path)


def advance(out):
    state, public = load(out)
    for doc_id, doc in state["documents"].items():
        text = public[doc["members"][0]].policy_text
        for _ in range(16):
            stage = doc["stage"]
            if stage == "done":
                break
            if stage == "source":
                previous = doc.get("structural_previous")
                tid = (
                    doc.get("initial_task")
                    if previous is None
                    else f"{state['task_namespace']}-d_{doc_id[:20]}-source-shape-1"
                )
                tid = tid or f"{state['task_namespace']}-d_{doc_id[:20]}-source-0"
                task = ensure(
                    out,
                    state,
                    doc_id,
                    tid,
                    source_request(
                        text, previous=previous, diagnostics=doc.get("structural_diagnostics")
                    ),
                )
                if task["status"] == "PENDING":
                    break
                try:
                    aligned, changes = align_citations(
                        raw(out, task), text, default_source="policy_text"
                    )
                    policy = validate_policy(text, aligned)
                except ValueError as error:
                    journal.reject(out, state, tid, error)
                    if doc["structural_used"]:
                        stop(out, state, doc_id, "ERROR", "source_structural_budget_exhausted")
                        break
                    doc.update(
                        structural_used=True,
                        structural_previous=raw(out, task),
                        structural_diagnostics=[{"error": str(error)}],
                    )
                    continue
                journal.accept(out, state, tid, policy, changes)
                doc.update(policy_task=tid, policy_origin_task=tid, stage="collect")
                continue
            policy = validate_policy(text, read(out / "validated" / (doc["policy_task"] + ".json")))
            if stage == "collect":
                tid = f"{state['task_namespace']}-d_{doc_id[:20]}-g0-review"
                task = ensure(
                    out,
                    state,
                    doc_id,
                    tid,
                    review_request(
                        text, policy, fitness=fitness(out, doc["policy_task"], text, policy)
                    ),
                )
                if task["status"] != "PENDING":
                    try:
                        aligned, changes = align_citations(
                            raw(out, task), text, default_source="policy_text"
                        )
                        review = validate_review(text, policy, aligned)
                    except ValueError as error:
                        journal.reject(out, state, tid, error)
                        stop(out, state, doc_id, "ERROR", "source_review_invalid")
                        break
                    journal.accept(out, state, tid, review, changes)
                    doc["initial_review_task"] = tid
                completed = [
                    bind_question(out, state, doc_id, item, public, policy)
                    for item in doc["members"]
                ]
                if task["status"] == "PENDING" or not all(completed):
                    break
                questions = [
                    (
                        public[i].question,
                        QuestionProposal.model_validate(
                            read(out / "validated" / (state["items"][i]["question_task"] + ".json"))
                        ),
                    )
                    for i in doc["members"]
                    if state["items"][i].get("question_task")
                ]
                agenda = make_agenda(policy, review, questions)
                if not any(q.status != "unsupported" for _, q in questions):
                    doc["stage"] = "scenarios"
                    continue
                if agenda.findings or agenda.target_demands:
                    doc.update(
                        semantic_used=True,
                        agenda=f"agendas/{state['task_namespace']}/{doc_id}.json",
                        previous_policy_task=doc["policy_task"],
                        stage="revision",
                    )
                    immutable(out / doc["agenda"], agenda.model_dump(mode="json"))
                else:
                    doc["stage"] = "scenarios"
                continue
            if stage == "revision":
                agenda = RepairAgenda.model_validate(read(out / doc["agenda"]))
                failed = doc.get("revision_failed")
                tid = (
                    f"{state['task_namespace']}-d_{doc_id[:20]}-revision-{int(failed is not None)}"
                )
                task = ensure(
                    out,
                    state,
                    doc_id,
                    tid,
                    revision_request(
                        text,
                        policy,
                        agenda,
                        failed=failed,
                        diagnostics=doc.get("revision_diagnostics"),
                    ),
                )
                if task["status"] == "PENDING":
                    break
                try:
                    aligned, changes = align_citations(
                        raw(out, task), text, default_source="policy_text"
                    )
                    revision = validate_revision(text, policy, agenda, aligned)
                except ValueError as error:
                    journal.reject(out, state, tid, error)
                    if doc["structural_used"]:
                        stop(out, state, doc_id, "ERROR", "source_structural_budget_exhausted")
                        break
                    doc.update(
                        structural_used=True,
                        revision_failed=raw(out, task),
                        revision_diagnostics=[{"error": str(error)}],
                    )
                    continue
                journal.accept(out, state, tid, revision, changes)
                # Keep policy and ledger separate; never treat the ledger as rules.
                policy_tid = tid + "-policy"
                immutable(
                    out / "validated" / (policy_tid + ".json"),
                    revision.policy.model_dump(mode="json"),
                )
                doc.update(
                    policy_task=policy_tid,
                    policy_origin_task=tid,
                    revision_task=tid,
                    generation=1,
                    stage="post_review",
                )
                doc["prior_questions"] = {
                    i: state["items"][i].get("question_task") for i in doc["members"]
                }
                for item in doc["members"]:
                    row = state["items"][item]
                    for key in ("question_task", "question_previous", "question_diagnostics"):
                        row.pop(key, None)
                continue
            if stage == "post_review":
                agenda = RepairAgenda.model_validate(read(out / doc["agenda"]))
                previous = validate_policy(
                    text, read(out / "validated" / (doc["previous_policy_task"] + ".json"))
                )
                revision = SourceRevision.model_validate(
                    read(out / "validated" / (doc["revision_task"] + ".json"))
                )
                tid = f"{state['task_namespace']}-d_{doc_id[:20]}-g1-review"
                task = ensure(
                    out,
                    state,
                    doc_id,
                    tid,
                    revision_review_request(
                        text,
                        previous,
                        agenda,
                        revision,
                        fitness(out, doc["policy_task"], text, policy),
                    ),
                )
                if task["status"] == "PENDING":
                    break
                try:
                    aligned, changes = align_citations(
                        raw(out, task), text, default_source="policy_text"
                    )
                    review = validate_review(text, policy, aligned)
                except ValueError as error:
                    journal.reject(out, state, tid, error)
                    stop(out, state, doc_id, "ERROR", "source_review_invalid")
                    break
                journal.accept(out, state, tid, review, changes)
                if review.findings:
                    stop(out, state, doc_id, "ABSTAIN", "source_semantic_budget_exhausted")
                    break
                doc["stage"] = "rebind"
                continue
            if stage == "rebind":
                if not all(
                    [
                        bind_question(out, state, doc_id, item, public, policy)
                        for item in doc["members"]
                    ]
                ):
                    break
                doc["stage"] = "scenarios"
                continue
            if stage == "scenarios":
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
                        tid = f"{state['task_namespace']}-i_{item}-g{doc['generation']}-scenario"
                        task = ensure(
                            out,
                            state,
                            doc_id,
                            tid,
                            scenario_request(public[item], policy, question),
                        )
                        if task["status"] == "PENDING":
                            continue
                        try:
                            aligned, changes = align_citations(
                                raw(out, task), public[item].scenario, default_source="scenario"
                            )
                            situation = Situation.model_validate(aligned)
                            result = decide_document(public[item], policy, question, situation)
                        except ValueError as error:
                            journal.reject(out, state, tid, error)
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
                        journal.accept(out, state, tid, situation, changes)
                    else:
                        try:
                            result = decide_document(public[item], policy, question, Situation())
                        except ValueError as error:
                            result = {
                                "status": "ERROR",
                                "answer": "abstain",
                                "stop": "kernel_lowering_failed",
                                "error": str(error),
                            }
                    finish(out, state, item, result)
                if all(state["items"][i]["status"] in TERMINAL for i in doc["members"]):
                    doc["stage"] = "done"
                break
            raise ValueError("unknown document stage: " + stage)
        else:
            raise RuntimeError("finite transition bound exceeded")
    write(out / "state.json", state)
    return status(out)


def status(out):
    state, _ = load(out)
    tasks = state["tasks"]
    receipts = {t["receipt"] for t in tasks.values() if "receipt" in t}
    inherited = set(state.get("lineage", {}).get("inherited_reply_receipts", ()))
    result = {
        "documents": len(state["documents"]),
        "items": len(state["items"]),
        "states": dict(Counter(r["status"] for r in state["items"].values())),
        "pending_phases": dict(
            Counter(t["phase"] for t in tasks.values() if t["status"] == "PENDING")
        ),
        "recorded_replies_total": len(receipts),
        "new_recorded_replies": len(receipts - inherited),
        "reused_tasks": sum(
            "reused_from" in t for t in tasks.values() if not t.get("lineage_only")
        ),
        "replayed_first_replies": sum(
            "replayed_from" in t for t in tasks.values() if not t.get("lineage_only")
        ),
        "semantic_agendas_issued": sum(d["semantic_used"] for d in state["documents"].values()),
        "structural_source_corrections_issued": sum(
            d["structural_used"] for d in state["documents"].values()
        ),
    }
    write(out / "status.json", result)
    return result


def export_pack(out, archive):
    state, _ = load(out)
    pending = {k: v for k, v in state["tasks"].items() if v["status"] == "PENDING"}
    if not pending:
        raise ValueError("no pending tasks to export")
    archive.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive, "x", zipfile.ZIP_DEFLATED) as z:
        z.writestr(
            "README.md",
            "NOT FOR COMMIT. Fill each response.json from its exact request.json. Preserve request hashes and the FIRST reply, even if invalid. Record actual provider/model/settings or explicitly unavailable values. No evaluator data or self-retries. Return the whole ZIP. Source revision and review sessions must not receive scenario tasks.\n",
        )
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
    return {"tasks": len(pending), "phases": dict(Counter(t["phase"] for t in pending.values()))}


def import_pack(out, archive):
    state, _ = load(out)
    blob = Path(archive).read_bytes()
    digest = hashlib.sha256(blob).hexdigest()
    target = out / "returned" / (digest + ".zip")
    target.parent.mkdir(exist_ok=True)
    if not target.exists():
        target.write_bytes(blob)
    prepared = []
    with zipfile.ZipFile(archive) as z:
        if (
            len(z.namelist()) != len(set(z.namelist()))
            or sum(i.file_size for i in z.infolist()) > 200_000_000
        ):
            raise ValueError("duplicate ZIP members or oversized intake")
        for name in z.namelist():
            if not name.startswith("tasks/") or not name.endswith("/response.json"):
                continue
            tid = name.split("/")[1]
            if name != f"tasks/{tid}/response.json" or tid not in state["tasks"]:
                raise ValueError("unknown task identity")
            task = state["tasks"][tid]
            envelope = journal.parse_json(z.read(name))
            if envelope.get("response") is None:
                continue
            if task.get("lineage_only") or task["status"] == "CANCELLED":
                raise ValueError("task is historical or cancelled")
            if journal.parse_json(z.read(f"tasks/{tid}/request.json")) != read(
                out / "requests" / (tid + ".json")
            ):
                raise ValueError("returned request/prompt/schema was changed")
            if envelope.get("request_sha256") != task["request_sha256"]:
                raise ValueError("reply bound to a different request")
            if not isinstance(envelope.get("response"), dict) or any(
                not isinstance(envelope.get(k), str) or not envelope[k].strip()
                for k in ("provider", "model", "settings")
            ):
                raise ValueError("reply needs object response and actual provider/model/settings")
            if task["status"] != "PENDING":
                if read(out / task["receipt"]) != envelope:
                    raise ValueError("first reply already recorded; no overwrite")
                continue
            prepared.append((tid, envelope))
    for tid, envelope in prepared:
        receipt = f"receipts/{tid}.json"
        immutable(out / receipt, envelope)
        state["tasks"][tid].update(status="RETURNED", receipt=receipt, archive_sha256=digest)
    write(out / "state.json", state)
    return {"imported": len(prepared), "archive_sha256": digest}


def freeze(out):
    state, _ = load(out)
    if any(r["status"] not in TERMINAL for r in state["items"].values()):
        raise ValueError("all items must be terminal before freeze")
    value = {
        "protocol": PROTOCOL,
        "code_sha256": state["code_sha256"],
        "public_sha256": state["public_sha256"],
        "items": [read(out / r["result"]) for _, r in sorted(state["items"].items())],
        "attempts_sha256": fingerprint(state["tasks"]),
        "acceptance": state["acceptance"],
        "lineage": state.get("lineage"),
    }
    immutable(out / "decision-freeze.json", value)
    return {"items": len(value["items"]), "freeze_sha256": fingerprint(value)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--action",
        required=True,
        choices=("prepare", "seed", "import", "advance", "status", "export", "freeze"),
    )
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--input", type=Path)
    parser.add_argument("--parent-run", type=Path)
    parser.add_argument("--archive", type=Path)
    parser.add_argument("--baseline-freeze", type=Path)
    parser.add_argument(
        "--answer-mode", choices=("determinate", "conditional"), default="conditional"
    )
    args = parser.parse_args()
    if args.action == "prepare":
        if args.input is None:
            parser.error("prepare requires --input")
        result = prepare(args.input, args.out, args.answer_mode, args.baseline_freeze)
    elif args.action == "seed":
        if args.parent_run is None:
            parser.error("seed requires --parent-run")
        result = seed(args.parent_run, args.out)
    elif args.action in ("import", "export"):
        if args.archive is None:
            parser.error("import/export requires --archive")
        result = (import_pack if args.action == "import" else export_pack)(args.out, args.archive)
    else:
        result = {"advance": advance, "status": status, "freeze": freeze}[args.action](args.out)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
