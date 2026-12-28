"""Register, run, and seal the three-arm development reviewer comparison."""

from __future__ import annotations

import argparse
import fcntl
import importlib.util
import shutil
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from app.dsl.ast import Expr, ExprOp

from bench.policy_authoring_feedback.logic import formula

from .authoring import Citation, clauses_for, parse_json, recover_json, resolve
from .mutations import expr_data
from .study import REPO, digest, file_hash, read, stable, write

ARMS = ("A", "B", "C")
SEED = "policyproof-review-r5-v1"
SETTINGS = {
    "model": "gpt-6-luna",
    "effort": "medium",
    "timeout_seconds": 120,
    "output_tokens": 1024,
    "attempts_per_slot": 1,
}
MAX_PLANNED = 225
TRANSPORT = REPO / "evidence/academic-blind-transfer/published/v3/comparison/author_run.py"
BINARY = Path(shutil.which("codex") or "/nonexistent/codex").resolve()
CEDAR_VOCABULARY = {
    "member": "the requester is a member",
    "owner": "the requester owns the document",
    "restricted": "the document is restricted",
    "suspended": "the requester is suspended",
    "edit": "the request is for editing; False means reading",
    "approved": "the request has temporary approval",
}
SARA_VOCABULARY = {
    "tax_year": "calendar year in which the tax year begins",
    "agi_usd": "adjusted gross income in whole USD",
    "joint_return": "the taxpayer filed a joint return",
    "surviving_spouse": "the taxpayer qualifies as a surviving spouse",
}
INSTRUCTIONS = (
    "Use the exact supplied benchmark source to assess both candidate expressions as complete "
    "decisions over the declared inputs. A comparison case, if supplied, gives predictions "
    "from the two candidates. Decide which is faithful to the source and handle the entire "
    "policy, including conditions that do not affect the example. Select A or B, give one "
    "complete replacement expression, or abstain if the source cannot settle the decision. "
    "Include packet_sha256, author, choice (A, B, repair, or abstain), and reason. If selecting "
    "or repairing, include citation with clause_id and one exact, uniquely occurring excerpt "
    "from that clause. For repair also include expression. For abstain omit expression and "
    "citation. Use only declared fields, True, False, integers, and/or/not, parentheses, "
    "and ==, !=, <, <=, >, >= in any replacement. Each expression must return a Boolean."
)
SIMPLE_OPS = {
    ExprOp.EQ: "==",
    ExprOp.NE: "!=",
    ExprOp.GT: ">",
    ExprOp.GE: ">=",
    ExprOp.LT: "<",
    ExprOp.LE: "<=",
}


def render(node: Expr) -> str:
    match node.op:
        case ExprOp.REF:
            return str(node.symbol_id)
        case ExprOp.BOOL:
            return str(node.bool_value)
        case ExprOp.INT:
            return str(node.int_value)
        case ExprOp.NOT:
            return f"(not {render(node.arg)})"
        case ExprOp.AND | ExprOp.OR:
            return "(" + f" {node.op.value} ".join(render(child) for child in node.args) + ")"
        case ExprOp.IMPLIES:
            return f"(not {render(node.antecedent)} or {render(node.consequent)})"
        case _:
            if node.op not in SIMPLE_OPS:
                raise ValueError(f"unsupported review expression {node.op}")
            return f"({render(node.left)} {SIMPLE_OPS[node.op]} {render(node.right)})"


def keyed(label: str) -> str:
    return digest(f"{SEED}/{label}".encode())


def choose_panel(selection):
    """One representative per witness per natural policy, four per small control."""
    panel = {}
    for key, policy in sorted(selection.items()):
        if policy["status"] != "executable":
            continue
        by_witness = {}
        ranked = sorted(
            (item for item in policy["mutations"] if item["status"] == "distinguished"),
            key=lambda item: keyed(item["id"]),
        )
        for item in ranked:
            by_witness.setdefault(item["witness_index"], item)
        chosen = list(by_witness.values())
        if policy["origin"] != "cedar_c3":
            by_edit = {}
            for item in chosen:
                by_edit.setdefault(item["edit"], item)
            seen = {item["id"] for item in by_edit.values()}
            chosen = (list(by_edit.values()) + [item for item in chosen if item["id"] not in seen])[
                :4
            ]
        for item in chosen:
            task = "t-" + keyed(item["id"])[:14]
            if task in panel:
                raise ValueError("hashed task identifier collision")
            panel[task] = {"policy": key, "mutation": item["id"]}
    return panel


