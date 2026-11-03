#!/usr/bin/env python3
"""Source-cited repair v2: operator receipts and separate factual branches.

V1 remains immutable. This successor reuses its execution and grounding checks,
not its author-facing exact-delta enumeration or rejected-parent answer policy.
No models, annotations, environment changes or permission changes are performed.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Literal

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT / "bench")]
import commitment_repair as v1  # noqa: E402
from pydantic import Field  # noqa: E402

PROTOCOL = "source-cited-commitment-repair-v2"
canonical, digest = v1.canonical, v1.digest


class Rationale(v1.Record):
    components: tuple[Literal["symbol", "rule", "query"], ...] = Field(min_length=1)
    reason: str = Field(min_length=1)
    evidence: tuple[v1.InputCitation, ...] = Field(min_length=1)


class Withdrawal(v1.Record):
    assertion: v1.Expr
    reason: str = Field(min_length=1)
    evidence: tuple[v1.InputCitation, ...] = Field(min_length=1)


class FactualReading(v1.Record):
    meaning: str = Field(min_length=1)
    premise: v1.Expr
    observations: tuple[v1.GroundedFact, ...]
    withdrawals: tuple[Withdrawal, ...] = ()
    evidence: tuple[v1.InputCitation, ...] = Field(min_length=1)
    unresolved: bool


class RepairReply(v1.Record):
    parent_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    action: Literal["retain", "correct", "withdraw"]
    prior_disposition: Literal["retained", "corrected", "withdrawn", "unresolved", "new"]
    defect_kind: Literal[
        "none", "query_meaning", "source_semantics", "source_scope", "observation_support"
    ]
    reason: str = Field(min_length=1)
    evidence: tuple[v1.InputCitation, ...] = ()
    formula: v1.FormulaReply
    observations: tuple[v1.GroundedFact, ...]
    target: v1.Target
    rationales: tuple[Rationale, ...] = ()
    withdrawals: tuple[Withdrawal, ...] = ()
    factual_readings: tuple[FactualReading, ...] = ()


def _receipts(public, parent, child, reply, timeout_ms, parent_target):
    required, checks, _ = v1._deltas(parent, child, timeout_ms)
    if parent_target is not None:
        previous = v1.Target.model_validate(parent_target)
        if any(
            getattr(previous, k) != getattr(reply.target, k)
            for k in ("meaning", "mode", "actor", "scope")
        ):
            required.add(("query", "query"))
    withdrawals = {v1.fact_id(w.assertion.model_dump(mode="json")): w for w in reply.withdrawals}
    lost = {key for kind, key in required if kind == "fact"}
    if len(withdrawals) != len(reply.withdrawals) or set(withdrawals) != lost:
        raise ValueError(
            "explicit withdrawals must identify exactly the lost/meaning-changed prior fact hashes"
        )
    for item in (*reply.withdrawals, *reply.rationales):
        v1._citations(item.evidence, public)
    receipts = []
    for kind, key in sorted(required):
        if kind == "fact":
            explanation = withdrawals[key]
            reason, evidence = explanation.reason, explanation.evidence
        else:
            matches = [r for r in reply.rationales if kind in r.components]
            if not matches:
                raise ValueError("missing semantic rationale for computed " + kind + " change")
            reason = "\n".join(r.reason for r in matches)
            evidence = tuple(c for r in matches for c in r.evidence)
        receipts.append(
            dict(
                component=kind,
                component_id=key,
                reason=reason,
                evidence=[c.model_dump(mode="json") for c in evidence],
            )
        )
    return receipts, checks


def _release(result):
    # Artifact preservation never authorizes a fresh release of the old answer.
    result["protocol"] = PROTOCOL
    result["parent_answer"] = result["before"]["answer"]
    result["answer_origin"] = "validated_candidate" if result["applied"] else "withheld"
    result["newly_validated"] = bool(result["applied"] and result["answer"] in {"yes", "no"})
    if result["disposition"] == "REJECTED_PARENT_RETAINED":
        result.update(disposition="REJECTED_PARENT_PRESERVED", answer="abstain")
    return result


def assess(
    public_raw, parent_raw, raw, *, timeout_ms=2000, parent_target=None, target_adjudication=None
):
    # Preserve execute-first diagnostics even for schema/receipt errors.
    baseline = v1.assess(
        public_raw, parent_raw, raw, timeout_ms=timeout_ms, parent_target=parent_target
    )
    baseline = _release(baseline)
    baseline.update(
        applied=False,
        newly_validated=False,
        answer_origin="withheld",
        disposition="REJECTED_PARENT_PRESERVED",
        answer="abstain",
    )
    try:
        reply = RepairReply.model_validate(raw)
        public = v1.RepairInput.model_validate(public_raw)
        if target_adjudication is not None:
            bound = assess_target(public_raw, target_adjudication)["adjudication"]
            if any(
                getattr(reply.target, k) != bound["selected"][k]
                for k in ("meaning", "mode", "actor", "scope")
            ):
                raise ValueError("target differs from the frozen independent adjudication")
            if bound["status"] == "ambiguous" and reply.target.alignment != "ambiguous":
                raise ValueError("independently unresolved target cannot be presented as exact")
        parent, child = v1._formula(parent_raw), v1._formula(reply.formula.model_dump(mode="json"))
        receipts, checks = _receipts(public, parent, child, reply, timeout_ms, parent_target)
        translated = reply.model_dump(
            mode="json", exclude={"rationales", "withdrawals", "factual_readings"}
        )
        translated["changes"] = receipts
        result = _release(
            v1.assess(
                public_raw,
                parent_raw,
                translated,
                timeout_ms=timeout_ms,
                parent_target=parent_target,
            )
        )
        result.update(
            change_receipts=receipts,
            fact_retention_checks=checks,
            semantic_rationales=[r.model_dump(mode="json") for r in reply.rationales],
        )
        branches = []
        for branch in reply.factual_readings:
            v1._citations(branch.evidence, public, sources={"question", "scenario"})
            if v1.expression(branch.premise.model_dump(mode="json")) == v1.expression(
                child["premise"]
            ):
                raise ValueError(
                    "factual readings must encode a distinct premise, not repeat the main query"
                )
            candidate = {**child, "premise": branch.premise.model_dump(mode="json")}
            branch_reply = reply.model_copy(update={"withdrawals": branch.withdrawals})
            changes, _ = _receipts(public, child, candidate, branch_reply, timeout_ms, None)
            proposal = {
                **translated,
                "parent_sha256": digest(child),
                "formula": candidate,
                "observations": [o.model_dump(mode="json") for o in branch.observations],
                "changes": changes,
                "action": "correct",
                "defect_kind": "observation_support",
                "reason": branch.meaning,
                "evidence": [c.model_dump(mode="json") for c in branch.evidence],
                "prior_disposition": "unresolved",
                "target": {**translated["target"], "alignment": "exact", "alternatives": []},
            }
            before = v1.probe(child, timeout_ms=timeout_ms, support=False)["answer"]
            after = v1.probe(candidate, timeout_ms=timeout_ms, support=False)["answer"]
            proposal["prior_disposition"] = (
                "unresolved"
                if after == "abstain"
                else "corrected"
                if before not in {after, "abstain"}
                else "new"
                if before == "abstain"
                else "retained"
            )
            checked = v1.assess(public_raw, child, proposal, timeout_ms=timeout_ms)
            if checked["errors"] or not checked["applied"]:
                raise ValueError("invalid factual branch: " + "; ".join(checked["errors"]))
            branches.append(
                dict(
                    meaning=branch.meaning,
                    unresolved=branch.unresolved,
                    premise=candidate["premise"],
                    diagnostic=checked["after"],
                    change_receipts=changes,
                )
            )
        result["factual_readings"] = branches
        result["review_reasons"] = (
            ["target"] if result["disposition"] == "NEEDS_TARGET_REVIEW" else []
        )
        material = any(
            b["unresolved"]
            and (
                b["diagnostic"]["answer"] != result["after"]["answer"]
                or b["diagnostic"]["answer"] not in {"yes", "no"}
            )
            for b in branches
        )
        disposition_error = ["prior commitment disposition does not match the actual transition"]
        if (
            material
            and result["errors"] in ([], disposition_error)
            and result["disposition"] != "WITHDRAWN"
        ):
            if reply.prior_disposition not in {"unresolved", "withdrawn"}:
                raise ValueError(
                    "material factual uncertainty must be explicitly unresolved/withdrawn"
                )
            result.update(
                applied=False,
                newly_validated=False,
                answer_origin="withheld",
                errors=[],
                answer="abstain",
                disposition="NEEDS_FACT_REVIEW",
            )
            result["review_reasons"].append("facts")
        result["independent_target_bound"] = target_adjudication is not None
        return result
    except (KeyError, TypeError, ValueError, v1.z3.Z3Exception) as error:
        baseline["errors"] = [str(error)]
        return baseline


PROMPT = """Use only the complete public input and parent. Return RepairReply once;
no evaluator, expected answer, solver/schema feedback or retry is available.
The parent and candidate execute globally before validation. Global inconsistent
or unknown premises cannot activate a correction. Retain preserves every prior
fact and symbol/query/rule meaning. Correct/withdraw requires a named defect,
reason and exact input citations. The parent hash must match.

