#!/usr/bin/env python3
"""Explicit, source-cited commitment repair; no evaluator or model access.

This is a new protocol, not a migration or a score-selected parent/child merge.
Parent artifacts survive rejected updates. Semantic uncertainty is a separate
disposition from execution, which always precedes the repair metadata checks.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import sys
from pathlib import Path
from typing import Literal

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT / "bench")]

import pydantic  # noqa: E402
import z3  # noqa: E402
from app.dsl.ast import Expr  # noqa: E402
from app.dsl.canonicalize import canonicalize_expr  # noqa: E402
from app.translation.decision import InputCitation, PublicInput, Record  # noqa: E402
from app.translation.sat_diagnostics import Logic, local_slice, probe, refs  # noqa: E402
from pydantic import Field  # noqa: E402
from solver_first_measurement import FormulaReply  # noqa: E402

PROTOCOL = "source-cited-commitment-repair-v1"
ENVELOPE_KEYS = {"request_sha256", "provider", "model", "settings", "response"}


def canonical(value):
    return json.dumps(
        value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    ).encode()


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def expression(value):
    return canonicalize_expr(Expr.model_validate(value)).model_dump(mode="json", exclude_none=True)


def fact_id(value):
    return digest(expression(value))


def atoms(value):
    value = expression(value)
    if value["op"] == "and":
        return {key: atom for child in value["args"] for key, atom in atoms(child).items()}
    if value["op"] == "bool" and value["bool_value"]:
        return {}
    return {fact_id(value): value}


class GroundedFact(Record):
    assertion: Expr
    evidence: tuple[InputCitation, ...] = Field(min_length=1)
    interpretation: str = Field(min_length=1)


class RepairInput(PublicInput):
    id: str = Field(pattern=r"^[A-Za-z0-9_-]+$")


class Reading(Record):
    meaning: str = Field(min_length=1)
    mode: Literal["permission", "obligation", "eligibility", "available_route", "guidance", "fact"]
    query: Expr
    evidence: tuple[InputCitation, ...] = Field(min_length=1)
    unresolved: bool


class Target(Record):
    meaning: str = Field(min_length=1)
    mode: Literal["permission", "obligation", "eligibility", "available_route", "guidance", "fact"]
    actor: str = Field(min_length=1)
    scope: str = Field(min_length=1)
    alignment: Literal["exact", "narrower", "broader", "ambiguous"]
    question_evidence: tuple[InputCitation, ...] = Field(min_length=1)
    alternatives: tuple[Reading, ...] = ()


class Change(Record):
    component: Literal["fact", "rule", "query", "symbol"]
    component_id: str = Field(min_length=1)
    reason: str = Field(min_length=1)
    evidence: tuple[InputCitation, ...] = Field(min_length=1)


class RepairReply(Record):
    parent_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    action: Literal["retain", "correct", "withdraw"]
    prior_disposition: Literal["retained", "corrected", "withdrawn", "unresolved", "new"]
    defect_kind: Literal[
        "none", "query_meaning", "source_semantics", "source_scope", "observation_support"
    ]
    reason: str = Field(min_length=1)
    evidence: tuple[InputCitation, ...] = ()
    formula: FormulaReply
    observations: tuple[GroundedFact, ...]
    target: Target
    changes: tuple[Change, ...] = ()


def _formula(raw):
    value = FormulaReply.model_validate(raw).model_dump(mode="json")
    for field, key in (("declarations", "symbol_id"), ("rules", "rule_id")):
        if len({r[key] for r in value[field]}) != len(value[field]):
            raise ValueError("duplicate formula identities")
    value["outputs"] = sorted(
        set(value["outputs"])
        | {d["symbol_id"] for d in value["declarations"] if d["role"] in {"derived", "decision"}}
    )
    return value


def _citations(citations, public, *, sources=None):
    for cite in citations:
        if sources is not None and cite.source not in sources:
            raise ValueError("citation uses a source outside this component's allowed inputs")
        cite.check(getattr(public, cite.source))


def _logical_check(formula, premise, query, timeout_ms):
    logic = Logic({**formula, "rules": [], "premise": premise, "query": query}, timeout_ms)
    return logic.check(logic.observed, z3.Not(logic.query), rules=False)["status"]


def _deltas(parent, child, timeout_ms):
    old = {d["symbol_id"]: d for d in parent["declarations"]}
    new = {d["symbol_id"]: d for d in child["declarations"]}
    changed_symbols = {sid for sid in old if old[sid] != new.get(sid)}
    required = {("symbol", sid) for sid in changed_symbols}
    old_rules = {r["rule_id"]: expression(r["assertion"]) for r in parent["rules"]}
    new_rules = {r["rule_id"]: expression(r["assertion"]) for r in child["rules"]}
    required |= {
        ("rule", rid)
        for rid in old_rules.keys() | new_rules.keys()
        if old_rules.get(rid) != new_rules.get(rid)
    }
    target_changed = expression(parent["query"]) != expression(child["query"]) or bool(
        refs(parent["query"]) & changed_symbols
    )
    if target_changed:
        required.add(("query", "query"))
    merged = {**old, **new}
    comparison = {**child, "declarations": list(merged.values())}
    fact_checks = {}
    for key, atom in atoms(parent["premise"]).items():
        status = (
            "meaning_changed"
            if refs(atom) & changed_symbols
            else _logical_check(comparison, child["premise"], atom, timeout_ms)
        )
        fact_checks[key] = status
        if status != "unsat":
            required.add(("fact", key))
    return required, fact_checks, target_changed


def assess(public_raw, parent_raw, raw, *, timeout_ms=2000, parent_target=None):
    """Assess one proposal without mutating the public input, parent, or reply."""
    if type(timeout_ms) is not int or not 1 <= timeout_ms <= 60_000:
        raise ValueError("timeout_ms must be an integer from 1 to 60000")
    public = RepairInput.model_validate(public_raw)
    parent = _formula(parent_raw)
    before = probe(parent, timeout_ms=timeout_ms, support=False)
    attempted = None
    after = None
    # Compile/execute the candidate even if its subsequent metadata is invalid.
    try:
        attempted = _formula(raw["formula"])
        after = probe(attempted, timeout_ms=timeout_ms, support=False)
    except (KeyError, TypeError, ValueError) as error:
        after = {
            "status": "ERROR",
            "answer": "abstain",
            "finding": "UNEXECUTABLE",
            "error": str(error),
        }
    result = {
        "protocol": PROTOCOL,
        "parent_sha256": digest(parent),
        "parent": parent,
        "before": before,
        "attempted": attempted,
        "after": after,
        "applied": False,
        "parent_preserved": True,
        "answer": before["answer"],
        "disposition": "REJECTED_PARENT_RETAINED",
        "errors": [],
        "qualification": "Provisional encoded-policy repair; citations do not certify English meaning.",
    }
    try:
        reply = RepairReply.model_validate(raw)
        if reply.parent_sha256 != digest(parent):
            raise ValueError("proposal belongs to a different parent")
        result.update(
            action=reply.action,
            prior_disposition=reply.prior_disposition,
            target=reply.target.model_dump(mode="json"),
        )
        if after["status"] == "ERROR" or after.get("joint", {}).get("status") != "sat":
            raise ValueError(
                "candidate must have conclusive, consistent global premises; no local-slice fallback"
            )
        _citations(reply.evidence, public)
        if reply.action in {"correct", "withdraw"} and (
            reply.defect_kind == "none" or not reply.evidence
        ):
            raise ValueError("correction/withdrawal requires a cited semantic defect")
        if reply.action == "retain" and reply.defect_kind != "none":
            raise ValueError("retain cannot silently repair a semantic defect; use correct")
        for rule in reply.formula.rules:
            if not rule.evidence:
                raise ValueError("every source rule needs exact policy evidence")
            for cite in rule.evidence:
                cite.check(public.policy_text)
        declarations = {d["symbol_id"]: d for d in attempted["declarations"]}
        if len(declarations) != len(attempted["declarations"]):
            raise ValueError("duplicate symbol identities")
        component = local_slice(attempted)
        live = refs(component["query"]) | set().union(
            *(refs(r["assertion"]) for r in component["rules"])
        )
        live -= set(attempted["outputs"])
        previous_atoms = atoms(parent["premise"])
        assertions = []
        for fact in reply.observations:
            assertion = fact.assertion.model_dump(mode="json")
            used = refs(assertion)
            if not used or any(declarations[sid]["role"] != "fact" for sid in used):
                raise ValueError("observations must name declared primitive facts, never outputs")
            if used & set(attempted["outputs"]):
                raise ValueError("an output cannot be asserted as an observation")
            if fact_id(assertion) not in previous_atoms and not used <= live:
                raise ValueError("new observations must connect to the live query component")
            _citations(fact.evidence, public, sources={"question", "scenario"})
            assertions.append(assertion)
        ledger = {"op": "and", "args": assertions}
        equivalent = {"op": "eq", "left": ledger, "right": attempted["premise"]}
        if (
            _logical_check(attempted, {"op": "bool", "bool_value": True}, equivalent, timeout_ms)
            != "unsat"
        ):
            raise ValueError("the cited fact ledger must account for the complete premise")
        required, checks, target_changed = _deltas(parent, attempted, timeout_ms)
        if parent_target is not None:
            old_target = Target.model_validate(parent_target)
            fields = ("meaning", "mode", "actor", "scope")
            if any(getattr(old_target, k) != getattr(reply.target, k) for k in fields):
                target_changed = True
                required.add(("query", "query"))
        result.update(required_changes=sorted(required), fact_retention_checks=checks)
        supplied = {(c.component, c.component_id) for c in reply.changes}
        if len(supplied) != len(reply.changes) or supplied != required:
            raise ValueError(
                "every actual fact/rule/query/symbol change needs exactly one explicit delta"
            )
        for change in reply.changes:
            _citations(change.evidence, public)
            needed = (
                "question"
                if change.component == "query"
                else "policy_text"
                if change.component == "rule"
                else None
            )
            if needed and not any(c.source == needed for c in change.evidence):
                raise ValueError("query/rule changes must cite their owning question/policy input")
        if reply.action == "retain" and required:
            raise ValueError(
                "retain cannot discard facts or change source/query meaning; use a cited correction"
            )
        target = reply.target
        _citations(target.question_evidence, public, sources={"question"})
        alternatives = []
        for reading in target.alternatives:
            _citations(reading.evidence, public)
            if not any(c.source == "question" for c in reading.evidence):
                raise ValueError("an alternative reading must be anchored to the actual question")
            alternative = probe(
                {**attempted, "query": reading.query.model_dump(mode="json")},
                timeout_ms=timeout_ms,
                support=False,
            )
            if alternative["status"] == "ERROR":
                raise ValueError("alternative reading is not executable")
            alternatives.append(
                {
                    "meaning": reading.meaning,
                    "mode": reading.mode,
                    "unresolved": reading.unresolved,
                    "diagnostic": alternative,
                }
            )
        result["target_alternatives"] = alternatives
        review = target.alignment != "exact" or any(
            a["unresolved"]
            and (
                a["diagnostic"]["answer"] != after["answer"]
                or a["diagnostic"]["answer"] not in {"yes", "no"}
            )
            for a in alternatives
        )
        if reply.action == "withdraw":
            if reply.prior_disposition != "withdrawn":
                raise ValueError("withdraw must explicitly withdraw the prior commitment")
            result.update(disposition="WITHDRAWN", answer="abstain")
            return result
        if after["finding"] == "UNKNOWN":
            if reply.prior_disposition not in {"unresolved", "withdrawn"}:
                raise ValueError("solver uncertainty must be explicitly unresolved")
            result.update(disposition="NEEDS_SOLVER_REVIEW", answer="abstain")
            return result
        if review:
            if reply.prior_disposition not in {"unresolved", "withdrawn"}:
                raise ValueError(
                    "material target uncertainty must be recorded as unresolved/withdrawn"
                )
            result.update(disposition="NEEDS_TARGET_REVIEW", answer="abstain")
            return result
        if after["answer"] not in {"yes", "no"}:
            if reply.action == "retain" and before["answer"] in {"yes", "no"}:
                raise ValueError("retain cannot silently lose an existing commitment")
            if reply.prior_disposition not in {"unresolved", "withdrawn"}:
                raise ValueError(
                    "a nondecisive child requires an explicit unresolved/withdrawn disposition"
                )
        else:
            expected = (
                "corrected"
                if target_changed or before["answer"] not in {after["answer"], "abstain"}
                else "new"
                if before["answer"] == "abstain"
                else "retained"
            )
            if reply.prior_disposition != expected:
                raise ValueError(
                    "prior commitment disposition does not match the actual transition"
                )
        result.update(
            applied=True,
            disposition="APPLIED",
            answer=after["answer"],
            candidate=attempted,
            target=target.model_dump(mode="json"),
            observations=[o.model_dump(mode="json") for o in reply.observations],
            action=reply.action,
            prior_disposition=reply.prior_disposition,
        )
    except (KeyError, TypeError, ValueError, z3.Z3Exception) as error:
        result["errors"].append(str(error))
    return result


PROMPT = """Repair this formula using only the complete public policy, question and
scenario. No evaluator or preferred answer is available. Return RepairReply.
Execute-first diagnostics are formula evidence, not facts. Preserve question
presuppositions as well as scenario facts when source supported. Ground every
primitive observation with its actual question/scenario citation. The fact
ledger must cover the whole premise; do not default unknown facts or observe
derived/decision outputs. New facts must connect to the live query component.

