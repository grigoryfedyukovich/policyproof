#!/usr/bin/env python3
"""Append-only, bounded grounding/refinement of executable hypothesis pools."""

from __future__ import annotations

import argparse
import copy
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
from app.translation.decision import PublicInput, fingerprint  # noqa: E402
from app.translation.proof_refinement import GroundingRefinementReply, apply_updates, result_for  # noqa: E402

PROTOCOL = "proof-refinement-v1"
read, write, immutable = journal.read, journal.write, journal.immutable

PROMPT = """Refine executable policy hypotheses by grounding the LIVE policy input
predicates against the actual scenario. Run meaning checks from the full source
and question; no evaluator or preferred answer is supplied. Existing hypotheses,
SAT models and previous refinements can be wrong. Do not search externally or
call a model API. This is one bounded round, not permission for self-retries.

The key missing step is predicate grounding. A fresh atom saying "the scenario
reports [sentence]" does no work unless it connects to a predicate in the query's
actual policy rules. Each hypothesis therefore has exact live_input_cards with
symbol IDs, descriptions and rule uses. Ground those SAME IDs from the actual
scenario, or leave them unknown. Do not return new narrative-only IDs. Never
copy a SAT assignment into the scenario, default unknown inputs true/false,
assert decisions/derived eligibility as facts, or invent a grant from necessities.
The source, not a desired verdict, determines whether C=>H, H=>C or C<=>H applies.

Return GroundingRefinementReply with parent_pool_sha256 copied unchanged,
updates and explanation. Supply one update for EACH active candidate, using
its exact candidate_id and candidate_sha256. No verdict or ClaimProgram wrapper.
An update has action retain, revise or reject, defect_kind, reason, evidence,
observations, replacement and unresolved_inputs. Read the response schema.

RETAIN: keep the candidate's source theory and query. Use observations=null to
keep its old premise. Otherwise give the complete replacement observations list
using only its listed live input IDs and exact scenario evidence. Preserve old
facts when the scenario supports them. An empty list deliberately leaves all
primitive facts free. unresolved_inputs names listed IDs, not new descriptions.
Do not rewrite T or Q merely because some facts remain unknown.

REVISE: supply a COMPLETE replacement FormulaReply only for an actual semantic
defect. Cite exact policy_text/question/scenario evidence and explain the actual
wrong or missing meaning using a non-none defect_kind. observations must be null;
the replacement has its own premise. Preserve supported clauses and facts;
identify why a formerly useful route changes. If a query is absent from every
rule, or no factual completion can force it, more disconnected scenario atoms
cannot fix it. Check the actual asked decision level, action, actor, polarity,
alternatives and governing source clauses. A sufficient source route must not be
weakened into a mere necessity, and an only-if condition is not a grant.

REJECT: retire an incorrect hypothesis with a specific semantic defect and exact
input evidence. replacement and observations must be null. Missing facts, failed
entailment, absent metadata/citations or disagreement alone are not reasons to
reject. Reject an actual wrong query, unsupported source claim, incorrect
observation assumption or unresolved material scope; do not preserve a bad
hypothesis simply because it once gave an answer. If there is a source-supported
replacement, prefer revise. Do not decide which hypothesis to retire by which
verdict you prefer. All original hypotheses and replies remain in the journal.

Every hypothesis includes global and query-component SAT diagnostics, both
models/cores and missing/unused-input information. Inspect the complete source,
not only earlier quotations. For a previously conclusive answer that becomes
open, explain the exact source-supported qualification or corrected grounding;
do not silently drop its governing clause. Treat a model as a possible world,
never an observed fact. A disconnected contradiction is still disclosed.

Citation sources in update.evidence are policy_text, question or scenario.
Observation evidence is a scenario Citation with start/end/quote. Replacement
rule citations bind policy_text, premise citations bind scenario and question
citations bind question. Offsets/quotes must match the exact supplied input.
Record the first reply and actual self-reported filling metadata even if invalid.
"""

GUIDE = """NOT FOR COMMIT. Use a fresh session containing ONLY this pack. Read
every complete request, including all candidate formulas, live_input_cards,
previous premise and both SAT models. Return GroundingRefinementReply directly
under response, not FormulaReply, ClaimProgram or an answer. Give one update per
active candidate. This is targeted predicate grounding and source-cited semantic
revision, not another full rewrite by default. Ground only existing live IDs.
Keep all nonresponse bytes unchanged. Preserve the first response, including
invalid ones, and actual provider/model/settings or explicit unavailable values.
No self-retries, web search, model API calls, author chats or evaluator files.
Return the entire ZIP. The operator runs SAT, records every retained/revised/
rejected hypothesis and reports all stage gains and regressions separately.
"""


