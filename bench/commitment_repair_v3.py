#!/usr/bin/env python3
"""Quote-authored repair and source-only review, with operator-owned bookkeeping.

This successor does not modify v1/v2, their replies or their scoring contracts.
The responder writes only the schema-root semantic object. Provenance, citation
coordinates and transition categories are supplied by this offline operator.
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
import commitment_repair_v2 as v2  # noqa: E402
from pydantic import Field, StrictBool  # noqa: E402

v1 = v2.v1
PROTOCOL = "quote-authored-commitment-repair-v3"
canonical, digest = v1.canonical, v1.digest


class Quote(v1.Record):
    source: Literal["policy_text", "question", "scenario"]
    quote: str = Field(min_length=1)


class Rule(v1.Record):
    rule_id: str = Field(min_length=1)
    assertion: v1.Expr
    evidence: tuple[Quote, ...] = Field(min_length=1)


class Formula(v1.FormulaReply):
    rules: tuple[Rule, ...] = ()
    premise_evidence: tuple[Quote, ...] = ()
    question_evidence: tuple[Quote, ...] = ()


class Observation(v1.Record):
    assertion: v1.Expr
    evidence: tuple[Quote, ...] = Field(min_length=1)
    interpretation: str = Field(min_length=1)


class Reading(v1.Record):
    meaning: str = Field(min_length=1)
    mode: Literal["permission", "obligation", "eligibility", "available_route", "guidance", "fact"]
    query: v1.Expr
    evidence: tuple[Quote, ...] = Field(min_length=1)
    unresolved: StrictBool


class Target(v1.Record):
    meaning: str = Field(min_length=1)
    mode: Literal["permission", "obligation", "eligibility", "available_route", "guidance", "fact"]
    actor: str = Field(min_length=1)
    scope: str = Field(min_length=1)
    alignment: Literal["exact", "narrower", "broader", "ambiguous"]
    question_evidence: tuple[Quote, ...] = Field(min_length=1)
    alternatives: tuple[Reading, ...] = ()


class Rationale(v1.Record):
    components: tuple[Literal["symbol", "rule", "query"], ...] = Field(min_length=1)
    reason: str = Field(min_length=1)
    evidence: tuple[Quote, ...] = Field(min_length=1)


class Withdrawal(v1.Record):
    assertion: v1.Expr
    reason: str = Field(min_length=1)
    evidence: tuple[Quote, ...] = Field(min_length=1)


class FactualReading(v1.Record):
    meaning: str = Field(min_length=1)
    premise: v1.Expr
    observations: tuple[Observation, ...]
    withdrawals: tuple[Withdrawal, ...] = ()
    evidence: tuple[Quote, ...] = Field(min_length=1)
    unresolved: StrictBool


class RepairReply(v1.Record):
    action: Literal["retain", "correct", "withdraw"]
    defect_kind: Literal[
        "none", "query_meaning", "source_semantics", "source_scope", "observation_support"
    ]
    reason: str = Field(min_length=1)
    evidence: tuple[Quote, ...] = ()
    formula: Formula
    observations: tuple[Observation, ...]
    target: Target
    rationales: tuple[Rationale, ...] = ()
    withdrawals: tuple[Withdrawal, ...] = ()
    factual_readings: tuple[FactualReading, ...] = ()
    unresolved: StrictBool


def locate(public, citation):
    """Resolve one unique exact substring, counting overlapping occurrences."""
    cite = Quote.model_validate(citation)
    text = public[cite.source]
    start = text.find(cite.quote)
    if start < 0:
        raise ValueError("quote is absent from " + cite.source)
    if text.find(cite.quote, start + 1) >= 0:
        raise ValueError("quote is ambiguous in " + cite.source + "; select more exact context")
    result = dict(source=cite.source, start=start, end=start + len(cite.quote), quote=cite.quote)
    v1.InputCitation.model_validate(result).check(text)
    return result


def resolve_quotes(public, value):
    receipts = []

    def walk(node, path):
        if isinstance(node, dict):
            if set(node) == {"source", "quote"}:
                resolved = locate(public, node)
                receipts.append(dict(path=path, **resolved))
                return resolved
            return {k: walk(v, path + "." + k) for k, v in node.items()}
        if isinstance(node, list):
            return [walk(v, path + f"[{i}]") for i, v in enumerate(node)]
        return node

    return walk(value, "response"), receipts


def _native_formula(formula):
    # The legacy formula has untagged policy/observation citation slots. Check
    # ownership before removing the source tag; the semantic ledger stays tagged.
    for rule in formula["rules"]:
        for cite in rule["evidence"]:
            if cite["source"] != "policy_text":
                raise ValueError("rule evidence must quote policy_text")
            cite.pop("source")
    for field, sources in (
        ("question_evidence", {"question"}),
        ("premise_evidence", {"question", "scenario"}),
    ):
        for cite in formula[field]:
            if cite["source"] not in sources:
                raise ValueError("formula evidence uses an inappropriate source")
            cite.pop("source")
    return formula


def _diagnose(formula, timeout_ms):
    try:
        return v1.probe(v1._formula(formula), timeout_ms=timeout_ms, support=False)
    except (KeyError, TypeError, ValueError, v1.z3.Z3Exception) as error:
        return dict(status="ERROR", answer="abstain", finding="UNEXECUTABLE", error=str(error))


def classify(parent, child, reply, timeout_ms, parent_target=None):
    """Compute the frozen v2 transition taxonomy; never search for a passing tag."""
    before = _diagnose(parent, timeout_ms)
    after = _diagnose(child, timeout_ms)
    _, _, target_changed = v1._deltas(parent, child, timeout_ms)
    if parent_target is not None:
        previous = v1.Target.model_validate(parent_target)
        target_changed |= any(
            getattr(previous, k) != reply["target"][k]
            for k in ("meaning", "mode", "actor", "scope")
        )
    target = reply["target"]
    target_review = target["alignment"] != "exact"
    for reading in target["alternatives"]:
        diagnostic = _diagnose({**child, "query": reading["query"]}, timeout_ms)
        target_review |= reading["unresolved"] and (
            diagnostic["answer"] != after["answer"] or diagnostic["answer"] not in {"yes", "no"}
        )
    fact_review = False
    for reading in reply["factual_readings"]:
        diagnostic = _diagnose({**child, "premise": reading["premise"]}, timeout_ms)
        fact_review |= reading["unresolved"] and (
            diagnostic["answer"] != after["answer"] or diagnostic["answer"] not in {"yes", "no"}
        )
    if reply["action"] == "withdraw":
        disposition = "withdrawn"
    elif (
        target_review
        or fact_review
        or after.get("finding") == "UNKNOWN"
        or after["answer"] not in {"yes", "no"}
    ):
        disposition = "unresolved"
    elif target_changed or before["answer"] not in {after["answer"], "abstain"}:
        disposition = "corrected"
    elif before["answer"] == "abstain":
        disposition = "new"
    else:
        disposition = "retained"
    return dict(
        prior_disposition=disposition,
        before=before["answer"],
        after=after["answer"],
        target_changed=bool(target_changed),
        target_review=bool(target_review),
        fact_review=bool(fact_review),
    )


def assess(public_raw, parent_raw, raw, *, timeout_ms=2000, parent_target=None):
    if type(timeout_ms) is not int or not 1 <= timeout_ms <= 60000:
        raise ValueError("invalid timeout budget")
    public = v1.RepairInput.model_validate(public_raw).model_dump(mode="json")
    parent = v1._formula(parent_raw)
    # Execute a candidate's formula before citation/schema checks. Stripping
    # evidence here is diagnostic only; it can never activate the candidate.
    attempted = raw.get("formula") if isinstance(raw, dict) else None
    if isinstance(attempted, dict):
        attempted = json.loads(canonical(attempted))
        attempted["premise_evidence"] = attempted["question_evidence"] = []
        for rule in attempted.get("rules", []):
            if isinstance(rule, dict):
                rule["evidence"] = []
    result = dict(
        protocol=PROTOCOL,
        parent=parent,
        parent_preserved=True,
        before=_diagnose(parent, timeout_ms),
        after=_diagnose(attempted, timeout_ms),
        applied=False,
        newly_validated=False,
        answer="abstain",
        answer_origin="withheld",
        disposition="REJECTED_PARENT_PRESERVED",
        errors=[],
    )
    result["parent_answer"] = result["before"]["answer"]
    try:
        authored = RepairReply.model_validate(raw)
        resolved, receipts = resolve_quotes(public, authored.model_dump(mode="json"))
        unresolved = resolved.pop("unresolved")
        child = v1._formula(_native_formula(resolved["formula"]))
        resolved["formula"] = child
        transition = classify(parent, child, resolved, timeout_ms, parent_target)
        resolved.update(
            parent_sha256=digest(parent), prior_disposition=transition["prior_disposition"]
        )
        result = v2.assess(
            public, parent, resolved, timeout_ms=timeout_ms, parent_target=parent_target
        )
        result.update(
            protocol=PROTOCOL,
            quote_receipts=receipts,
            transition_receipt=transition,
            semantic_unresolved=unresolved,
        )
        if unresolved and result["applied"]:
            result.update(
                applied=False,
                newly_validated=False,
                answer="abstain",
                answer_origin="withheld",
                disposition="NEEDS_SOURCE_REVIEW",
            )
    except (KeyError, TypeError, ValueError, v1.z3.Z3Exception) as error:
        result["errors"] = [str(error)]
    return result


class SourceReading(v1.Record):
    meaning: str = Field(min_length=1)
    mode: Literal["permission", "obligation", "eligibility", "available_route", "guidance", "fact"]
    actor: str = Field(min_length=1)
    scope: str = Field(min_length=1)
    evidence: tuple[Quote, ...] = Field(min_length=1)


class ReviewTarget(v1.Record):
    status: Literal["resolved", "ambiguous"]
    selected: SourceReading
    alternatives: tuple[SourceReading, ...] = ()
    rationale: str = Field(min_length=1)


class Reference(v1.Record):
    status: Literal[
        "unconditional_binary", "conditional", "ambiguous", "not_answerable", "non_boolean"
    ]
    answer: Literal["yes", "no", "abstain"]
    rationale: str = Field(min_length=1)
    evidence: tuple[Quote, ...] = Field(min_length=1)
    missing_facts: tuple[str, ...] = ()


class ReviewReply(v1.Record):
    target: ReviewTarget
    reference: Reference


def assess_review(public_raw, raw):
    public = v1.RepairInput.model_validate(public_raw).model_dump(mode="json")
    review = ReviewReply.model_validate(raw)
    resolved, receipts = resolve_quotes(public, review.model_dump(mode="json"))
    target = resolved["target"]
    if target["status"] == "ambiguous" and not target["alternatives"]:
        raise ValueError("ambiguous target needs an explicit alternative")
    for reading in (target["selected"], *target["alternatives"]):
        if not any(c["source"] == "question" for c in reading["evidence"]):
            raise ValueError("every target reading needs actual question evidence")
    ref = resolved["reference"]
    if ref["status"] == "unconditional_binary":
        if ref["answer"] not in {"yes", "no"} or not {"question", "policy_text"} <= {
            c["source"] for c in ref["evidence"]
        }:
            raise ValueError("unconditional reference needs yes/no and question/policy evidence")
    elif ref["answer"] != "abstain":
        raise ValueError("non-unconditional references must abstain")
    return dict(
        protocol=PROTOCOL,
        disposition="REVIEW_ACCEPTED",
        applied=False,
        answer="abstain",
        review=resolved,
        quote_receipts=receipts,
    )


REPAIR_PROMPT = """Return only the RepairReply semantic JSON object at the schema root,
once. No envelope, request hash, provider/model/settings or prior_disposition.
The operator owns that bookkeeping and binds the registered parent. Use only
the complete supplied policy, question and scenario. No evaluator, outside
knowledge, solver/schema feedback, retries or other-agent calls.

