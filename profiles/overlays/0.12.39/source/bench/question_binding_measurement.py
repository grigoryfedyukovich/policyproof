#!/usr/bin/env python3
"""Registered new-method comparison on a completed, already-exposed cohort."""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT / "bench")]
import recorded_pack as transport  # noqa: E402
import shared_program_measurement as parent_api  # noqa: E402
from app.translation.decision import fingerprint  # noqa: E402
from app.translation.question_binding import QuestionBindingReply, execute_bindings  # noqa: E402
from app.translation.shared_program import theory_core  # noqa: E402

PROTOCOL = "signed-question-binding-v1"
METHOD_ID = "signed-targets-0.12.39"
MAX_REFINEMENTS = 1
read, immutable = parent_api.read, parent_api.immutable
sha = transport.sha

INITIAL_PROMPT = """Rebind ALL supplied questions to the inherited shared policy
program. This is a registered NEW METHOD on already-exposed development data,
not fresh policy generation or an extension/reset of the completed parent run.
The program is a fallible earlier interpretation. Its old case queries,
observations, predictions and evaluator labels are not supplied in this initial
request. Use only the supplied public texts and source program. No web, external
model API, author chat, evaluator, hidden replacement or self-retry.

Return QuestionBindingReply directly under response, ONE reply for the policy,
with exactly one cases entry per requested id. Retain every FIRST response and
actual self-reported provider/model/settings, even when invalid.

CONSTRUCT THE QUESTION BEFORE CHOOSING SOURCE SYMBOLS:
For non-Boolean requests, state a precise source-governed verification
proposition and its scope; do not pretend a YES/NO is a complete natural-language
answer. Those items are measured separately from unconditional Boolean ones.
1. Read each question and its scenario first. intent.statement states exactly
   what a YES would affirm, not an instruction to bind a question. Write a
   source-independent intent using positive proposition meanings: actor,
   action, object, modality, process stage, time, and scope. Distinguish owing
   from not owing, permission from obligation, eligibility from an application
   instruction, payment from refund, and general from assisted services.
2. intent.target is a signed tree: atom, compare, all, any, if. EVERY node has
   explicit sign=positive/negative. An atom names an intent atom_id, NOT a
   source symbol. Negated questions are represented by target.sign=negative
   over their positive proposition. A comparison names a comparison_id with
   exact eq/ne/lt/le/gt/ge, truth/quantity/entity domain, explicit unit/domain
   and BOTH semantic operands. Preserve the real comparison: 'same authority'
   is not OR(authority-A-applies, authority-B-applies). 'Same procedure' needs
   procedure meanings, not merely a pair of authority names.
3. Only then map each intent atom to one Boolean source symbol. atom.symbol_sign
   says whether source-symbol=true means the POSITIVE intent proposition or
   its NEGATION. The compiler applies this sign and the independent question
   sign. Example: source no_levy=true means member owes no levy. For 'Does the
   member owe a levy?', target sign is positive, source symbol_sign is negative;
   Q compiles to NOT no_levy. For 'Does the member owe NO levy?', target sign
   is negative and source symbol_sign stays negative, giving double negation.
   Never rename a negative source fact into a positive payment question.
4. Each atom/term binding supplies its positive meaning, exact tagged evidence
   and a concrete explanation of the mapping. Use canonical matching meaning
   fields when genuinely aligned; expose stage/subject/modality differences,
   never copy a generic binding instruction for every case. Names/descriptions
   in the inherited program may be ambiguous: cite the source and make the
   alias sign explicit. No automatic duty=>permission or not-banned=>permitted
   inference is introduced by the compiler.
5. A comparison binding has two typed expression terms. Numeric additions
   require unit (e.g. days, years); retain exact bounds and arithmetic. Entity
   identities may use declared Int terms with unit='entity:authority' or another
   precise domain, defined by source rules to consistent finite integer codes.
   Give the SAME entity the SAME code; distinct codes are a fallible explicit
   interpretation requiring source support, not a proof from spelling. The
   intent comparison's unit is the domain name, e.g. authority. Do not use
   Boolean availability atoms, arithmetic on identity codes or numeric ordering
   to answer identity questions. Both operands must be source-defined terms.
6. added_declarations/added_rules may construct missing precise source targets,
   definitions, quantities and routes with exact policy citations. They are
   additive and shared by the policy's cases; inherited IDs/rules cannot be
   changed, redeclared or deleted. Keep individual case facts out of shared
   rules. Reconstruct the asked route with its guards instead of deleting the
   last goal link or substituting a broader nearby output. If an inherited
   output has the wrong scope, construct a precise new one from the source.
7. Ground primitive observations from question OR scenario with source-tagged
   exact evidence. Unknowns remain free; do not observe decisions or unexplained
   eligibility bundles. Facts stated in a question count as facts. Represent
   an intended hypothetical carefully: an implication whose antecedent is
   impossible under the observations can be vacuous and is explicitly flagged.
8. Return the best executable binding even where meaning metadata is uncertain.
   disposition=bind is provisional. disposition=abstain explicitly withholds a
   decision AFTER its executable formula has run; explain the unresolved target
   precisely. No verdict, CAR, FormulaReply or SharedProgramReply wrapper.

The operator runs inherited formulas and every usable compiled target first,
then records source/meaning warnings. It checks both query polarities and SAT
disagreement between the new query and the private inherited query under the
NEW T/P. Agreement is not an English certificate, and disagreement does not make
either candidate an automatic winner. Primary and explicitly marked execution-
fallback results are separately frozen before evaluator access. No improvement
is assumed. Do not choose a target from an imagined expected answer.
"""