retain means genuinely retaining source/query meaning and prior facts while
adding supported observations. To remove or correct a fact, change a rule,
reinterpret a symbol, or change the query, use correct with a specific semantic
defect, exact input evidence and one change per actual affected component.
Use the supplied prior-fact hashes as fact component_ids, rule IDs for rules,
symbol IDs for changed/removed symbols, and query for the query component.
New or changed rules need their own rule delta. Explain the prior commitment
as retained, corrected, withdrawn, unresolved or new; do not merely confirm it.

Bind the literal asked actor, action, scope and decision mode. Permission is
not advice, eligibility is not just an available application channel, and the
existence of an application route is not unconditional current authorization.
Do not add qualifiers such as personally/without authorization unless the
inputs support them. Record materially different readings with their actual
queries and unresolved flags. Alternatives are not presumed mutually exclusive.
A source-proven correction may change the query; an erroneous old target is
not immutable. Irreducible ambiguity must be unresolved, never hidden in prose
while retaining a decisive answer. Quotes constrain provenance, not English
faithfulness. Return the first response once; no solver/schema feedback retry.
"""


def _decode(raw):
    def pairs(items):
        value = {}
        for key, item in items:
            if key in value:
                raise ValueError("duplicate JSON key: " + key)
            value[key] = item
        return value

    def invalid(value):
        raise ValueError("invalid JSON constant: " + value)

    return json.loads(raw, object_pairs_hook=pairs, parse_constant=invalid)


def _safe(path):
    path = path.absolute()
    if any(p.is_symlink() for p in (path, *path.parents)):
        raise ValueError("symlink paths are not accepted")
    path = path.resolve()
    if path == ROOT or any(
        path.is_relative_to(ROOT / d)
        for d in ("backend", "bench", "profiles", "tests", ".git", ".venv")
    ):
        raise ValueError("job data must be outside source and environment directories")
    if any(
        (p / "pyvenv.cfg").exists() or p.name in {"site-packages", "dist-packages"}
        for p in path.parents
    ):
        raise ValueError("job data must be outside Python environments")
    return path


def _file(out, name):
    path = out / name
    if any(p.is_symlink() for p in (path, *path.parents)):
        raise ValueError("symlink artifact paths are not accepted")
    return path


def _write(path, raw):
    if any(p.is_symlink() for p in (path, *path.parents)):
        raise ValueError("symlink artifact paths are not accepted")
    if path.exists():
        if path.read_bytes() != raw:
            raise ValueError("immutable file differs: " + str(path))
        return
    with path.open("xb") as stream:
        stream.write(raw)


def source_identity():
    paths = [
        Path(__file__),
        ROOT / "bench/solver_first_measurement.py",
        ROOT / "bench/direct_measurement.py",
        *sorted((ROOT / "backend/app").rglob("*.py")),
    ]
    expected = {p.resolve() for p in paths}
    for value in (FormulaReply, Logic, InputCitation, Expr):
        if Path(sys.modules[value.__module__].__file__).resolve() not in expected:
            raise ValueError("repair dependencies loaded from a different source tree")
    return {
        "files": {
            p.relative_to(ROOT).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in paths
        },
        "python": sys.version,
        "platform": platform.platform(),
        "pydantic": pydantic.__version__,
        "z3": z3.get_version_string(),
    }


def prepare(public_path, parent_path, out, *, timeout_ms=2000, parent_target_path=None):
    out = _safe(out)
    if out.exists():
        raise ValueError("prepare needs a new job directory")
    if type(timeout_ms) is not int or not 1 <= timeout_ms <= 60_000:
        raise ValueError("invalid timeout budget")
    public = RepairInput.model_validate(_decode(public_path.read_bytes())).model_dump(mode="json")
    parent = _formula(_decode(parent_path.read_bytes()))
    parent_target = (
        Target.model_validate(_decode(parent_target_path.read_bytes())).model_dump(mode="json")
        if parent_target_path
        else None
    )
    if parent_target is not None:
        _citations(
            Target.model_validate(parent_target).question_evidence,
            RepairInput.model_validate(public),
            sources={"question"},
        )
    request = {
        "protocol": PROTOCOL,
        "prompt": PROMPT,
        "payload": {
            "public": public,
            "parent": parent,
            "parent_target": parent_target,
            "parent_sha256": digest(parent),
            "prior_facts": atoms(parent["premise"]),
            "diagnostics": probe(parent, timeout_ms=timeout_ms, support=False),
        },
        "schema": RepairReply.model_json_schema(),
    }
    request["request_sha256"] = digest(request)
    registration = {
        "protocol": PROTOCOL,
        "source_identity": source_identity(),
        "timeout_ms": timeout_ms,
        "request_bytes_sha256": hashlib.sha256(canonical(request)).hexdigest(),
        "attempt_budget": 1,
        "annotations_read": False,
    }
    out.mkdir(parents=True)
    _write(out / "request.json", canonical(request))
    _write(out / "registration.json", canonical(registration))
    return {"request_sha256": request["request_sha256"], "job": str(out)}


def collect(out):
    out = _safe(out)
    for name in (
        "registration.json",
        "request.json",
        "response.json",
        "captured-response.json",
        "result.json",
        "done.json",
        "collection-start.json",
        "collect.lock",
    ):
        _file(out, name)
    lock = out / "collect.lock"
    try:
        with lock.open("x") as stream:
            stream.write(
                "Exclusive collection; inspect an interrupted operation before resuming.\n"
            )
    except FileExistsError as error:
        raise ValueError("collection busy or interrupted; inspect collect.lock") from error
    try:
        return _collect_locked(out)
    finally:
        lock.unlink()


def _collect_locked(out):
    registration = _decode((out / "registration.json").read_bytes())
    if registration["protocol"] != PROTOCOL or registration["source_identity"] != source_identity():
        raise ValueError("registered source/environment changed")
    request_raw = (out / "request.json").read_bytes()
    if hashlib.sha256(request_raw).hexdigest() != registration["request_bytes_sha256"]:
        raise ValueError("registered request changed")
    request = _decode(request_raw)
    raw = (out / "response.json").read_bytes()
    _write(out / "captured-response.json", raw)
    if (out / "result.json").exists():
        seal = _decode((out / "done.json").read_bytes())
        if seal != {
            "request_sha256": request["request_sha256"],
            "raw_response_sha256": hashlib.sha256(raw).hexdigest(),
            "result_sha256": hashlib.sha256((out / "result.json").read_bytes()).hexdigest(),
            "registration_sha256": hashlib.sha256(
                (out / "registration.json").read_bytes()
            ).hexdigest(),
        }:
            raise ValueError("completed result or binding changed")
        return _decode((out / "result.json").read_bytes())
    if (out / "collection-start.json").exists() or (out / "done.json").exists():
        raise ValueError(
            "incomplete collection; preserve the first capture and inspect before recovery"
        )
    _write(
        out / "collection-start.json",
        canonical(
            {
                "request_sha256": request["request_sha256"],
                "raw_response_sha256": hashlib.sha256(raw).hexdigest(),
            }
        ),
    )
    try:
        envelope = _decode(raw)
        if not isinstance(envelope, dict) or set(envelope) != ENVELOPE_KEYS:
            raise ValueError("exact five-field response envelope required")
        if envelope["request_sha256"] != request["request_sha256"]:
            raise ValueError("response belongs to a different request")
        if any(
            not isinstance(envelope[k], str) or not envelope[k].strip()
            for k in ("provider", "model", "settings")
        ):
            raise ValueError(
                "actual provider/model/settings or explicit unavailable values required"
            )
        result = assess(
            request["payload"]["public"],
            request["payload"]["parent"],
            envelope["response"],
            timeout_ms=registration["timeout_ms"],
            parent_target=request["payload"].get("parent_target"),
        )
    except (KeyError, TypeError, ValueError) as error:
        result = {
            "protocol": PROTOCOL,
            "disposition": "TRANSPORT_REJECTED",
            "applied": False,
            "parent_preserved": True,
            "errors": [str(error)],
            "answer": "abstain",
        }
    result.update(
        request_sha256=request["request_sha256"],
        raw_response_sha256=hashlib.sha256(raw).hexdigest(),
        registration_sha256=hashlib.sha256((out / "registration.json").read_bytes()).hexdigest(),
        annotations_read=False,
        new_dispatch_retry=False,
    )
    _write(out / "result.json", canonical(result))
    _write(
        out / "done.json",
        canonical(
            {
                "request_sha256": request["request_sha256"],
                "raw_response_sha256": result["raw_response_sha256"],
                "result_sha256": hashlib.sha256(canonical(result)).hexdigest(),
                "registration_sha256": result["registration_sha256"],
            }
        ),
    )
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    p = sub.add_parser("prepare")
    p.add_argument("--public", type=Path, required=True)
    p.add_argument("--parent", type=Path, required=True)
    p.add_argument("--timeout-ms", type=int, default=2000)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--parent-target", type=Path)
    p = sub.add_parser("collect")
    p.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        result = (
            prepare(
                args.public,
                args.parent,
                args.out,
                timeout_ms=args.timeout_ms,
                parent_target_path=args.parent_target,
            )
            if args.action == "prepare"
            else collect(args.out)
        )
    except (OSError, KeyError, TypeError, ValueError) as error:
        parser.exit(2, f"error: {error}\n")
    print(
        json.dumps(
            {
                k: result[k]
                for k in ("job", "request_sha256", "disposition", "applied", "answer")
                if k in result
            },
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