Do not enumerate structural component IDs: operator code computes receipts.
For every changed kind (symbol/rule/query), supply at least one semantic rationale
with that kind in components. Extra relevant rationale kinds are a provenance
journal, not an error. Query rationales must include question citations; rule
rationales must include policy citations. Existing symbol descriptions, sorts
and roles count as meaning changes, even when formula ASTs stay unchanged.
Every lost or meaning-changed PRIOR fact needs an explicit withdrawal using its
prior assertion AST, reason and input citations; no extra/duplicate withdrawals.
Supported new facts go in observations, not withdrawals or component IDs.

Every observation cites exact question/scenario text, uses primitive fact
symbols only, and together is logically equivalent to the complete premise
without policy rules. New facts connect to the live query component. Unknown
facts are never false by default. Every rule cites exact policy text.

Bind target actor, scope, meaning and mode to the actual question. Each target
alternative has its own query and MUST include an exact QUESTION citation.
It varies the query under the same premises; alternatives need not be exclusive.
Factual readings instead vary the PREMISE under the same rules and query. Each
has a distinct premise, a complete observation ledger, question/scenario
evidence and explicit withdrawn assertion ASTs relative to the MAIN candidate's
premise. Operator code hashes assertions; do not compute hashes yourself.
Do not repeat a query as a factual branch.
Unresolved readings that differ in answer or remain open withhold commitment.
Narrower/broader/ambiguous alignment also withholds. Record material uncertainty
as prior_disposition unresolved/withdrawn. A decisive child is corrected when
target meaning changes or the parent answer flips; new when the parent abstains;
otherwise retained. Nondecisive children are unresolved/withdrawn. Retain may
not silently turn a decisive parent into an open child.
If a frozen source-only adjudication is supplied, copy its selected meaning,
mode, actor and scope exactly. Ambiguous adjudication requires ambiguous target
alignment; it may not be silently resolved by the repair author.

