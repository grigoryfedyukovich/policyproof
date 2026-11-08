#!/usr/bin/env python3
"""Offline formula-first conversion, SAT diagnosis and one calibration reply.

All answers are provisional formula predictions. No evaluator is read here.
Existing strict workflows and their journals are not changed or migrated.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import zipfile
from collections import Counter
from pathlib import Path
from typing import Literal

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT / "bench")]

import direct_measurement as journal  # noqa: E402
from app.dsl.ast import Expr  # noqa: E402
from app.translation.decision import Citation, PublicInput, Record, fingerprint  # noqa: E402
from app.translation.sat_diagnostics import local_slice, probe, refs  # noqa: E402
from pydantic import Field  # noqa: E402

PROTOCOL = "solver-first-v1"
read, write, immutable = journal.read, journal.write, journal.immutable


class FormulaSymbol(Record):
    symbol_id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    sort: Literal["Bool", "Int", "Real"] = "Bool"
    description: str = Field(min_length=1)
    role: Literal["fact", "derived", "decision"] = "fact"


class FormulaRule(Record):
    rule_id: str = Field(min_length=1)
    assertion: Expr
    evidence: tuple[Citation, ...] = ()


class FormulaReply(Record):
    declarations: tuple[FormulaSymbol, ...] = Field(min_length=1)
    rules: tuple[FormulaRule, ...] = ()
    premise: Expr
    query: Expr
    outputs: tuple[str, ...] = ()
    premise_evidence: tuple[Citation, ...] = ()
    question_evidence: tuple[Citation, ...] = ()
    interpretation: str = Field(min_length=1)
    uncertainties: tuple[str, ...] = ()


PROMPT = """Produce an executable best candidate T, S, Q for the actual policy,
scenario and YES proposition. This is ONE bounded calibration of already recorded
conversions, using SAT feedback; do not create catalogs or require document-wide
approval before returning formulas. The original source and question control
meaning. Existing formulas, audits, witnesses and counterexamples may be wrong.
Do not predict a desired verdict or optimize for a known answer. No evaluator is
available. Use only supplied public inputs; no external search or model API calls.

Return FormulaReply directly: declarations, rules, premise, query, outputs,
premise_evidence, question_evidence, interpretation, uncertainties. No claim,
policy or formula wrapper. Introduce meaning-preserving atoms where needed;
actor/action/object/decision-level metadata is not an execution prerequisite.
Preserve those actual meanings in descriptions and the query nonetheless.
sort is Bool, Int or Real. role is fact, derived or decision. Numeric descriptions
state their units. outputs lists decisions and source-derived classifications,
not primitive observed inputs. A genuine Boolean question needs a nonconstant
query that expresses exactly what YES affirms, including negation/compound parts.
Do not replace it with the closest available output or a tautology. If an actual
question cannot be represented faithfully, record that precise uncertainty.

Each rule is a complete Boolean assertion, with all governing qualifications,
shared requirements, alternative routes, exceptions, headings and definitions.
Use C=>H for a supported grant, H=>C for an only-if restriction, C<=>H only for
actual equivalence. Do not weaken a grant into only a necessity, or invent a
grant from necessary conditions. Put NOT(exception) once into applicability.
Preserve explicit prohibitions and negative obligations as distinct meanings;
absence of an open grant is not a ban and obligation does not imply permission.
No fact defaults: unknown observations stay free, never assumed true or false.

Ground primitive facts from the actual scenario, with exact evidence. Do not
assert eligibility/permission/the answer as an observation or encode several
missing conditions into a fact named eligible. Use source definitions where
needed. Missing source meaning is an explicit uncertainty; it must not prevent
returning the best available literal candidate for diagnosis. Do not silently
remove governing uncertainty or qualified clauses to obtain a SAT answer.

SAT reports include global consistency, both query polarities, checked witnesses,
rule cores, and a query-component diagnostic. A satisfying assignment is a
possible model, not evidence that unknown facts hold in the scenario. Inspect
counterexamples for lost clauses, wrong direction, accidental conclusion facts,
wrong query identity, or facts that the scenario actually supplies. Compare
recorded alternatives against the source, not against a preferred prediction.
An off-component contradiction is still reported; deciding its English relevance
belongs to calibration, not an automatic deletion rule. Source-semantic audit
findings are evidence to address, not an immutable target veto.

