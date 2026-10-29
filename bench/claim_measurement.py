#!/usr/bin/env python3
"""Offline claim-first experiment. Never reads evaluators or calls a model API."""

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
sys.path[:0] = [str(ROOT / "backend"), str(ROOT / "bench")]

import direct_measurement as journal  # noqa: E402
from app.translation.claim_policy import (  # noqa: E402
    PROTOCOL,
    ClaimProgram,
    ClaimProposal,
    SupportedClaim,
    audit_request,
    claim_request,
    decide_claim,
    policy_request,
    review_request,
    validate_response,
)
from app.translation.decision import PublicInput, Situation, fingerprint, refs  # noqa: E402
from app.translation.direct_policy import QuestionProposal, primitive_cards  # noqa: E402
from app.translation.direct_service import scenario_request  # noqa: E402

read, write, immutable = journal.read, journal.write, journal.immutable
TERMINAL = journal.TERMINAL
ROLE = {
    "claim": "claim",
    "claim_shape": "claim",
    "claim_review": "review",
    "claim_policy": "policy",
    "claim_policy_shape": "policy",
    "claim_policy_repair": "policy",
    "claim_audit": "review",
    "scenario": "scenario",
}
GUIDE = """NOT FOR COMMIT. Fill response.json from the entire exact request.json.
Keep EVERY nonresponse member byte-for-byte unchanged and return the whole ZIP.
Use a fresh session for this role only. Claim context resolves referents only;
policy-writing sessions must not receive claim/scenario packs or their chats.
Review sessions must be independent of authors. Preserve the FIRST response,
including invalid ones. No self-retries. Record actual provider/model/settings,
or explicit unavailable values. Never invent metadata or use evaluator/operator
files, external search or desired verdicts. A changed request is a new task,
not a refill of an old response. The operator owns all bounded corrections.
Read the discriminated response schema: unsupported claims need a specific
rejection kind/feature, supported claims need a complete typed goal. ClaimProgram
contains the complete policy, unchanged claim hash and evidenced exclusions.
Exclusions cannot overlap represented rule/gap/diagnostic evidence. An unknown
governing scope remains blocking. Independent audits must inspect the full
source, not merely quoted passages; they return findings, not a rewritten model.
"""


def code_fingerprint():
    paths = [
        Path(__file__),
        Path(journal.__file__),
        ROOT / "bench/claim_score.py",
        ROOT / "bench/validate_claim_pack.py",
        *sorted((ROOT / "backend/app").rglob("*.py")),
    ]
    return fingerprint(
        {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}
    )


def load(out):
    state = read(out / "state.json")
    rows = read(out / "public.json")
    if state["protocol"] != PROTOCOL or state["code_sha256"] != code_fingerprint():
        raise ValueError("run belongs to different source code; use its exact saved release")
    if fingerprint(rows) != state["public_sha256"]:
        raise ValueError("immutable public inputs changed")
    if {r["id"] for r in rows} != set(state["items"]) or len(rows) != len(state["items"]):
        raise ValueError("run/public cohort changed")
    for tid, task in state["tasks"].items():
        frame = read(out / "requests" / (tid + ".json"))
        if task["request_sha256"] != frame["request_sha256"] or frame[
            "request_sha256"
        ] != fingerprint({k: v for k, v in frame.items() if k != "request_sha256"}):
            raise ValueError("immutable request changed")
        if (
            task["status"] == "ACCEPTED"
            and fingerprint(read(out / "validated" / (tid + ".json")))
            != read(out / "validation" / (tid + ".json"))["canonical_response_sha256"]
        ):
            raise ValueError("accepted canonical response changed")
    return state, {
        r["id"]: PublicInput.model_validate({k: r[k] for k in PublicInput.model_fields})
        for r in rows
    }


