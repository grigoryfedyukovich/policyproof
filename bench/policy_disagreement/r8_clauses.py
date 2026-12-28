"""Translate local Cedar readings into host-wired, source-linked Boolean policies."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from app.dsl.ast import Expr, ExprOp, FrozenModel, SourceRef
from pydantic import Field, StrictBool

from .authoring import Citation, clauses_for, input_evidence, parse_json, recover_json, resolve
from .mutations import combine
from .preservation import negate
from .review_trial import CEDAR_VOCABULARY

type Action = Literal["any", "read", "edit"]
type Effect = Literal["permit", "forbid"]
type Attribute = Literal["approved", "member", "owner", "restricted", "suspended"]
SENTENCE = re.compile(r"\S.*?(?:[.!?](?=\s|$)|$)", re.S)
DEFAULT = re.compile(
    r"Deny by default\.|Default deny applies\.|Start with default denial\.|"
    r"Deny (?:a request )?without a grant\.|(?:Deny|Forbid) other requests\.|"
    r"(?:All )?[Oo]ther requests (?:are denied|have no grant)\.|"
    r"Requests without a grant are denied\.|Deny requests without a grant\.|"
    r"No (?:other (?:read |edit )?)?grants? appl(?:y|ies)(?: by default)?\.|"
    r"Neither exception creates a new grant\.|These exceptions never create a grant\."
)
RESTRICTION = re.compile(
    r"\b(?:forbid\w*|denies|denied|cancels|blocks|rules out|mandatory|"
    r"also requires|additionally requires|also need|retain permission|retain (?:their|an) "
    r"(?:existing |reading )?grant)\b",
    re.I,
)


@dataclass(frozen=True)
class Sentence:
    id: str
    paragraph: str
    text: str
    span: SourceRef

    @property
    def structural_note(self):
        return bool(DEFAULT.fullmatch(self.text))


def sentences(source):
    documents = {"source": source}
    clauses = clauses_for(documents)
    rows = {}
    for paragraph, clause in clauses.items():
        for ordinal, match in enumerate(SENTENCE.finditer(clause.text), 1):
            text = match[0].rstrip()
            identity = f"{paragraph}.s{ordinal:02d}"
            citation = Citation(clause_id=paragraph, excerpt=text)
            rows[identity] = Sentence(
                identity, paragraph, text, resolve(citation, clauses, documents)
            )
    return rows


class Match(FrozenModel):
    action: Action
    groups: tuple[dict[Attribute, StrictBool], ...] = Field(min_length=1, max_length=8)


class LocalRule(FrozenModel):
    effect: Effect
    when: Match
    unless: tuple[Match, ...] = Field(default=(), max_length=4)


class Attachment(FrozenModel):
    target_sentence: str
    target_effect: Effect
    target_action: Action
    exception: Match


class Reading(FrozenModel):
    rules: tuple[LocalRule, ...] = Field(default=(), max_length=6)
    attachments: tuple[Attachment, ...] = Field(default=(), max_length=4)
    reason: str = Field(min_length=1, max_length=400)


class SentenceReply(FrozenModel):
    status: Literal["interpreted", "unsupported"]
    readings: tuple[Reading, ...] = Field(default=(), max_length=3)
    reason: str = Field(default="", max_length=400)


class ClauseReply(FrozenModel):
    author: str
    packet_sha256: str
    sentences: dict[str, dict]


def packet(source, paragraph, focus=None):
    inventory = sentences(source)
    anchors = tuple(key for key, item in inventory.items() if item.paragraph == paragraph)
    requested = tuple(key for key in anchors if not inventory[key].structural_note)
    if focus is not None:
        if set(focus) - set(requested):
            raise ValueError(
                "correction must target only executable-clause slots in this paragraph"
            )
        requested = tuple(focus)
    return {
        "inputs": CEDAR_VOCABULARY,
        "output": {"id": "allow", "sort": "Bool"},
        "focus": list(requested),
        "source_sentences": {key: item.text for key, item in inventory.items()},
        "host_handled_notes": [key for key, item in inventory.items() if item.structural_note],
        "response_schema": ClauseReply.model_json_schema(),
        "sentence_schema": SentenceReply.model_json_schema(),
        "instructions": (
            "Interpret only the focus sentence IDs, with all source sentences available as context. "
            "Return author, packet_sha256 and sentences, a mapping with exactly those IDs. "
            "For each sentence, return interpreted with up to three genuinely distinct plausible "
            "readings, strongest first. Use two or three when there is ambiguity and one when the "
            "meaning is clear. If unable to encode a normative sentence, return unsupported with "
            "a reason. Give a brief reason per reading. "
            "A rule is a permit or overriding forbid with a when match and optional unless matches. "
            "A match has an action (read, edit, any) and groups: each group is a dictionary mapping "
            "described attributes to true/false. All attributes in one group must match. Any one "
            "matching group is sufficient. An empty group matches every profile for its action. "
            "Use action for edit vs read. Use member, owner, restricted, suspended and approved as "
            "attributes. Multiple grants are disjoined. Applicable forbids override all grants. "
            "For a necessary condition on a grant, encode the failing profiles as a forbid. "
            "Attach an exception to a rule in this sentence using its unless field. If another "
            "sentence explicitly modifies a single rule, use an attachment with target_sentence, "
            "target_effect, target_action (the existing rule's exact action), and exception match. "
            "Cover every grant and restriction stated in a focus sentence. The host assigns "
            "source spans, policy identifiers and default denial."
        ),
    }


def validate_reading(reading, identity, normative):
    if not reading.rules and not reading.attachments:
        raise ValueError("a normative sentence needs a rule or an exception attachment")
    if (
        RESTRICTION.search(normative[identity])
        and not reading.attachments
        and all(rule.effect == "permit" and not rule.unless for rule in reading.rules)
    ):
        raise ValueError("the sentence states a restriction that needs a forbid or exception")
    for attachment in reading.attachments:
        if attachment.target_sentence not in normative or attachment.target_sentence == identity:
            raise ValueError("external exception must identify another normative source sentence")


def admit(raw, job, packet_value):
    expected = packet_value["focus"]
    evidence = input_evidence(raw)
    try:
        candidate, edit = recover_json(raw)
        reply = ClauseReply.model_validate(parse_json(candidate))
        if (reply.author, reply.packet_sha256) != (job["author"], job["packet_sha256"]):
            raise ValueError("submission must bind to its isolated clause packet")
        if set(reply.sentences) - set(expected):
            raise ValueError("submission contains sentence IDs outside its focus")
    except (ValueError, RecursionError) as error:
        return {
            "capture": evidence,
            "sentences": {key: {"status": "invalid", "error": str(error)} for key in expected},
        }
    result = {"capture": evidence, "sentences": {}, "syntax_repair": edit}
    normative = {
        key: text
        for key, text in packet_value["source_sentences"].items()
        if key not in packet_value["host_handled_notes"]
    }
    for key in expected:
        try:
            row = SentenceReply.model_validate(reply.sentences.get(key))
            if row.status == "unsupported":
                if row.readings or not row.reason.strip():
                    raise ValueError("unsupported requires a reason and no readings")
            else:
                if not row.readings:
                    raise ValueError("interpreted sentence requires at least one reading")
                for reading in row.readings:
                    validate_reading(reading, key, normative)
            result["sentences"][key] = row.model_dump(mode="json")
        except (ValueError, RecursionError) as error:
            result["sentences"][key] = {"status": "invalid", "error": str(error)}
    return result


def join(op, expressions):
    expressions = tuple(expressions)
    return combine(op, expressions) if expressions else Expr.boolean(op == ExprOp.AND)


def matcher(match):
    alternatives = (
        join(
            ExprOp.AND,
            (
                Expr.ref(key) if value else negate(Expr.ref(key))
                for key, value in sorted(group.items())
            ),
        )
        for group in match.groups
    )
    predicate = join(ExprOp.OR, alternatives)
    if match.action == "any":
        return predicate
    action = Expr.ref("edit") if match.action == "edit" else negate(Expr.ref("edit"))
    return join(ExprOp.AND, (action, predicate))


def compose(inventory, choices):
    """Wire one reading for every normative sentence and apply default denial."""
    normative = {key: row.text for key, row in inventory.items() if not row.structural_note}
    if set(choices) != set(normative):
        raise ValueError("complete policy requires a reading for every normative sentence")
    instances = [
        (key, rule, list(rule.unless)) for key, choice in choices.items() for rule in choice.rules
    ]
    links = []
    for key, choice in choices.items():
        validate_reading(choice, key, normative)
        for addition in choice.attachments:
            matching = [
                index
                for index, (anchor, rule, _) in enumerate(instances)
                if (anchor, rule.effect, rule.when.action)
                == (addition.target_sentence, addition.target_effect, addition.target_action)
            ]
            if len(matching) != 1:
                raise ValueError("exception does not identify exactly one rule in this combination")
            (index,) = matching
            instances[index][2].append(addition.exception)
            links.append({"from": key, "to_rule": index})
    effects = {"permit": [], "forbid": []}
    for _, rule, exceptions in instances:
        effects[rule.effect].append(
            join(
                ExprOp.AND, (matcher(rule.when), *(negate(matcher(match)) for match in exceptions))
            )
        )
    decision = join(
        ExprOp.AND,
        (join(ExprOp.OR, effects["permit"]), negate(join(ExprOp.OR, effects["forbid"]))),
    )
    provenance = {
        "rules": [
            {"id": index, "sentence": key, "span": inventory[key].span.model_dump(mode="json")}
            for index, (key, _, _) in enumerate(instances)
        ],
        "attachments": links,
        "structural_notes": [key for key, item in inventory.items() if item.structural_note],
    }
    return decision, provenance