def pair_payload(policy, edit, arm):
    order = edit["order"]
    if sorted(order) != ["alternative", "original"]:
        raise ValueError("invalid candidate presentation order")
    names = ("A", "B")
    index = {"original": 0, "alternative": 1}
    expressions = {"original": policy["original"], "alternative": edit["alternative"]}
    vocabulary = CEDAR_VOCABULARY if policy["domain"] == "cedar" else SARA_VOCABULARY
    target = (
        "Does the policy allow this complete request?"
        if policy["domain"] == "cedar"
        else "Does the unadjusted section 68 limitation trigger in the section 68(b)(1)(A) band? "
        "Treat joint filing and surviving-spouse status as disjoint fixture categories. "
        "Use calendar years 2013 through 2030 in this benchmark scope. "
        "The deduction amount is outside the target."
    )
    scenario = None
    if arm in ("B", "C"):
        facts, values = (
            (edit["random_scenario"], edit["random_predictions"])
            if arm == "B"
            else (edit["facts"], edit["predictions"])
        )
        scenario = {
            "facts": facts,
            "predictions": {
                name: values[index[key]] for name, key in zip(names, order, strict=True)
            },
        }
    return {
        "instructions": INSTRUCTIONS,
        "target": target,
        "typed_inputs": vocabulary,
        "input_types": {
            key: "Int" if key in ("tax_year", "agi_usd") else "Bool" for key in vocabulary
        },
        "source_clauses": {
            key: value.text for key, value in clauses_for({"source": policy["source"]}).items()
        },
        "candidates": {
            name: render(Expr.model_validate(expressions[key]))
            for name, key in zip(names, order, strict=True)
        },
        "scenario": scenario,
    }