def code_fingerprint():
    paths = [
        Path(__file__),
        ROOT / "bench/solver_first_progress.py",
        Path(journal.__file__),
        *sorted((ROOT / "backend/app").rglob("*.py")),
    ]
    return fingerprint(
        {p.relative_to(ROOT).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}
    )


def load(out):
    s, inputs = read(out / "state.json"), read(out / "inputs.json")
    if s["protocol"] != PROTOCOL or s["code_sha256"] != code_fingerprint():
        raise ValueError("Use the exact saved proof-refinement release")
    if fingerprint(inputs) != s["inputs_sha256"]:
        raise ValueError("Public inputs or initial hypotheses changed")
    pool = read(out / s["pool"])
    if fingerprint(pool) != s["pool_sha256"]:
        raise ValueError("Current hypothesis pool changed")
    if set(pool) != {r["id"] for r in inputs}:
        raise ValueError("Public cohort differs from pool")
    for tid, t in s["tasks"].items():
        f = read(out / "requests" / (tid + ".json"))
        if (
            f["request_sha256"] != t["request_sha256"]
            or fingerprint({k: v for k, v in f.items() if k != "request_sha256"})
            != t["request_sha256"]
        ):
            raise ValueError("Immutable request changed")
    for stage in s["history"]:
        if hashlib.sha256((out / stage["path"]).read_bytes()).hexdigest() != stage["sha256"]:
            raise ValueError("Historical stage freeze changed")
    return s, {r["id"]: r for r in inputs}, pool


def prepare(source, history_path, out, max_rounds=3):
    inputs = read(source)
    history = read(history_path)
    seen = set()
    for r in inputs:
        if set(r) != {"id", *PublicInput.model_fields, "candidates"}:
            raise ValueError("Only public inputs and hypotheses are allowed")
        if not re.fullmatch(r"[A-Za-z0-9_-]+", r["id"]) or r["id"] in seen:
            raise ValueError("Unique safe IDs required")
        seen.add(r["id"])
        PublicInput.model_validate({k: r[k] for k in PublicInput.model_fields})
        if len({c["candidate_id"] for c in r["candidates"]}) != len(r["candidates"]):
            raise ValueError("Duplicate candidate IDs")
    if not seen or max_rounds < 2 or max_rounds > 5:
        raise ValueError("Nonempty cohort and 2..5 total refinements required")
    out.mkdir(parents=True, exist_ok=False)
    immutable(out / "inputs.json", inputs)
    entries = []
    for h in history:
        p = Path(h["source_path"])
        if hashlib.sha256(p.read_bytes()).hexdigest() != h["sha256"]:
            raise ValueError("Imported historical freeze changed")
        value = read(p)
        if len(value["items"]) != len(seen) or {r["id"] for r in value["items"]} != seen:
            raise ValueError("Historical stages need the exact same cohort")
        path = "history/check-" + str(len(entries)) + ".json"
        (out / path).parent.mkdir(parents=True, exist_ok=True)
        (out / path).write_bytes(p.read_bytes())
        entries.append({k: v for k, v in h.items() if k != "source_path"} | {"path": path})
    if (
        not entries
        or entries[-1]["stage"] != 1
        or any(e["stage"] not in {0, 1} for e in entries)
        or not any(e["stage"] == 0 for e in entries)
    ):
        raise ValueError("Import the actual first check and first refinement separately")
    pool = {r["id"]: [dict(c, active=True) for c in r["candidates"]] for r in inputs}
    immutable(out / "pools/before-grounding.json", pool)
    initial = [result_for(i, pool[i]) for i in sorted(pool)]
    immutable(
        out / "initial-pool-diagnostics.json",
        {
            "qualification": "Unpromoted accumulation diagnostic, not the actual first refinement result",
            "items": initial,
        },
    )
    write(
        out / "state.json",
        {
            "protocol": PROTOCOL,
            "code_sha256": code_fingerprint(),
            "inputs_sha256": fingerprint(inputs),
            "pool": "pools/before-grounding.json",
            "pool_sha256": fingerprint(pool),
            "round": 1,
            "max_rounds": max_rounds,
            "tasks": {},
            "history": entries,
        },
    )
    return status(out)


def status(out):
    s, inputs, pool = load(out)
    return {
        "items": len(inputs),
        "round_completed": s["round"],
        "maximum_refinements": s["max_rounds"],
        "recorded_first_replies": sum("receipt" in t for t in s["tasks"].values()),
        "pending_tasks": sum(t["status"] == "PENDING" for t in s["tasks"].values()),
        "active_hypotheses": sum(sum(c.get("active", True) for c in cs) for cs in pool.values()),
    }


