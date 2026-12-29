"""Capture typed Cedar readings with host-bound citations for a future scope replay."""

from __future__ import annotations

import argparse
from dataclasses import asdict
from pathlib import Path
from typing import Annotated, Literal

from app.dsl.ast import FrozenModel
from pydantic import Field, StrictBool, TypeAdapter

from . import r85_source_checks as author
from . import r88_context as context
from . import r88_replay as replay
from . import r88c_trial as trial
from .authoring import clauses_for, parse_json, recover_json
from .r8_clauses import DEFAULT, SENTENCE, Action, Attribute
from .review_trial import CEDAR_VOCABULARY
from .study import digest, read, stable, write
from .witness import cedar_domain

PROTOCOL = "policyproof-r88-reader-evidence-v2"
type Text = Annotated[str, Field(pattern=r"\S")]
type Keys = Annotated[tuple[Text, ...], Field(min_length=1)]

INSTRUCTIONS = (
    "Interpret only the supplied synthetic Cedar policy. Return one JSON object conforming to "
    "response_schema. Copy packet_sha256 exactly. Use reviewed with one to three coherent "
    "readings, or abstain with a note if you cannot supply a reading. "
    "For every grant, barrier condition, barrier scope, and clearance, cite source_sentences "
    "by ID in sentence_ids. The host resolves each ID to its literal sentence. Do not copy "
    "excerpts or supply offsets. Use action read, edit, or any. The terms object contains "
    "only conjunctive Boolean attributes. Use separate grant routes for disjunction. "
    "Each barrier must explicitly specify global scope or the affected grant keys, with source "
    "evidence for that scope. Always give a clearances array, even if empty. A clearance lifts "
    "only its own barrier and does not add a grant. Deny by default. "
    "Account for each sentence by citing it in an operative rule, linking context to an "
    "existing rule key with an explanation, or marking the sentence unresolved with a reason. "
    "The host handles the listed default-deny notes. Mark any partly understood sentence "
    "unresolved even if you can encode part of it. Preserve competing plausible interpretations "
    "as separate readings. Do not omit uncertain scope or invent a rule to fill a gap."
)


class Condition(FrozenModel):
    action: Action
    terms: dict[Attribute, StrictBool]
    sentence_ids: Keys


class Grant(FrozenModel):
    key: Text
    when: Condition


class GlobalScope(FrozenModel):
    kind: Literal["global"]
    sentence_ids: Keys


class GrantScope(FrozenModel):
    kind: Literal["grants"]
    grant_keys: Keys
    sentence_ids: Keys


class Barrier(FrozenModel):
    key: Text
    when: Condition
    scope: Annotated[GlobalScope | GrantScope, Field(discriminator="kind")]
    clearances: tuple[Condition, ...]


class ContextLink(FrozenModel):
    rule_keys: Keys
    reason: Text


class Reading(FrozenModel):
    name: Text
    grants: tuple[Grant, ...]
    barriers: tuple[Barrier, ...]
    context: dict[Text, ContextLink]
    unresolved: dict[Text, Text]


class BoundReply(FrozenModel):
    packet_sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    note: Text


class Reviewed(BoundReply):
    status: Literal["reviewed"]
    readings: Annotated[tuple[Reading, ...], Field(min_length=1, max_length=3)]


class Abstention(BoundReply):
    status: Literal["abstain"]


REPLY = TypeAdapter(Annotated[Reviewed | Abstention, Field(discriminator="status")])


def sentence_inventory(source):
    """Assign character spans by occurrence, including identical sentence text."""
    rows = {}
    for paragraph, clause in clauses_for({"source": source}).items():
        for index, match in enumerate(SENTENCE.finditer(clause.text), 1):
            sentence = match[0].rstrip()
            start = clause.start + match.start()
            rows[f"{paragraph}.s{index:02d}"] = {
                "text": sentence,
                "start": start,
                "end": start + len(sentence),
            }
    if not rows:
        raise ValueError("reader packet needs policy source sentences")
    return rows


def host_notes(inventory):
    return [key for key, row in inventory.items() if DEFAULT.fullmatch(row["text"])]


def source_packet(source):
    inventory = sentence_inventory(source)
    body = {
        "protocol": PROTOCOL,
        "source": source,
        "source_sentences": {key: row["text"] for key, row in inventory.items()},
        "host_handled_notes": host_notes(inventory),
        "inputs": dict(CEDAR_VOCABULARY),
        "instructions": INSTRUCTIONS,
        "response_schema": REPLY.json_schema(),
    }
    return body | {"packet_sha256": digest(stable(body))}


def anchor(key):
    return f"[{key}]"


