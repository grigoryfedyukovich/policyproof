#!/usr/bin/env python3
"""Offline shared-policy construction with immutable first replies and lineage."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import zipfile
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT / "bench")]
import direct_measurement as journal  # noqa: E402
from app.translation.decision import PublicInput, fingerprint  # noqa: E402
from app.translation.shared_program import SharedProgramReply, execute_program  # noqa: E402

PROTOCOL = "shared-source-program-v1"
read, write, immutable = journal.read, journal.write, journal.immutable

PROMPT = """Construct ONE coherent policy program for this complete policy and
ALL its supplied cases. This is a new conversion method in one bounded round,
not a review of old formulas. No previous hypothesis, prediction, solver witness
or evaluator label is supplied. Use only the public policy/question/scenario
texts and language understanding. No external search, model API, author chat,
evaluator files, hidden response replacement or self-retry is permitted.

Return SharedProgramReply directly under response. Top-level declarations,
rules and outputs form ONE shared source theory, reused unchanged for every case.
Return exactly one cases entry per requested id, with query, observations,
question_evidence, interpretation and uncertainties. Also return interpretation
and uncertainties for the shared program, and explicit optional completions.
No verdict, FormulaReply, GroundingRefinementReply or CAR wrapper.

Use this constructive algorithm:
1. Read ALL questions to identify the precise propositions to represent: actor,
   action/object, jurisdiction, time, polarity, modality and process stage. Apply,
   get help applying, qualify, receive, request, appeal and comply are distinct.
   Preserve facts and hypothetical conditions stated in a question as well as
   the scenario; resolve ordinary references using both. For a non-Boolean request,
   identify a precise source-governed factual proposition or numeric relation and
   explain what is being tested. Never use a content-free YES atom or tautology.
2. Read the WHOLE policy once as a program. Recover headings, definitions,
   populations, shared gates, exceptions, temporal qualifications and alternative
   sufficient routes. Build concrete subject-relative primitive inputs, derived
   predicates and decision outputs. Every case uses the SAME meanings and IDs;
   each case independently supplies values for that subject. Never put an
   individual case's observations into the shared source rules.
3. Construct connected decision routes, not a few lexically matching sentences.
   Use C=>H for a supported grant, H=>C for an only-if restriction and both
   directions only for actual equivalence. Preserve positive/negative statements
   and numeric units/bounds (within ten days is <=10, not =10).
   Permission is not the negation of a prohibition; a duty is not a grant.
   An unconditional policy fact can be a source assertion. Do not erase actor,
   time or applicability guards by linking a nearby sentence to a question-named
   atom. No fixed sentence quota or keyword selector is acceptable.
4. Bind EVERY query to an expression in the source-defined predicates. Work
   backwards from the exact question and forwards from all supported routes.
   If a tempting link is wrong, CONSTRUCT a supported replacement route;
   deleting the last bridge and keeping the same free answer atom is not repair.
   Use a precise unresolved distinction only when full-source reconstruction
   truly cannot settle it. Missing lexical identity is not that distinction.
5. Ground concrete primitive observations using exact evidence from scenario OR
   question. Each observation has assertion, evidence and interpretation.
   Its evidence includes source=question or scenario and exact start/end/quote.
   Put hypothetical conditions in the query antecedent when that better expresses
   the question than treating them as present facts. Never observe the decision,
   default unknowns true/false, invent a compound 'eligible' fact, or copy an
   imagined SAT world into observations. Unknown facts remain free.
6. Keep literal rules faithful to source direction. Optionally propose completions
   for a Boolean decision/derived head whose POSITIVE sufficient routes you judge
   exhaustive after reading the whole source. Name ALL its positive defining
   route_rule_ids, with an explicit reason and exact policy evidence. The operator
   tests H=>OR(route bodies) as an ASSUMPTION alongside literal rules. This does
   NOT convert necessities into grants, close an unmodeled query to false, or
   claim a proven source equivalence.