def export_pack(out, archive):
    s, inputs, pool = load(out)
    if s["round"] >= s["max_rounds"]:
        raise ValueError("Registered refinement budget exhausted")
    n = s["round"] + 1
    if any(t["round"] == n for t in s["tasks"].values()):
        raise ValueError("This round is already exported; use its original pack")
    tasks = {}
    for item in sorted(inputs):
        active = [c for c in pool[item] if c.get("active", True)]
        if not active:
            continue
        public = PublicInput.model_validate({k: inputs[item][k] for k in PublicInput.model_fields})
        diag = result_for(item, active)
        payload = {
            **public.model_dump(mode="json"),
            "parent_pool_sha256": s["pool_sha256"],
            "round": n,
            "candidates": active,
            "diagnostics": diag,
        }
        frame = {
            "protocol": PROTOCOL,
            "phase": "ground_and_check",
            "prompt": PROMPT,
            "payload": payload,
            "schema": GroundingRefinementReply.model_json_schema(),
        }
        frame["request_sha256"] = fingerprint(frame)
        tid = "i_" + item + "-ground-r" + str(n)
        immutable(out / "requests" / (tid + ".json"), frame)
        task = {
            "item": item,
            "round": n,
            "status": "PENDING",
            "request_sha256": frame["request_sha256"],
        }
        tasks[tid] = task
        s["tasks"][tid] = task
    if not tasks:
        raise ValueError("No active hypotheses to refine")
    manifest = {"protocol": PROTOCOL, "round": n, "tasks": tasks}
    manifest["export_id"] = fingerprint({**manifest, "guide": GUIDE})
    members = {
        "manifest.json": json.dumps(manifest, indent=2).encode(),
        "TASK_GUIDE.md": GUIDE.encode(),
    }
    for tid, t in tasks.items():
        members[f"tasks/{tid}/request.json"] = (out / "requests" / (tid + ".json")).read_bytes()
        members[f"tasks/{tid}/response.json"] = json.dumps(
            {
                "request_sha256": t["request_sha256"],
                "provider": "",
                "model": "",
                "settings": "",
                "response": None,
            },
            indent=2,
        ).encode()
    immutable(
        out / "exports" / (manifest["export_id"] + ".json"),
        {
            "members": sorted(members),
            "nonresponse_sha256": {
                k: hashlib.sha256(v).hexdigest()
                for k, v in members.items()
                if not k.endswith("/response.json")
            },
        },
    )
    archive.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive, "x", zipfile.ZIP_DEFLATED) as z:
        for name, data in members.items():
            z.writestr(name, data)
    write(out / "state.json", s)
    return {"round": n, "tasks": len(tasks), "export_id": manifest["export_id"]}


def import_pack(out, archive):
    s, inputs, pool = load(out)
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
        if m["protocol"] != PROTOCOL or not re.fullmatch(r"[a-f0-9]{64}", m["export_id"]):
            raise ValueError("Unknown registered export")
        registry = read(out / "exports" / (m["export_id"] + ".json"))
        if set(registry["members"]) != {i.filename for i in z.infolist() if not i.is_dir()}:
            raise ValueError("Changed pack membership")
        for name, d in registry["nonresponse_sha256"].items():
            if hashlib.sha256(z.read(name)).hexdigest() != d:
                raise ValueError("Changed nonresponse bytes")
        for tid in m["tasks"]:
            t = s["tasks"][tid]
            env = journal.parse_json(z.read(f"tasks/{tid}/response.json"))
            if env.get("response") is None:
                continue
            if (
                set(env) != {"request_sha256", "provider", "model", "settings", "response"}
                or env["request_sha256"] != t["request_sha256"]
            ):
                raise ValueError("Changed envelope/binding")
            if not isinstance(env["response"], dict) or any(
                not isinstance(env.get(k), str) or not env[k].strip()
                for k in ("provider", "model", "settings")
            ):
                raise ValueError("Object reply and actual metadata required")
            if "receipt" in t:
                if read(out / t["receipt"]) != env:
                    raise ValueError("First response cannot be overwritten")
                continue
            if t["round"] != s["round"] + 1:
                raise ValueError("Round is already sealed")
            prepared.append((tid, env))
    p = out / "returned" / (digest + ".zip")
    p.parent.mkdir(exist_ok=True)
    if p.exists():
        if p.read_bytes() != blob:
            raise ValueError("Archive identity mismatch")
    else:
        p.write_bytes(blob)
    for tid, env in prepared:
        receipt = "receipts/" + tid + ".json"
        immutable(out / receipt, env)
        s["tasks"][tid].update(status="RETURNED", receipt=receipt, archive_sha256=digest)
    write(out / "state.json", s)
    return {"recorded_first_replies": len(prepared), "archive_sha256": digest}