def prepare(inputs, out, answer_mode, baseline_freeze=None):
    if answer_mode not in {"determinate", "conditional"}:
        raise ValueError("invalid answer mode")
    values = read(inputs)
    if not isinstance(values, list) or not values:
        raise ValueError("input must be a nonempty public item list")
    public, items = [], {}
    for value in values:
        if set(value) != {"id", *PublicInput.model_fields}:
            raise ValueError(
                "only id and exact public fields are allowed; keep evaluators separate"
            )
        item = str(value["id"])
        if not re.fullmatch(r"[A-Za-z0-9_-]+", item) or item in items:
            raise ValueError("item IDs must be unique safe identifiers")
        p = PublicInput.model_validate({k: value[k] for k in PublicInput.model_fields})
        public.append({"id": item, **p.model_dump(mode="json")})
        items[item] = {
            "status": "PENDING",
            "stage": "claim",
            "generation": 0,
            "claim_shape_used": False,
            "policy_shape_used": False,
            "semantic_used": False,
            "claim_review_used": False,
        }
    state = {
        "protocol": PROTOCOL,
        "code_sha256": code_fingerprint(),
        "public_sha256": fingerprint(public),
        "answer_mode": answer_mode,
        "items": items,
        "tasks": {},
        "budgets": {
            "claim_structural_corrections": 1,
            "unsupported_claim_reviews": 1,
            "policy_structural_corrections_across_generations": 1,
            "policy_semantic_repairs": 1,
            "scenario_corrections": 0,
            "audit_corrections": 0,
        },
        "acceptance": {
            "qualification": "adaptive development; no held-out accuracy claim",
            "baseline_freeze_sha256": hashlib.sha256(baseline_freeze.read_bytes()).hexdigest()
            if baseline_freeze
            else None,
            "require_both": ["greater committed coverage", "greater correct/wrong ratio"],
            "conditional_scoring": "separate; never first-label TP/TN",
        },
    }
    out.mkdir(parents=True, exist_ok=False)
    immutable(out / "public.json", public)
    write(out / "state.json", state)
    return advance(out)


def ensure(out, state, item, tid, frame):
    if tid in state["tasks"]:
        if state["tasks"][tid]["request_sha256"] != frame["request_sha256"]:
            raise ValueError("task dependency changed without a new identity")
        return state["tasks"][tid]
    task = {
        "status": "PENDING",
        "phase": frame["phase"],
        "item": item,
        "request_sha256": frame["request_sha256"],
    }
    immutable(out / "requests" / (tid + ".json"), frame)
    for old_id, old in state["tasks"].items():
        if old["status"] == "ACCEPTED" and old["request_sha256"] == frame["request_sha256"]:
            task.update(old, item=item, reused_from=old_id)
            for directory in ("validated", "validation"):
                immutable(
                    out / directory / (tid + ".json"), read(out / directory / (old_id + ".json"))
                )
            break
    state["tasks"][tid] = task
    return task


def consume(out, state, tid):
    task = state["tasks"][tid]
    if task["status"] == "ACCEPTED":
        return validate_response(
            read(out / "requests" / (tid + ".json")), read(out / task["receipt"])["response"]
        )[0]
    frame = read(out / "requests" / (tid + ".json"))
    try:
        value, changes = validate_response(frame, read(out / task["receipt"])["response"])
    except ValueError as error:
        journal.reject(out, state, tid, error)
        raise
    journal.accept(out, state, tid, value, changes)
    return value


def finish(out, state, item, result):
    row = state["items"][item]
    artifact = {"id": item, **result}
    row.update(
        status=result["status"],
        stage="done",
        result=f"results/{item}.json",
        result_sha256=fingerprint(artifact),
    )
    immutable(out / row["result"], artifact)


def stop(out, state, item, status, reason):
    finish(out, state, item, {"status": status, "answer": "abstain", "stop": reason})


def freeze_claim(out, row, item, proposal, origin):
    row.update(claim=f"claims/{item}.json", claim_origin_task=origin)
    immutable(out / row["claim"], proposal.model_dump(mode="json"))
    row["claim_sha256"] = fingerprint(proposal)


def current_claim(out, row):
    value = ClaimProposal.model_validate(read(out / row["claim"]))
    if fingerprint(value) != row["claim_sha256"]:
        raise ValueError("frozen claim changed")
    origin = read(out / "validated" / (row["claim_origin_task"] + ".json"))
    expected = origin["proposal"] if "proposal" in origin else origin
    if value.model_dump(mode="json") != expected:
        raise ValueError("frozen claim differs from its accepted origin")
    return value