def compile_reading(reading, name, inventory, labels):
    cited = set()

    def cite(ids):
        if len(set(ids)) != len(ids) or set(ids) - inventory.keys():
            raise ValueError("rule citations must name distinct issued sentence IDs")
        cited.update(ids)

    def condition(item):
        cite(item.sentence_ids)
        terms = dict(item.terms)
        if item.action != "any":
            terms["edit"] = item.action == "edit"
        # All cited IDs were checked against the source spans. The existing checker
        # sees the first ID as an anchor in the host-generated inventory.
        return context.Condition(anchor(item.sentence_ids[0]), tuple(sorted(terms.items())))

    grants = tuple(context.Grant(item.key, condition(item.when)) for item in reading.grants)
    barriers = []
    for item in reading.barriers:
        cite(item.scope.sentence_ids)
        scope = item.scope.grant_keys if isinstance(item.scope, GrantScope) else None
        barriers.append(
            context.Barrier(
                item.key, condition(item.when), scope, tuple(map(condition, item.clearances))
            )
        )
    rule_keys = {rule.key for rule in (*grants, *barriers)}
    for link in reading.context.values():
        if set(link.rule_keys) - rule_keys or len(set(link.rule_keys)) != len(link.rule_keys):
            raise ValueError("context must link to distinct executable rule keys")
    accounted = cited | reading.context.keys() | reading.unresolved.keys()
    if accounted - inventory.keys():
        raise ValueError("coverage names an unissued sentence ID")
    missing = inventory.keys() - accounted - set(host_notes(inventory))
    if missing:
        raise ValueError(f"unaccounted source sentences: {', '.join(sorted(missing))}")
    # An unresolved sentence can affect either grants or barriers. Preserve that
    # uncertainty even when another reading accounts for the same sentence.
    complete = not reading.unresolved
    bound = context.Reading(name, grants, tuple(barriers), complete, complete)
    bound.validate(labels)
    return bound


def checked_packet(issued):
    source = issued.get("source")
    if not isinstance(source, str) or issued != source_packet(source):
        raise ValueError("reader packet changed or is not a canonical source packet")
    inventory = sentence_inventory(source)
    return inventory, "\n".join(map(anchor, inventory))


def bind_reply(raw, issued, inventory, labels, reviewer):
    payload, recovery = recover_json(raw)
    reply = REPLY.validate_python(parse_json(payload))
    if reply.packet_sha256 != issued["packet_sha256"]:
        raise ValueError("reader reply does not bind to the issued packet")
    readings = ()
    if isinstance(reply, Reviewed):
        readings = tuple(
            compile_reading(item, f"{reviewer}/{item.name}", inventory, labels)
            for item in reply.readings
        )
        if len({reading.name for reading in readings}) != len(readings):
            raise ValueError("duplicate reading names")
    return (
        {
            "status": "accepted" if readings else "abstain",
            "reply_sha256": digest(raw),
            "packet_sha256": reply.packet_sha256,
            "json_recovery": recovery,
            "reply": reply.model_dump(mode="json"),
            "source_spans": inventory,
            "coverage_complete": {item.name: not item.unresolved for item in reply.readings}
            if isinstance(reply, Reviewed)
            else {},
        },
        readings,
    )


def decode(raw, issued):
    """Bind a reader reply to its source packet and record the resolved evidence."""
    inventory, labels = checked_packet(issued)
    receipt, _ = bind_reply(raw, issued, inventory, labels, "reader")
    return receipt


def paired_admission(raw, author_packet, reader_packet, reader_replies):
    """Replay the existing gate with the new evidence format and unchanged author bytes."""
    old = author.admit(raw, author_packet)
    result = {"original": old, "revised": old, "source_audit": None, "reader_evidence": {}}
    if not trial.reviewable(old):
        return result
    inventory, labels = checked_packet(reader_packet)
    if reader_packet["source"] != author_packet["source"]:
        raise ValueError("reader and author packets refer to different policy sources")
    if reader_replies.keys() - set(replay.REVIEWERS):
        raise ValueError("reader identity falls outside the matched pair")
    readings = []
    for reviewer in replay.REVIEWERS:
        blob = reader_replies.get(reviewer)
        if blob is None:
            receipt = {"status": "missing"}
        else:
            try:
                receipt, bound = bind_reply(blob, reader_packet, inventory, labels, reviewer)
            except (ValueError, RecursionError) as error:
                receipt = {"status": "invalid", "reply_sha256": digest(blob), "error": str(error)}
            else:
                readings.extend(bound)
        result["reader_evidence"][reviewer] = receipt
    if any(row["status"] != "accepted" for row in result["reader_evidence"].values()):
        return result
    domain = cedar_domain()
    findings = replay.old_flags(raw, old, domain)
    indices = sorted({index for item in findings for index in item["all_profile_indices"]})
    unchanged = old["unchecked"]["formula"]
    audit = context.audit(
        labels,
        tuple(readings),
        replay.decision_table(domain, unchanged),
        tuple(replay.profile(domain.rows[index]) for index in indices),
    )
    result["source_audit"] = {"challenged_profile_indices": indices, **asdict(audit)}
    if audit.status == "explained":
        result["revised"] = old | {"status": "accepted", "formula": unchanged}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    packet = actions.add_parser("packet")
    packet.add_argument("source", type=Path)
    packet.add_argument("output", type=Path)
    validate = actions.add_parser("validate")
    validate.add_argument("packet", type=Path)
    validate.add_argument("reply", type=Path)
    validate.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.action == "packet":
        result = source_packet(args.source.read_bytes().decode("utf-8"))
    else:
        result = decode(args.reply.read_bytes(), read(args.packet))
    write(args.output, result)


if __name__ == "__main__":
    main()
