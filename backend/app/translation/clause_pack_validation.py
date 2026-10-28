"""Read-only contextual checks over public task ZIPs; no evaluator/run access."""

from __future__ import annotations

import hashlib
import json
import re
import zipfile
from pathlib import Path

from app.dsl.ast import Expr
from app.translation import clause_plan_service as service
from app.translation import construct_service, obligation_service
from app.translation.clause_plan_compiler import compile_plan
from app.translation.clause_plan_models import PlanSituation
from app.translation.decision import (
    Citation,
    DecisionSymbol,
    Goal,
    PublicInput,
    Theory,
    build_claim,
    fingerprint,
    refs,
)
from app.translation.obligation_compiler import validate_catalog

VALIDATION_README = """Public read-only contextual validation

Use the matching source release outside the private operator checkpoint:
  python bench/validate_clause_pack.py --archive /absolute/filled-pack.zip --report /absolute/validation.json
No evaluation annotations, expected answers, operator directory or network are needed.
Keep every request/prompt unchanged. Validation does not import, advance, alter
replies, spend an attempt, or certify English meaning. Preserve and return the
first generated reply even when invalid; let the controller issue its one recorded
repair. Do not edit an already generated attempted reply in place. Operator intake
also binds this ZIP to its exported immutable frontier. Record actual provider/model.
"""