REFINEMENT_PROMPT = """Refine the first signed question bindings ONCE using the
public source/question/scenario, previous first reply, and recorded SAT feedback.
This is the one registered refinement of the new method. Parent history remains
closed; no evaluator labels, web, external model API, author chat or self-retry.

Return the COMPLETE QuestionBindingReply, including all additive declarations,
rules and one binding for EVERY requested case. The inherited program is still
immutable. Retain an existing definition/binding by copying it in full, not by
omitting it. Each FIRST refinement reply is final as evidence, even if invalid.

Read the literal question again before looking at the predicted answer. Check
whether YES to the compiled expression actually means YES to the question:
polarity, actor, action/object, scope, modality, stage, time, and both comparison
operands. Inspect intent/binding field differences, countermodel query values,
source cores, missing inputs and vacuous hypothetical warnings. Formal agreement
can still share a wrong target; disagreement does not instruct you to restore
the inherited query. Check English meaning with source evidence.

Prefer a concrete intent/sign/term/query or observation repair. Construct a
precise added source route only when a specific guard, definition or target is
missing; do not merely delete old policy rules or assert the desired decision.
All alias signs and comparison structures remain explicit as in the initial
schema. Unknown facts stay free. For a genuinely unresolved/unsupported target,
return its best executable binding with disposition=abstain and a specific
reason. This withholds after SAT; it is not a pre-SAT document approval gate.
Keep every gain, lost correct answer and new error visible. Never choose using
gold labels or turn an execution fallback into a claim of new semantic success.
"""

GUIDE = """NOT FOR COMMIT. Use a fresh session with ONLY this pack. There is one
signed-binding task per policy and a cases entry for every supplied question.
Read the full request, schema and source. Return QuestionBindingReply directly
under response, with explicit question signs, source alias signs and both typed
operands for comparisons. Do not return a verdict or the previous shared-program
schema. Add precise source definitions only; inherited source rules are immutable.
Preserve each FIRST reply, actual self-reported provider/model/settings or
explicit unavailable values, and request_sha256. Change ONLY response.json
members. Keep every other byte unchanged, including msg.txt. No web, model API,
evaluator, author chat or self-retry. Return the entire ZIP. This is a new-method
comparison on already-exposed data, not a fresh or held-out benchmark claim.
The operator executes usable formulas before metadata warnings, freezes the
whole cohort, and reports first check and each bounded refinement separately.
"""


def code_fingerprint():
    paths = [
        Path(__file__),
        ROOT / "bench/question_binding_score.py",
        Path(transport.__file__),
        Path(parent_api.__file__),
        ROOT / "bench/direct_measurement.py",
        ROOT / "bench/solver_first_progress.py",
        ROOT / "bench/direct_score.py",
        *sorted((ROOT / "backend/app").rglob("*.py")),
    ]
    return fingerprint({p.relative_to(ROOT).as_posix(): sha(p) for p in paths})


def profile_fingerprint():
    return fingerprint(
        {
            "method_id": METHOD_ID,
            "max_refinements": MAX_REFINEMENTS,
            "initial_prompt": INITIAL_PROMPT,
            "refinement_prompt": REFINEMENT_PROMPT,
            "guide": GUIDE,
            "schema": QuestionBindingReply.model_json_schema(),
        }
    )