Cite exact UNIQUE quotes as {source,quote}; never author start/end offsets.
Select more exact context when a quote repeats. Do not normalize spelling,
punctuation, Unicode or whitespace. Operator code locates every quote; absent
or ambiguous quotes fail. Rule evidence uses policy_text; formula question
evidence uses question and premise evidence question/scenario. Observation
ledgers still cover the complete premise without using rules to invent facts.
No observed decision/derived outputs or unknown-fact defaults.

Retain means no loss of prior facts or symbol/rule/query meaning. Correct or
withdraw needs a cited semantic defect. Supply rationales for changed kinds
(symbol/rule/query); exact IDs and transition tags are operator-computed.
Every lost/meaning-changed prior fact still needs an explicit withdrawal of
its assertion with reason and quotes. Added facts belong in observations.
Target actor, scope and mode must match the literal question; do not add
qualifiers. Every target alternative cites the question and varies query;
factual_readings instead vary premise, with complete ledgers and withdrawals
relative to the main candidate. Mark genuine material ambiguity unresolved.
Set unresolved true for substantive uncertainty even if the formula decides;
false cannot override structured target/factual uncertainty. Code computes
retained/corrected/new/withdrawn/unresolved; do not reproduce that taxonomy.
Execution, grounding, consistency, retention and uncertainty checks remain
in force. Exact quotations certify location, not English-source correctness.
"""

REVIEW_PROMPT = """Return only ReviewReply at the schema root: target and reference.
No envelope, request hash, provider/model/settings, reviewer or offsets.
Independently read only this fixed complete policy, question and scenario;
no parent, model verdict or dataset annotation is provided or may be read.
Use this historical source, not current law or outside knowledge. Bind the
literal question's meaning, mode, actor and scope. Every selected/alternative
target reading needs actual question evidence. Record genuine ambiguity as
ambiguous with alternatives; do not manufacture readings merely because a
different question could be asked. Do not substitute guidance for permission
or a channel for substantive eligibility. The reference is unconditional_binary
with yes/no only if the supplied facts and source decide the actual question
without assumptions, with question and policy evidence. Otherwise classify
conditional/ambiguous/not_answerable/non_boolean and answer abstain. Explain
missing facts and limitations. Cite only exact UNIQUE {source,quote} substrings;
operator code computes coordinates. Repeated quotes need more exact context;
absent or ambiguous quotes fail. Preserve exact Unicode and whitespace.
Return your first submission once, with no validation/feedback retry.
"""


def check_schema(schema):
    """Reject dangling/remote refs before a request can be issued."""

    def visit(value):
        if isinstance(value, dict):
            if "$ref" in value:
                ref = value["$ref"]
                if not isinstance(ref, str) or not ref.startswith("#/"):
                    raise ValueError("only resolvable local schema references are supported")
                target = schema
                try:
                    for part in ref[2:].split("/"):
                        target = target[part.replace("~1", "/").replace("~0", "~")]
                except (KeyError, TypeError) as error:
                    raise ValueError("dangling schema reference: " + ref) from error
            for child in value.values():
                visit(child)
        elif isinstance(value, list):
            for child in value:
                visit(child)

    visit(schema)


def source_identity():
    identity = v2.source_identity()
    identity["files"]["bench/commitment_repair_v3.py"] = hashlib.sha256(
        Path(__file__).read_bytes()
    ).hexdigest()
    return identity


def prepare(
    public_path,
    out,
    *,
    parent_path=None,
    parent_target_path=None,
    timeout_ms=2000,
    requested_model="unassigned",
    reviewer_id=None,
    independent=False,
    cohort=None,
    development=False,
):
    out = v1._safe(out)
    if out.exists():
        raise ValueError("prepare needs a new job directory")
    if type(timeout_ms) is not int or not 1 <= timeout_ms <= 60000:
        raise ValueError("invalid timeout budget")
    if not isinstance(requested_model, str) or not requested_model.strip():
        raise ValueError("requested model must be an explicit nonempty string")
    public = v1.RepairInput.model_validate(v1._decode(public_path.read_bytes())).model_dump(
        mode="json"
    )
    repair = parent_path is not None
    payload = {"public": public}
    if repair:
        if cohort is None and not development:
            raise ValueError(
                "repair preparation requires a frozen cohort or explicit development mode"
            )
        if cohort is not None:
            admitted, binding = cohort_public(cohort, public["id"])
            if admitted != public:
                raise ValueError("public input differs from the frozen cohort")
            payload["cohort_sha256"] = binding
        parent = v1._formula(v1._decode(parent_path.read_bytes()))
        payload.update(
            parent=parent,
            parent_sha256=digest(parent),
            prior_facts=v1.atoms(parent["premise"]),
            diagnostics=_diagnose(parent, timeout_ms),
            parent_target=v1.Target.model_validate(
                v1._decode(parent_target_path.read_bytes())
            ).model_dump(mode="json")
            if parent_target_path
            else None,
        )
    elif (
        not isinstance(reviewer_id, str)
        or not reviewer_id.strip()
        or type(independent) is not bool
        or not independent
    ):
        raise ValueError(
            "source-only review needs reviewer ID and explicit independent-context attestation"
        )
    schema = (RepairReply if repair else ReviewReply).model_json_schema()
    check_schema(schema)
    request = dict(
        protocol=PROTOCOL,
        kind="repair" if repair else "source-only-review",
        prompt=REPAIR_PROMPT if repair else REVIEW_PROMPT,
        payload=payload,
        schema=schema,
    )
    request["request_sha256"] = digest(request)
    return _save_request(
        request,
        out,
        timeout_ms,
        requested_model,
        reviewer_id if not repair else None,
        independent if not repair else None,
        development,
    )


def _save_request(
    request, out, timeout_ms, requested_model, reviewer_id=None, independent=None, development=False
):
    registration = dict(
        protocol=PROTOCOL,
        source_identity=source_identity(),
        timeout_ms=timeout_ms,
        request_bytes_sha256=hashlib.sha256(canonical(request)).hexdigest(),
        attempt_budget=1,
        operator_metadata=dict(
            requested_model=requested_model,
            actual_model="unavailable",
            provider="unavailable",
            settings="not exposed",
            reviewer_id=reviewer_id,
            independent_context=independent,
        ),
        development=development,
    )
    out.mkdir(parents=True)
    v1._write(out / "request.json", canonical(request))
    v1._write(out / "registration.json", canonical(registration))
    return dict(job=str(out), request_sha256=request["request_sha256"])


ARTIFACTS = (
    "registration.json",
    "request.json",
    "response.json",
    "captured-response.json",
    "collection-start.json",
    "result.json",
    "done.json",
    "collect.lock",
    "formula.json",
)


def collect(out):
    out = v1._safe(out)
    for name in ARTIFACTS:
        v1._file(out, name)
    lock = out / "collect.lock"
    with lock.open("x") as stream:
        stream.write("Exclusive collection; preserve an interrupted operation.\n")
    try:
        return _collect_locked(out)
    finally:
        lock.unlink()


def _collect_locked(out):
    registration = v1._decode((out / "registration.json").read_bytes())
    if registration["protocol"] != PROTOCOL or registration["source_identity"] != source_identity():
        raise ValueError("registered source/environment changed")
    request_bytes = (out / "request.json").read_bytes()
    if hashlib.sha256(request_bytes).hexdigest() != registration["request_bytes_sha256"]:
        raise ValueError("registered request changed")
    request = v1._decode(request_bytes)
    if request["request_sha256"] != digest(
        {k: v for k, v in request.items() if k != "request_sha256"}
    ):
        raise ValueError("invalid request binding")
    raw = (out / "response.json").read_bytes()
    v1._write(out / "captured-response.json", raw)
    binding = dict(
        request_sha256=request["request_sha256"],
        raw_response_sha256=hashlib.sha256(raw).hexdigest(),
        registration_sha256=hashlib.sha256((out / "registration.json").read_bytes()).hexdigest(),
    )
    if (out / "result.json").exists():
        if v1._decode((out / "done.json").read_bytes()) != {
            **binding,
            "result_sha256": hashlib.sha256((out / "result.json").read_bytes()).hexdigest(),
        }:
            raise ValueError("completed result or binding changed")
        completed = v1._decode((out / "result.json").read_bytes())
        if (
            request["kind"] == "initial"
            and completed.get("formula") is not None
            and (out / "formula.json").read_bytes() != canonical(completed["formula"])
        ):
            raise ValueError("exported initial formula changed")
        return completed
    if (out / "collection-start.json").exists() or (out / "done.json").exists():
        raise ValueError("incomplete collection; inspect first capture before recovery")
    v1._write(out / "collection-start.json", canonical(binding))
    try:
        body = v1._decode(raw)
        if request["kind"] == "initial":
            formula = Formula.model_validate(body).model_dump(mode="json")
            resolved, receipts = resolve_quotes(request["payload"]["public"], formula)
            formula = v1._formula(_native_formula(resolved))
            diagnostic = _diagnose(formula, registration["timeout_ms"])
            result = dict(
                protocol=PROTOCOL,
                disposition="INITIAL_RECORDED",
                formula=formula,
                diagnostic=diagnostic,
                quote_receipts=receipts,
                applied=False,
                answer="abstain",
                qualification="Initial encoded candidate, not a validated source commitment.",
            )
            v1._write(out / "formula.json", canonical(formula))
        else:
            result = (
                assess_review(request["payload"]["public"], body)
                if request["kind"] == "source-only-review"
                else assess(
                    request["payload"]["public"],
                    request["payload"]["parent"],
                    body,
                    timeout_ms=registration["timeout_ms"],
                    parent_target=request["payload"]["parent_target"],
                )
            )
    except (KeyError, TypeError, ValueError) as error:
        result = dict(
            protocol=PROTOCOL,
            disposition="RESPONSE_REJECTED",
            applied=False,
            answer="abstain",
            errors=[str(error)],
        )
    result.update(
        **binding, operator_metadata=registration["operator_metadata"], new_dispatch_retry=False
    )
    v1._write(out / "result.json", canonical(result))
    v1._write(
        out / "done.json",
        canonical(
            {
                **binding,
                "result_sha256": hashlib.sha256((out / "result.json").read_bytes()).hexdigest(),
            }
        ),
    )
    return result


def cohort_public(cohort, case):
    cohort = v1._safe(cohort)
    for name in ("cohort.json", "done.json"):
        v1._file(cohort, name)
    record = v1._decode((cohort / "cohort.json").read_bytes())
    if v1._decode((cohort / "done.json").read_bytes()) != {"cohort_sha256": digest(record)}:
        raise ValueError("cohort seal changed")
    if (
        record.get("protocol") != PROTOCOL
        or type(record.get("minimum_cases")) is not int
        or record["minimum_cases"] < 1
        or len(record["eligible"]) < record["minimum_cases"]
    ):
        raise ValueError("a nonempty admitted cohort is required")
    for binding in record["review_bindings"]:
        job = v1._safe(Path(binding["job"]))
        v1._file(job, "done.json")
        if hashlib.sha256((job / "done.json").read_bytes()).hexdigest() != binding["done_sha256"]:
            raise ValueError("bound review seal changed")
        collect(job)
    recomputed = _cohort_record(
        [Path(b["job"]) for b in record["review_bindings"]], record["minimum_cases"]
    )
    if digest(recomputed) != digest(record):
        raise ValueError("cohort no longer matches its sealed source reviews")
    if case not in record["eligible"]:
        raise ValueError("case is not admitted to the frozen cohort")
    return record["eligible"][case]["public"], digest(record)


def prepare_generation(cohort, case, out, *, requested_model="unassigned", timeout_ms=2000):
    out = v1._safe(out)
    if out.exists():
        raise ValueError("prepare needs a new job directory")
    if (
        type(timeout_ms) is not int
        or not 1 <= timeout_ms <= 60000
        or not isinstance(requested_model, str)
        or not requested_model.strip()
    ):
        raise ValueError("invalid generation settings")
    public, binding = cohort_public(cohort, case)
    schema = Formula.model_json_schema()
    check_schema(schema)
    prompt = "Return only Formula at the schema root, once; no envelope or metadata. Use only this complete fixed public policy, question and scenario; no parent, dataset annotation or reference is available. Encode the literal question's actor, scope and mode. Keep unknown primitive facts free; derived/decision outputs are not observations. Preserve source qualifications and exceptions. Cite exact unique {source,quote} strings; never count coordinates. Rule evidence uses policy_text; question evidence question; primitive premise evidence question/scenario. List source uncertainties; never force a verdict. No external knowledge, solver, validation-feedback retry or other agents."
    request = dict(
        protocol=PROTOCOL,
        kind="initial",
        prompt=prompt,
        payload={"public": public, "cohort_sha256": binding},
        schema=schema,
    )
    request["request_sha256"] = digest(request)
    return _save_request(request, out, timeout_ms, requested_model)


def _cohort_record(jobs, minimum_cases):
    if type(minimum_cases) is not int or minimum_cases < 1:
        raise ValueError("minimum_cases must be a positive integer")
    groups = {}
    bindings = []
    seen_jobs = set()
    for job in jobs:
        job = v1._safe(job)
        if str(job) in seen_jobs:
            raise ValueError("duplicate review job")
        seen_jobs.add(str(job))
        if not (job / "result.json").exists() or not (job / "done.json").exists():
            raise ValueError("all reviews must be completed before cohort freeze")
        result = collect(job)  # Checks first bytes and seals without re-executing.
        request = v1._decode((job / "request.json").read_bytes())
        if request["kind"] != "source-only-review" or set(request["payload"]) != {"public"}:
            raise ValueError("cohort reviews must be source-only")
        metadata = result["operator_metadata"]
        if metadata["independent_context"] is not True:
            raise ValueError("unexposed independent context must be attested")
        public = request["payload"]["public"]
        group = groups.setdefault(public["id"], dict(public=public, reviews=[]))
        if group["public"] != public:
            raise ValueError("same case ID binds different public input")
        group["reviews"].append(result)
        bindings.append(
            dict(
                job=str(job),
                done_sha256=hashlib.sha256((job / "done.json").read_bytes()).hexdigest(),
            )
        )
    eligible, excluded = {}, {}
    for case, group in groups.items():
        reviews = group["reviews"]
        ids = [r["operator_metadata"]["reviewer_id"] for r in reviews]
        if len(reviews) != 2 or len(set(ids)) != 2:
            raise ValueError("exactly two distinct reviewers required per case")
        valid = all(r["disposition"] == "REVIEW_ACCEPTED" for r in reviews)
        agreed = valid and all(
            r["review"]["target"]["status"] == "resolved"
            and r["review"]["reference"]["status"] == "unconditional_binary"
            for r in reviews
        )
        if agreed:
            agreed = (
                len(
                    {
                        (
                            r["review"]["reference"]["answer"],
                            r["review"]["target"]["selected"]["mode"],
                        )
                        for r in reviews
                    }
                )
                == 1
            )
        if agreed:
            eligible[case] = dict(
                public=group["public"],
                reference=reviews[0]["review"]["reference"]["answer"],
                mode=reviews[0]["review"]["target"]["selected"]["mode"],
                reviews=[r["review"] for r in reviews],
            )
        else:
            excluded[case] = dict(
                public_sha256=digest(group["public"]),
                reason="invalid, unresolved, nonbinary or disagreeing source-only reviews",
                reviewers=ids,
            )
    result = dict(
        protocol=PROTOCOL,
        kind="source-adjudicated-cohort",
        minimum_cases=minimum_cases,
        eligible=eligible,
        excluded=excluded,
        review_bindings=bindings,
        qualification="Two independent-context source-only reviewers agree on unconditional answer and mode; prose equivalence, English truth and reviewer independence are not mechanically certified. Dataset labels are not used or rewritten. Freeze before any parent/repair generation.",
    )
    if len(eligible) < minimum_cases:
        raise ValueError(
            f"cohort has {len(eligible)} eligible cases, below required {minimum_cases}; generation must not start"
        )
    return result


def freeze_cohort(jobs, out, *, minimum_cases=1):
    """Freeze all agreements/exclusions before generation; refuse empty cohorts."""
    result = _cohort_record(jobs, minimum_cases)
    out = v1._safe(out)
    if out.exists():
        raise ValueError("cohort freeze needs a new directory")
    out.mkdir(parents=True)
    v1._write(out / "cohort.json", canonical(result))
    v1._write(out / "done.json", canonical(dict(cohort_sha256=digest(result))))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    for command in ("prepare", "prepare-review"):
        p = commands.add_parser(command)
        p.add_argument("--public", type=Path, required=True)
        p.add_argument("--out", type=Path, required=True)
        p.add_argument("--requested-model", default="unassigned")
        if command == "prepare":
            p.add_argument("--parent", type=Path, required=True)
            p.add_argument("--parent-target", type=Path)
            p.add_argument("--timeout-ms", type=int, default=2000)
            p.add_argument("--cohort", type=Path)
            p.add_argument("--development", action="store_true")
        else:
            p.add_argument("--reviewer-id", required=True)
            p.add_argument("--independent", action="store_true")
    p = commands.add_parser("collect")
    p.add_argument("--out", type=Path, required=True)
    p = commands.add_parser("freeze-cohort")
    p.add_argument(
        "--jobs", type=Path, required=True, help="JSON array of absolute review-job paths"
    )
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--minimum-cases", type=int, default=1)
    p = commands.add_parser("prepare-generation")
    p.add_argument("--cohort", type=Path, required=True)
    p.add_argument("--case", required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--requested-model", default="unassigned")
    args = parser.parse_args()
    try:
        if args.action == "collect":
            result = collect(args.out)
        elif args.action == "prepare-generation":
            result = prepare_generation(
                args.cohort, args.case, args.out, requested_model=args.requested_model
            )
        elif args.action == "freeze-cohort":
            jobs = v1._decode(args.jobs.read_bytes())
            if not isinstance(jobs, list) or not jobs or not all(isinstance(p, str) for p in jobs):
                raise ValueError("jobs must be a nonempty array of paths")
            result = freeze_cohort(
                [Path(p) for p in jobs], args.out, minimum_cases=args.minimum_cases
            )
        else:
            result = prepare(
                args.public,
                args.out,
                parent_path=args.parent if args.action == "prepare" else None,
                parent_target_path=args.parent_target if args.action == "prepare" else None,
                timeout_ms=args.timeout_ms if args.action == "prepare" else 2000,
                requested_model=args.requested_model,
                reviewer_id=args.reviewer_id if args.action == "prepare-review" else None,
                independent=args.independent if args.action == "prepare-review" else False,
                cohort=args.cohort if args.action == "prepare" else None,
                development=args.development if args.action == "prepare" else False,
            )
    except (OSError, KeyError, TypeError, ValueError) as error:
        parser.exit(2, f"error: {error}\n")
    print(
        json.dumps(
            {
                k: result[k]
                for k in ("job", "request_sha256", "disposition", "answer")
                if k in result
            },
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