Use Bool, Int or Real; numeric descriptions state units. Roles are fact, derived
or decision. outputs includes derived/decision predicates, not primitive inputs.
Rules have rule_id, complete Boolean assertion and exact policy evidence
start/end/quote. Query evidence binds its exact question. Cite headings and
governing clauses where needed, not just a superficially related quotation.
Return the best executable shared T and all Q/P bindings even where uncertain.
There is no inventory, document-approval or semantic preflight phase.
The operator executes usable bindings, then records metadata warnings and
separate literal/route-completed outcomes. Preserve every first response
and actual self-reported filling metadata, even when invalid.
"""

GUIDE = """NOT FOR COMMIT. Use a fresh session with ONLY this pack. There is one
construction task per exact policy; each contains all its cases. Read the complete
source and every question/scenario. Return SharedProgramReply directly under
response: ONE shared theory and exactly one binding per requested case id.
This is constructive policy compilation, not sentence selection or deletion
review. Use the supplied schema, including question/scenario evidence for each
observation. Optional route completion is an explicit assumption, reported
separately. Preserve each FIRST reply, even if invalid, and actual
provider/model/settings or explicit unavailable values. No external search,
model API, author chat, evaluator or self-retry. Change ONLY response.json
members. Keep all other bytes unchanged, including msg.txt. Return the entire
ZIP. The operator runs SAT and freezes the entire public cohort before scoring.
No accuracy improvement is claimed until the actual replies are measured.
"""


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def code_fingerprint():
    paths = [
        Path(__file__),
        ROOT / "bench/shared_program_score.py",
        ROOT / "bench/solver_first_progress.py",
        Path(journal.__file__),
        *sorted((ROOT / "backend/app").rglob("*.py")),
    ]
    return fingerprint({p.relative_to(ROOT).as_posix(): sha(p) for p in paths})


def profile_fingerprint():
    return fingerprint(
        {"prompt": PROMPT, "guide": GUIDE, "schema": SharedProgramReply.model_json_schema()}
    )


def safe_path(root, name):
    value = (root / name).resolve()
    if not value.is_relative_to(root.resolve()):
        raise ValueError("Journal path leaves its checkpoint")
    return value


def public_groups(value):
    if not isinstance(value, dict) or set(value) != {"qualification", "policies"}:
        raise ValueError("Expected prepared public-only policy groups")
    groups, seen, policy_hashes = {}, set(), set()
    if not isinstance(value["policies"], list) or not value["policies"]:
        raise ValueError("Nonempty public policy groups required")
    for group in value["policies"]:
        if set(group) != {"policy_id", "policy_sha256", "policy_text", "cases"}:
            raise ValueError("Only exact source text and public cases may enter a task")
        pid = group["policy_id"]
        digest = hashlib.sha256(group["policy_text"].encode()).hexdigest()
        if (
            not re.fullmatch(r"[A-Za-z0-9_-]+", pid)
            or pid in groups
            or digest in policy_hashes
            or digest != group["policy_sha256"]
        ):
            raise ValueError("Unique safe policy IDs and exact source hashes required")
        if not isinstance(group["cases"], list) or not group["cases"]:
            raise ValueError("Each policy needs its complete public cases")
        for case in group["cases"]:
            if (
                set(case) != {"id", "question", "scenario"}
                or not re.fullmatch(r"[A-Za-z0-9_-]+", case["id"])
                or case["id"] in seen
            ):
                raise ValueError(
                    "Unique safe case IDs and only public question/scenario fields required"
                )
            PublicInput(
                policy_text=group["policy_text"],
                question=case["question"],
                scenario=case["scenario"],
            )
            seen.add(case["id"])
        groups[pid] = group
        policy_hashes.add(digest)
    return groups


def flatten(groups):
    return {
        c["id"]: {
            "policy_text": g["policy_text"],
            "question": c["question"],
            "scenario": c["scenario"],
        }
        for g in groups.values()
        for c in g["cases"]
    }


def request(group):
    frame = {
        "protocol": PROTOCOL,
        "phase": "construct_shared_program",
        "prompt": PROMPT,
        "payload": {k: group[k] for k in ("policy_id", "policy_text", "cases")},
        "schema": SharedProgramReply.model_json_schema(),
    }
    frame["request_sha256"] = fingerprint(frame)
    return frame


def prepare(source, parent, parent_code, out, baseline_freeze=None):
    value = read(source)
    groups = public_groups(value)
    # Verify the predecessor with its exact saved release, not a hash bypass.
    verified = subprocess.run(
        [
            sys.executable,
            str(parent_code / "bench/proof_refinement_measurement.py"),
            "--action",
            "verify",
            "--out",
            str(parent),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if verified.returncode or journal.parse_json(verified.stdout) != {"verified": True}:
        raise ValueError("Exact predecessor verification failed: " + verified.stderr)
    ps = read(parent / "state.json")
    if (
        ps["protocol"] != "proof-refinement-v1"
        or ps["round"] >= ps["max_rounds"]
        or any(t["status"] in {"PENDING", "RETURNED"} for t in ps["tasks"].values())
    ):
        raise ValueError("Predecessor must have a sealed round and remaining registered budget")
    previous = {
        r["id"]: {k: r[k] for k in ("policy_text", "question", "scenario")}
        for r in read(parent / "inputs.json")
    }
    if previous != flatten(groups):
        raise ValueError("Public cohort differs from the verified predecessor")
    if [h["stage"] for h in ps["history"]] != list(range(ps["round"] + 1)):
        raise ValueError("Import every actual previous stage without skipping or relabeling")
    baseline_sha = None
    if baseline_freeze:
        baseline = read(baseline_freeze)
        if len(baseline["items"]) != len(previous) or {r["id"] for r in baseline["items"]} != set(
            previous
        ):
            raise ValueError("Registered baseline must cover exactly the same cohort")
        baseline_sha = sha(baseline_freeze)
    out.mkdir(parents=True, exist_ok=False)
    immutable(out / "inputs.json", value)
    if baseline_freeze:
        (out / "baseline.json").write_bytes(baseline_freeze.read_bytes())
    shutil.copytree(parent, out / "parent")
    pm = {
        p.relative_to(out / "parent").as_posix(): sha(p)
        for p in (out / "parent").rglob("*")
        if p.is_file()
    }
    immutable(out / "parent-manifest.json", pm)
    history = []
    for h in ps["history"]:
        p = safe_path(parent, h["path"])
        frozen = read(p)
        if (
            sha(p) != h["sha256"]
            or len(frozen["items"]) != len(previous)
            or {r["id"] for r in frozen["items"]} != set(previous)
        ):
            raise ValueError("Predecessor freeze/cohort changed")
        path = "history/check-" + str(h["stage"]) + ".json"
        (out / path).parent.mkdir(exist_ok=True)
        (out / path).write_bytes(p.read_bytes())
        history.append({**h, "path": path})
    write(
        out / "state.json",
        {
            "protocol": PROTOCOL,
            "code_sha256": code_fingerprint(),
            "profile_sha256": profile_fingerprint(),
            "inputs_sha256": fingerprint(value),
            "parent_manifest_sha256": fingerprint(pm),
            "parent_code_sha256": ps["code_sha256"],
            "baseline_freeze_sha256": baseline_sha,
            "round": ps["round"],
            "issued_stage": ps["round"] + 1,
            "max_rounds": ps["max_rounds"],
            "sealed": False,
            "tasks": {},
            "history": history,
        },
    )
    return status(out)


def load(out):
    s = read(out / "state.json")
    if (
        s["protocol"] != PROTOCOL
        or s["code_sha256"] != code_fingerprint()
        or s["profile_sha256"] != profile_fingerprint()
    ):
        raise ValueError("Use the exact saved shared-program implementation/profile")
    value = read(out / "inputs.json")
    if fingerprint(value) != s["inputs_sha256"]:
        raise ValueError("Public source/case inputs changed")
    groups = public_groups(value)
    if (
        s["baseline_freeze_sha256"] is not None
        and sha(out / "baseline.json") != s["baseline_freeze_sha256"]
    ):
        raise ValueError("Registered baseline freeze changed")
    pm = read(out / "parent-manifest.json")
    if fingerprint(pm) != s["parent_manifest_sha256"] or any(
        sha(safe_path(out / "parent", n)) != h for n, h in pm.items()
    ):
        raise ValueError("Verified predecessor evidence changed")
    parent_state = read(out / "parent/state.json")
    expected_history = [
        {**h, "path": "history/check-" + str(h["stage"]) + ".json"} for h in parent_state["history"]
    ]
    if (
        s["max_rounds"] != parent_state["max_rounds"]
        or s["issued_stage"] != parent_state["round"] + 1
        or s["parent_code_sha256"] != parent_state["code_sha256"]
        or s["history"][: len(expected_history)] != expected_history
    ):
        raise ValueError("Predecessor history or registered budget was reset")
    if s["round"] != (s["issued_stage"] if s["sealed"] else parent_state["round"]):
        raise ValueError("Completed stage does not match its sealed state")
    policy_ids = [t["policy_id"] for t in s["tasks"].values()]
    if (s["tasks"] or s["sealed"]) and (
        len(policy_ids) != len(groups) or set(policy_ids) != set(groups)
    ):
        raise ValueError("Issued policy tasks differ from the public groups")
    for h in s["history"]:
        if sha(safe_path(out, h["path"])) != h["sha256"]:
            raise ValueError("A sealed stage changed")
    for tid, t in s["tasks"].items():
        frame = read(out / "requests" / (tid + ".json"))
        if (
            t["policy_id"] not in groups
            or frame != request(groups[t["policy_id"]])
            or frame["request_sha256"] != t["request_sha256"]
        ):
            raise ValueError("Immutable public request changed")
    return s, groups


def status(out):
    s, groups = load(out)
    return {
        "policies": len(groups),
        "items": len(flatten(groups)),
        "round_completed": s["round"],
        "issued_stage": s["issued_stage"],
        "maximum_refinements": s["max_rounds"],
        "first_replies": sum("receipt" in t for t in s["tasks"].values()),
        "pending_tasks": sum(t["status"] == "PENDING" for t in s["tasks"].values()),
        "sealed": s["sealed"],
    }


def export_pack(out, archive):
    s, groups = load(out)
    if s["sealed"] or s["tasks"] or s["issued_stage"] > s["max_rounds"]:
        raise ValueError("This bounded construction round is already issued or closed")
    tasks = {}
    members = {
        "TASK_GUIDE.md": GUIDE.encode(),
        "msg.txt": b"construct shared source programs and joint question scenario bindings\n",
    }
    for pid in sorted(groups):
        frame = request(groups[pid])
        tid = "p_" + pid + "-joint-r" + str(s["issued_stage"])
        immutable(out / "requests" / (tid + ".json"), frame)
        tasks[tid] = {
            "policy_id": pid,
            "case_ids": [c["id"] for c in groups[pid]["cases"]],
            "status": "PENDING",
            "request_sha256": frame["request_sha256"],
        }
        members[f"tasks/{tid}/request.json"] = (out / "requests" / (tid + ".json")).read_bytes()
        members[f"tasks/{tid}/response.json"] = json.dumps(
            {
                "request_sha256": frame["request_sha256"],
                "provider": "",
                "model": "",
                "settings": "",
                "response": None,
            },
            indent=2,
        ).encode()
    manifest = {"protocol": PROTOCOL, "stage": s["issued_stage"], "tasks": tasks}
    manifest["export_id"] = fingerprint({**manifest, "guide": GUIDE})
    members["manifest.json"] = json.dumps(manifest, indent=2).encode()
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
    archive.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive, "x", zipfile.ZIP_DEFLATED) as z:
        for name, blob in members.items():
            z.writestr(name, blob)
    s["tasks"] = tasks
    s["export_id"] = manifest["export_id"]
    write(out / "state.json", s)
    return {
        "tasks": len(tasks),
        "items": len(flatten(groups)),
        "stage": s["issued_stage"],
        "export_id": manifest["export_id"],
    }


def import_pack(out, archive):
    s, groups = load(out)
    blob = archive.read_bytes()
    digest = hashlib.sha256(blob).hexdigest()
    prepared = []
    with zipfile.ZipFile(archive) as z:
        if (
            len(z.namelist()) != len(set(z.namelist()))
            or sum(i.file_size for i in z.infolist()) > 200_000_000
        ):
            raise ValueError("Duplicate members or oversized pack")
        m = journal.parse_json(z.read("manifest.json"))
        if m["protocol"] != PROTOCOL or m["export_id"] != s.get("export_id"):
            raise ValueError("Unknown registered export")
        registry = read(out / "exports" / (m["export_id"] + ".json"))
        if set(z.namelist()) != set(registry["members"]) or any(
            hashlib.sha256(z.read(n)).hexdigest() != h
            for n, h in registry["nonresponse_sha256"].items()
        ):
            raise ValueError("Protected pack membership/bytes changed")
        for tid in m["tasks"]:
            t = s["tasks"][tid]
            rb = z.read(f"tasks/{tid}/response.json")
            env = journal.parse_json(rb)
            if env.get("response") is None and not any(
                env.get(k) for k in ("provider", "model", "settings")
            ):
                continue
            if (
                set(env) != {"request_sha256", "provider", "model", "settings", "response"}
                or env["request_sha256"] != t["request_sha256"]
            ):
                raise ValueError("Changed response envelope or request binding")
            if any(
                not isinstance(env[k], str) or not env[k].strip()
                for k in ("provider", "model", "settings")
            ):
                raise ValueError("Actual self-reported metadata required")
            if "receipt" in t:
                if read(out / t["receipt"]) != env:
                    raise ValueError("The first reply cannot be overwritten")
                continue
            if s["sealed"]:
                raise ValueError("Construction round is sealed")
            prepared.append((tid, env, hashlib.sha256(rb).hexdigest()))
    if prepared:
        p = out / "returned" / (digest + ".zip")
        p.parent.mkdir(exist_ok=True)
        if p.exists() and p.read_bytes() != blob:
            raise ValueError("Archive identity changed")
        if not p.exists():
            p.write_bytes(blob)
        for tid, env, member_hash in prepared:
            receipt = "receipts/" + tid + ".json"
            immutable(out / receipt, env)
            s["tasks"][tid].update(
                status="RETURNED",
                receipt=receipt,
                archive_sha256=digest,
                response_member_sha256=member_hash,
            )
        write(out / "state.json", s)
    return {"recorded_first_replies": len(prepared), "archive_sha256": digest}


def advance(out):
    s, groups = verify(out)
    if s["sealed"]:
        return status(out)
    if not s["tasks"] or any("receipt" not in t for t in s["tasks"].values()):
        raise ValueError("Every issued policy reply must return before whole-cohort freezing")
    literal, completed = [], []
    for tid, t in s["tasks"].items():
        raw = read(out / t["receipt"])["response"]
        g = groups[t["policy_id"]]
        path = "processed/" + tid + ".json"
        if (out / path).exists():
            record = read(out / path)
            if (
                record["raw_response_sha256"] != fingerprint(raw)
                or record["code_sha256"] != s["code_sha256"]
                or record["request_sha256"] != t["request_sha256"]
            ):
                raise ValueError("Cannot resume a different processed first reply")
        else:
            record = {
                "raw_response_sha256": fingerprint(raw),
                "code_sha256": s["code_sha256"],
                "request_sha256": t["request_sha256"],
                "result": execute_program(g["policy_text"], g["cases"], raw),
            }
            immutable(out / path, record)
        for item in record["result"]["items"]:
            literal.append({**item, "policy_id": t["policy_id"], "task_id": tid})
            completed.append(
                {
                    "id": item["id"],
                    "policy_id": t["policy_id"],
                    "task_id": tid,
                    **item.get(
                        "route_completed",
                        {
                            "status": "ERROR",
                            "answer": "abstain",
                            "error": item.get("error", "No executable case"),
                        },
                    ),
                }
            )
        t.update(status="PROCESSED", processed=path, processed_sha256=sha(out / path))
    literal.sort(key=lambda r: r["id"])
    completed.sort(key=lambda r: r["id"])
    if len(literal) != len(flatten(groups)) or {r["id"] for r in literal} != set(flatten(groups)):
        raise ValueError("Construction did not cover exactly the whole public cohort")
    base = {
        "protocol": PROTOCOL,
        "stage": s["issued_stage"],
        "code_sha256": s["code_sha256"],
        "inputs_sha256": s["inputs_sha256"],
        "parent_freeze_sha256": s["history"][-1]["sha256"],
        "attempts_sha256": fingerprint(s["tasks"]),
        "qualification": "Adaptive provisional shared-program hypotheses, not held out or English-faithfulness certificates",
    }
    path = "stages/stage-" + str(s["issued_stage"]) + ".json"
    immutable(
        out / path,
        {**base, "encoding": "literal", "new_replies": len(s["tasks"]), "items": literal},
    )
    alternative = "stages/stage-" + str(s["issued_stage"]) + "-route-completed.json"
    immutable(
        out / alternative,
        {
            **base,
            "encoding": "route_completion_hypothesis",
            "new_replies": 0,
            "shared_first_replies": len(s["tasks"]),
            "literal_freeze_sha256": sha(out / path),
            "items": completed,
        },
    )
    s["history"].append(
        {
            "stage": s["issued_stage"],
            "label": "After shared-program construction (literal)",
            "kind": "shared_program_construction",
            "path": path,
            "sha256": sha(out / path),
            "new_replies": len(s["tasks"]),
        }
    )
    s.update(
        round=s["issued_stage"],
        sealed=True,
        completion_freeze=alternative,
        completion_freeze_sha256=sha(out / alternative),
    )
    write(out / "state.json", s)
    return {
        "stage": s["round"],
        "items": len(literal),
        "first_replies": len(s["tasks"]),
        "literal_states": dict(Counter(r["status"] for r in literal)),
        "completed_states": dict(Counter(r["status"] for r in completed)),
    }


def verify(out):
    s, groups = load(out)
    archives = {}
    expected_literal, expected_completed = [], []
    try:
        for tid, t in s["tasks"].items():
            if "receipt" not in t:
                continue
            d = t["archive_sha256"]
            if d not in archives:
                p = out / "returned" / (d + ".zip")
                if sha(p) != d:
                    raise ValueError("Original first archive changed")
                archives[d] = zipfile.ZipFile(p)
            z = archives[d]
            rb = z.read(f"tasks/{tid}/response.json")
            if (
                hashlib.sha256(rb).hexdigest() != t["response_member_sha256"]
                or journal.parse_json(rb) != read(out / t["receipt"])
                or journal.parse_json(z.read(f"tasks/{tid}/request.json"))
                != read(out / "requests" / (tid + ".json"))
            ):
                raise ValueError("First reply/request differs from original ZIP")
            if "processed" in t:
                p = safe_path(out, t["processed"])
                record = read(p)
                if (
                    sha(p) != t["processed_sha256"]
                    or record["raw_response_sha256"]
                    != fingerprint(read(out / t["receipt"])["response"])
                    or record["request_sha256"] != t["request_sha256"]
                    or record["code_sha256"] != s["code_sha256"]
                ):
                    raise ValueError("Processed first-reply cache changed")
                for item in record["result"]["items"]:
                    expected_literal.append({**item, "policy_id": t["policy_id"], "task_id": tid})
                    expected_completed.append(
                        {
                            "id": item["id"],
                            "policy_id": t["policy_id"],
                            "task_id": tid,
                            **item.get(
                                "route_completed",
                                {
                                    "status": "ERROR",
                                    "answer": "abstain",
                                    "error": item.get("error", "No executable case"),
                                },
                            ),
                        }
                    )
    finally:
        for z in archives.values():
            z.close()
    if s["sealed"]:
        if sha(out / s["completion_freeze"]) != s["completion_freeze_sha256"]:
            raise ValueError("Alternative completion freeze changed")
        expected_literal.sort(key=lambda r: r["id"])
        expected_completed.sort(key=lambda r: r["id"])
        if (
            read(out / s["history"][-1]["path"])["items"] != expected_literal
            or read(out / s["completion_freeze"])["items"] != expected_completed
        ):
            raise ValueError("Frozen outcomes differ from processed first replies")
    return s, groups


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--action",
        choices=["prepare", "export", "import", "advance", "verify", "status"],
        required=True,
    )
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--input", type=Path)
    p.add_argument("--parent", type=Path)
    p.add_argument("--parent-code", type=Path)
    p.add_argument("--archive", type=Path)
    p.add_argument("--baseline-freeze", type=Path)
    a = p.parse_args()
    if a.action == "prepare":
        if not a.input or not a.parent or not a.parent_code:
            p.error("prepare needs --input, --parent and its exact --parent-code")
        result = prepare(a.input, a.parent, a.parent_code, a.out, a.baseline_freeze)
    elif a.action in {"export", "import"}:
        if not a.archive:
            p.error("export/import needs --archive")
        result = (
            export_pack(a.out, a.archive) if a.action == "export" else import_pack(a.out, a.archive)
        )
    elif a.action == "advance":
        result = advance(a.out)
    elif a.action == "verify":
        verify(a.out)
        result = {"verified": True}
    else:
        result = status(a.out)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