def advance(out):
    state, public = load(out)
    for item, row in state["items"].items():
        p = public[item]
        for _ in range(20):
            stage = row["stage"]
            if stage == "done":
                break
            if stage == "claim":
                tid = f"i_{item}-claim-{int(row['claim_shape_used'])}"
                task = ensure(
                    out,
                    state,
                    item,
                    tid,
                    claim_request(
                        p,
                        state["answer_mode"],
                        failed=row.get("claim_failed"),
                        diagnostics=row.get("claim_diagnostics"),
                    ),
                )
                if task["status"] == "PENDING":
                    break
                try:
                    proposal = consume(out, state, tid)
                except ValueError as error:
                    if row["claim_shape_used"]:
                        stop(out, state, item, "ERROR", "claim_structural_budget_exhausted")
                        break
                    row.update(
                        claim_shape_used=True,
                        claim_failed=read(out / task["receipt"])["response"],
                        claim_diagnostics=[{"error": str(error)}],
                    )
                    continue
                row["candidate_task"] = tid
                if not isinstance(proposal.claim, SupportedClaim):
                    row["stage"] = "claim_review"
                else:
                    freeze_claim(out, row, item, proposal, tid)
                    row["stage"] = "policy"
                continue
            if stage == "claim_review":
                candidate = ClaimProposal.model_validate(
                    read(out / "validated" / (row["candidate_task"] + ".json"))
                )
                tid = f"i_{item}-rejection-review"
                task = ensure(
                    out, state, item, tid, review_request(p, candidate, state["answer_mode"])
                )
                row["claim_review_used"] = True
                if task["status"] == "PENDING":
                    break
                try:
                    review = consume(out, state, tid)
                except ValueError:
                    stop(out, state, item, "ERROR", "claim_review_invalid")
                    break
                freeze_claim(out, row, item, review.proposal, tid)
                if not isinstance(review.proposal.claim, SupportedClaim):
                    finish(
                        out,
                        state,
                        item,
                        {
                            "status": "ABSTAIN",
                            "answer": "abstain",
                            "stop": "audited_unsupported_question",
                            "rejection_kind": review.proposal.claim.kind,
                            "claim_sha256": fingerprint(review.proposal),
                        },
                    )
                    break
                row["stage"] = "policy"
                continue
            proposal = current_claim(out, row)
            if stage == "policy":
                previous = (
                    ClaimProgram.model_validate(row["semantic_previous"])
                    if row.get("semantic_previous")
                    else None
                )
                tid = f"i_{item}-policy-g{row['generation']}-shape{int(row.get('policy_failed') is not None)}"
                task = ensure(
                    out,
                    state,
                    item,
                    tid,
                    policy_request(
                        p,
                        proposal,
                        previous=previous,
                        findings=row.get("semantic_findings"),
                        failed=row.get("policy_failed"),
                        diagnostics=row.get("policy_diagnostics"),
                    ),
                )
                if task["status"] == "PENDING":
                    break
                try:
                    program = consume(out, state, tid)
                except ValueError as error:
                    if row["policy_shape_used"]:
                        stop(out, state, item, "ERROR", "policy_structural_budget_exhausted")
                        break
                    row.update(
                        policy_shape_used=True,
                        policy_failed=read(out / task["receipt"])["response"],
                        policy_diagnostics=[{"error": str(error)}],
                    )
                    continue
                row.update(program_task=tid, stage="audit")
                continue
            program = ClaimProgram.model_validate(
                read(out / "validated" / (row["program_task"] + ".json"))
            )
            if stage == "audit":
                tid = f"i_{item}-audit-g{row['generation']}"
                task = ensure(out, state, item, tid, audit_request(p, proposal, program))
                if task["status"] == "PENDING":
                    break
                try:
                    audit = consume(out, state, tid)
                except ValueError:
                    stop(out, state, item, "ERROR", "claim_program_audit_invalid")
                    break
                row["audit_task"] = tid
                if any(f.kind == "claim" for f in audit.findings):
                    stop(out, state, item, "ABSTAIN", "claim_fidelity_failed")
                    break
                if audit.findings:
                    if row["semantic_used"]:
                        stop(out, state, item, "ABSTAIN", "claim_policy_semantic_budget_exhausted")
                        break
                    row.update(
                        semantic_used=True,
                        generation=1,
                        stage="policy",
                        semantic_previous=program.model_dump(mode="json"),
                        semantic_findings=[f.model_dump(mode="json") for f in audit.findings],
                    )
                    row.pop("policy_failed", None)
                    row.pop("policy_diagnostics", None)
                    continue
                row["stage"] = "scenario"
                continue
            if stage == "scenario":
                question = QuestionProposal(
                    status="supported",
                    goal=proposal.claim.goal,
                    evidence=proposal.claim.evidence,
                    reason=proposal.claim.reason,
                )
                situation = Situation()
                if primitive_cards(program.policy, refs(proposal.claim.goal.query)):
                    tid = f"i_{item}-scenario"
                    task = ensure(
                        out, state, item, tid, scenario_request(p, program.policy, question)
                    )
                    if task["status"] == "PENDING":
                        break
                    try:
                        situation = consume(out, state, tid)
                    except ValueError:
                        stop(out, state, item, "ERROR", "scenario_validation_failed")
                        break
                try:
                    result = decide_claim(p, proposal, program, situation)
                except ValueError as error:
                    result = {
                        "status": "ERROR",
                        "answer": "abstain",
                        "stop": "claim_kernel_validation_failed",
                        "error": str(error),
                    }
                finish(out, state, item, {**result, "audit_task": row["audit_task"]})
                break
            raise ValueError("unknown claim stage")
        else:
            raise RuntimeError("finite claim transition bound exceeded")
    write(out / "state.json", state)
    return status(out)