def parent_inputs(parent):
    ps = read(parent / "state.json")
    groups = parent_api.public_groups(read(parent / "inputs.json"))
    frozen = read(parent_api.safe_path(parent, ps["history"][-1]["path"]))
    inherited = {r["id"]: r["literal_formula"] for r in frozen["items"]}
    if len(inherited) != len(frozen["items"]) or set(inherited) != set(parent_api.flatten(groups)):
        raise ValueError("Every inherited case needs its actual executable source program")
    programs = {}
    for task in ps["tasks"].values():
        raw = read(parent_api.safe_path(parent, task["receipt"]))["response"]
        program = {
            k: raw[k]
            for k in ("declarations", "rules", "outputs", "interpretation", "uncertainties")
        }
        # Avoid trusting a question-selected replacement theory: all case
        # formulas must share exactly the actual recorded source assertions.
        core = theory_core(program)
        for iid in task["case_ids"]:
            f = inherited[iid]
            if f["declarations"] != [d.model_dump(mode="json") for d in core.declarations] or f[
                "rules"
            ] != [r.model_dump(mode="json") for r in core.rules]:
                raise ValueError("Inherited case theory differs from its shared source program")
        if task["policy_id"] in programs:
            raise ValueError("Duplicate inherited policy program")
        programs[task["policy_id"]] = program
    if set(programs) != set(groups):
        raise ValueError("One actual inherited program per exact policy required")
    return {
        "public": read(parent / "inputs.json"),
        "programs": programs,
        "inherited_formulas": inherited,
    }