Use the full source, not only old citations. Cite exact source spans in each
rule's evidence and scenario spans in premise_evidence, and cite the question
under question_evidence. Explain the resulting interpretation and every remaining
uncertainty. Original attempts stay immutable; this reply is a NEW candidate.
Preserve the FIRST reply and actual provider/model/settings even if invalid.
No self-retry or hidden response replacement. The operator runs SAT immediately.
"""

GUIDE = """NOT FOR COMMIT. Use a fresh formula-calibration session with only this
pack. Read each entire exact request.json, including public inputs, candidate
formulas and SAT diagnostics. Every task is independent. Return FormulaReply
directly under the response envelope's response key, not ClaimProgram/ClaimAudit
and not a verdict. This one pass combines source formulas, scenario grounding and
the exact asked proposition. Do not feed a satisfying model back as observed fact.
Only response.json members may change. Preserve every FIRST reply, including
invalid ones. Record actual provider/model/settings or explicit unavailable
values. No web search, model API, evaluator/operator files or author-chat copying.
Return the whole ZIP with all nonresponse bytes unchanged. SAT will run before
semantic/metadata warnings can withhold a provisional diagnostic. These are
experimental formulas, not certified source interpretations.
"""


def code_fingerprint():
    paths = [
        Path(__file__),
        ROOT / "bench/solver_first_score.py",
        Path(journal.__file__),
        *sorted((ROOT / "backend/app").rglob("*.py")),
    ]
    return fingerprint(
        {p.relative_to(ROOT).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}
    )


def load(out):
    state, inputs = read(out / "state.json"), read(out / "inputs.json")
    if state["protocol"] != PROTOCOL or state["code_sha256"] != code_fingerprint():
        raise ValueError("Use the exact saved solver-first release for this checkpoint")
    if fingerprint(inputs) != state["inputs_sha256"]:
        raise ValueError("Immutable public inputs or recorded seeds changed")
    if len(inputs) != len(state["items"]) or {r["id"] for r in inputs} != set(state["items"]):
        raise ValueError("Public cohort or item journal changed")
    for task_id, task in state["tasks"].items():
        frame = read(out / "requests" / (task_id + ".json"))
        if task["request_sha256"] != frame["request_sha256"] or frame[
            "request_sha256"
        ] != fingerprint({k: v for k, v in frame.items() if k != "request_sha256"}):
            raise ValueError("Immutable request frame changed")
    return state, {r["id"]: r for r in inputs}


def analyze(public, candidate):
    formula = candidate["formula"]
    # Execute first. English/citation/target metadata below never prevents this.
    global_result = probe(formula)
    sliced = local_slice(formula)
    local_result = probe(sliced)
    warnings = list(candidate.get("warnings", []))
    warnings += list(formula.get("uncertainties", []))
    if global_result["finding"] == "INCONSISTENT":
        warnings.append("Global theory or observations are inconsistent")
    if sliced["omitted_rule_ids"]:
        warnings.append(
            "Query-component diagnosis omits disconnected rules; this is not a whole-policy proof"
        )
    if refs(formula.get("premise", {})) & set(formula.get("outputs", [])):
        warnings.append(
            "Premise references a decision or source-derived output; check for assumed conclusions"
        )
    declarations = {d["symbol_id"]: d for d in formula["declarations"] if d.get("symbol_id")}
    if not formula.get("question_evidence"):
        warnings.append("Question evidence is not recorded in this candidate")
    if refs(formula.get("premise", {})) and not formula.get("premise_evidence"):
        warnings.append("Scenario evidence is not recorded for this premise")
    for r in formula["rules"]:
        if not r.get("evidence"):
            warnings.append("Rule " + r["rule_id"] + " lacks exact source evidence")
        for c in r.get("evidence", []):
            try:
                Citation.model_validate(c).check(public.policy_text)
            except ValueError:
                warnings.append("Rule " + r["rule_id"] + " has an invalid source citation")
    for key, text in [
        ("premise_evidence", public.scenario),
        ("question_evidence", public.question),
    ]:
        for c in formula.get(key, []):
            try:
                Citation.model_validate(c).check(text)
            except ValueError:
                warnings.append(key + " contains an invalid citation")
    for d in declarations.values():
        if d.get("role") not in (None, "fact", "derived", "decision"):
            warnings.append("Unknown declared role for " + d["symbol_id"])
    chosen = global_result if global_result["answer"] in {"yes", "no"} else local_result
    return {
        "candidate_id": candidate["candidate_id"],
        "formula_sha256": fingerprint(formula),
        "global": global_result,
        "query_component": local_result,
        "omitted_rule_ids": sliced["omitted_rule_ids"],
        "provisional_answer": chosen["answer"],
        "basis": "global" if chosen is global_result else "query_component",
        "warnings": sorted(set(warnings)),
        "qualification": "Provisional interpretation and formula scope; never a source-faithfulness certificate",
    }


def advance(out):
    state, inputs = load(out)
    summaries = {}
    for item, entry in state["items"].items():
        public = PublicInput.model_validate({k: inputs[item][k] for k in PublicInput.model_fields})
        candidates = inputs[item]["candidates"]
        error = None
        if entry.get("task"):
            task = state["tasks"][entry["task"]]
            if task.get("receipt"):
                envelope = read(out / task["receipt"])
                try:
                    value = FormulaReply.model_validate(envelope["response"])
                    formula = value.model_dump(mode="json")
                    formula["outputs"] = sorted(
                        set(formula["outputs"])
                        | {
                            d["symbol_id"]
                            for d in formula["declarations"]
                            if d["role"] in {"decision", "derived"}
                        }
                    )
                    immutable(out / "validated" / (entry["task"] + ".json"), formula)
                    task["status"] = "ACCEPTED"
                    candidates = [{"candidate_id": entry["task"], "formula": formula}]
                    entry["calibrated"] = True
                except ValueError as e:
                    task["status"] = "REJECTED"
                    error = str(e)
        reports = [analyze(public, c) for c in candidates]
        answers = {
            r["provisional_answer"] for r in reports if r["provisional_answer"] in {"yes", "no"}
        }
        # A malformed calibration must not erase an already executable seed.
        # Its rejected first reply and error remain visible beside that fallback.
        status = (
            "PROVISIONAL"
            if len(answers) == 1
            else "CONFLICT"
            if len(answers) > 1
            else "ERROR"
            if error or candidates and all(r["global"]["status"] == "ERROR" for r in reports)
            else "OPEN"
            if candidates
            else "UNFORMULATED"
        )
        answer = next(iter(answers)) if status == "PROVISIONAL" else "abstain"
        artifact = {
            "id": item,
            "status": status,
            "answer": answer,
            "calibrated": entry.get("calibrated", False),
            "candidates": reports,
            "error": error,
            "qualification": "Experimental provisional answer; strict verifier unchanged",
        }
        entry.update(status=status, answer=answer)
        write(out / "diagnostics" / (item + ".json"), artifact)
        summaries[item] = artifact
    write(out / "state.json", state)
    result = {
        "items": len(summaries),
        "states": dict(Counter(r["status"] for r in summaries.values())),
        "answers": dict(Counter(r["answer"] for r in summaries.values())),
        "calibrated": sum(r["calibrated"] for r in summaries.values()),
        "recorded_first_replies": sum("receipt" in t for t in state["tasks"].values()),
        "items_with_sat_diagnostics": sum(bool(r["candidates"]) for r in summaries.values()),
    }
    write(out / "status.json", result)
    return result


def prepare(inputs_path, out):
    inputs = read(inputs_path)
    if not inputs:
        raise ValueError("A nonempty public cohort is required")
    ids = set()
    for r in inputs:
        if set(r) != {"id", *PublicInput.model_fields, "candidates"}:
            raise ValueError("Only exact public fields and recorded formula candidates are allowed")
        if (
            not isinstance(r["id"], str)
            or not re.fullmatch(r"[A-Za-z0-9_-]+", r["id"])
            or r["id"] in ids
        ):
            raise ValueError("Unique safe item IDs required")
        PublicInput.model_validate({k: r[k] for k in PublicInput.model_fields})
        ids.add(r["id"])
        for c in r["candidates"]:
            if (
                set(c) - {"candidate_id", "formula", "warnings", "origin"}
                or not {"candidate_id", "formula"} <= c.keys()
            ):
                raise ValueError("Invalid seed candidate envelope")
    out.mkdir(parents=True, exist_ok=False)
    immutable(out / "inputs.json", inputs)
    write(
        out / "state.json",
        {
            "protocol": PROTOCOL,
            "code_sha256": code_fingerprint(),
            "inputs_sha256": fingerprint(inputs),
            "items": {i: {"status": "PENDING", "calibrated": False} for i in sorted(ids)},
            "tasks": {},
            "budget": {"calibration_replies_per_item": 1},
            "qualification": "Adaptive experimental conversion; provisional outputs only",
        },
    )
    return advance(out)


def export_pack(out, archive, scope="executable"):
    state, inputs = load(out)
    if (out / "decision-freeze.json").exists():
        raise ValueError("Finalized experiment; use a new run for new tasks")
    selected = [
        i
        for i in sorted(inputs)
        if not state["items"][i].get("calibrated") and (scope == "all" or inputs[i]["candidates"])
    ]
    tasks = {}
    for item in selected:
        entry = state["items"][item]
        tid = "i_" + item + "-sat-calibration-0"
        payload = {k: inputs[item][k] for k in PublicInput.model_fields}
        payload["recorded_candidates"] = inputs[item]["candidates"]
        payload["sat_diagnostics"] = read(out / "diagnostics" / (item + ".json"))
        frame = {
            "protocol": PROTOCOL,
            "phase": "sat_calibration",
            "prompt": PROMPT,
            "payload": payload,
            "schema": FormulaReply.model_json_schema(),
        }
        frame["request_sha256"] = fingerprint(frame)
        immutable(out / "requests" / (tid + ".json"), frame)
        task = {
            "phase": frame["phase"],
            "item": item,
            "request_sha256": frame["request_sha256"],
            "status": "PENDING",
        }
        if tid in state["tasks"]:
            if state["tasks"][tid] != task:
                continue
        else:
            state["tasks"][tid] = task
        entry["task"] = tid
        tasks[tid] = task
    if not tasks:
        raise ValueError("No unreturned calibration tasks")
    manifest = {"protocol": PROTOCOL, "tasks": tasks}
    manifest["export_id"] = fingerprint({**manifest, "guide": GUIDE})
    members = {
        "manifest.json": json.dumps(manifest, indent=2).encode(),
        "TASK_GUIDE.md": GUIDE.encode(),
    }
    for tid, task in tasks.items():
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
        for n, data in members.items():
            z.writestr(n, data)
    write(out / "state.json", state)
    return {"tasks": len(tasks), "scope": scope, "export_id": manifest["export_id"]}


def import_pack(out, archive):
    state, inputs = load(out)
    if (out / "decision-freeze.json").exists():
        raise ValueError("Finalized experiment; first replies cannot be changed")
    data = archive.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    prepared = []
    with zipfile.ZipFile(archive) as z:
        if (
            len(z.namelist()) != len(set(z.namelist()))
            or sum(i.file_size for i in z.infolist()) > 200_000_000
        ):
            raise ValueError("Duplicate ZIP members or oversized archive")
        manifest = journal.parse_json(z.read("manifest.json"))
        if manifest["protocol"] != PROTOCOL or not re.fullmatch(
            r"[0-9a-f]{64}", manifest["export_id"]
        ):
            raise ValueError("Unknown export protocol or identity")
        registration = read(out / "exports" / (manifest["export_id"] + ".json"))
        if {i.filename for i in z.infolist() if not i.is_dir()} != set(registration["members"]):
            raise ValueError("Changed pack membership")
        for name, expected in registration["nonresponse_sha256"].items():
            if hashlib.sha256(z.read(name)).hexdigest() != expected:
                raise ValueError("Changed nonresponse bytes")
        for tid in manifest["tasks"]:
            task = state["tasks"][tid]
            env = journal.parse_json(z.read(f"tasks/{tid}/response.json"))
            if env.get("response") is None:
                continue
            if (
                set(env) != {"request_sha256", "provider", "model", "settings", "response"}
                or env["request_sha256"] != task["request_sha256"]
            ):
                raise ValueError("Changed response envelope or request binding")
            if not isinstance(env["response"], dict) or any(
                not isinstance(env.get(k), str) or not env[k].strip()
                for k in ("provider", "model", "settings")
            ):
                raise ValueError("Object reply and actual self-reported metadata required")
            if task.get("receipt"):
                if read(out / task["receipt"]) != env:
                    raise ValueError("First reply already recorded; no overwrite")
                continue
            prepared.append((tid, env))
    returned = out / "returned" / (digest + ".zip")
    returned.parent.mkdir(exist_ok=True)
    if returned.exists():
        if returned.read_bytes() != data:
            raise ValueError("Returned archive identity collision")
    else:
        returned.write_bytes(data)
    for tid, envelope in prepared:
        receipt = "receipts/" + tid + ".json"
        immutable(out / receipt, envelope)
        state["tasks"][tid].update(status="RETURNED", receipt=receipt, archive_sha256=digest)
    write(out / "state.json", state)
    return {"recorded_first_replies": len(prepared), "archive_sha256": digest}


def freeze(out, *, snapshot=False):
    state, inputs = load(out)
    if not snapshot and any(not t.get("receipt") for t in state["tasks"].values()):
        raise ValueError("All issued calibration tasks must return before final freeze")
    advance(out)
    state, inputs = load(out)
    verify_receipts(out, state)
    value = {
        "protocol": PROTOCOL,
        "code_sha256": state["code_sha256"],
        "inputs_sha256": state["inputs_sha256"],
        "attempts_sha256": fingerprint(state["tasks"]),
        "snapshot": snapshot,
        "qualification": "Provisional formula experiment; never a strict source-faithfulness measurement",
        "items": [read(out / "diagnostics" / (i + ".json")) for i in sorted(inputs)],
    }
    path = out / ("snapshot-freeze.json" if snapshot else "decision-freeze.json")
    immutable(path, value)
    return {"items": len(value["items"]), "snapshot": snapshot, "sha256": fingerprint(value)}


def verify_receipts(out, state):
    archives = {}
    for tid, task in state["tasks"].items():
        if not task.get("receipt"):
            continue
        digest = task["archive_sha256"]
        if digest not in archives:
            path = out / "returned" / (digest + ".zip")
            if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
                raise ValueError("Raw first archive changed")
            archives[digest] = zipfile.ZipFile(path)
        z = archives[digest]
        if journal.parse_json(z.read(f"tasks/{tid}/response.json")) != read(out / task["receipt"]):
            raise ValueError("First receipt changed")
        if journal.parse_json(z.read(f"tasks/{tid}/request.json")) != read(
            out / "requests" / (tid + ".json")
        ):
            raise ValueError("Original request changed")
        if task["status"] == "ACCEPTED":
            value = FormulaReply.model_validate(read(out / task["receipt"])["response"]).model_dump(
                mode="json"
            )
            value["outputs"] = sorted(
                set(value["outputs"])
                | {
                    d["symbol_id"]
                    for d in value["declarations"]
                    if d["role"] in {"decision", "derived"}
                }
            )
            if value != read(out / "validated" / (tid + ".json")):
                raise ValueError("Canonical formula differs from the original first response")
    for z in archives.values():
        z.close()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--action",
        choices=["prepare", "advance", "export", "import", "freeze", "snapshot"],
        required=True,
    )
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--input", type=Path)
    p.add_argument("--archive", type=Path)
    p.add_argument("--scope", choices=["executable", "all"], default="executable")
    a = p.parse_args()
    if a.action == "prepare":
        if not a.input:
            p.error("prepare requires --input")
        result = prepare(a.input, a.out)
    elif a.action in ("export", "import"):
        if not a.archive:
            p.error("export/import requires --archive")
        result = (
            export_pack(a.out, a.archive, a.scope)
            if a.action == "export"
            else import_pack(a.out, a.archive)
        )
    elif a.action in ("freeze", "snapshot"):
        result = freeze(a.out, snapshot=a.action == "snapshot")
    else:
        result = advance(a.out)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
