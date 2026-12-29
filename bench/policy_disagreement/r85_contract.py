"""Schema-backed Cedar fallback authoring and bounded historical citation repair."""

from __future__ import annotations

from . import r7_transfer as native
from . import structured
from .authoring import Citation, parse_json, recover_json
from .study import digest, stable


def packet(source, author):
    contract = native.contract(source)
    example = structured.FragmentReply(
        author=author,
        packet_sha256="0" * 64,
        status="translated",
        program=structured.Program(
            target="allow",
            steps=(structured.Step(op="ref", field="member"),),
            citations=(
                Citation(clause_id="source:p0001", excerpt="Exact excerpt from the source."),
            ),
        ),
    )
    return contract.packet() | {
        "author": author,
        "response_schema": structured.FragmentReply.model_json_schema(),
        "response_example": example.model_dump(mode="json", exclude_none=True),
        "instructions": (
            "Formalize the complete allow decision from this source, including default denial and "
            "overrides. The response example illustrates shape. Use the assigned author and supplied "
            "packet hash, and use actual clauses and excerpts. Build the decision from typed steps. "
            "Inputs reference earlier step indices starting at zero, every step is used, and the "
            "last step is the decision. For each citation use its single clause ID and a unique "
            "verbatim excerpt. If the source cannot be translated, abstain with a reason."
        ),
    }


def admit(raw, issued):
    reply = structured.FragmentReply.model_validate(parse_json(recover_json(raw)[0]))
    if (reply.author, reply.packet_sha256) != (issued["author"], digest(stable(issued))):
        raise ValueError("submission does not bind to the issued packet and author")
    if reply.status == "abstain" and reply.program is None and reply.reason.strip():
        return {"status": "abstain", "reason": reply.reason}
    if reply.status != "translated" or reply.program is None:
        raise ValueError("expected a translated program or explained abstention")
    source = "\n\n".join(clause["text"] for clause in issued["clauses"].values())
    native.bound_program(reply.program)
    module = structured.construct(native.contract(source), reply.program, reply.author)
    return {"status": "accepted", "formula": native.expression(module.model_dump(mode="json"))}


def normalize_archived_citations(reply):
    """Repair singleton ID lists inside the existing program citation objects."""
    if set(reply) != {"status", "program"} or reply["status"] != "translated":
        return reply, []
    program = reply["program"]
    if not isinstance(program, dict) or not isinstance(program.get("citations"), list):
        return reply, []
    citations, changed = [], []
    for index, citation in enumerate(program["citations"]):
        if not isinstance(citation, dict) or "clause_ids" not in citation:
            citations.append(citation)
            continue
        ids = citation["clause_ids"]
        if "clause_id" in citation:
            raise ValueError(f"citation {index} has conflicting clause ID fields")
        if not isinstance(ids, list) or len(ids) != 1:
            raise ValueError(f"citation {index} requires exactly one archived clause ID")
        revised = {key: value for key, value in citation.items() if key != "clause_ids"}
        revised["clause_id"] = ids[0]
        Citation.model_validate(revised)
        citations.append(revised)
        changed.append(index)
    return reply | {"program": program | {"citations": citations}}, changed