Rejected proposals preserve parent artifacts and diagnostics, but return
abstain; their old answer is not a newly validated commitment. Exact quotations
check provenance, not English truth. Formula diagnostics do not certify source
meaning. No qualifiers such as personally/without authorization may be invented.
"""


def source_identity():
    identity = v1.source_identity()
    identity["files"]["bench/commitment_repair_v2.py"] = hashlib.sha256(
        Path(__file__).read_bytes()
    ).hexdigest()
    return identity


class SourceReading(v1.Record):
    meaning: str = Field(min_length=1)
    mode: Literal["permission", "obligation", "eligibility", "available_route", "guidance", "fact"]
    actor: str = Field(min_length=1)
    scope: str = Field(min_length=1)
    evidence: tuple[v1.InputCitation, ...] = Field(min_length=1)


class TargetAdjudication(v1.Record):
    reviewer: str = Field(min_length=1)
    parent_and_reference_unseen: Literal[True]
    status: Literal["resolved", "ambiguous"]
    selected: SourceReading
    alternatives: tuple[SourceReading, ...] = ()
    rationale: str = Field(min_length=1)


def assess_target(public_raw, raw):
    public = v1.RepairInput.model_validate(public_raw)
    adjudication = TargetAdjudication.model_validate(raw)
    if adjudication.status == "ambiguous" and not adjudication.alternatives:
        raise ValueError("ambiguous adjudication needs explicit alternative readings")
    for reading in (adjudication.selected, *adjudication.alternatives):
        v1._citations(reading.evidence, public)
        if not any(c.source == "question" for c in reading.evidence):
            raise ValueError("every adjudicated reading must cite the actual question")
    return dict(
        protocol=PROTOCOL,
        disposition="TARGET_RECORDED",
        applied=False,
        answer="abstain",
        adjudication=adjudication.model_dump(mode="json"),
        qualification="Source-only interpretation record; reviewer independence is declared, not mechanically proven. No reference label is changed.",
    )


def prepare_target(public_path, out):
    out = v1._safe(out)
    if out.exists():
        raise ValueError("prepare needs a new job directory")
    public = v1.RepairInput.model_validate(v1._decode(public_path.read_bytes())).model_dump(
        mode="json"
    )
    request = dict(
        protocol=PROTOCOL,
        kind="source-only-target",
        prompt="Read only this public input. Independently bind the literal question's meaning, mode, actor and scope before seeing any parent, model answer, reference label or error report. Return TargetAdjudication. Every selected/alternative reading must quote the actual question with exact offsets; policy/scenario citations may supplement it. Record unresolved readings as ambiguous. Do not infer missing facts, force a Boolean answer or adjudicate from a reference label. Return once, no feedback retry. If previously exposed, do not certify parent_and_reference_unseen.",
        payload={"public": public},
        schema=TargetAdjudication.model_json_schema(),
    )
    request["request_sha256"] = digest(request)
    registration = dict(
        protocol=PROTOCOL,
        source_identity=source_identity(),
        timeout_ms=2000,
        request_bytes_sha256=hashlib.sha256(canonical(request)).hexdigest(),
        attempt_budget=1,
        annotations_read=False,
    )
    out.mkdir(parents=True)
    v1._write(out / "request.json", canonical(request))
    v1._write(out / "registration.json", canonical(registration))
    return dict(job=str(out), request_sha256=request["request_sha256"])


# Frozen v1 transport semantics, separately bound to the v2 contract.
_safe = v1._safe
_file = v1._file
_write = v1._write
_decode = v1._decode
_formula = v1._formula
_citations = v1._citations
RepairInput = v1.RepairInput
Target = v1.Target
atoms = v1.atoms
probe = v1.probe
ENVELOPE_KEYS = v1.ENVELOPE_KEYS


def prepare(
    public_path,
    parent_path,
    out,
    *,
    timeout_ms=2000,
    parent_target_path=None,
    adjudication_job=None,
):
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
    adjudication = None
    adjudication_binding = None
    if adjudication_job is not None:
        saved = _safe(adjudication_job)
        if not (saved / "result.json").exists() or not (saved / "done.json").exists():
            raise ValueError("adjudication must be completed before repair preparation")
        for name in (
            "request.json",
            "registration.json",
            "response.json",
            "captured-response.json",
            "result.json",
            "done.json",
        ):
            _file(saved, name)
        source_request = _decode((saved / "request.json").read_bytes())
        if source_request.get("kind") != "source-only-target" or source_request["payload"] != {
            "public": public
        }:
            raise ValueError("adjudication must be source-only and bind this exact public input")
        completed = collect(saved)
        if completed["disposition"] != "TARGET_RECORDED":
            raise ValueError("adjudication was not accepted")
        adjudication = completed["adjudication"]
        adjudication_binding = {
            "request_sha256": source_request["request_sha256"],
            "done_sha256": hashlib.sha256((saved / "done.json").read_bytes()).hexdigest(),
        }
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
            "target_adjudication": adjudication,
            "adjudication_binding": adjudication_binding,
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
        result = (
            assess_target(request["payload"]["public"], envelope["response"])
            if request.get("kind") == "source-only-target"
            else assess(
                request["payload"]["public"],
                request["payload"]["parent"],
                envelope["response"],
                timeout_ms=registration["timeout_ms"],
                parent_target=request["payload"].get("parent_target"),
                target_adjudication=request["payload"].get("target_adjudication"),
            )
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
    p.add_argument("--adjudication-job", type=Path)
    p = sub.add_parser("prepare-target")
    p.add_argument("--public", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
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
                adjudication_job=args.adjudication_job,
            )
            if args.action == "prepare"
            else prepare_target(args.public, args.out)
            if args.action == "prepare-target"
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