def _unique(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValueError("duplicate JSON key in task archive")
        value[key] = item
    return value


def loads(raw):
    return json.loads(raw, object_pairs_hook=_unique)


def prompt_text(frame):
    return (
        frame["prompt"]
        + "\nINPUT:\n"
        + json.dumps(frame["payload"], ensure_ascii=False, indent=2)
        + "\nJSON SCHEMA:\n"
        + json.dumps(frame["schema"], indent=2)
        + "\n"
    )


def public_from_frame(frame):
    p = frame["payload"]
    return PublicInput(
        policy_text=p["policy_text"], question=p["question"], scenario=p["reference_context"]
    )


def _engine(protocol):
    if protocol == service.PROTOCOL:
        return service
    from app.translation import source_program_service

    if protocol == source_program_service.PROTOCOL:
        return source_program_service
    raise ValueError("unsupported public planning protocol")


def canonical_frame(frame, *, engine=None):
    if engine is not None and engine is not service:
        return engine.canonical_frame(frame)
    phase, p = frame["phase"], frame["payload"]
    if phase in {"source_obligations", "source_repair"}:
        expected = service.source_request(p["policy_text"])
        if phase == "source_repair":
            expected = obligation_service._repair(
                expected, p["previous_proposal"], p["structural_diagnostics"]["reason"]
            )
        return expected
    if phase in {service.ITEM_PHASE, service.REPAIR_PHASE}:
        expected = service.item_request(
            public_from_frame(frame), p["source_catalog"], answer_mode=p["answer_mode"]
        )
        if phase == service.REPAIR_PHASE:
            expected = service.repair_request(
                expected, p["previous_proposal"], p["structural_diagnostics"]["reason"]
            )
        return expected
    if phase == "scenario":
        if set(p) != {"scenario", "facts"}:
            raise ValueError("scenario input contains fields outside primitive observations")
        return service.request("scenario", p, service.SCENARIO_PROMPT)
    raise ValueError("unknown public pack phase")


def read_pack(archive):
    with zipfile.ZipFile(archive) as z:
        names = z.namelist()
        if len(set(names)) != len(names):
            raise ValueError("duplicate archive member")
        if sum(i.file_size for i in z.infolist()) > 512 * 1024 * 1024:
            raise ValueError("public filling pack exceeds 512 MiB uncompressed")
        if z.testzip() is not None:
            raise ValueError("corrupt archive member")
        current = loads(z.read("frontier.json"))
        if set(current) != {"protocol", "experiment_id", "tasks"}:
            raise ValueError("not a clause-plan frontier")
        engine = _engine(current["protocol"])
        if not re.fullmatch(r"[0-9a-f]{64}", current["experiment_id"]):
            raise ValueError("invalid experiment identity")
        expected = {"frontier.json", "README.txt", "VALIDATE.txt"}
        if z.read("VALIDATE.txt").decode() != VALIDATION_README:
            raise ValueError("public validation instructions changed")
        seen = set()
        dependencies = set()
        rows = []
        for task in current["tasks"]:
            if set(task) != {"task", "id", "section", "phase", "request_sha256", "folder"}:
                raise ValueError("invalid task manifest fields")
            if not re.fullmatch(r"task-[0-9]{4,}-[a-z_]+", task["task"]) or not re.fullmatch(
                r"[A-Za-z0-9_-]+", task["id"]
            ):
                raise ValueError("unsafe task identity")
            if task["task"] in seen or task["folder"] != task["section"] + "/" + task["id"]:
                raise ValueError("duplicate task or invalid source folder")
            seen.add(task["task"])
            dependency = (task["section"], task["id"], task["phase"])
            if dependency in dependencies:
                raise ValueError("duplicate logical task dependency")
            dependencies.add(dependency)
            phases = (
                getattr(engine, "DOCUMENT_PHASES", {"source_obligations", "source_repair"})
                if task["section"] == "documents"
                else {engine.ITEM_PHASE, engine.REPAIR_PHASE, "scenario"}
                if task["section"] == "items"
                else set()
            )
            if task["phase"] not in phases:
                raise ValueError("task phase belongs to a different section")
            prefix = task["task"] + "/"
            expected |= {prefix + n for n in ["request.json", "prompt.txt", "response.json"]}
            frame = loads(z.read(prefix + "request.json"))
            if (
                task["phase"] != frame["phase"]
                or task["request_sha256"] != frame["request_sha256"]
                or canonical_frame(frame, engine=engine) != frame
            ):
                raise ValueError("public request/prompt/schema identity changed")
            if z.read(prefix + "prompt.txt").decode() != prompt_text(frame):
                raise ValueError("task prompt differs from its bound request")
            if z.getinfo(prefix + "response.json").file_size > 8_000_000:
                raise ValueError("response exceeds supported 8 MB bound")
            rows.append((task, frame, loads(z.read(prefix + "response.json"))))
        if set(names) != expected:
            raise ValueError("unexpected or missing public pack members")
    return current, rows


def validate_scenario(frame, raw):
    value = PlanSituation.model_validate(raw)
    symbols = [
        DecisionSymbol.model_validate({k: card[k] for k in DecisionSymbol.model_fields})
        for card in frame["payload"]["facts"]
    ]
    ids = {s.symbol_id for s in symbols}
    if len(ids) != len(symbols) or any(s.kind != "fact" for s in symbols):
        raise ValueError("primitive cards need distinct factual input symbols")
    if any(not refs(o.assertion) <= ids for o in value.observations) or any(
        not set(d.symbols) <= ids for d in value.diagnostics
    ):
        raise ValueError("observation or diagnostic names an unsupplied primitive card")
    sentinel = "public_validation_goal"
    while sentinel in ids:
        sentinel += "_x"
    question = "Validate primitive observations."
    citation = Citation(start=0, end=len(question), quote=question)
    public = PublicInput(
        policy_text="Public primitive validation.",
        question=question,
        scenario=frame["payload"]["scenario"],
    )
    goal = Goal(
        symbols=(
            DecisionSymbol(
                symbol_id=sentinel,
                kind="permission",
                description=question,
                actor="validator",
                object="observation",
            ),
        ),
        query=Expr.ref(sentinel),
        question_evidence=(citation,),
        interpretation=question,
    )
    value = construct_service._align(public, value, "scenario")
    build_claim(public, goal, Theory(symbols=tuple(symbols)), value, allow_numeric_bounds=True)
    return value


def validate_response(frame, receipt, *, engine=None):
    if engine is not None and engine is not service:
        return engine.validate_public_response(frame, receipt)
    service.validate_envelope(frame, receipt)
    phase, p = frame["phase"], frame["payload"]
    service.schema_for(phase).model_validate(receipt["response"])
    if phase in {"source_obligations", "source_repair"}:
        if phase == "source_repair":
            try:
                validate_catalog(p["policy_text"], p["previous_proposal"])
            except ValueError:
                if fingerprint(p["previous_proposal"]) == fingerprint(receipt["response"]):
                    raise ValueError("no progress: repeated invalid source proposal") from None
            else:
                raise ValueError("source repair has no invalid first proposal")
        validate_catalog(p["policy_text"], receipt["response"])
    elif phase in {service.ITEM_PHASE, service.REPAIR_PHASE}:
        public = public_from_frame(frame)
        if phase == service.REPAIR_PHASE:
            try:
                compile_plan(
                    public,
                    p["source_catalog"],
                    p["previous_proposal"],
                    answer_mode=p["answer_mode"],
                )
            except ValueError:
                if fingerprint(p["previous_proposal"]) == fingerprint(receipt["response"]):
                    raise ValueError("no progress: repeated invalid clause plan") from None
            else:
                raise ValueError("plan repair has no invalid first proposal")
        compile_plan(public, p["source_catalog"], receipt["response"], answer_mode=p["answer_mode"])
    else:
        validate_scenario(frame, receipt["response"])


def validate_pack(archive):
    frontier, entries = read_pack(archive)
    engine = _engine(frontier["protocol"])
    rows = []
    for task, frame, receipt in entries:
        row = {
            "id": task["id"],
            "phase": task["phase"],
            "request_sha256": frame["request_sha256"],
            "receipt_sha256": fingerprint(receipt),
        }
        if receipt.get("response") is None:
            row.update(status="unfilled", valid=False)
        else:
            try:
                validate_response(frame, receipt, engine=engine)
            except (ValueError, KeyError) as error:
                row.update(status="invalid", valid=False, reason=str(error))
                if hasattr(error, "report"):
                    row["preflight"] = error.report
            else:
                row.update(status="valid", valid=True)
        rows.append(row)
    return {
        "protocol": engine.PROTOCOL,
        "experiment_id": frontier["experiment_id"],
        "archive_sha256": hashlib.sha256(Path(archive).read_bytes()).hexdigest(),
        "items": len(rows),
        "submitted": sum(r["status"] != "unfilled" for r in rows),
        "invalid": sum(r["status"] == "invalid" for r in rows),
        "ready_for_intake": bool(rows) and all(r["valid"] for r in rows),
        "read_only": True,
        "operator_binding_verified": False,
        "qualification": "Public structural/contextual validation; English semantics and applicability remain proposals. Operator intake additionally verifies exported request authority.",
        "rows": rows,
    }
