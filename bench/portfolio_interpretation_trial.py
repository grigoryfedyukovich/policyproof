"""Freeze, capture, execute and evaluate the integrated interpretation qualification."""

from __future__ import annotations

import argparse
import re
from collections import Counter
from datetime import UTC, datetime
from itertools import chain
from math import ceil
from pathlib import Path
from random import Random
from typing import Literal

from pydantic import Field

from bench.portfolio_case_records import parse_records
from bench.portfolio_corpus_checks import public_surface
from bench.portfolio_corpus_journal import (
    DispatchBlocked,
    claim_attempt,
    prepare_delivery,
    seal_attempt,
    verify_receipt,
)
from bench.portfolio_corpus_planning import pack
from bench.portfolio_question_interpreter import (
    MAX_EDIT_BYTES,
    SourceSpan,
    _locations,
    build_packet,
    request,
    select,
)
from bench.portfolio_runtime import Strict
from bench.portfolio_scoring import _confusion, _metric
from bench.roadmap_full_inputs import canonical, digest, read, seal, seal_bytes

MODEL = "gpt-6-luna"
PROTOCOL = "policyproof-question-interpretation-v1"
ARMS = ("p0", "raw_proposal", "integrated")
MAX_WIRE = 56_000
MAX_CASES = 4
UNCHANGED = 16
FIXED_P0 = {"TP": 49, "TN": 32, "FP": 5, "FN": 4, "abstain": 16}
M2_GATE = {"correct": 83, "FP": 5, "FN": 4, "abstain": 16,
           "joint_supported_definitive_gains": 2, "confirmed_harms": 0, "possible_harms": 0}
ORDINARY_SCREEN = {"size": 16, "structurally_admitted": 15, "reached_executor": 12}
ORDINARY_GATE = {"structurally_admitted": 101, "reached_executor": 80}
M3_GATE = {"binary": 64, "conditional": 32, "families": 24, "joint_net_gains": 3,
           "gain_families": 3, "verification_net_benefits": 1, "possible_harms": 0}
STAGES = ("direct", "interpretation", "assessment-1", "assessment-2")

ASSESS = """Assess the complete responses against the original question, scenario and pinned sources.
The named reference is the response before candidate revisions and may itself be wrong.
Assess each anonymous response on its own merits. Yes/no strength describes its real commitment,
including any limitations in its explanation, rather than a label in isolation.
For each variant, mark whether it is adequate, supported, and gives useful guidance to the original
question. Compare with the reference to determine whether it introduces a material unsupported
commitment or loses source-supported useful content. If wording is semantically unchanged, both edit
harms are no. Use unresolved where evidence is insufficient. Give a concise reason tied to exact
source quotes and give at least one quote whenever making a positive support judgement or identifying
a harm. Cite exact source IDs and occurrence numbers. Return ratings only in the supplied schema."""


class Grade(Strict):
    adequate: Literal["yes", "no", "unresolved"]
    supported: Literal["yes", "no", "unresolved"]
    definitive: Literal["yes", "no", "qualified", "unresolved"]
    useful_guidance: Literal["yes", "no", "unresolved"]
    introduced_unsupported: Literal["yes", "no", "unresolved"]
    lost_supported: Literal["yes", "no", "unresolved"]
    reason: str = Field(min_length=1, max_length=600)
    evidence: list[SourceSpan] = Field(max_length=4)


def _pins(stage=None):
    modules = (
        "portfolio_interpretation_trial", "portfolio_question_interpreter", "portfolio_interpretation_benchmark",
        "portfolio_interpretation_native",
        "portfolio_corpus_journal", "portfolio_corpus_checks", "portfolio_case_records", "portfolio_corpus_planning",
        "portfolio_extension", "portfolio_runtime", "portfolio_scoring", "roadmap_full_inputs",
    )
    if stage == "ordinary":
        modules += ("portfolio_ordinary_producer", "portfolio_occurrence_binding",
                    "portfolio_interpretation_edit_contract")
    return {name: digest(Path(__file__).with_name(name + ".py").read_bytes()) for name in modules}


def _answer(response):
    label = response["aggregate_decision"]["answer"]
    return label if label in {"yes", "no", "abstain"} else "failure"


def _surface(response):
    result = public_surface(response)
    selected = result["selected_response"]
    if selected:
        result["selected_response"] = {key: val for key, val in selected.items()
                                       if key in {"answer", "rationale", "gap", "evidence", "conditions",
                                                  "interpretation_conditions", "answer_branches"}}
    return result


def _body(response):
    """Presentation evidence can change without changing an answer or its guidance."""
    surface = _surface(response)
    selected = surface.get("selected_response") or {}
    return {"answer": surface["answer"], "guidance": surface["qualified_or_criteria"],
            "selected": {k: selected[k] for k in ("rationale", "gap", "conditions",
                                                 "interpretation_conditions", "answer_branches") if k in selected}}


def _index_rows(path):
    import json

    with path.open() as stream:
        rows = [json.loads(line) for line in stream if line.strip()] if path.suffix == ".jsonl" else json.load(stream)
    result = {row["case_id"]: row for row in rows}
    if len(result) != len(rows):
        raise ValueError(f"duplicate enrolled identity in {path.name}")
    return result


def freeze_m2(out, baseline_path, labels_path, histories, corpus=None):
    rows, labels = map(_index_rows, (baseline_path, labels_path))
    from bench.arcbench.dataset import doc_plain_text

    markup = {}
    if corpus:
        for document in read(corpus / "documents.json"):
            raw = document["contents"]
            markup.setdefault(digest(doc_plain_text(raw).encode()), []).append(raw)
    public, private = {}, {}
    for cid, label in labels.items():
        truth = label["published"]
        if truth not in {"yes", "no"}:
            continue
        baseline, inputs = (rows[cid][key] for key in ("response", "inputs"))
        forms = markup.get(digest(inputs["policy"].encode()), [])
        if forms and all(form == forms[0] for form in forms):
            inputs = inputs | {"primary_markup": forms[0]}
        public[cid] = {"inputs": inputs, "baseline": baseline}
        private[cid] = {"published": truth, "index_id": label["index_id"], "track": "binary"}
        build_packet(inputs, baseline)
    counts = _confusion(_metric(_answer(row["baseline"]), private[cid]["published"]) for cid, row in public.items())
    if len(public) != 106 or any(counts[k] != v for k, v in FIXED_P0.items()):
        raise ValueError("entire P0 enrollment and confusion must match the archive")
    files = [baseline_path, labels_path] + ([corpus / "documents.json"] if corpus else [])
    return freeze(out, public, private, "m2", histories=histories,
                  provenance={str(p): digest(p.read_bytes()) for p in files})


def freeze_ordinary(out, archive, histories):
    """Reuse the fixed published cohort and the complete pinned P0 surfaces."""
    files = [archive / name for name in ("registration.json", "runtime.json", "evaluator/labels.json")]
    origin, public, labels = (read(path) for path in files)
    counts = _confusion(_metric(_answer(row["baseline"]), labels[cid]["published"]) for cid, row in public.items())
    if (origin["stage"] != "m2" or len(public) != len(labels) or len(public) != 106
            or any(label["published"] not in {"yes", "no"} for label in labels.values())
            or digest(canonical(public)) != origin["public_sha256"]
            or digest(canonical(labels)) != origin["evaluator_sha256"]
            or any(counts[key] != value for key, value in FIXED_P0.items())):
        raise ValueError("fixed P0 archive failed integrity or enrollment checks")
    if not histories:
        raise ValueError("ordinary qualification requires native cost observations")
    return freeze(out, public, labels, "ordinary", histories=histories,
                  provenance={str(p): digest(p.read_bytes()) for p in files})


