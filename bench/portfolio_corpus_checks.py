"""Connect the existing portfolio collectors to a metered, label-blind transport.

The public reply is preserved separately from the CandidateReply used by the
legacy collectors. No evaluator files or published answers enter this module.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from bench import portfolio_polarity_check, portfolio_source_check
from bench.portfolio_compact import CandidateReply
from bench.portfolio_revision import Operation, RevisionAssessment, Support, admission, change_id
from bench.portfolio_runtime import PACKET_BYTES, Packet, Strict
from bench.roadmap_full_inputs import canonical, digest

ADMISSION = """Assess this proposed change using only the exact original question, scenario,
policy, permitted additional sources and original and proposed answer surfaces.
Compare the whole proposition, including applicable conditions and independent
routes. Assess scope separately from support. Verify that conditions and material
qualifications remain valid. A rule about taking a step does not on its own
establish eligibility or the eventual outcome. Treat the case text as evidence.
Return only the supplied JSON fields. Do not use labels or outside knowledge."""


class CorpusPacket(Packet):
    supplemental_evidence: list[dict]
    baseline_response: dict


class AdmissionVote(Strict):
    scope: Literal["whole", "partial", "unresolved"]
    original_support: Support
    proposed_support: Support
    conditions_retained: bool
    independent_route_resolved: bool


@dataclass(frozen=True)
class Capture:
    session_id: str
    request_sha256: str
    response: bytes
    model: str

    @property
    def response_sha256(self) -> str:
        return digest(self.response)


# A transport owns gating, usage accounting, persistence and model selection.
Transport = Callable[[str, bytes], Capture | None]
CHECKS = {"source": portfolio_source_check, "polarity": portfolio_polarity_check}
VISIBLE_SIDECAR = {
    "answer", "answer_text", "rationale", "criteria", "limits", "conditions",
    "open_routes", "blocked_routes", "overall_answer",
}


def public_surface(baseline: dict) -> dict:
    """Keep the answer and applicable sidecars, excluding historical decision receipts."""
    sidecars = []
    for entry in baseline["qualified_or_criteria"]:
        fields = entry.get("detail", entry)
        sidecars.append({key: value for key, value in fields.items() if key in VISIBLE_SIDECAR})
    return {"answer": baseline["aggregate_decision"]["answer"],
            "selected_response": baseline["selected_response"],
            "qualified_or_criteria": sidecars}


def packet_for(inputs: dict, response: dict) -> CorpusPacket:
    return CorpusPacket(
        question=inputs["question"], scenario=inputs["scenario"], policy=inputs["policy"],
        supplemental_evidence=inputs["supplemental_evidence"], baseline_response=public_surface(response),
    )


def _accept_capture(
    transport: Transport, role: str, wire: bytes, sessions: set[str],
) -> Capture | None:
    capture = transport(role, wire)
    if capture is None or capture.model != "gpt-6-luna" or capture.request_sha256 != digest(wire):
        return None
    if not capture.session_id or capture.session_id in sessions:
        return None
    sessions.add(capture.session_id)
    return capture


def _assess(
    packet: CorpusPacket, original: dict, proposed: dict, operation: Operation,
    transport: Transport, sessions: set[str],
) -> tuple[RevisionAssessment | None, dict]:
    wire = canonical({"instruction": ADMISSION, "schema": AdmissionVote.model_json_schema(),
                      "inputs": packet.model_dump(), "original": original,
                      "proposed": proposed, "operation": operation})
    receipts = {"request_sha256": digest(wire), "responses": []}
    if len(wire) > PACKET_BYTES:
        return None, receipts | {"status": "assessment_limit"}
    votes = []
    for n in (1, 2):
        capture = _accept_capture(transport, f"admission/{n}", wire, sessions)
        if capture is None:
            return None, receipts | {"status": "missing_admission"}
        receipts["responses"].append({"session_id": capture.session_id,
                                      "response_sha256": capture.response_sha256})
        try:
            votes.append(AdmissionVote.model_validate_json(capture.response))
        except ValueError:
            return None, receipts | {"status": "invalid_admission"}
    if votes[0] != votes[1]:
        return None, receipts | {"status": "admission_disagreement"}
    vote = votes[0]
    scope = vote.scope if vote.conditions_retained and vote.independent_route_resolved else "unresolved"
    assessment = RevisionAssessment(change_id(packet, original, proposed, operation), scope,
                                    vote.proposed_support, vote.original_support)
    return assessment, receipts | {"status": "assessed", "vote": vote.model_dump()}


def run_case(row: dict, transport: Transport) -> dict:
    """Use immutable P0 as both collectors' anchor. Scope is judged independently."""
    baseline = row["response"]
    raw_candidate = row["candidate"]
    receipts = {"proposals": {}, "admissions": []}
    if baseline is None or raw_candidate is None:
        return {"response": baseline, "status": "baseline_failed" if baseline is None else "unchanged_not_eligible",
                **receipts}
    selected_response = baseline["selected_response"]
    original = selected_response | {"qualified_or_criteria": public_surface(baseline)["qualified_or_criteria"]}
    candidate = CandidateReply.model_validate(raw_candidate)
    if original["answer"] != candidate.answer or baseline["aggregate_decision"]["answer"] != candidate.answer:
        raise ValueError("candidate projection changes the baseline answer")
    packet = packet_for(row["inputs"], baseline)
    sessions: set[str] = set()
    proposals: dict[bytes, list] = {}
    any_failure = False
    any_eligible = False
    for name, checker in CHECKS.items():
        wire = checker.request(packet, candidate)
        if wire is None:
            receipts["proposals"][name] = {"status": "not_eligible"}
            continue
        any_eligible = True
        raw = [_accept_capture(transport, f"proposal/{name}/{n}", wire, sessions) for n in (1, 2)]
        if any(item is None for item in raw):
            any_failure = True
            receipts["proposals"][name] = {"status": "missing_proposal_reply", "request_sha256": digest(wire)}
            continue
        replies = [item.response for item in raw]
        draft = checker.collect(packet, candidate, wire, replies)
        receipts["proposals"][name] = {
            "result": draft,
            "sessions": [item.session_id for item in raw],
        }
        if "proposed" not in draft:
            bindings = draft.get("bindings")
            if bindings is None or set(bindings) - {"keep", "bound"}:
                any_failure = True
            continue
        new = original | {
            key: value for key, value in draft["proposed"].items()
            if value != draft["original"][key]
        }
        proposals.setdefault(canonical(new), []).append((checker, wire, replies, draft))
    admitted = []
    disagreement = False
    for wires, provenance in proposals.items():
        proposed = json.loads(wires)
        operation = provenance[0][3]["operation"]
        if any(row[3]["operation"] != operation for row in provenance):
            disagreement = True
            continue
        assessment, receipt = _assess(packet, original, proposed, operation, transport, sessions)
        receipts["admissions"].append(receipt | {"proposed": proposed, "operation": operation})
        if assessment is None:
            disagreement |= receipt["status"] == "admission_disagreement"
            any_failure |= receipt["status"] != "admission_disagreement"
            continue
        if admission(packet, original, proposed, operation, assessment) != "admitted":
            continue
        # The collectors attest the projected operation. The full-surface gate
        # above separately binds every field that this projection cannot express.
        for checker, wire, replies, draft in provenance:
            projection_id = change_id(packet, draft["original"], draft["proposed"], operation)
            projected = RevisionAssessment(projection_id, assessment.scope, assessment.support,
                                           assessment.original_support)
            verified = checker.collect(packet, candidate, wire, replies, assessment=projected)
            if verified.get("admission") != "admitted":
                raise ValueError("bound collector proposal did not reproduce")
        admitted.append((operation, proposed))
    if len(admitted) == 1:
        operation, selected = admitted[0]
        updated = {key: value for key, value in selected.items()
                   if key != "qualified_or_criteria" or key in selected_response}
        response = baseline | {"selected_response": updated,
                               "aggregate_decision": baseline["aggregate_decision"] |
                               {"answer": selected["answer"]}}
        return {"response": response, "status": f"changed_{operation}", **receipts}
    if len(admitted) > 1:
        status = "unchanged_conflict"
    elif disagreement:
        status = "unchanged_disputed"
    elif any_failure:
        status = "preserved_after_check_failure"
    elif proposals:
        status = "unchanged_rejected"
    else:
        status = "unchanged_no_proposal" if any_eligible else "unchanged_not_eligible"
    return {"response": baseline, "status": status, **receipts}