def status(out):
    state, _ = load(out)
    tasks = state["tasks"]
    result = {
        "items": len(state["items"]),
        "states": dict(Counter(r["status"] for r in state["items"].values())),
        "pending_phases": dict(
            Counter(t["phase"] for t in tasks.values() if t["status"] == "PENDING")
        ),
        "recorded_first_replies": len({t["receipt"] for t in tasks.values() if "receipt" in t}),
        "exact_request_reuses": sum("reused_from" in t for t in tasks.values()),
        "semantic_repairs_issued": sum(r["semantic_used"] for r in state["items"].values()),
        "rejection_reviews_issued": sum(r["claim_review_used"] for r in state["items"].values()),
    }
    write(out / "status.json", result)
    return result


def export_pack(out, archive, role=None):
    state, _ = load(out)
    pending = {
        k: v
        for k, v in state["tasks"].items()
        if v["status"] == "PENDING" and (role is None or ROLE[v["phase"]] == role)
    }
    if not pending:
        raise ValueError("no pending tasks for that role")
    roles = {ROLE[t["phase"]] for t in pending.values()}
    if len(roles) != 1:
        raise ValueError("export claim, policy, independent review and scenario roles separately")
    role = roles.pop()
    manifest = {"protocol": PROTOCOL, "role": role, "tasks": pending}
    manifest["export_id"] = fingerprint({**manifest, "guide": GUIDE})
    members = {
        "manifest.json": json.dumps(manifest, indent=2).encode(),
        "TASK_GUIDE.md": GUIDE.encode(),
    }
    for tid, task in sorted(pending.items()):
        members[f"tasks/{tid}/request.json"] = (out / "requests" / (tid + ".json")).read_bytes()
        members[f"tasks/{tid}/response.json"] = json.dumps(
            {
                "request_sha256": task["request_sha256"],
                "provider": "",
                "model": "",
                "settings": "",
                "response": None,
            },
            indent=2,
        ).encode()
    archive.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive, "x", zipfile.ZIP_DEFLATED) as z:
        for name, blob in members.items():
            z.writestr(name, blob)
    immutable(
        out / "exports" / (manifest["export_id"] + ".json"),
        {
            "members": sorted(members),
            "nonresponse_sha256": {
                n: hashlib.sha256(b).hexdigest()
                for n, b in members.items()
                if not n.endswith("/response.json")
            },
        },
    )
    return {"tasks": len(pending), "role": role, "export_id": manifest["export_id"]}


def import_pack(out, archive):
    state, _ = load(out)
    blob = archive.read_bytes()
    digest = hashlib.sha256(blob).hexdigest()
    prepared = []
    with zipfile.ZipFile(archive) as z:
        if (
            len(z.namelist()) != len(set(z.namelist()))
            or sum(i.file_size for i in z.infolist()) > 200_000_000
        ):
            raise ValueError("duplicate ZIP members or oversized intake")
        manifest = journal.parse_json(z.read("manifest.json"))
        export_id = manifest.get("export_id", "")
        if not re.fullmatch(r"[a-f0-9]{64}", export_id):
            raise ValueError("unknown export identity")
        registration = read(out / "exports" / (export_id + ".json"))
        if {i.filename for i in z.infolist() if not i.is_dir()} != set(registration["members"]):
            raise ValueError("returned pack membership changed")
        for name, expected in registration["nonresponse_sha256"].items():
            if hashlib.sha256(z.read(name)).hexdigest() != expected:
                raise ValueError("returned nonresponse member changed")
        for tid in manifest["tasks"]:
            task = state["tasks"][tid]
            envelope = journal.parse_json(z.read(f"tasks/{tid}/response.json"))
            if envelope.get("response") is None:
                continue
            if set(envelope) != {"request_sha256", "provider", "model", "settings", "response"}:
                raise ValueError("response envelope has missing or extra fields")
            if envelope["request_sha256"] != task["request_sha256"]:
                raise ValueError("reply bound to a different request")
            if not isinstance(envelope["response"], dict) or any(
                not isinstance(envelope[k], str) or not envelope[k].strip()
                for k in ("provider", "model", "settings")
            ):
                raise ValueError("object response and actual filling metadata required")
            if task["status"] != "PENDING":
                if read(out / task["receipt"]) != envelope:
                    raise ValueError("first reply already recorded; no overwrite")
                continue
            prepared.append((tid, envelope))
    returned = out / "returned" / (digest + ".zip")
    returned.parent.mkdir(exist_ok=True)
    if not returned.exists():
        returned.write_bytes(blob)
    for tid, envelope in prepared:
        receipt = f"receipts/{tid}.json"
        immutable(out / receipt, envelope)
        state["tasks"][tid].update(status="RETURNED", receipt=receipt, archive_sha256=digest)
    write(out / "state.json", state)
    return {"imported": len(prepared), "archive_sha256": digest}