def _ordinary_checkpoint_order(public):
    # Match the P0 answer distribution as closely as the 16 slots permit.
    # Selection and ties use case IDs only, independently of correctness.
    size = ORDINARY_SCREEN["size"]
    groups = {answer: [] for answer in ("yes", "no", "abstain")}
    for cid in sorted(public, key=lambda cid: digest(canonical(["ordinary-checkpoint", cid]))):
        groups[_answer(public[cid]["baseline"])].append(cid)
    slots = {answer: size * len(cases) // len(public) for answer, cases in groups.items()}
    remainder = sorted(groups, key=lambda answer: (-(size * len(groups[answer]) % len(public)), answer))
    for answer in remainder[:size - sum(slots.values())]:
        slots[answer] += 1
    return [cid for answer, cases in groups.items() for cid in cases[:slots[answer]]]


def freeze(out, public, private, stage, *, histories, provenance=None):
    if stage not in {"m2", "m3", "authored", "ordinary"} or public.keys() != private.keys() or not public:
        raise ValueError("evaluation and runtime enrollments must agree")
    registration = {
        "protocol": PROTOCOL, "model": MODEL, "stage": stage, "enrollment": len(public),
        "runtime_sha256": _pins(stage), "public_sha256": digest(canonical(public)),
        "evaluator_sha256": digest(canonical(private)), "provenance": provenance or {},
        "max_wire_bytes": MAX_WIRE, "max_cases_per_wire": MAX_CASES, "retries": 0,
        "gates": M2_GATE if stage in {"m2", "ordinary"} else M3_GATE if stage == "m3" else {},
        "unchanged_sample_priority": sorted(public, key=lambda cid: digest(canonical([PROTOCOL, "unchanged", cid]))),
        "stage_scope": {
            "m2": "Archived exposed development qualification across the complete P0 fixed 106.",
            "m3": "New predictions on source-disjoint real questions under the declared exposure audit.",
            "authored": "Offline fixtures. Proposal replies are authored and receive no model credit.",
            "ordinary": "One ordinary-input qualification against the complete archived P0 fixed 106.",
        }[stage],
    }
    seal(out / "runtime.json", public)
    seal(out / "evaluator/labels.json", private)
    entry = "direct" if stage == "m3" else "interpretation"
    first = []
    if entry == "direct":
        requests = {cid: direct_request(row["inputs"]) for cid, row in public.items()}
    elif stage == "ordinary":
        from bench.portfolio_ordinary_producer import PROTOCOL as producer_protocol
        from bench.portfolio_ordinary_producer import request as producer_request

        first = _ordinary_checkpoint_order(public)
        requests = {cid: producer_request(row["inputs"], row["baseline"]) for cid, row in public.items()}
        registration.update(producer_contract=producer_protocol, checkpoint_cases=first,
                            checkpoint_gate=ORDINARY_SCREEN, execution_gate=ORDINARY_GATE,
                            preservation_sample=registration["unchanged_sample_priority"][:UNCHANGED])
    else:
        requests = {cid: request(build_packet(row["inputs"], row["baseline"])) for cid, row in public.items()}
    _, batches = queue(out, entry, requests, first=first)
    if stage == "ordinary":
        registration["generation_queue_sha256"] = digest((out / "queue/interpretation.json").read_bytes())
    seal(out / "registration.json", registration)
    forecast(out, entry, public, batches, histories)
    return {"stage": stage, "enrollment": len(public), "entry": entry, "jobs": len(batches)}


def _load(out, *, evaluator=False):
    registration = read(out / "registration.json")
    if registration["protocol"] != PROTOCOL or registration["runtime_sha256"] != _pins(registration["stage"]):
        raise DispatchBlocked("frozen candidate revision changed")
    if (registration["stage"] == "ordinary" and registration["generation_queue_sha256"]
            != digest((out / "queue/interpretation.json").read_bytes())):
        raise DispatchBlocked("frozen ordinary generation queue changed")
    public = read(out / "runtime.json")
    if digest(canonical(public)) != registration["public_sha256"]:
        raise DispatchBlocked("frozen runtime packets changed")
    if not evaluator:
        return registration, public
    labels = read(out / "evaluator/labels.json")
    if digest(canonical(labels)) != registration["evaluator_sha256"] or labels.keys() != public.keys():
        raise DispatchBlocked("frozen evaluator membership changed")
    return registration, public, labels


def queue(out, role, requests, *, first=()):
    leading = set(first)
    partitions = ([{cid: requests[cid] for cid in first},
                   {cid: req for cid, req in requests.items() if cid not in leading}] if first else [requests])
    if first and ({canonical(req) for req in partitions[0].values()}
                  & {canonical(req) for req in partitions[1].values()}):
        raise ValueError("identical generation requests straddle the predeclared checkpoint")
    packets = [pack([{"role": role, "case_id": cid, "request": req} for cid, req in partition.items()],
                    MAX_CASES, MAX_WIRE, case_records=True) for partition in partitions]
    batches = {key: list(chain.from_iterable(packet[key] for packet in packets)) for key in ("batches", "oversized")}
    jobs = []
    for index, batch in enumerate(batches["batches"], 1):
        key = f"{role}-{index:03d}"
        wire = batch["wire"].encode()
        wire_hash = digest(wire)
        delivery = prepare_delivery(wire, (out / "deliveries" / key).resolve())
        job = {"key": key, "members": batch["members"], "wire_sha256": wire_hash,
               "delivery_sha256": digest(delivery.read_bytes()), "bytes": len(wire)}
        seal_bytes(out / "wires" / (key + ".txt"), wire)
        jobs.append(job)
    index = {"role": role, "jobs": jobs, "oversized": sorted(chain.from_iterable(
        row["case_ids"] for row in batches["oversized"])), "request_sha256": digest(canonical(requests))}
    seal(out / "queue" / (role + ".json"), index)
    return index, jobs


def _job(out, name):
    if not re.fullmatch(r"(?:direct|interpretation|assessment-[12])-[0-9]{3,4}", name):
        raise DispatchBlocked("unregistered native job identity")
    stage = name.rsplit("-", 1)[0]
    _load(out)
    job, = (row for row in read(out / "queue" / (stage + ".json"))["jobs"] if row["key"] == name)
    wire = (out / "wires" / (name + ".txt")).read_bytes()
    manifest = (out / "deliveries" / name / "manifest.json").read_bytes()
    if job["wire_sha256"] != digest(wire) or job["delivery_sha256"] != digest(manifest):
        raise DispatchBlocked("registered payload changed")
    return job, wire, manifest


def claim(out, name, usage, *, reader=None):
    """Expose only an already-registered job to the native launcher."""
    authorization_path = out / "authorization.json"
    if not authorization_path.is_file():
        raise DispatchBlocked("no scoped qualification allowance")
    authorization = read(authorization_path)
    if authorization["registration_sha256"] != digest((out / "registration.json").read_bytes()):
        raise DispatchBlocked("allowance is not bound to this qualification")
    forecast_path = out / "forecast.json"
    if authorization["forecast_sha256"] != digest(forecast_path.read_bytes()):
        raise DispatchBlocked("qualification forecast differs")
    forecasted = read(forecast_path)
    if (usage["budget"]["cap_tokens"] != authorization["cumulative_limit"]
            or authorization["cumulative_limit"] - authorization["observed_at_start"] < forecasted["planning_total"]
            or usage["budget"]["observed_tokens"] < authorization["observed_at_start"]
            or usage["budget"]["next_dispatch_tokens"] < forecasted["closeout_and_inflight"]):
        raise DispatchBlocked("ledger lacks full qualification allowance or reserve")
    if read(out / "registration.json")["stage"] == "m3":
        predecessor = Path(authorization["predecessor_closeout"])
        prior = read(predecessor)
        prior_registration = read(predecessor.with_name("registration.json"))
        if (prior["stage"] != "m2" or prior["decision"] != "pass"
                or prior_registration["runtime_sha256"] != _pins()
                or digest(predecessor.read_bytes()) != authorization["predecessor_closeout_sha256"]):
            raise DispatchBlocked("M3 requires a passing M2 for the identical candidate")
    job, wire, _ = _job(out, name)
    registration = read(out / "registration.json")
    if registration["stage"] == "ordinary":
        first = set(registration["checkpoint_cases"])
        if not name.startswith("interpretation-") or not set(chain.from_iterable(job["members"].values())) <= first:
            if ordinary_checkpoint(out)["decision"] != "pass":
                raise DispatchBlocked("ordinary producer checkpoint has not passed")
    pre_dispatch = usage | {"claimed_at": datetime.now(UTC).isoformat()}
    if reader:
        pre_dispatch["expected_reader"] = reader
    state = claim_attempt(out / "attempts" / name, wire, usage, pre_dispatch=pre_dispatch)
    return {"state": state, "job": job}


def record(out, job_name, journal, session, reply):
    """Seal the native first reply, or a terminal exact-delivery failure."""
    stage = out / "attempts" / job_name
    job, wire, manifest = _job(out, job_name)
    if read(stage / "claim.json") != {"request_sha256": job["wire_sha256"]}:
        raise DispatchBlocked("native result does not belong to a claim")
    terminal = stage / "terminal.json"
    if terminal.is_file():
        return read(terminal)
    archived, raw = journal.read_bytes(), reply.read_bytes()
    from bench.portfolio_corpus_journal import _journal_rows
    from bench.portfolio_corpus_transport import NativeWindow

    native = list(_journal_rows(archived))
    if not any(row.get("type") == "event_msg" and row["payload"].get("type") == "task_complete"
               for row in native):
        raise DispatchBlocked("native reader is still incomplete")
    prior = read(stage / "pre-dispatch-usage.json")
    meta = [row for row in native if row.get("type") == "session_meta"]
    if len(meta) != 1 or datetime.fromisoformat(meta[0]["timestamp"]) < datetime.fromisoformat(prior["claimed_at"]):
        raise DispatchBlocked("native reader session predates the claim")
    source = meta[0]["payload"].get("source")
    if "expected_reader" in prior and (
        not isinstance(source, dict)
        or source.get("subagent", {}).get("thread_spawn", {}).get("agent_path") != prior["expected_reader"]
    ):
        raise DispatchBlocked("native reader does not match the registered dispatch")
    if session in {row["session"] for row in (prior["main"], *prior["workers"])}:
        raise DispatchBlocked("native session already appeared in the dispatch ledger")
    for path in (out / "attempts").glob("*/terminal.json"):
        if read(path)["session_id"] == session:
            raise DispatchBlocked("native session already used by this trial")
    observed = NativeWindow(job_name, "production" if job_name.startswith(("direct", "interpretation"))
                            else "assessment", session, journal).observed()["observed_tokens"]
    try:
        receipt = verify_receipt(archived, session, wire, raw, manifest, one_call=True, allow_joined=True)
    except DispatchBlocked as error:
        seal_bytes(stage / "first-final.bin", raw)
        result = {"status": "delivery_failure", "session_id": session, "reason": str(error),
                  "observed_tokens": observed, "wire_sha256": digest(wire), "native_sha256": digest(archived)}
        seal(terminal, result)
        lock = stage.parent / ".active-dispatch.lock"
        if lock.is_file() and Path(lock.read_text()) == stage.resolve():
            lock.unlink()
    else:
        seal_attempt(stage, wire, raw, receipt)
        result = {"status": "verified_reply", "session_id": session,
                  "observed_tokens": receipt["observed_tokens"], "wire_sha256": digest(wire)}
        seal(terminal, result)
    return result


def collect(out, role, *, only=None, allow_undispatched=False):
    index = read(out / "queue" / (role + ".json"))
    captures = {cid: ("oversized_packet", None) for cid in index["oversized"]}
    for job in index["jobs"]:
        stage = out / "attempts" / job["key"]
        members = set(chain.from_iterable(job["members"].values()))
        if only is not None and members.isdisjoint(only):
            continue
        terminal = stage / "terminal.json"
        if not terminal.is_file() and allow_undispatched:
            tag = "attempt_incomplete" if (stage / "claim.json").is_file() else "not_dispatched"
            captures.update({cid: (tag, None) for cid in members})
            continue
        status = read(terminal)["status"]
        if status == "fixture_reply":
            if read(out / "registration.json")["stage"] != "authored":
                raise DispatchBlocked("offline fixtures are restricted to the authored run")
            raw = (stage / "reply.bin").read_bytes()
            if digest(raw) != read(stage / "terminal.json")["reply_sha256"]:
                raise DispatchBlocked("authored reply changed")
        elif status == "verified_reply":
            _job(out, job["key"])
            seal_record = read(stage / "seal.json")
            raw = (stage / "reply.bin").read_bytes()
            usage_bytes = (stage / "usage.bin").read_bytes()
            receipt = read(stage / "usage.bin")
            if (seal_record != {"request_sha256": digest((stage / "request.bin").read_bytes()),
                                "reply_sha256": digest(raw), "usage_sha256": digest(usage_bytes)}
                    or seal_record["request_sha256"] != job["wire_sha256"]
                    or receipt["model"] != MODEL or receipt["delivery_manifest_sha256"] != job["delivery_sha256"]
                    or receipt["session_id"] != read(stage / "terminal.json")["session_id"]):
                raise DispatchBlocked("native receipt differs from sealed first reply")
        elif status == "delivery_failure":
            for cases in job["members"].values():
                for cid in cases:
                    captures[cid] = (status, None)
            continue
        else:
            raise DispatchBlocked("unknown reader terminal record")
        for item in parse_records(list(job["members"]), raw)["cases"]:
            for cid in job["members"][item["id"]]:
                if cid in captures:
                    raise DispatchBlocked("duplicate case capture")
                captures[cid] = (item["status"], (item["row"] or {}).get("response"))
    return captures if only is None else {cid: value for cid, value in captures.items() if cid in only}


def _ordinary_execution(public, captures):
    from bench.portfolio_ordinary_producer import execute as producer_execute

    return {cid: producer_execute(public[cid]["inputs"], public[cid]["baseline"], raw, status)
            for cid, (status, raw) in captures.items()}


def ordinary_checkpoint(out):
    registration, public = _load(out)
    first = set(registration["checkpoint_cases"])
    captures = collect(out, "interpretation", only=first, allow_undispatched=True)
    answers = _ordinary_execution(public, captures)
    terminal = sum(row["status"] not in {"attempt_incomplete", "not_dispatched"} for row in answers.values())
    counts = {key: sum(row[key] for row in answers.values()) for key in ORDINARY_GATE}
    passed = all(counts[key] >= ORDINARY_SCREEN[key] for key in counts)
    decision = "pending" if terminal != ORDINARY_SCREEN["size"] else "pass" if passed else "fail"
    result = counts | {"decision": decision, "terminal": terminal,
                       "cases": {cid: row["status"] for cid, row in answers.items()}}
    if decision != "pending":
        seal(out / "checkpoint.json", result)
    return result


def execute(out):
    registration, public = _load(out)
    if registration["stage"] == "m3":
        base = read(out / "fresh-baselines.json")
    else:
        base = {cid: row["baseline"] for cid, row in public.items()}
    stage = registration["stage"]
    stopped = stage == "ordinary" and ordinary_checkpoint(out)["decision"] == "fail"
    captures = collect(out, "interpretation", allow_undispatched=stopped)
    if captures.keys() != public.keys():
        raise DispatchBlocked("interpretation enrollment lacks a terminal position")
    selected = _ordinary_execution(public, captures) if stage == "ordinary" else {
        cid: select(row["inputs"], base[cid], captures[cid][1], capture_status=captures[cid][0])
        for cid, row in public.items()
    }
    seal(out / "terminal-answers.json", selected)
    return selected


DIRECT = """Answer the original question using the complete pinned sources and scenario. Give the
strongest justified answer and retain useful conditional guidance. Keep each alternative answer
with the exact policy units required for it. Use abstain when a definitive yes or no is not supported.
Return the schema object and cite an exact supporting source span for a definitive answer."""


class Branch(Strict):
    answer: str = Field(min_length=1, max_length=400)
    conditions: list[SourceSpan] = Field(max_length=8)


class Direct(Strict):
    answer: Literal["yes", "no", "abstain"]
    rationale: str = Field(min_length=1, max_length=2_000)
    gap: str | None = Field(default=None, max_length=600)
    evidence: SourceSpan | None
    branches: list[Branch] = Field(max_length=8)


def direct_request(inputs):
    from bench.portfolio_extension import ExtensionPacket
    from bench.portfolio_question_interpreter import source_packet

    return {"instruction": DIRECT, "schema": Direct.model_json_schema(),
            "inputs": source_packet(ExtensionPacket.model_validate(inputs))}


def _direct_response(inputs, state, value):
    if state == "present":
        try:
            data = Direct.model_validate(value)
            packet = direct_request(inputs)["inputs"]
            evidence = _locations(packet, data.evidence) if data.evidence else None
            if (data.answer not in {"yes", "no", "abstain"} or data.answer in {"yes", "no"} and not evidence
                    or not data.rationale.strip()):
                raise ValueError("invalid direct commitment")
            branches = [[branch.answer, [_locations(packet, span)["quote"] for span in branch.conditions]]
                        for branch in data.branches]
            selected = {"answer": data.answer, "rationale": data.rationale, "gap": data.gap,
                        "answer_branches": branches or ([[data.answer, []]] if data.answer != "abstain" else []),
                        "evidence": evidence}
            if len(canonical(selected)) > MAX_EDIT_BYTES:
                raise ValueError("direct response exceeds the registered limit")
            return "valid", {"aggregate_decision": {"answer": data.answer}, "selected_response": selected,
                             "qualified_or_criteria": []}
        except ValueError:
            state = "invalid"
    return state, {"aggregate_decision": {"answer": "failure"}, "selected_response": None, "qualified_or_criteria": []}


def freeze_interpretations(out):
    registration, public = _load(out)
    if registration["stage"] != "m3":
        raise ValueError("fresh baseline generation belongs to transfer")
    direct = collect(out, "direct")
    if direct.keys() != public.keys():
        raise DispatchBlocked("direct baseline enrollment is incomplete")
    states, rows = {}, {}
    for cid, row in public.items():
        states[cid], rows[cid] = _direct_response(row["inputs"], *direct[cid])
    seal(out / "fresh-baselines.json", rows)
    seal(out / "fresh-status.json", states)
    jobs, _ = queue(out, "interpretation", {cid: request(build_packet(row["inputs"], rows[cid]))
                                             for cid, row in public.items()})
    return {"direct_status": dict(Counter(states.values())), "interpretation_jobs": len(jobs["jobs"])}


def _review_request(packet, reference, variants):
    grade = Grade.model_json_schema()
    definitions = grade.pop("$defs")
    schema = {"type": "object", "additionalProperties": False, "$defs": definitions,
              "properties": {key: grade for key in variants}, "required": list(variants)}
    return {"instruction": ASSESS, "schema": schema,
            "inputs": {**packet, "reference": reference, "variants": variants}}


def plan_assessments(out):
    registration, public = _load(out)
    results = read(out / "terminal-answers.json")
    if results.keys() != public.keys():
        raise DispatchBlocked("answer enrollment changed")
    changed, required = _assessment_ids(registration, results)
    assessor_key = {}
    jobs = []
    for reader in (1, 2):
        offered, aliases_for_reader = {}, {}
        for cid in sorted(required):
            responses = results[cid]["arms"]
            packet = build_packet(public[cid]["inputs"], responses["p0"])
            reference = packet.pop("baseline_response")
            surfaces = {arm: canonical(_surface(responses[arm])) for arm in ARMS}
            order = sorted(set(surfaces.values()), key=lambda s: digest(canonical([PROTOCOL, reader, cid, digest(s)])))
            aliases = dict(zip(order, "ABC", strict=False))
            variants = {aliases[surfaces[arm]]: _surface(responses[arm]) for arm in ARMS}
            if registration["stage"] == "ordinary":
                from bench.portfolio_occurrence_binding import assessment_request

                offered[cid] = assessment_request(packet, reference, variants)
            else:
                offered[cid] = _review_request(packet, reference, variants)
            aliases_for_reader[cid] = {arm: aliases[surface] for arm, surface in surfaces.items()}
        role = f"assessment-{reader}"
        job_index, _ = queue(out, role, offered)
        jobs.append({"reader": reader, "jobs": len(job_index["jobs"]), "oversized": len(job_index["oversized"])})
        assessor_key[role] = aliases_for_reader
    seal(out / "evaluator/assessment-key.json", assessor_key)
    return {"changed": len(changed), "required": len(required), "jobs": jobs}


def _assessment_ids(registration, results):
    changed = {cid for cid, result in results.items()
               if any(_body(result["arms"][arm]) != _body(result["arms"]["p0"]) for arm in ARMS[1:])}
    if registration["stage"] == "ordinary":
        return changed, changed | set(registration["preservation_sample"])
    unchanged = [cid for cid in registration["unchanged_sample_priority"] if cid not in changed]
    return changed, set(results) if registration["stage"] == "m3" else changed | set(unchanged[:UNCHANGED])


def _grade(raw, packet):
    try:
        grade = Grade.model_validate(raw)
        if not grade.reason.strip():
            return None
        if not grade.evidence and "yes" in (grade.supported, grade.introduced_unsupported, grade.lost_supported):
            return None
        for source in grade.evidence:
            _locations(packet, source)
        return grade.model_dump()
    except ValueError:
        return None


def _jointly_supported(votes, answer=None):
    return len(votes) == 2 and all(vote and vote["adequate"] == vote["supported"] == "yes"
                                   and (answer is None or vote["definitive"] == answer) for vote in votes)


def _harms(votes, *, changed):
    if not changed:
        return {"confirmed": [], "possible": []}
    confirmed, possible = [], []
    for field in ("introduced_unsupported", "lost_supported"):
        states = [vote[field] for vote in votes if vote]
        if states == ["yes", "yes"]:
            confirmed.append(field)
        if any(state in {"yes", "unresolved"} for state in states):
            possible.append(field)
    return {"confirmed": confirmed, "possible": possible}


def _conditions(response):
    selected = response["selected_response"] or {}
    return selected.get("answer_branches", [[_answer(response), []]] if _answer(response) in {"yes", "no"} else [])


def _family_interval(records):
    if not records:
        return None
    groups = sorted(records)
    rng = Random(527)
    draws = []
    for _ in range(2_000):
        sample = rng.choices(groups, k=len(groups))
        draws.append(sum(sum(records[key]) for key in sample) / sum(len(records[key]) for key in sample))
    draws.sort()
    return {"estimate": sum(sum(v) for v in records.values()) / sum(map(len, records.values())),
            "lower": draws[49], "upper": draws[1949], "families": len(groups), "resamples": len(draws)}


def _report(registration, labels, answers, assessment):
    from bench.conditionalqa_metrics import score_answers

    cases, transitions, statuses = {}, Counter(), Counter()
    binary = {cid for cid, label in labels.items() if label.get("published") in {"yes", "no"}}
    by_arm = {arm: [] for arm in ARMS}
    harms, family_deltas = Counter(), Counter()
    gained, lost, preservation_losses, raw_benefit = set(), set(), set(), set()
    raw_family_records, supported_family_records = {}, {}
    joint_condition = dict.fromkeys(ARMS, 0)
    condition_metrics = {arm: Counter() for arm in ARMS}
    missing = 0
    for cid, result in answers.items():
        label = labels[cid]
        comparison = result["arms"]
        decisions = {arm: _answer(value) for arm, value in comparison.items()}
        changed = {arm: _body(response) != _body(comparison["p0"]) for arm, response in comparison.items()}
        assigned = assessment.get(cid, {})
        required = cid in assessment
        missing += required and any(len(votes) != 2 or any(v is None for v in votes) for votes in assigned.values())
        row = {"status": result["status"], "admission": result["admission"], "outcomes": decisions,
               "semantic_change": changed, "assessment": assigned}
        statuses[result["status"]] += 1
        risks = _harms(assigned.get("integrated", []), changed=changed["integrated"])
        for kind, values in risks.items():
            harms[kind] += bool(values)
        row["integrated_harms"] = risks
        if (changed["integrated"] and decisions["p0"] in {"yes", "no"}
                and _jointly_supported(assigned.get("p0", []), decisions["p0"])
                and (decisions["integrated"] != decisions["p0"]
                     or not _jointly_supported(assigned.get("integrated", []), decisions["p0"]))):
            preservation_losses.add(cid)
        if cid in binary:
            expected = label["published"]
            metrics = {arm: _metric(value, expected) for arm, value in decisions.items()}
            row["published_outcome"] = metrics
            for arm, value in metrics.items():
                by_arm[arm].append(value)
            transitions[(metrics["p0"], metrics["integrated"])] += 1
            base_correct, int_correct = decisions["p0"] == expected, decisions["integrated"] == expected
            before = _jointly_supported(assigned.get("p0", []), expected)
            after = _jointly_supported(assigned.get("integrated", []), expected)
            if int_correct and not base_correct and after and decisions["p0"] != "failure":
                gained.add(cid)
            if base_correct and not int_correct and before:
                lost.add(cid)
            family = label.get("family", "unknown")
            support_delta = int(int_correct and after) - int(base_correct and before)
            family_deltas[family] += support_delta
            raw_family_records.setdefault(family, []).append(int(int_correct) - int(base_correct))
            supported_family_records.setdefault(family, []).append(support_delta)
            raw = assigned.get("raw_proposal", [])
            raw_harm = _harms(raw, changed=changed["raw_proposal"])
            if (decisions["raw_proposal"] != expected and int_correct and after
                    or changed["raw_proposal"] and raw_harm["confirmed"] and not any(risks.values())):
                raw_benefit.add(cid)
        elif label.get("track") == "conditional":
            row["published_conditions"] = {}
            for arm in ARMS:
                joint_condition[arm] += _jointly_supported(assigned.get(arm, []))
                metrics = score_answers(_conditions(comparison[arm]), label["answers"])
                row["published_conditions"][arm] = metrics
                condition_metrics[arm].update(metrics)
        cases[cid] = row
    by_arm = {arm: _confusion(values) for arm, values in by_arm.items()}
    candidate = by_arm["integrated"]
    stage = registration["stage"]
    qualifications = {}
    if stage in {"m2", "ordinary"}:
        qualifications = {"published": candidate["correct"] >= M2_GATE["correct"]
                          and all(candidate[k] <= M2_GATE[k] for k in ("FP", "FN", "abstain")),
                          "supported_gain": len(gained) >= M2_GATE["joint_supported_definitive_gains"],
                          "preservation": not preservation_losses and not harms["possible"]}
    if stage == "ordinary":
        qualifications["verification"] = bool(raw_benefit)
    if stage == "m3":
        base = by_arm["p0"]
        families = {labels[cid]["family"] for cid in gained}
        qualifications = {"supported_gain": len(gained) - len(lost) >= M3_GATE["joint_net_gains"]
                          and len(families) >= M3_GATE["gain_families"],
                          "published": all(candidate[k] <= base[k] for k in ("FP", "FN", "abstain")),
                          "verification": len(raw_benefit) >= M3_GATE["verification_net_benefits"],
                          "conditional": joint_condition["integrated"] >= joint_condition["p0"],
                          "preservation": not preservation_losses and not harms["possible"]}
    n_conditional = sum(label.get("track") == "conditional" for label in labels.values())
    return {
        "enrolled": len(cases), "status": dict(statuses), "published": by_arm,
        "transitions": {f"{a}_to_{b}": n for (a, b), n in sorted(transitions.items())},
        "supported_definitive_gains": sorted(gained), "supported_definitive_losses": sorted(lost),
        "definitive_preservation_losses": sorted(preservation_losses),
        "verification_benefits": sorted(raw_benefit), "conditional_enrollment": n_conditional,
        "conditional_supported": joint_condition, "conditional_metrics": {
            arm: {k: v / n_conditional for k, v in metrics.items()} if n_conditional else {}
            for arm, metrics in condition_metrics.items()
        },
        "family_supported_deltas": family_deltas,
        "paired_family_bootstrap_95": {
            "published": _family_interval(raw_family_records), "jointly_supported": _family_interval(supported_family_records)
        } if stage == "m3" else None,
        "harm": {"confirmed": harms["confirmed"], "possible": harms["possible"]},
        "missing_required_cases": missing, "checks": qualifications, "cases": cases,
        "decision": ("offline_only" if stage == "authored" else "incomplete" if missing
                     else "pass" if all(qualifications.values()) else "fail"),
    }


def score(out):
    registration, public, labels = _load(out, evaluator=True)
    answers = read(out / "terminal-answers.json")
    if answers.keys() != labels.keys():
        raise DispatchBlocked("score enrollment differs from the frozen cohort")
    ordinary = registration["stage"] == "ordinary"
    checkpoint = ordinary_checkpoint(out) if ordinary else None
    stopped = checkpoint is not None and checkpoint["decision"] == "fail"
    key = {} if stopped else read(out / "evaluator/assessment-key.json")
    if ordinary and not stopped:
        _, required = _assessment_ids(registration, answers)
        if set(key) != {"assessment-1", "assessment-2"} or any(set(rows) != required for rows in key.values()):
            raise DispatchBlocked("ordinary assessment enrollment differs from the frozen rule")
    assessments = {}
    for role, aliases in key.items():
        captured = collect(out, role)
        if aliases.keys() != captured.keys():
            raise DispatchBlocked("required assessor enrollment differs")
        for cid, arms in aliases.items():
            packet = build_packet(public[cid]["inputs"], answers[cid]["arms"]["p0"])
            state, content = captured[cid]
            content = content if state == "present" and isinstance(content, dict) else {}
            target = assessments.setdefault(cid, {arm: [] for arm in ARMS})
            for arm, alias in arms.items():
                if ordinary:
                    from bench.portfolio_occurrence_binding import validate_grade

                    target[arm].append(validate_grade(packet, content.get(alias)))
                else:
                    target[arm].append(_grade(content.get(alias), packet))
    result = _report(registration, labels, answers, assessments)
    if ordinary:
        totals = {key: sum(row[key] for row in answers.values()) for key in ORDINARY_GATE}
        result.update(checkpoint=checkpoint, producer=totals,
                      complete_106=not stopped and not any(
                          row["status"] in {"not_dispatched", "attempt_incomplete"} for row in answers.values()))
        result["checks"].update({key: count >= ORDINARY_GATE[key] for key, count in totals.items()})
        if stopped:
            result.update(decision="producer_checkpoint_failed", published_partial_fallback=True)
        elif result["decision"] == "pass" and not all(result["checks"].values()):
            result["decision"] = "fail"
    seal(out / "evaluator/results.json", result)
    return result


def forecast(out, entry, public, jobs, histories):
    """Reserve all possible reviews and later generation before the first dispatch."""
    samples = []
    for path in histories:
        raw = read(path)
        samples.append((raw["delivered_bytes"], raw["observed_tokens"], digest(path.read_bytes())))
    stage = read(out / "registration.json")["stage"]
    authoring = entry == "interpretation" and stage == "authored"
    if not samples and not authoring:
        raise ValueError("qualification forecast requires measured native reader receipts")
    if authoring:
        seal(out / "forecast.json", {"kind": "offline_fixture", "planning_total": 0})
        return

    # Use measured session maxima as a floor and grow the floor for larger new packets.
    # One case per remaining job is the reserve when actual replies are not available.
    high = max(tokens for _, tokens, _ in samples)
    mean_bytes = ceil(sum(byte for byte, _, _ in samples) / len(samples))

    def reserve(byte_count):
        return ceil(max(high, high * byte_count / (2 * mean_bytes)) * 1.35)

    actual = sum(reserve(job["bytes"]) for job in jobs)
    future = {role: [] for role in STAGES[1:]}
    if entry == "direct":
        # All original-source bytes plus bounded first baseline added to the interpretation.
        for row in public.values():
            placeholder = {"aggregate_decision": {"answer": "abstain"},
                           "selected_response": {"answer": "abstain", "rationale": "x" * MAX_EDIT_BYTES},
                           "qualified_or_criteria": []}
            wire = pack([{"role": "interpretation", "case_id": "forecast",
                          "request": request(build_packet(row["inputs"], placeholder))}],
                        1, MAX_WIRE, case_records=True)
            future["interpretation"].append(len(wire["batches"][0]["wire"].encode())
                                            if wire["batches"] else MAX_WIRE)

    for row in public.values():
        placeholder = {"aggregate_decision": {"answer": "abstain"},
                       "selected_response": {"answer": "abstain", "rationale": "x" * MAX_EDIT_BYTES},
                       "qualified_or_criteria": []}
        baseline = row.get("baseline", placeholder)
        packet = build_packet(row["inputs"], baseline)
        reference = packet.pop("baseline_response")
        proposed = _surface(baseline)
        variants = {"A": proposed, "B": proposed | {"bounded_edit": "x" * (2 * MAX_EDIT_BYTES)},
                    "C": proposed | {"bounded_edit": "x" * (2 * MAX_EDIT_BYTES)}}
        if stage == "ordinary":
            from bench.portfolio_occurrence_binding import assessment_request

            review = assessment_request(packet, reference, variants)
        else:
            review = _review_request(packet, reference, variants)
        lengths = pack([{"role": "assessment-1", "case_id": "forecast", "request": review}],
                       1, MAX_WIRE, case_records=True)
        bound = len(lengths["batches"][0]["wire"].encode()) if lengths["batches"] else MAX_WIRE
        for role in ("assessment-1", "assessment-2"):
            future[role].append(bound)
    anticipated = {role: sum(map(reserve, sizes)) for role, sizes in future.items()}
    experimental = actual + sum(anticipated.values())
    # 65% experimental, 20% implementation/coordination, 15% closeout/in-flight.
    plan = ceil(experimental / .65)
    coordination = plan * 20 // 100
    closeout = ceil(plan * .15)
    plan = max(plan, experimental + coordination + closeout)
    seal(out / "forecast.json", {
        "kind": "bounded_complete_schedule", "observed_sample_count": len(samples),
        "observed_token_max": high, "observed_mean_wire_bytes": mean_bytes,
        "sample_sha256": sorted(sample[2] for sample in samples),
        "entry": {"stage": entry, "jobs": len(jobs), "bytes": sum(j["bytes"] for j in jobs), "tokens": actual},
        "maximum_followups": {role: {"jobs": len(future[role]), "bytes": sum(future[role]),
                                    "tokens": anticipated[role]} for role in future},
        "experimental": experimental, "coordination_and_validation": coordination,
        "closeout_and_inflight": closeout, "planning_total": plan,
        "assumptions": "No future case share is assumed after first generation. Each enrolled case could require "
                       "both readers. Session estimates use a measured maximum with byte scaling and 35% headroom.",
    })


def _fixture(out, role, replies, *, malformed=None):
    if read(out / "registration.json")["stage"] != "authored":
        raise DispatchBlocked("native runs cannot accept fixture replies")
    for job in read(out / "queue" / (role + ".json"))["jobs"]:
        records = []
        for identity, cases in job["members"].items():
            matching = [replies[cid] for cid in cases if cid in replies]
            if not matching:
                continue
            if any(matching[0] != value for value in matching):
                raise ValueError("deduplicated fixture responses disagree")
            value = b"{bad json" if malformed in cases else canonical(matching[0])
            records.append(f"CASE {identity} ".encode() + value)
        raw = b"\n".join(records)
        stage = out / "attempts" / job["key"]
        seal_bytes(stage / "reply.bin", raw)
        seal(stage / "terminal.json", {"status": "fixture_reply", "reply_sha256": digest(raw)})


def _authored_inputs():
    from bench.portfolio_interpretation_cases import cases
    from bench.portfolio_interpretation_scope_controls import cases as scope_cases

    public, labels, replies = {}, {}, {}
    for suite, make in (("controlled", cases), ("scope", scope_cases)):
        casebook, oracle = make()
        for cid, row in casebook.items():
            expected = oracle["cases"][cid]
            text = "\n".join(entry["text"] for entry in row["policy"])
            inputs = {key: row[key] for key in ("question", "scenario")} | {"policy": text, "supplemental_evidence": []}
            baseline = {"aggregate_decision": {"answer": "abstain"},
                        "selected_response": {"answer": "abstain", "rationale": "Prior guidance remains."},
                        "qualified_or_criteria": [{"conditions": ["preserve me"]}]}
            public[cid] = {"inputs": inputs, "baseline": baseline}
            answer = expected["derived"]["answer"]
            labels[cid] = {"published": answer, "scope": suite,
                           "expected_answer": answer, "material_unknowns": expected["derived"]["material_unknowns"]}
            packet = build_packet(inputs, baseline)
            policy, start = {}, 1
            for entry in row["policy"]:
                amount = len(entry["text"].splitlines())
                policy[entry["id"]] = (start, start + amount - 1, entry["text"])
                start += amount
            facts = {}
            for name, value in expected["facts"].items():
                if value == "unknown":
                    facts[name] = {"kind": "unknown", "description": row["fact_vocabulary"][name]}
                else:
                    quote = expected["fact_quote_anchors"][name][0]
                    facts[name] = {"kind": "reported", "description": row["fact_vocabulary"][name],
                                   "value": value, "evidence": {"quote": quote, "start": row["scenario"].index(quote)}}
            rules, proof = [], []
            underlying = {"yes": "no", "no": "yes"}.get(answer, answer) if expected["negated"] else answer
            for index, rule in enumerate(expected["rules"], 1):
                first, last, quote = policy[rule["source"]]
                id_ = "r" + str(index)
                rules.append({"id": id_, "scope": "target", "source": [
                    {"source": packet["primary_source_id"], "first": first, "last": last, "quote": quote}],
                    "binding": "Authored control binds this rule to the question.",
                    "route": None, "direction": "sufficient", "result": rule["result"],
                    "applicability": [[]], "requirements": rule["when"], "exceptions": []})
                if rule["result"] == underlying:
                    proof.append(id_)
            replies[cid] = {
                "target": {"wording": {"quote": inputs["question"]}, "actor": "Actor in the original question",
                           "action": row["target_vocabulary"][expected["target"]], "object": "Original target",
                           "applicability": "Authored case", "kind": "outcome", "negated": expected["negated"],
                           "ambiguous": False},
                "facts": facts, "rules": rules, "exhaustive": None, "unresolved_scope": False,
                "proposed": {"answer": answer if answer in {"yes", "no"} and proof else "keep",
                             "support": proof if answer in {"yes", "no"} else [], "conditions": [],
                             "replace_quote": None},
            }
    return public, labels, replies


def authored(out):
    public, labels, replies = _authored_inputs()
    freeze(out, public, labels, "authored", histories=())
    _fixture(out, "interpretation", replies)
    rows = execute(out)
    diagnostics = Counter()
    for cid, result in rows.items():
        expected = labels[cid]
        if (result["status"] != "valid" or result["derived"]["answer"] != expected["expected_answer"]
                or result["derived"]["material_unknowns"] != expected["material_unknowns"]
                or _answer(result["arms"]["integrated"]) != expected["expected_answer"]
                or result["arms"]["integrated"]["qualified_or_criteria"] != public[cid]["baseline"]["qualified_or_criteria"]):
            raise ValueError(f"authored input-to-answer path failed for {cid}: {result.get('reason', result['admission'])}")
        diagnostics[expected["scope"]] += 1
    plan_assessments(out)
    key = read(out / "evaluator/assessment-key.json")
    for role, aliases in key.items():
        grades = {}
        for cid, arms in aliases.items():
            grades[cid] = {}
            for arm, alias in arms.items():
                decision = _answer(rows[cid]["arms"][arm])
                grades[cid][alias] = {"adequate": "unresolved", "supported": "unresolved",
                                      "definitive": decision if decision in {"yes", "no"} else "unresolved",
                                      "useful_guidance": "unresolved", "introduced_unsupported": "no",
                                      "lost_supported": "no", "reason": "Authored path fixture only.", "evidence": []}
        _fixture(out, role, grades)
    result = score(out)
    seal(out / "closeout.json", {"stage": "authored", "decisions": len(rows),
                                "authored_suites": diagnostics, "native_generation_jobs": 0,
                                "assessment": "Deterministic fixtures, no semantic credit",
                                "score_sha256": digest((out / "evaluator/results.json").read_bytes())})
    return {"terminal": len(rows), "authored": diagnostics, "decision": result["decision"]}


def _family(url):
    from urllib.parse import urlsplit

    parts = urlsplit(url)
    path = [part for part in parts.path.casefold().split("/") if part]
    prefixes = {"guidance", "government", "publications", "collections", "help", "browse", "policy-papers"}
    while path and path[0] in prefixes:
        path.pop(0)
    if not parts.hostname or not path:
        raise ValueError("document needs a stable source family key")
    return parts.hostname.casefold().removeprefix("www.") + "/" + path[0]


def freeze_m3(out, corpus, histories, exposure):
    from bench.arcbench.dataset import doc_plain_text
    from bench.conditionalqa_contract import annotations, track

    files = {split: corpus / (split + ".json") for split in ("documents", "train", "dev", "test_no_answer")}
    docs = {row["url"]: row for row in read(files["documents"])}
    seen_urls = {row["url"] for name in ("dev", "test_no_answer") for row in read(files[name])}
    seen_ids, seen_hashes = set(), set()
    for path in exposure:
        supplied = read(path)
        for row in supplied.values() if isinstance(supplied, dict) else supplied:
            if row.get("url"):
                seen_urls.add(row["url"])
            if row.get("document_sha256"):
                seen_hashes.add(row["document_sha256"])
            if row.get("index_id"):
                seen_ids.add(row["index_id"])
    seen_families = {_family(url) for url in seen_urls}
    hashes = {url: digest(canonical(doc["contents"])) for url, doc in docs.items()}
    seen_hashes.update(hashes[url] for url in seen_urls if url in docs)
    distinct = {}
    eligible = {"binary": [], "conditional": []}
    for row in read(files["train"]):
        url = row["url"]
        if url in seen_urls or row["id"] in seen_ids or hashes[url] in seen_hashes or _family(url) in seen_families:
            continue
        if track(row) == "unconditional_binary":
            eligible["binary"].append(row)
        elif any(conditions for _, conditions in annotations(row)["answers"]):
            eligible["conditional"].append(row)
    public, private = {}, {}
    chosen_units, chosen_families, chosen_urls = set(), set(), set()
    for kind, quota in sorted((("binary", M3_GATE["binary"]), ("conditional", M3_GATE["conditional"])),
                              key=lambda v: len({row["url"] for row in eligible[v[0]]}) / v[1]):
        order = sorted(eligible[kind], key=lambda row: digest(canonical([PROTOCOL, "transfer", row["id"]])))
        enrolled = 0
        for unique_family in (True, False):
            for row in order:
                url, source = row["url"], docs[row["url"]]["contents"]
                family, sha = _family(url), hashes[url]
                if (url in chosen_urls or sha in chosen_units or unique_family and family in chosen_families):
                    continue
                inputs = {"question": row["question"], "scenario": row["scenario"],
                          "policy": "\n".join(source), "supplemental_evidence": []}
                # Exclude only an operationally oversized original before selecting this untouched cohort.
                probe = pack([{"role": "direct", "case_id": "size-probe", "request": direct_request(inputs)}],
                             1, MAX_WIRE, case_records=True)
                if probe["oversized"]:
                    continue
                cid = "x-" + digest(canonical([PROTOCOL, row["id"], sha]))[:24]
                label = annotations(row)
                public[cid] = {"inputs": inputs}
                private[cid] = {"published": label["answers"][0][0].strip().lower() if kind == "binary" else None,
                                "answers": label["answers"], "track": kind, "url": url,
                                "document_sha256": sha, "plain_sha256": digest(doc_plain_text(source).encode()),
                                "family": family, "index_id": row["id"]}
                chosen_units.add(sha)
                chosen_families.add(family)
                chosen_urls.add(url)
                enrolled += 1
                if enrolled == quota:
                    break
            if enrolled == quota:
                break
        distinct[kind] = enrolled
        if enrolled != quota:
            raise ValueError(f"M3 requires {quota} {kind} documents; only {enrolled} met the exposure constraints")
    if len(chosen_families) < M3_GATE["families"]:
        raise ValueError("M3 policy family quota could not be met")
    seal(out / "evaluator/exposure-audit.json", {
        "counts": distinct, "distinct_families": len(chosen_families),
        "eligible_cases": {kind: len(rows) for kind, rows in eligible.items()},
        "exposed_url_count": len(seen_urls), "exposed_family_count": len(seen_families),
        "exposed_hash_count": len(seen_hashes),
        "family_key": "Source host and first substantive article path component. This is a lineage proxy.",
        "scope": "Disjoint from recorded exposures by ID, exact URL, exact content, and the declared family proxy. "
                 "Broader semantic family overlap and native model pretraining exposure are unknown.",
    })
    return freeze(out, public, private, "m3", histories=histories,
                  provenance={str(p): digest(p.read_bytes()) for p in (*files.values(), *exposure)})


def closeout(out, usage):
    """Record a single source-pinned ledger and the scientific gate outcome."""
    registration, _ = _load(out)
    result_path = out / "evaluator/results.json"
    result = read(result_path)
    from bench.portfolio_corpus_journal import validate_ledger

    ledger = read(usage) if isinstance(usage, Path) else usage
    meter_complete = True
    try:
        # Closeout accounts for observed usage without claiming any new work.
        validate_ledger(ledger | {"budget": ledger["budget"] | {
            "cap_tokens": ledger["budget"]["cap_tokens"] + 1, "next_dispatch_tokens": 1,
        }})
    except DispatchBlocked:
        meter_complete = False
    statuses = []
    for path in (out / "attempts").glob("*/terminal.json"):
        statuses.append(read(path))
    sessions = {row["session"]: row for row in ledger["workers"]}
    for capture in statuses:
        recorded_meter = sessions.get(capture.get("session_id"))
        if recorded_meter is None or recorded_meter["observed_tokens"] < capture["observed_tokens"]:
            meter_complete = False
    authorization = read(out / "authorization.json")
    metered = ledger["budget"]["observed_tokens"] - authorization["observed_at_start"]
    if not 0 <= metered <= authorization["cumulative_limit"] - authorization["observed_at_start"]:
        meter_complete = False
    outcome = {"stage": registration["stage"], "enrolled": result["enrolled"],
               "decision": result["decision"] if meter_complete else "incomplete",
               "usage_complete": meter_complete, "observed_increment": metered,
               "ledger": ledger, "receipt_statuses": dict(Counter(row["status"] for row in statuses)),
               "results_sha256": digest(result_path.read_bytes())}
    seal(out / "closeout.json", outcome)
    return {key: outcome[key] for key in ("stage", "enrolled", "decision", "usage_complete", "observed_increment")}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare-m2", "prepare-m3", "prepare-ordinary", "authored", "claim",
                                           "record", "step", "checkpoint", "authorize-ordinary",
                                           "fresh-interpretation", "execute",
                                           "assessment", "score", "closeout"))
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--labels", type=Path)
    parser.add_argument("--corpus", type=Path)
    parser.add_argument("--archive", type=Path)
    parser.add_argument("--exposure", type=Path, action="append", default=[])
    parser.add_argument("--history", type=Path, action="append", default=[])
    parser.add_argument("--job")
    parser.add_argument("--usage", type=Path)
    parser.add_argument("--journal", type=Path)
    parser.add_argument("--session")
    parser.add_argument("--reply", type=Path)
    parser.add_argument("--coordinator")
    parser.add_argument("--allowance", type=int)
    args = parser.parse_args()
    from bench.portfolio_interpretation_native import authorize_ordinary, step

    actions = {
        "prepare-m2": lambda: freeze_m2(args.out, args.baseline, args.labels, args.history, args.corpus),
        "prepare-m3": lambda: freeze_m3(args.out, args.corpus, args.history, args.exposure),
        "prepare-ordinary": lambda: freeze_ordinary(args.out, args.archive, args.history),
        "authored": lambda: authored(args.out),
        "claim": lambda: claim(args.out, args.job, read(args.usage)),
        "record": lambda: record(args.out, args.job, args.journal, args.session, args.reply),
        "step": lambda: step(args.out, args.usage, args.coordinator),
        "checkpoint": lambda: ordinary_checkpoint(args.out),
        "authorize-ordinary": lambda: authorize_ordinary(args.out, args.usage, args.allowance),
        "fresh-interpretation": lambda: freeze_interpretations(args.out),
        "execute": lambda: dict(Counter(row["status"] for row in execute(args.out).values())),
        "assessment": lambda: plan_assessments(args.out),
        "score": lambda: {k: v for k, v in score(args.out).items() if k != "cases"},
        "closeout": lambda: closeout(args.out, args.usage),
    }
    print(canonical(actions[args.action]()).decode())


if __name__ == "__main__":
    main()
