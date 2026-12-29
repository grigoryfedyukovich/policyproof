"""Compile source-linked grant and restriction interpretations into a Cedar decision."""

from __future__ import annotations

from typing import Annotated, Literal

from app.dsl.ast import FrozenModel
from pydantic import Field

from .authoring import parse_json, recover_json
from .mutations import expr_data
from .r8_clauses import LocalRule, Match, Reading, compose, sentences
from .review_trial import CEDAR_VOCABULARY
from .study import digest, stable


class Restriction(FrozenModel):
    when: Match
    clearances: tuple[Match, ...] = Field(default=(), max_length=4)


class Rules(FrozenModel):
    kind: Literal["rules"]
    grants: tuple[Match, ...] = Field(default=(), max_length=6)
    restrictions: tuple[Restriction, ...] = Field(default=(), max_length=6)


class Context(FrozenModel):
    kind: Literal["context"]
    linked_sentences: tuple[str, ...] = Field(min_length=1, max_length=6)
    reason: str = Field(min_length=1, max_length=240)


type Meaning = Annotated[Rules | Context, Field(discriminator="kind")]


class Reply(FrozenModel):
    author: str = Field(min_length=1)
    packet_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    status: Literal["translated", "abstain"]
    meanings: dict[str, Meaning] = Field(default_factory=dict)
    reason: str = Field(default="", max_length=400)


def packet(source, author):
    inventory = sentences(source)
    example = Reply(
        author=author,
        packet_sha256="0" * 64,
        status="translated",
        meanings={
            "example-grant": Rules(
                kind="rules", grants=(Match(action="any", groups=({"member": True},)),)
            ),
            "example-barrier": Rules(
                kind="rules",
                restrictions=(
                    Restriction(
                        when=Match(action="edit", groups=({"restricted": True},)),
                        clearances=(Match(action="edit", groups=({"owner": True},)),),
                    ),
                ),
            ),
        },
    )
    return {
        "author": author,
        "source": source,
        "source_sentences": {key: row.text for key, row in inventory.items()},
        "focus": [key for key, row in inventory.items() if not row.structural_note],
        "inputs": CEDAR_VOCABULARY,
        "response_schema": Reply.model_json_schema(),
        "response_example": example.model_dump(mode="json", exclude_defaults=True),
        "instructions": (
            "Return one raw JSON object using the supplied author and packet hash. Cover every "
            "focus sentence ID exactly once. The example illustrates the shape only. Do not return "
            "a formula, a truth table or a list of numbered steps. The host composes the decision. "
            "A grant is eligibility for an action based on its stated qualifying conditions. Use "
            "action any only for both read and edit. A match holds when any attribute group matches; "
            "all fields within a group must match. An empty group matches across attributes. "
            "A restriction's when describes the barrier itself, such as suspended true. If the "
            "barrier applies, it blocks the request unless at least one of its clearances matches. "
            "Clearance never confers a grant. Put distinct barriers in separate restrictions so "
            "clearing one cannot bypass another. Keep all action and ownership conditions attached "
            "to their actual grant or barrier. When another sentence specifies how a grant survives "
            "a barrier, record the underlying eligibility and the barrier with its stated clearance. "
            "Keep any other eligibility conditions. A context meaning is allowed for a sentence "
            "whose effect is already encoded in the explicitly linked rules in other focus sentences, "
            "or a sentence explaining which grants or barriers govern. Describe the connection briefly. "
            "Read the entire source before constructing local meanings. If you cannot faithfully "
            "express a sentence with this schema, abstain with a reason."
        ),
    }


def compose_meanings(source, meanings):
    inventory = sentences(source)
    normative = {key for key, row in inventory.items() if not row.structural_note}
    if not normative or meanings.keys() != normative:
        raise ValueError("every normative sentence needs one meaning")
    rules = {}
    context = []
    for key in inventory:
        if key not in meanings:
            continue
        item = meanings[key]
        if isinstance(item, Context):
            if not item.reason.strip() or not all(
                isinstance(meanings.get(target), Rules) for target in item.linked_sentences
            ):
                raise ValueError(f"{key}: context must link directly to executable sentences")
            context.append(
                {
                    "sentence": key,
                    "links": list(item.linked_sentences),
                    "span": inventory[key].span.model_dump(mode="json"),
                    "reason": item.reason,
                }
            )
            continue
        effects = (
            *(LocalRule(effect="permit", when=grant) for grant in item.grants),
            *(
                LocalRule(effect="forbid", when=rule.when, unless=rule.clearances)
                for rule in item.restrictions
            ),
        )
        if not effects:
            raise ValueError(f"{key}: a rules meaning requires at least one grant or restriction")
        rules[key] = Reading(rules=effects, reason="Source-linked grant or restriction.")
    if not rules:
        raise ValueError("the source needs at least one executable sentence")
    # The established composer applies default denial and overriding forbids.
    filtered = {key: row for key, row in inventory.items() if key in rules or row.structural_note}
    expression, provenance = compose(filtered, rules)
    return expression, provenance | {"context": context}


def admit(raw, issued):
    reply = Reply.model_validate(parse_json(recover_json(raw)[0]))
    if (reply.author, reply.packet_sha256) != (issued["author"], digest(stable(issued))):
        raise ValueError("submission does not bind to the issued packet and author")
    if reply.status == "abstain":
        if reply.meanings or not reply.reason.strip():
            raise ValueError("abstention requires a reason and no meanings")
        return {"status": "abstain", "reason": reply.reason}
    expression, provenance = compose_meanings(issued["source"], reply.meanings)
    return {"status": "accepted", "formula": expr_data(expression), "provenance": provenance}
