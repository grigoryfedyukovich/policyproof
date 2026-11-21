"""Prove an explicitly qualified record rule under partial Boolean observations."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated, Literal

import z3
from pydantic import Field, StrictInt

from bench.answer_specific_policy_qa_v1 import FactReply
from bench.answer_specific_review import Record

BinaryReply = Literal["yes", "no"]


class RecordLiteral(Record):
    field_index: StrictInt = Field(ge=0)
    equals: BinaryReply


_Term = Annotated[tuple[RecordLiteral, ...], Field(min_length=1)]


class RecordRule(Record):
    """A disjunction of nonempty conjunctions over ordered record fields."""

    any_of: tuple[_Term, ...] = Field(min_length=1)


@dataclass(frozen=True)
class RuleProof:
    answer: BinaryReply
    support: tuple[int, ...]


@dataclass(frozen=True)
class UnresolvedRule:
    pivotal_fields: tuple[int, ...]
    yes_completion: tuple[BinaryReply, ...]
    no_completion: tuple[BinaryReply, ...]


def _field_indices(rule: RecordRule, field_count: int, *, require_all: bool) -> tuple[int, ...]:
    if type(field_count) is not int or field_count < 1:
        raise ValueError("a record rule requires a positive field count")
    if not rule.any_of or any(not term for term in rule.any_of):
        raise ValueError("a record rule requires at least one nonempty term")
    used = set()
    terms = set()
    for term in rule.any_of:
        indices = {literal.field_index for literal in term}
        if any(not 0 <= index < field_count for index in indices):
            raise ValueError("record rule field index is out of range")
        if len(indices) != len(term):
            raise ValueError("a term cannot repeat or contradict a record literal")
        key = frozenset((literal.field_index, literal.equals) for literal in term)
        if key in terms:
            raise ValueError("duplicate record rule term")
        terms.add(key)
        used.update(indices)
    if require_all and len(used) != field_count:
        raise ValueError("a record rule must reference every required field")
    return tuple(sorted(used))


def verify_width(rule: RecordRule, field_count: int) -> None:
    """Require every record field to be used by an unambiguous rule."""
    _field_indices(rule, field_count, require_all=True)


def select_fields(rule: RecordRule, field_count: int) -> tuple[RecordRule, tuple[int, ...]]:
    """Project a reviewed rule onto its used fields in original order."""
    fields = _field_indices(rule, field_count, require_all=False)
    indices = {original: compact for compact, original in enumerate(fields)}
    projected = RecordRule(
        any_of=tuple(
            tuple(
                RecordLiteral(field_index=indices[literal.field_index], equals=literal.equals)
                for literal in term
            )
            for term in rule.any_of
        )
    )
    return projected, fields


def _compile(
    rule: RecordRule, replies: tuple[FactReply, ...], *, require_all: bool = True
) -> tuple[tuple[z3.BoolRef, ...], z3.BoolRef, dict[int, z3.BoolRef]]:
    _field_indices(rule, len(replies), require_all=require_all)
    if any(value not in ("yes", "no", "unknown") for value in replies):
        raise ValueError("record rule replies must be yes, no or unknown")

    ctx = z3.Context()
    fields = tuple(z3.Bool(f"record_field_{index}", ctx=ctx) for index in range(len(replies)))
    literals = {"yes": fields, "no": tuple(z3.Not(field) for field in fields)}
    terms = [
        z3.And([literals[literal.equals][literal.field_index] for literal in term])
        for term in rule.any_of
    ]
    known = {
        index: literals[value][index] for index, value in enumerate(replies) if value != "unknown"
    }
    return fields, z3.Or(terms), known


def prove(rule: RecordRule, replies: tuple[FactReply, ...]) -> RuleProof | None:
    """Return an invariant answer and inclusion-minimal observation support.

    Unknown occurrences share the same variable for their field. Remove known
    observations from highest to lowest index, preferring earlier observations
    when either is sufficient. An empty support is a rule-level constant.
    """
    _, positive, known = _compile(rule, replies)
    solver = z3.Solver(ctx=positive.ctx)
    negative = z3.Not(positive)
    possibilities = (
        solver.check(positive, *known.values()),
        solver.check(negative, *known.values()),
    )
    answer: BinaryReply
    if possibilities == (z3.sat, z3.unsat):
        answer, other = "yes", negative
    elif possibilities == (z3.unsat, z3.sat):
        answer, other = "no", positive
    else:
        return None

    support = known.copy()
    for index in reversed(known):
        result = solver.check(other, *(value for key, value in support.items() if key != index))
        if result == z3.unknown:
            return None
        if result == z3.unsat:
            del support[index]
    return RuleProof(answer, tuple(support))


def _completion(model: z3.ModelRef, fields: tuple[z3.BoolRef, ...]) -> tuple[BinaryReply, ...]:
    return tuple(
        "yes" if z3.is_true(model.eval(field, model_completion=True)) else "no" for field in fields
    )


def find_unresolved(rule: RecordRule, replies: tuple[FactReply, ...]) -> UnresolvedRule | None:
    """Identify unresolved fields that can flip the rule and two disagreeing completions.

    A field is pivotal when changing only that unknown can flip the answer in
    some completion of the known observations.
    """
    fields, positive, known = _compile(rule, replies)
    solver = z3.Solver(ctx=positive.ctx)
    observations = tuple(known.values())
    if solver.check(positive, *observations) != z3.sat:
        return None
    yes = _completion(solver.model(), fields)
    if solver.check(z3.Not(positive), *observations) != z3.sat:
        return None
    no = _completion(solver.model(), fields)

    true, false = (z3.BoolVal(value, ctx=positive.ctx) for value in (True, False))
    pivotal = []
    for index, field in enumerate(fields):
        if index in known:
            continue
        when_yes = z3.substitute(positive, (field, true))
        when_no = z3.substitute(positive, (field, false))
        status = solver.check(z3.Xor(when_yes, when_no), *observations)
        if status == z3.unknown:
            return None
        if status == z3.sat:
            pivotal.append(index)
    return UnresolvedRule(tuple(pivotal), yes, no)
