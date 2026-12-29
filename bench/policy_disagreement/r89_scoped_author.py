"""Author a Cedar policy with cited grants and explicitly scoped barriers."""

from __future__ import annotations

import argparse
from dataclasses import replace
from pathlib import Path
from typing import Annotated, Literal

from app.dsl.ast import ExprOp, FrozenModel
from pydantic import Field, TypeAdapter

from . import r85_source_checks as source_checks
from . import r88_clearance_admission as review_gate
from . import r88_clearance_check as diagnostics
from . import r88_reader_contract as reader
from .authoring import parse_json, recover_json
from .mutations import expr_data
from .preservation import negate
from .r8_clauses import Match, join, matcher
from .review_trial import CEDAR_VOCABULARY
from .study import digest, read, stable, write
from .witness import cedar_domain

PROTOCOL = "policyproof-r89-scoped-author-v1"


class BoundReply(FrozenModel):
    author: reader.Text
    packet_sha256: Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
    note: reader.Text


class Translation(BoundReply):
    status: Literal["translated"]
    reading: reader.Reading


class Abstention(BoundReply):
    status: Literal["abstain"]


REPLY = TypeAdapter(Annotated[Translation | Abstention, Field(discriminator="status")])

INSTRUCTIONS = (
    "Translate the entire synthetic policy into one source-linked reading. Return one raw JSON "
    "object conforming to response_schema and copy author and packet_sha256. Use translated for a "
    "complete interpretation or abstain with a note if a material condition cannot be resolved. "
    "Use grants for independent permission routes and barriers for restrictions. Every barrier "
    "must explicitly apply globally or list the keys of its affected grants. A clearance lifts "
    "only its own barrier, so a grant must still be eligible and all other barriers still apply. "
    "If approval clears an unrestricted-document condition, put restricted=true in that "
    "barrier and omit restricted=false from the underlying grant for the cleared action. "
    "Keep ownership, membership, activity, and all other independent conditions. Split read "
    "and edit into separate grants if different restrictions or clearances apply. A grant "
    "has one conjunctive set of terms. Use separate grant keys for alternative routes. "
    "Use source sentence IDs for every grant, barrier, scope and clearance. Cite the sentence "
    "that supplies a grant first, followed by any qualifying sentences. Account for every "
    "other substantive sentence by linking context or identifying unresolved evidence. "
    "Deny by default. Use only the supplied source and field definitions."
)


def packet(source, author):
    inventory = reader.sentence_inventory(source)
    body = {
        "protocol": PROTOCOL,
        "author": author,
        "source": source,
        "source_sentences": {key: row["text"] for key, row in inventory.items()},
        "host_handled_notes": reader.host_notes(inventory),
        "inputs": dict(CEDAR_VOCABULARY),
        "instructions": INSTRUCTIONS,
        "response_schema": REPLY.json_schema(),
    }
    return body | {"packet_sha256": digest(stable(body))}


def predicate(condition):
    fields = dict(condition.terms)
    edit = fields.pop("edit", None)
    action = "any" if edit is None else "edit" if edit else "read"
    return matcher(Match(action=action, groups=(fields,)))


def compose(reading):
    """Build the Boolean decision from a source-validated scoped reading."""
    global_guards = []
    local_guards = {grant.key: [] for grant in reading.grants}
    for barrier in reading.barriers:
        survives = negate(
            join(
                ExprOp.AND,
                (
                    predicate(barrier.when),
                    *(negate(predicate(item)) for item in barrier.clearances),
                ),
            )
        )
        if barrier.scope is None:
            global_guards.append(survives)
        else:
            for key in barrier.scope:
                local_guards[key].append(survives)
    permits = join(
        ExprOp.OR,
        (
            join(ExprOp.AND, (predicate(grant.when), *local_guards[grant.key]))
            for grant in reading.grants
        ),
    )
    return join(ExprOp.AND, (permits, *global_guards))