def verify_receipts(out, state):
    archives = {}
    for tid, task in state["tasks"].items():
        if "receipt" not in task:
            continue
        digest = task["archive_sha256"]
        if digest not in archives:
            path = out / "returned" / (digest + ".zip")
            if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
                raise ValueError("original returned archive changed")
            with zipfile.ZipFile(path) as z:
                archives[digest] = {
                    n: journal.parse_json(z.read(n))
                    for n in z.namelist()
                    if n.startswith("tasks/") and n.endswith(("/request.json", "/response.json"))
                }
        source_id = Path(task["receipt"]).stem
        if archives[digest][f"tasks/{source_id}/response.json"] != read(
            out / task["receipt"]
        ) or archives[digest][f"tasks/{source_id}/request.json"] != read(
            out / "requests" / (tid + ".json")
        ):
            raise ValueError("receipt or request differs from original returned archive")
        if task["status"] == "ACCEPTED":
            original = validate_response(
                read(out / "requests" / (tid + ".json")), read(out / task["receipt"])["response"]
            )[0]
            if original.model_dump(mode="json") != read(out / "validated" / (tid + ".json")):
                raise ValueError("canonical value differs from validated original first reply")
    for row in state["items"].values():
        if "claim" in row:
            current_claim(out, row)


def freeze(out):
    state, _ = load(out)
    if any(r["status"] not in TERMINAL for r in state["items"].values()):
        raise ValueError("all items must be terminal before freeze")
    verify_receipts(out, state)
    for item, row in state["items"].items():
        artifact = read(out / row["result"])
        if (
            artifact["id"] != item
            or artifact["status"] != row["status"]
            or fingerprint(artifact) != row["result_sha256"]
        ):
            raise ValueError("immutable decision artifact changed")
    value = {
        "protocol": PROTOCOL,
        "code_sha256": state["code_sha256"],
        "public_sha256": state["public_sha256"],
        "attempts_sha256": fingerprint(state["tasks"]),
        "items_state_sha256": fingerprint(state["items"]),
        "acceptance": state["acceptance"],
        "items": [read(out / row["result"]) for _, row in sorted(state["items"].items())],
    }
    immutable(out / "decision-freeze.json", value)
    return {"items": len(value["items"]), "freeze_sha256": fingerprint(value)}


def verify_frozen(out):
    state, _ = load(out)
    value = read(out / "decision-freeze.json")
    if (
        value["attempts_sha256"] != fingerprint(state["tasks"])
        or value["public_sha256"] != state["public_sha256"]
        or value["code_sha256"] != state["code_sha256"]
        or value["acceptance"] != state["acceptance"]
        or value["items_state_sha256"] != fingerprint(state["items"])
    ):
        raise ValueError("freeze differs from its experiment journal")
    if value["items"] != [
        read(out / row["result"]) for _, row in sorted(state["items"].items())
    ] or any(r["status"] not in TERMINAL for r in state["items"].values()):
        raise ValueError("freeze differs from complete decision artifacts")
    verify_receipts(out, state)
    return value


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--action",
        choices=("prepare", "import", "advance", "status", "export", "freeze"),
        required=True,
    )
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--input", type=Path)
    parser.add_argument("--archive", type=Path)
    parser.add_argument("--role", choices=("claim", "policy", "review", "scenario"))
    parser.add_argument("--baseline-freeze", type=Path)
    parser.add_argument(
        "--answer-mode", choices=("determinate", "conditional"), default="conditional"
    )
    args = parser.parse_args()
    if args.action == "prepare":
        if args.input is None:
            parser.error("prepare requires --input")
        result = prepare(args.input, args.out, args.answer_mode, args.baseline_freeze)
    elif args.action in {"import", "export"}:
        if args.archive is None:
            parser.error("import/export requires --archive")
        result = (
            import_pack(args.out, args.archive)
            if args.action == "import"
            else export_pack(args.out, args.archive, args.role)
        )
    else:
        result = {"advance": advance, "status": status, "freeze": freeze}[args.action](args.out)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
