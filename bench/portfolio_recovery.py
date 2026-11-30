"""Ordinary candidate recovery with optional citations and proof assurance."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field

from bench.answer_specific_policy_qa_v1 import _strict
from bench.portfolio_compact import (
    INITIAL,
    ORDINARY,
    CandidateReply,
    GuidedReply,
    _pool,
    _render,
    check_proof,
    needs_reconsideration,
    target_question_span,
)
from bench.portfolio_runtime import (
    PACKET_BYTES,
    RESPONSE_BYTES,
    Packet,
    Strict,
    Text,
    Transport,
    _span,
)
from bench.roadmap_full_inputs import canonical, digest, read


class Citation(Strict):
    source: Literal["P", "S", "Q"]
    quote: Text


class GroundedCandidate(CandidateReply):
    target_span: Text
    basis: Literal["rule", "case"]
    evidence: Annotated[list[Citation], Field(max_length=4)] = Field(default_factory=list)


SOURCE_GUIDANCE = """
Copy the complete original question into target_span. For a mixed question that
also asks for criteria, copy just its final yes-or-no question. Cite short exact
source quotes using P for the policy rule, S for scenario facts, and Q only for
facts expressly reported in the question. Use basis rule for an answer about what
the policy says in general. Use basis case when applying the rule to this person's
facts and cite both the policy and those facts. Check that any rule about a
possibility, route, deadline or exception answers the question actually asked.
If a decisive fact is missing, leave it unresolved and explain the condition.
Return only the reply object described by schema.
"""


def request(
    packet: Packet, *, prior: Sequence[CandidateReply] = (), capture_evidence: bool = False
) -> bytes:
    """Render the direct or ordinary reconsideration request."""
    schema = GroundedCandidate if capture_evidence else CandidateReply
    instruction = ORDINARY if prior else INITIAL
    wire = canonical({
        "instruction": instruction + SOURCE_GUIDANCE if capture_evidence else instruction,
        "schema": schema.model_json_schema(),
        "inputs": packet.model_dump(),
        "prior": [item.model_dump() for item in prior],
    })
    if len(wire) > PACKET_BYTES:
        raise ValueError("request exceeds the packet limit")
    return wire


def evidence_receipt(packet: Packet, reply: CandidateReply | None) -> dict:
    """Record source location and provenance without making an entailment claim."""
    if not isinstance(reply, GroundedCandidate):
        return {"status": "unavailable", "spans": []}
    expected = target_question_span(packet.question)
    if reply.target_span != expected or not _span(packet.question, expected):
        return {"status": "unbound_target", "spans": []}
    text = {"P": packet.policy, "S": packet.scenario, "Q": packet.question}
    spans = []
    for cite in reply.evidence:
        source = text[cite.source]
        if not _span(source, cite.quote):
            return {"status": "unbound_evidence", "spans": spans}
        start = source.index(cite.quote)
        spans.append({"source": cite.source, "quote": cite.quote,
                      "start": start, "end": start + len(cite.quote)})
    cited = {span["source"] for span in spans}
    complete = "P" in cited and (reply.basis == "rule" or bool(cited & {"S", "Q"}))
    return {"status": "bound" if complete else "incomplete_evidence", "spans": spans}


def resolve(
    packet: Packet,
    initial: CandidateReply | None,
    ordinary: CandidateReply | None = None,
    *,
    saved: Sequence[CandidateReply] = (),
    proof: GuidedReply | None = None,
    capture_evidence: bool = False,
) -> dict:
    """Select an ordinary answer and optionally report proof findings beside it."""
    selected = _pool(initial, None, saved)
    lane = "initial" if selected is initial and initial is not None else "saved" if selected else None
    receipt = evidence_receipt(packet, selected)
    ordinary_receipt = evidence_receipt(packet, ordinary)
    if ordinary is not None and (
        selected is None or not capture_evidence or ordinary_receipt["status"] == "bound"
    ):
        criteria = ordinary.criteria or (selected.criteria if selected else None)
        selected = ordinary.model_copy(update={"criteria": criteria})
        lane, receipt = "ordinary", ordinary_receipt
    if selected is None:
        lane = "unavailable"
    output = _render(packet, selected, "unverified")
    output.update(selection=lane, evidence=receipt, ordinary_evidence=ordinary_receipt)
    if proof is not None:
        trace = check_proof(packet, proof) if output["kind"] != "criteria" else []
        supported = {item["polarity"] for item in trace if item["status"] == "supported_under_bindings"}
        status = (
            "conflicting" if len(supported) > 1
            else "agrees" if supported == {output["answer"]}
            else "disagrees" if supported
            else "inconclusive"
        )
        output["assurance"] = {"status": status, "supported": sorted(supported), "trace": trace}
    return output


def _collect(
    wire: bytes, transport: Transport, *, capture_evidence: bool
) -> tuple[CandidateReply | None, dict]:
    raw = transport(wire)
    capture = {
        "request": wire.decode(), "request_sha256": digest(wire),
        "reply_sha256": digest(raw) if raw is not None else None,
    }
    if raw is None or len(raw) > RESPONSE_BYTES:
        return None, capture | {"status": "missing_or_oversized_reply"}
    try:
        capture["reply"] = raw.decode()
        reply, metadata = parse_candidate(_strict(raw), capture_evidence=capture_evidence)
    except (ValueError, RecursionError):
        return None, capture | {"status": "invalid_reply"}
    return reply, capture | {"status": "completed", "optional_evidence": metadata}


def parse_candidate(raw: dict, *, capture_evidence: bool) -> tuple[CandidateReply, str]:
    """Keep a valid answer when optional citation metadata fails validation."""
    if not capture_evidence:
        return CandidateReply.model_validate(raw), "not_requested"
    try:
        return GroundedCandidate.model_validate(raw), "accepted"
    except ValueError:
        answer = {key: value for key, value in raw.items()
                  if key not in {"target_span", "basis", "evidence"}} if isinstance(raw, dict) else raw
        return CandidateReply.model_validate(answer), "invalid_preserved_in_raw_reply"


def run(
    packet: Packet,
    transport: Transport,
    *,
    initial: CandidateReply | None = None,
    saved: Sequence[CandidateReply] = (),
    proof: GuidedReply | None = None,
    capture_evidence: bool = False,
) -> dict:
    """Use a cached candidate or one direct call, followed by at most one ordinary call."""
    captures = []
    ordinary = None
    base = initial or _pool(None, None, saved)
    if base is None:
        wire = request(packet, capture_evidence=capture_evidence)
        initial, captured = _collect(wire, transport, capture_evidence=capture_evidence)
        base = initial
        captures.append(captured | {"phase": "initial"})
    if _render(packet, base, "unverified")["kind"] != "criteria" and needs_reconsideration(base, saved):
        context = [base or CandidateReply(answer="abstain", rationale="The initial reply is unavailable.")]
        context.extend(item for item in saved if item is not base and item.answer != context[0].answer)
        wire = request(packet, prior=context[:3], capture_evidence=capture_evidence)
        ordinary, captured = _collect(wire, transport, capture_evidence=capture_evidence)
        captures.append(captured | {"phase": "ordinary"})
    return resolve(
        packet, initial, ordinary, saved=saved, proof=proof, capture_evidence=capture_evidence
    ) | {"captures": captures}


def _stored(raw: dict | None) -> CandidateReply | None:
    if raw is None:
        return None
    has_metadata = isinstance(raw, dict) and bool({"target_span", "basis", "evidence"} & raw.keys())
    return parse_candidate(raw, capture_evidence=has_metadata)[0]


def _stored_list(rows: list[dict]) -> list[CandidateReply]:
    candidates = []
    for row in rows:
        parsed = _stored(row)
        if parsed is None:
            raise ValueError("a stored candidate list must contain objects")
        candidates.append(parsed)
    return candidates


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("initial", "reconsider", "resolve"))
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument(
        "--capture-evidence", action="store_true",
        help="request exact citations and require a bound receipt before replacing a prior answer",
    )
    args = parser.parse_args()
    data = read(args.input)
    packet = Packet.model_validate(data["inputs"])
    if args.mode == "initial":
        sys.stdout.buffer.write(request(packet, capture_evidence=args.capture_evidence))
    elif args.mode == "reconsider":
        if not data.get("prior"):
            parser.error("reconsider requires a nonempty prior candidate list")
        sys.stdout.buffer.write(request(
            packet, prior=_stored_list(data["prior"]), capture_evidence=args.capture_evidence
        ))
    else:
        proof = GuidedReply.model_validate(data["proof"]) if data.get("proof") else None
        answer = resolve(packet, _stored(data.get("initial")), _stored(data.get("ordinary")),
                         saved=_stored_list(data.get("saved", [])), proof=proof,
                         capture_evidence=args.capture_evidence)
        print(json.dumps(answer, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