def native():
    spec = importlib.util.spec_from_file_location("frozen_disagreement_review_transport", TRANSPORT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.MODEL = SETTINGS["model"]
    module.EFFORT = SETTINGS["effort"]
    module.TIME_LIMIT = SETTINGS["timeout_seconds"]
    module.OUTPUT_BUDGET = SETTINGS["output_tokens"]
    return module


def catalog(parent):
    freeze = read(parent / "freeze.json")
    if (
        file_hash(parent / "selection.json") != freeze["selection_sha256"]
        or file_hash(parent / "domains.json") != freeze["domains_sha256"]
    ):
        raise ValueError("R4 catalog differs from the label-blind freeze")
    return read(parent / "selection.json"), freeze


def pairs(selection):
    return {item["id"]: item for row in selection.values() for item in row.get("mutations", [])}


def code_hashes():
    module = Path(__file__).with_name("review_score.py")
    paths = (
        Path(__file__),
        module,
        TRANSPORT,
        Path(__file__).with_name("authoring.py"),
        Path(__file__).with_name("evaluate.py"),
        Path(__file__).with_name("study.py"),
        Path(__file__).with_name("witness.py"),
        REPO / "bench/policy_authoring_feedback/logic.py",
    )
    return {str(path.relative_to(REPO)): file_hash(path) for path in paths}


def freeze_trial(root, parent):
    selection, upstream = catalog(parent)
    panel = choose_panel(selection)
    pending = len(ARMS) * len(panel)
    if not panel or pending > MAX_PLANNED:
        raise ValueError(f"expected no more than {MAX_PLANNED} planned reviewer slots")
    alternatives = pairs(selection)
    root.mkdir(mode=0o700)
    (root / "jobs").mkdir()
    for arm in ARMS:
        (root / f"{arm}-inbox").mkdir(mode=0o700)
    write(root / "custody.json", panel)
    transport = native()
    launcher = transport.LAUNCHER.replace("8192 tokens", f"{SETTINGS['output_tokens']} tokens")
    jobs = []
    for task, item in panel.items():
        for arm in ARMS:
            policy, edit = selection[item["policy"]], alternatives[item["mutation"]]
            opaque = "review-" + keyed(f"{task}/{arm}")[:20]
            packet = stable(pair_payload(policy, edit, arm))
            h = digest(packet)
            prompt = launcher.format(digest=h, author=opaque).encode() + packet
            folder = root / "jobs" / opaque
            folder.mkdir(mode=0o700)
            (folder / "packet.json").write_bytes(packet)
            (folder / "prompt.txt").write_bytes(prompt)
            jobs.append(
                {
                    "job_id": opaque,
                    "arm": arm,
                    "task": task,
                    "author": opaque,
                    "packet_sha256": h,
                    "prompt_sha256": digest(prompt),
                    "slot_name": f"{task}.json",
                }
            )
    write(
        root / "registration.json",
        {
            "protocol": SEED,
            "settings": SETTINGS,
            "jobs": sorted(jobs, key=lambda job: job["job_id"]),
            "custody_sha256": file_hash(root / "custody.json"),
            "r4_root": str(parent.resolve()),
            "r4_freeze_sha256": file_hash(parent / "freeze.json"),
            "r4_selection_sha256": upstream["selection_sha256"],
            "binary": str(BINARY),
            "binary_sha256": file_hash(BINARY),
            "code_sha256": code_hashes(),
            "panel": "natural policy/witness representatives and distinct edit categories for controls",
            "primary": "per-policy corrections, regressions and net on the same reserved inputs; "
            "contrast C vs B then C vs A, group by source policy family",
            "stop": "one independent response per registered arm and task; no additional round",
        },
    )
    print("Frozen", len(panel), "tasks and", pending, "review slots", flush=True)


def registered(root, *, verify_binary=False):
    record = read(root / "registration.json")
    if record["code_sha256"] != code_hashes() or record["settings"] != SETTINGS:
        raise ValueError("registered implementation or model settings changed")
    if file_hash(root / "custody.json") != record["custody_sha256"]:
        raise ValueError("operator custody differs from the registered panel")
    parent = Path(record["r4_root"])
    if (
        file_hash(parent / "freeze.json") != record["r4_freeze_sha256"]
        or file_hash(parent / "selection.json") != record["r4_selection_sha256"]
    ):
        raise ValueError("R4 freeze or selection changed")
    if verify_binary and (
        str(BINARY) != record["binary"] or file_hash(BINARY) != record["binary_sha256"]
    ):
        raise ValueError("native launcher changed")
    for job in record["jobs"]:
        folder = root / "jobs" / job["job_id"]
        if (
            file_hash(folder / "prompt.txt") != job["prompt_sha256"]
            or file_hash(folder / "packet.json") != job["packet_sha256"]
        ):
            raise ValueError(f"registered packet or prompt changed for {job['job_id']}")
    return record


def launch(root, workers):
    record = registered(root, verify_binary=True)
    runner = native()
    with (root / "dispatch.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if (root / "sealed.json").exists():
            raise ValueError("the run is already sealed")
        with ThreadPoolExecutor(max_workers=workers) as pool:
            list(pool.map(lambda job: runner.execute(root, BINARY, job), record["jobs"]))


def response(raw, job, packet, policy):
    candidate, syntax_repair = recover_json(raw)
    value = parse_json(candidate)
    if any(value.get(key) != job[key] for key in ("author", "packet_sha256")):
        raise ValueError("incorrect author or packet binding")
    common = {"author", "packet_sha256", "choice", "reason"}
    if not isinstance(value.get("reason"), str) or not value["reason"].strip():
        raise ValueError("a review needs a short reason")
    choice = value.get("choice")
    if choice == "abstain" and set(value) == common:
        return {"status": "abstain", "reason": value["reason"], "syntax_repair": syntax_repair}
    if choice not in ("A", "B", "repair"):
        raise ValueError("unsupported review choice")
    expected = common | {"citation"} | ({"expression"} if choice == "repair" else set())
    if set(value) != expected:
        raise ValueError("unexpected or missing response fields")
    citation = Citation.model_validate(value["citation"])
    sources = {"source": policy["source"]}
    span = resolve(citation, clauses_for(sources), sources)
    row = {
        "status": "accepted",
        "choice": choice,
        "reason": value["reason"],
        "citation": citation.model_dump(mode="json"),
        "resolved_span": span.model_dump(mode="json"),
        "syntax_repair": syntax_repair,
    }
    if choice == "repair":
        fields = {
            key: int if key in ("tax_year", "agi_usd") else bool for key in packet["typed_inputs"]
        }
        row["formula"] = expr_data(formula(value["expression"], fields))
    return row


def seal(root):
    record = registered(root)
    panel = read(root / "custody.json")
    selection, _ = catalog(Path(record["r4_root"]))
    rows, sessions = {}, set()
    with (root / "dispatch.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        for job in record["jobs"]:
            path = root / "jobs" / job["job_id"]
            terminal = read(path / "terminal.json")
            if len(set(terminal.get("sessions", []))) != len(terminal.get("sessions", [])):
                raise ValueError("duplicate author identity within a slot")
            if sessions.intersection(terminal.get("sessions", [])):
                raise ValueError("native author session reused across slots")
            sessions.update(terminal.get("sessions", []))
            status = terminal["status"]
            raw = path / "first-message.bin"
            raw_hash = file_hash(raw) if raw.is_file() else None
            row = {
                "task": job["task"],
                "arm": job["arm"],
                "terminal": terminal,
                "terminal_sha256": file_hash(path / "terminal.json"),
                "first_message_sha256": raw_hash,
                "status": status,
            }
            if status == "captured":
                if raw_hash != terminal["response_sha256"] or len(terminal["sessions"]) != 1:
                    raise ValueError("captured response differs from the native terminal receipt")
                if terminal["observed"] != {
                    "model": SETTINGS["model"],
                    "effort": SETTINGS["effort"],
                }:
                    raise ValueError("captured response settings differ")
                try:
                    row.update(
                        response(
                            raw.read_bytes(),
                            job,
                            read(path / "packet.json"),
                            selection[panel[job["task"]]["policy"]],
                        )
                    )
                except (ValueError, TypeError, RecursionError) as error:
                    row.update(status="invalid", error=str(error))
            rows[job["job_id"]] = row
        write(
            root / "sealed.json",
            {"registration_sha256": file_hash(root / "registration.json"), "slots": rows},
        )
    print("Sealed", len(rows), dict(Counter(row["status"] for row in rows.values())), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("freeze", "launch", "seal"))
    parser.add_argument("root", type=Path)
    parser.add_argument("--parent", type=Path)
    parser.add_argument("--workers", type=int, default=10)
    args = parser.parse_args()
    if args.command == "freeze":
        if args.parent is None:
            parser.error("--parent is required for freeze")
        freeze_trial(args.root, args.parent)
    elif args.command == "launch":
        launch(args.root, args.workers)
    else:
        seal(args.root)


if __name__ == "__main__":
    main()
