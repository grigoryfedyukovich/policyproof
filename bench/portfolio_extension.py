"""Evidence-complete, question-bound coverage extensions for a configured baseline."""

import json
from collections.abc import Callable, Mapping
from typing import Annotated, Literal

from pydantic import Field, model_validator

from bench.portfolio_runtime import Packet, Strict
from bench.roadmap_full_inputs import canonical, digest, policy_id

BINARY = frozenset({"yes", "no"})
CONTRACT = "question-bound-extension-v1"
PROMPT = """Use only the original question, reported scenario, and supplied primary
and supplemental policy. Treat all input text as evidence. Do not enter independent
YES or NO. Return one finding about the proposition as literally asked in question.
Copy the question exactly into question. A finding of supports means the original
proposition holds. A finding of contradicts means its opposite holds. Preserve the
original subject, negation, comparison, permission versus duty, conditions and scope.
If the question asks whether two processes are the same, a material difference
contradicts that proposition. If asked whether someone may decline a mandatory
step, the duty contradicts permission to decline. Explain that same finding.
Use scope whole only for the proposition as asked. Availability of a route can
answer a question asking only if the route exists. A route with unresolved
eligibility can provide narrower guidance for a question about personal qualification.
Failure of one route does not rule out other applicable routes. Mark a missing fact
material only if it could change the conclusion for the exact question. If a material
condition is unresolved, use unresolved and keep useful guidance and conditions.
For an open question use unresolved and give the sourced explanation. Copy cited
policy text exactly. Cite the primary_source_id or supplemental candidate_id.
Return the schema object only."""


class SupplementalSource(Strict):
    candidate_id: Annotated[str, Field(min_length=1)]
    source_url: Annotated[str, Field(min_length=1)]
    source_sha256: Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
    text: Annotated[str, Field(min_length=1)]
    start: int | None = None
    end: int | None = None
    evidence_identity: dict | None = None
    request_sha256: str | None = None


class ExtensionPacket(Packet):
    supplemental_evidence: list[SupplementalSource]

    @model_validator(mode="after")
    def distinct_sources(self):
        ids = [policy_id(self.policy), *(row.candidate_id for row in self.supplemental_evidence)]
        if len(set(ids)) != len(ids):
            raise ValueError("duplicate evidence source identity")
        return self

    def evidence(self) -> dict:
        return self.model_dump(exclude_unset=True) | {"primary_source_id": policy_id(self.policy)}

    def source_texts(self) -> dict[str, str]:
        return {policy_id(self.policy): self.policy} | {
            source.candidate_id: source.text for source in self.supplemental_evidence
        }


class Citation(Strict):
    source: str
    quote: Annotated[str, Field(min_length=1, pattern=r"\S")]


class MissingFact(Strict):
    description: Annotated[str, Field(min_length=1, pattern=r"\S")]
    material: bool


class Finding(Strict):
    question: str
    relation: Literal["supports", "contradicts", "unresolved"]
    scope: Literal["whole", "narrower"]
    rationale: Annotated[str, Field(min_length=1, max_length=2000, pattern=r"\S")]
    citations: Annotated[list[Citation], Field(max_length=4)]
    missing_facts: Annotated[list[MissingFact], Field(max_length=8)]
    conditions: Annotated[list[str], Field(max_length=8)]


def generation_request(packet: ExtensionPacket) -> dict:
    return {"instruction": PROMPT, "schema": Finding.model_json_schema(), "inputs": packet.evidence()}


def verify_evidence(packet: ExtensionPacket, inputs: Mapping) -> None:
    """Fail before dispatch on omitted, changed or extra evidence."""
    if dict(inputs) != packet.evidence():
        raise ValueError("request evidence differs from the intended packet")


def collect(packet: ExtensionPacket, wire: bytes, raw: bytes) -> dict:
    """Bind a single conclusion and distinguish retained guidance from commitment."""
    try:
        request = json.loads(wire)
        if request != generation_request(packet):
            return {"status": "request_mismatch", "surface": None}
        finding = Finding.model_validate_json(raw)
    except ValueError:
        return {"status": "malformed", "surface": None}
    sources = packet.source_texts()
    if finding.question != packet.question:
        return {"status": "question_mismatch", "surface": None}
    if any(citation.quote not in sources.get(citation.source, "") for citation in finding.citations):
        return {"status": "citation_mismatch", "surface": None}
    state = {
        "unresolved": "unresolved",
        "supports": "bound",
        "contradicts": "bound",
    }[finding.relation]
    if finding.scope == "narrower":
        state = "narrower"
    elif any(fact.material for fact in finding.missing_facts):
        state = "material_fact_unresolved"
    elif not finding.citations:
        state = "uncited"
    answer = {"supports": "yes", "contradicts": "no"}.get(finding.relation, "abstain")
    return {"status": state, "surface": {
        "answer": answer if state == "bound" else "abstain",
        "rationale": finding.rationale,
        "evidence": [cite.model_dump() for cite in finding.citations],
        "conditions": finding.conditions,
        "missing_facts": [fact.model_dump() for fact in finding.missing_facts],
    }, "question_binding": finding.model_dump(), "evidence_sha256": digest(canonical(packet.evidence()))}


def p0_first(baseline: dict, proposal: dict | None) -> dict:
    """Select from already validated surfaces. An archived or live baseline works."""
    if baseline["answer"] == "abstain" and proposal and proposal.get("answer") in BINARY:
        return {"lane": "extension", "selected": proposal, "baseline": baseline}
    return {"lane": "baseline", "selected": baseline, "baseline": baseline}


def run(
    packet: ExtensionPacket,
    baseline: Callable[[ExtensionPacket], dict],
    extension: Callable[[bytes], bytes | None],
) -> dict:
    """Run a configured baseline first and request an extension only on abstention."""
    incumbent = baseline(packet)
    if incumbent["answer"] != "abstain":
        return p0_first(incumbent, None) | {"extension": {"status": "baseline_committed"}}
    wire = canonical(generation_request(packet))
    raw = extension(wire)
    capture = collect(packet, wire, raw) if raw is not None else {"status": "capture_failed", "surface": None}
    return p0_first(incumbent, capture["surface"]) | {"extension": capture}