def prepare(parent, parent_code, out):
    verified = subprocess.run(
        [
            sys.executable,
            str(parent_code / "bench/shared_program_measurement.py"),
            "--action",
            "verify",
            "--out",
            str(parent),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if verified.returncode or parent_api.journal.parse_json(verified.stdout) != {"verified": True}:
        raise ValueError("Exact predecessor verification failed: " + verified.stderr)
    ps = read(parent / "state.json")
    if (
        ps["protocol"] != parent_api.PROTOCOL
        or not ps["sealed"]
        or ps["round"] != ps["max_rounds"]
        or any(t["status"] != "PROCESSED" for t in ps["tasks"].values())
    ):
        raise ValueError("New method requires a completed predecessor with its old budget closed")
    inputs = parent_inputs(parent)
    out.mkdir(parents=True, exist_ok=False)
    shutil.copytree(parent, out / "parent")
    pm = {
        p.relative_to(out / "parent").as_posix(): sha(p)
        for p in (out / "parent").rglob("*")
        if p.is_file()
    }
    immutable(out / "parent-manifest.json", pm)
    immutable(out / "inputs.json", inputs)
    definition = {
        "protocol": PROTOCOL,
        "method_id": METHOD_ID,
        "max_refinements": MAX_REFINEMENTS,
        "profile_sha256": profile_fingerprint(),
        "parent_manifest_sha256": fingerprint(pm),
        "parent_code_sha256": ps["code_sha256"],
        "parent_closed_round": ps["round"],
        "parent_registered_maximum": ps["max_rounds"],
        "prior_first_replies": sum(h["new_replies"] for h in ps["history"]),
        "inputs_sha256": fingerprint(inputs),
        "baseline_freeze_sha256": ps["baseline_freeze_sha256"],
        "qualification": "Explicit new method on already-exposed adaptive data; no parent budget reset or fresh/held-out claim",
    }
    immutable(out / "definition.json", definition)
    transport.atomic_state(
        out / "state.json",
        {
            "protocol": PROTOCOL,
            "method_id": METHOD_ID,
            "code_sha256": code_fingerprint(),
            "profile_sha256": profile_fingerprint(),
            "definition_sha256": fingerprint(definition),
            "completed_stage": -1,
            "max_refinements": MAX_REFINEMENTS,
            "tasks": {},
            "batches": [],
            "history": [],
        },
    )
    return status(out)


def stage_paths(stage):
    return f"stages/method-{stage}.json", f"stages/method-{stage}-execution-fallback.json"


def get_previous(out, state, policy_id):
    task = next(
        t for t in state["tasks"].values() if t["stage"] == 0 and t["policy_id"] == policy_id
    )
    record = read(out / task["processed"])
    return {
        "first_reply": read(out / task["receipt"])["envelope"]["response"],
        "executed": record["result"],
    }


def request(out, state, inputs, group, stage):
    pid = group["policy_id"]
    payload = {
        "policy_id": pid,
        "policy_text": group["policy_text"],
        "source_program": inputs["programs"][pid],
        "cases": group["cases"],
    }
    if stage == 1:
        payload["previous"] = get_previous(out, state, pid)
        payload["inherited_queries"] = {
            c["id"]: inputs["inherited_formulas"][c["id"]]["query"] for c in group["cases"]
        }
    frame = {
        "protocol": PROTOCOL,
        "method_id": METHOD_ID,
        "method_stage": stage,
        "phase": "construct_signed_targets" if stage == 0 else "refine_signed_targets",
        "prompt": INITIAL_PROMPT if stage == 0 else REFINEMENT_PROMPT,
        "payload": payload,
        "schema": QuestionBindingReply.model_json_schema(),
    }
    frame["request_sha256"] = fingerprint(frame)
    return frame


def load(out):
    s = read(out / "state.json")
    definition = read(out / "definition.json")
    if (
        s["protocol"] != PROTOCOL
        or s["method_id"] != METHOD_ID
        or s["code_sha256"] != code_fingerprint()
        or s["profile_sha256"] != profile_fingerprint()
    ):
        raise ValueError("Use the exact saved signed-binding code/profile")
    if (
        fingerprint(definition) != s["definition_sha256"]
        or definition["protocol"] != PROTOCOL
        or definition["method_id"] != METHOD_ID
        or definition["profile_sha256"] != profile_fingerprint()
        or definition["max_refinements"] != s["max_refinements"]
        or s["max_refinements"] != MAX_REFINEMENTS
    ):
        raise ValueError("Registered method definition/budget changed")
    pm = read(out / "parent-manifest.json")
    if fingerprint(pm) != definition["parent_manifest_sha256"] or any(
        sha(parent_api.safe_path(out / "parent", n)) != h for n, h in pm.items()
    ):
        raise ValueError("Completed predecessor evidence changed")
    ps = read(out / "parent/state.json")
    if (
        not ps["sealed"]
        or ps["round"] != ps["max_rounds"]
        or ps["round"] != definition["parent_closed_round"]
        or ps["max_rounds"] != definition["parent_registered_maximum"]
        or ps["code_sha256"] != definition["parent_code_sha256"]
        or sum(h["new_replies"] for h in ps["history"]) != definition["prior_first_replies"]
        or ps["baseline_freeze_sha256"] != definition["baseline_freeze_sha256"]
    ):
        raise ValueError("Prior actual history/exposure/budget changed")
    inputs = read(out / "inputs.json")
    if fingerprint(inputs) != definition["inputs_sha256"] or inputs != parent_inputs(
        out / "parent"
    ):
        raise ValueError("Inherited public texts/programs/formulas changed")
    groups = parent_api.public_groups(inputs["public"])
    completed = s["completed_stage"]
    if (
        not isinstance(completed, int)
        or not -1 <= completed <= MAX_REFINEMENTS
        or [h["method_stage"] for h in s["history"]] != list(range(completed + 1))
    ):
        raise ValueError("New-method stages skipped, relabeled or reset")
    if [b["stage"] for b in s["batches"]] not in [
        list(range(completed + 1)),
        list(range(completed + 2)),
    ] or len(s["batches"]) > MAX_REFINEMENTS + 1:
        raise ValueError("Issued stages differ from the registered bounded sequence")
    all_task_ids = []
    for batch in s["batches"]:
        stage = batch["stage"]
        if not isinstance(batch["export_id"], str) or not re.fullmatch(
            r"[a-f0-9]{64}", batch["export_id"]
        ):
            raise ValueError("Invalid registered export identity")
        expected_tids = sorted(f"p_{pid}-target-{stage}" for pid in groups)
        if batch["task_ids"] != expected_tids:
            raise ValueError("Every issued stage must cover every public policy")
        registry = read(out / "exports" / (batch["export_id"] + ".json"))
        if sha(out / "exports" / (batch["export_id"] + ".json")) != batch["registry_sha256"]:
            raise ValueError("Protected export registry changed")
        if (
            registry["task_ids"] != expected_tids
            or registry["stage"] != stage
            or registry["protocol"] != PROTOCOL
            or registry["method_id"] != METHOD_ID
        ):
            raise ValueError("Registered export changed")
        for tid in expected_tids:
            all_task_ids.append(tid)
            task = s["tasks"][tid]
            pid = task["policy_id"]
            frame = request(out, s, inputs, groups[pid], stage)
            if (
                tid != f"p_{pid}-target-{stage}"
                or task["stage"] != stage
                or task["case_ids"] != [c["id"] for c in groups[pid]["cases"]]
                or frame != read(out / "requests" / (tid + ".json"))
                or frame["request_sha256"] != task["request_sha256"]
            ):
                raise ValueError("Immutable signed-binding request/task changed")
            if (
                sha(out / "requests" / (tid + ".json"))
                != registry["nonresponse_sha256"][f"tasks/{tid}/request.json"]
            ):
                raise ValueError("Registered request bytes changed")
    if set(all_task_ids) != set(s["tasks"]):
        raise ValueError("Unregistered tasks entered the method")
    for h in s["history"]:
        path, fallback = stage_paths(h["method_stage"])
        if (
            h["path"] != path
            or h["fallback_path"] != fallback
            or sha(out / path) != h["sha256"]
            or sha(out / fallback) != h["fallback_sha256"]
        ):
            raise ValueError("A frozen new-method result changed")
    return s, inputs, groups, definition


def status(out):
    s, inputs, groups, d = load(out)
    return {
        "method_id": METHOD_ID,
        "policies": len(groups),
        "items": len(parent_api.flatten(groups)),
        "completed_method_stage": s["completed_stage"],
        "maximum_method_refinements": MAX_REFINEMENTS,
        "parent_completed_round": d["parent_closed_round"],
        "parent_maximum": d["parent_registered_maximum"],
        "prior_first_replies": d["prior_first_replies"],
        "new_first_replies": sum("receipt" in t for t in s["tasks"].values()),
        "pending_tasks": sum(t["status"] == "PENDING" for t in s["tasks"].values()),
    }


def export_pack(out, archive):
    s, inputs, groups, d = verify(out)
    stage = s["completed_stage"] + 1
    if stage > MAX_REFINEMENTS or len(s["batches"]) != stage:
        raise ValueError("The next bounded method stage is already issued or closed")
    frames = {}
    for pid in sorted(groups):
        tid = f"p_{pid}-target-{stage}"
        frames[tid] = (
            request(out, s, inputs, groups[pid], stage),
            {"policy_id": pid, "case_ids": [c["id"] for c in groups[pid]["cases"]]},
        )
    tasks, batch = transport.create_pack(
        out,
        archive,
        protocol=PROTOCOL,
        method_id=METHOD_ID,
        stage=stage,
        frames=frames,
        guide=GUIDE,
        message="bind signed question targets with explicit comparisons and source aliases\n",
    )
    s["tasks"].update(tasks)
    s["batches"].append(batch)
    transport.atomic_state(out / "state.json", s)
    return {
        "method_stage": stage,
        "tasks": len(tasks),
        "items": len(parent_api.flatten(groups)),
        "export_id": batch["export_id"],
        "prior_first_replies": d["prior_first_replies"],
    }


def import_pack(out, archive):
    s, _, _, _ = verify(out)
    return transport.import_pack(out, s, archive)


def expected_rows(out, state, stage):
    rows, fallback = [], []
    for tid, t in state["tasks"].items():
        if t["stage"] != stage or "processed" not in t:
            continue
        result = read(out / t["processed"])["result"]
        for item in result["items"]:
            rows.append({**item, "policy_id": t["policy_id"], "task_id": tid})
            fallback.append(
                {
                    "id": item["id"],
                    "policy_id": t["policy_id"],
                    "task_id": tid,
                    **item["execution_fallback"],
                }
            )
    return sorted(rows, key=lambda r: r["id"]), sorted(fallback, key=lambda r: r["id"])


def advance(out):
    s, inputs, groups, d = verify(out)
    stage = s["completed_stage"] + 1
    if stage > MAX_REFINEMENTS or len(s["batches"]) != stage + 1:
        return status(out)
    tasks = [(tid, t) for tid, t in s["tasks"].items() if t["stage"] == stage]
    if any("receipt" not in t for _, t in tasks):
        raise ValueError("Every issued policy reply must return before whole-cohort freezing")
    for tid, t in tasks:
        raw = read(out / t["receipt"])["envelope"]["response"]
        path = f"processed/{tid}.json"
        if (out / path).exists():
            record = read(out / path)
            if (
                record["raw_response_sha256"] != fingerprint(raw)
                or record["request_sha256"] != t["request_sha256"]
                or record["code_sha256"] != s["code_sha256"]
            ):
                raise ValueError("Cannot resume a different first processed reply")
        else:
            g = groups[t["policy_id"]]
            cases = [{**c, "policy_text": g["policy_text"]} for c in g["cases"]]
            record = {
                "raw_response_sha256": fingerprint(raw),
                "request_sha256": t["request_sha256"],
                "code_sha256": s["code_sha256"],
                "result": execute_bindings(
                    inputs["programs"][t["policy_id"]], cases, inputs["inherited_formulas"], raw
                ),
            }
            immutable(out / path, record)
        t.update(status="PROCESSED", processed=path, processed_sha256=sha(out / path))
    rows, fallback = expected_rows(out, s, stage)
    ids = set(parent_api.flatten(groups))
    if len(rows) != len(ids) or {r["id"] for r in rows} != ids or len(fallback) != len(ids):
        raise ValueError("Signed method did not cover exactly the public cohort")
    path, fallback_path = stage_paths(stage)
    base = {
        "protocol": PROTOCOL,
        "method_id": METHOD_ID,
        "method_stage": stage,
        "code_sha256": s["code_sha256"],
        "definition_sha256": s["definition_sha256"],
        "attempts_sha256": fingerprint({tid: t for tid, t in tasks}),
        "qualification": d["qualification"],
    }
    immutable(
        out / path, {**base, "view": "compiled_binding", "new_replies": len(tasks), "items": rows}
    )
    immutable(
        out / fallback_path,
        {
            **base,
            "view": "execution_fallback",
            "new_replies": 0,
            "shared_first_replies": len(tasks),
            "compiled_freeze_sha256": sha(out / path),
            "items": fallback,
        },
    )
    s["history"].append(
        {
            "method_stage": stage,
            "path": path,
            "sha256": sha(out / path),
            "fallback_path": fallback_path,
            "fallback_sha256": sha(out / fallback_path),
            "new_replies": len(tasks),
        }
    )
    s["completed_stage"] = stage
    transport.atomic_state(out / "state.json", s)
    return {
        "method_stage": stage,
        "items": len(rows),
        "new_first_replies": len(tasks),
        "compiled_states": dict(Counter(r["status"] for r in rows)),
        "fallback_states": dict(Counter(r["status"] for r in fallback)),
        "refinement_exported_automatically": False,
    }


def verify(out):
    s, inputs, groups, d = load(out)
    transport.verify_receipts(out, s)
    for tid, t in s["tasks"].items():
        if "processed" in t:
            path = "processed/" + tid + ".json"
            if t["processed"] != path or sha(out / path) != t["processed_sha256"]:
                raise ValueError("Processed first-reply cache changed")
            record = read(out / path)
            if (
                record["raw_response_sha256"]
                != fingerprint(read(out / t["receipt"])["envelope"]["response"])
                or record["code_sha256"] != s["code_sha256"]
                or record["request_sha256"] != t["request_sha256"]
                or t["status"] != "PROCESSED"
            ):
                raise ValueError("Processed result differs from its first reply")
        elif t["status"] == "PROCESSED":
            raise ValueError("Missing processed first result")
    ids = set(parent_api.flatten(groups))
    for h in s["history"]:
        stage = h["method_stage"]
        if any(t["status"] != "PROCESSED" for t in s["tasks"].values() if t["stage"] == stage):
            raise ValueError("Incomplete policy stage was frozen")
        expected, fallback = expected_rows(out, s, stage)
        a, b = read(out / h["path"]), read(out / h["fallback_path"])
        if (
            a["items"] != expected
            or b["items"] != fallback
            or a["method_stage"] != stage
            or b["method_stage"] != stage
            or a["method_id"] != METHOD_ID
            or b["method_id"] != METHOD_ID
            or a["code_sha256"] != s["code_sha256"]
            or b["code_sha256"] != s["code_sha256"]
            or a["definition_sha256"] != s["definition_sha256"]
            or b["definition_sha256"] != s["definition_sha256"]
            or a["new_replies"] != len(groups)
            or b["new_replies"] != 0
            or b["compiled_freeze_sha256"] != h["sha256"]
        ):
            raise ValueError("Frozen outcomes differ from processed first replies")
        if len(expected) != len(ids) or {r["id"] for r in expected} != ids:
            raise ValueError("Frozen comparison cohort changed")
    return s, inputs, groups, d


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--action",
        required=True,
        choices=["prepare", "export", "import", "advance", "verify", "status"],
    )
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--parent", type=Path)
    p.add_argument("--parent-code", type=Path)
    p.add_argument("--archive", type=Path)
    a = p.parse_args()
    if a.action == "prepare":
        if not a.parent or not a.parent_code:
            p.error("prepare needs --parent and its exact saved --parent-code")
        result = prepare(a.parent, a.parent_code, a.out)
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