def advance(out):
    s, inputs, pool = load(out)
    n = s["round"] + 1
    tasks = {tid: t for tid, t in s["tasks"].items() if t["round"] == n}
    if not tasks:
        return status(out)
    if any("receipt" not in t for t in tasks.values()):
        raise ValueError("Every issued task must return before sealing a whole-cohort round")
    parent = s["pool_sha256"]
    new = copy.deepcopy(pool)
    errors = {}
    changes = {}
    for tid, t in tasks.items():
        raw = read(out / t["receipt"])["response"]
        item = t["item"]
        public = PublicInput.model_validate({k: inputs[item][k] for k in PublicInput.model_fields})
        try:
            updated, log = apply_updates(public, pool[item], raw, parent, n)
            canonical = GroundingRefinementReply.model_validate(raw).model_dump(mode="json")
            immutable(out / "validated" / (tid + ".json"), canonical)
            new[item] = updated
            changes[item] = log
            t["status"] = "ACCEPTED"
        except ValueError as e:
            errors[item] = str(e)
            t["status"] = "REJECTED"
    results = []
    for item in sorted(inputs):
        result = result_for(item, new[item])
        result["refinement_error"] = errors.get(item)
        result["hypothesis_updates"] = changes.get(item, [])
        results.append(result)
    pool_path = "pools/stage-" + str(n) + ".json"
    immutable(out / pool_path, new)
    frozen = {
        "protocol": PROTOCOL,
        "stage": n,
        "code_sha256": s["code_sha256"],
        "inputs_sha256": s["inputs_sha256"],
        "parent_pool_sha256": parent,
        "pool_sha256": fingerprint(new),
        "attempts_sha256": fingerprint(
            {tid: t for tid, t in s["tasks"].items() if t["round"] <= n}
        ),
        "items": results,
        "qualification": "Provisional, source-cited hypothesis refinement; no held-out claim",
    }
    freeze_path = "stages/stage-" + str(n) + ".json"
    immutable(out / freeze_path, frozen)
    s.update(round=n, pool=pool_path, pool_sha256=fingerprint(new))
    s["history"].append(
        {
            "stage": n,
            "label": "After refinement " + str(n),
            "kind": "grounding_refinement",
            "path": freeze_path,
            "sha256": hashlib.sha256((out / freeze_path).read_bytes()).hexdigest(),
            "new_replies": len(tasks),
        }
    )
    write(out / "state.json", s)
    return {
        "round": n,
        "items": len(results),
        "states": dict(Counter(r["status"] for r in results)),
        "answers": dict(Counter(r["answer"] for r in results)),
        "accepted_replies": sum(t["status"] == "ACCEPTED" for t in tasks.values()),
        "rejected_replies": len(errors),
        "applied_hypothesis_changes": sum(
            c.get("applied", False) for cs in changes.values() for c in cs
        ),
    }


def verify(out):
    s, inputs, pool = load(out)
    archives = {}
    for tid, t in s["tasks"].items():
        if "receipt" not in t:
            continue
        d = t["archive_sha256"]
        if d not in archives:
            p = out / "returned" / (d + ".zip")
            if hashlib.sha256(p.read_bytes()).hexdigest() != d:
                raise ValueError("Raw first archive changed")
            archives[d] = zipfile.ZipFile(p)
        z = archives[d]
        if journal.parse_json(z.read(f"tasks/{tid}/response.json")) != read(
            out / t["receipt"]
        ) or journal.parse_json(z.read(f"tasks/{tid}/request.json")) != read(
            out / "requests" / (tid + ".json")
        ):
            raise ValueError("Raw first reply/request differs from journal")
        if t["status"] == "ACCEPTED" and GroundingRefinementReply.model_validate(
            read(out / t["receipt"])["response"]
        ).model_dump(mode="json") != read(out / "validated" / (tid + ".json")):
            raise ValueError("Canonical reply changed")
    for z in archives.values():
        z.close()
    return s, inputs, pool


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--action",
        choices=["prepare", "export", "import", "advance", "status", "verify"],
        required=True,
    )
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--input", type=Path)
    p.add_argument("--history", type=Path)
    p.add_argument("--archive", type=Path)
    p.add_argument("--max-rounds", type=int, default=3)
    a = p.parse_args()
    if a.action == "prepare":
        if not a.input or not a.history:
            p.error("prepare needs --input and --history")
        result = prepare(a.input, a.history, a.out, a.max_rounds)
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