def clearance_checks(labels, reading, expression):
    domain = cedar_domain()
    full = domain.table(expression)
    barriers = {barrier.key: (i, barrier) for i, barrier in enumerate(reading.barriers)}
    rows = diagnostics.check_reading(labels, reading)
    for item in rows:
        i, barrier = barriers[item["barrier"]]
        j = item["clearance_index"]
        removed = replace(barrier, clearances=barrier.clearances[:j] + barrier.clearances[j + 1 :])
        remainder = replace(
            reading, barriers=reading.barriers[:i] + (removed,) + reading.barriers[i + 1 :]
        )
        disabled = domain.table(compose(remainder))
        item["decision_effect_profiles"] = [
            k for k, (a, b) in enumerate(zip(full, disabled, strict=True)) if a != b
        ]
    return rows


def admit(raw, issued):
    """Bind a first submission, compile it, and preserve any author-side findings."""
    if issued != packet(issued["source"], issued["author"]):
        raise ValueError("author packet changed or is not canonical")
    payload, recovery = recover_json(raw)
    reply = REPLY.validate_python(parse_json(payload))
    if (reply.author, reply.packet_sha256) != (issued["author"], issued["packet_sha256"]):
        raise ValueError("submission does not bind to its issued author packet")
    receipt = {
        "protocol": PROTOCOL,
        "packet_sha256": reply.packet_sha256,
        "reply_sha256": digest(raw),
        "json_recovery": recovery,
        "reply": reply.model_dump(mode="json"),
    }
    if isinstance(reply, Abstention):
        return receipt | {"status": "abstain"}

    inventory = reader.sentence_inventory(issued["source"])
    labels = "\n".join(map(reader.anchor, inventory))
    reading = reader.compile_reading(reply.reading, reply.reading.name, inventory, labels)
    expression = compose(reading)
    checks = clearance_checks(labels, reading, expression)
    blocks = {barrier.key: barrier for barrier in reply.reading.barriers}
    findings = []
    for item in checks:
        barrier = blocks[item["barrier"]]
        clearance = barrier.clearances[item["clearance_index"]]
        item["sentence_ids"] = {
            "barrier": list(barrier.when.sentence_ids),
            "scope": list(barrier.scope.sentence_ids),
            "clearance": list(clearance.sentence_ids),
        }
        if item["status"] == "no_eligible_grant":
            findings.append(
                {
                    "code": "clearance_has_no_eligible_grant",
                    "barrier": barrier.key,
                    "clearance_index": item["clearance_index"],
                }
            )
    obligations = source_checks.constraints(issued["source"])
    for grant in reply.reading.grants:
        sentence = grant.when.sentence_ids[0]
        if obligations.get(sentence, {}).get("role") == "requirement":
            findings.append(
                {"code": "requirement_as_grant", "sentence": sentence, "grant": grant.key}
            )
    operative = {key for grant in reply.reading.grants for key in grant.when.sentence_ids}
    operative.update(
        key
        for barrier in reply.reading.barriers
        for item in barrier.clearances
        for key in item.sentence_ids
    )
    missing_cues = review_gate.clearance_cues(issued["source"]).keys() - operative
    if missing_cues:
        findings.append({"code": "unlinked_clearance_cue", "sentences": sorted(missing_cues)})
    if reply.reading.unresolved:
        findings.append(
            {"code": "unresolved_source", "sentences": sorted(reply.reading.unresolved)}
        )

    compiled = {"status": "accepted", "formula": expr_data(expression)}
    receipt |= {"source_spans": inventory, "clearance_checks": checks, "findings": findings}
    if findings:
        return receipt | {"status": "flagged", "unchecked": compiled}
    return receipt | compiled


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="command", required=True)
    issue = actions.add_parser("packet")
    issue.add_argument("source", type=Path)
    issue.add_argument("author")
    issue.add_argument("output", type=Path)
    check = actions.add_parser("admit")
    check.add_argument("packet", type=Path)
    check.add_argument("reply", type=Path)
    check.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.command == "packet":
        result = packet(args.source.read_text(encoding="utf-8"), args.author)
    else:
        result = admit(args.reply.read_bytes(), read(args.packet))
    write(args.output, result)


if __name__ == "__main__":
    main()
