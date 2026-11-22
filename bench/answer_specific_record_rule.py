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


@dataclass(frozen=True)
class UnresolvedDirections:
    pivotal_fields: tuple[int, ...]
    yes_completion: tuple[BinaryReply, ...] | None
    no_completion: tuple[BinaryReply, ...] | None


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
    return _remap(rule, {original: compact for compact, original in enumerate(fields)}), fields


def _remap(rule: RecordRule, indices: dict[int, int]) -> RecordRule:
    return RecordRule(
        any_of=tuple(
            tuple(
                RecordLiteral(field_index=indices[literal.field_index], equals=literal.equals)
                for literal in term
            )
            for term in rule.any_of
        )
    )


def _compile(
    rule: RecordRule,
    replies: tuple[FactReply, ...],
    *,
    require_all: bool = True,
    context: z3.Context | None = None,
) -> tuple[tuple[z3.BoolRef, ...], z3.BoolRef, dict[int, z3.BoolRef]]:
    _field_indices(rule, len(replies), require_all=require_all)
    if any(value not in ("yes", "no", "unknown") for value in replies):
        raise ValueError("record rule replies must be yes, no or unknown")

    ctx = z3.Context() if context is None else context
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

    return _proof_support(solver, answer, other, known)


def _proof_support(
    solver: z3.Solver, answer: BinaryReply, other: z3.BoolRef, known: dict[int, z3.BoolRef]
) -> RuleProof | None:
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


def _pivotal_fields(
    solver: z3.Solver,
    fields: tuple[z3.BoolRef, ...],
    known: dict[int, z3.BoolRef],
    conditions: tuple[z3.BoolRef, ...],
) -> tuple[int, ...] | None:
    true, false = (z3.BoolVal(value, ctx=solver.ctx) for value in (True, False))
    pivotal = []
    for index, field in enumerate(fields):
        if index in known:
            continue
        changes = [
            z3.Xor(
                z3.substitute(condition, (field, true)), z3.substitute(condition, (field, false))
            )
            for condition in conditions
        ]
        status = solver.check(z3.Or(changes), *known.values())
        if status == z3.unknown:
            return None
        if status == z3.sat:
            pivotal.append(index)
    return tuple(pivotal)


def _validate_lookup_fields(
    fields: tuple[z3.BoolRef, ...],
    known: dict[int, z3.BoolRef],
    requested: tuple[int, ...],
) -> None:
    if (
        not requested
        or len(set(requested)) != len(requested)
        or any(
            type(index) is not int or not 0 <= index < len(fields) or index in known
            for index in requested
        )
    ):
        raise ValueError("lookup must request distinct unknown field indices")


def _answers_after_lookup(
    fields: tuple[z3.BoolRef, ...],
    positive: z3.BoolRef,
    negative: z3.BoolRef,
    known: dict[int, z3.BoolRef],
    requested: tuple[int, ...],
    *,
    first: tuple[int, ...] = (),
) -> tuple[BinaryReply, ...]:
    _validate_lookup_fields(fields, known, requested)
    if first and (
        any(type(index) is not int or index not in requested for index in first)
        or len(set(first)) != len(first)
        or len(first) == len(requested)
    ):
        raise ValueError("first lookup must request a proper subset of the unknown fields")
    unobserved = [
        field for index, field in enumerate(fields) if index not in known and index not in requested
    ]
    solver = z3.Solver(ctx=positive.ctx)
    claims: tuple[tuple[BinaryReply, z3.BoolRef], ...] = (("yes", positive), ("no", negative))
    if first:
        pending = [
            field for index, field in enumerate(fields) if index not in known and index not in first
        ]
        # Keep the first reply fixed. For each polarity there must be a completion
        # of the pending fields that prevents a proof from the first reply alone.
        solver.add(*(z3.Not(z3.ForAll(pending, claim)) for _, claim in claims))
    answers = []
    for answer, claim in claims:
        # Requested fields can take any value. A possible reply is decisive
        # only if the conclusion holds across all remaining unobserved fields.
        invariant = z3.ForAll(unobserved, claim) if unobserved else claim
        if solver.check(invariant, *known.values()) == z3.sat:
            answers.append(answer)
    return tuple(answers)


def _records_cover(
    fields: tuple[z3.BoolRef, ...],
    positive: z3.BoolRef,
    negative: z3.BoolRef,
    known: dict[int, z3.BoolRef],
    first: tuple[int, ...],
    successors: tuple[tuple[int, ...], ...],
) -> bool:
    _validate_lookup_fields(fields, known, first)

    def decisive(observed: tuple[int, ...]) -> z3.BoolRef:
        hidden = [field for i, field in enumerate(fields) if i not in known and i not in observed]
        if not hidden:
            return z3.Or(positive, negative)
        return z3.Or(z3.ForAll(hidden, positive), z3.ForAll(hidden, negative))

    choices = [decisive(first)]
    for second in successors:
        observed = first + second
        _validate_lookup_fields(fields, known, observed)
        if not second:
            raise ValueError("a successor must request at least one field")
        # The second scope is chosen after the first values are known. Its
        # reply may prove either polarity, but all of its full replies must decide.
        choices.append(z3.ForAll([fields[i] for i in second], decisive(observed)))
    plan = z3.ForAll([fields[i] for i in first], z3.Or(choices))
    solver = z3.Solver(ctx=positive.ctx)
    return bool(solver.check(z3.Not(plan), *known.values()) == z3.unsat)


def records_cover(
    rule: RecordRule,
    replies: tuple[FactReply, ...],
    first: tuple[int, ...],
    successors: tuple[tuple[int, ...], ...] = (),
    *,
    licensed: tuple[BinaryReply, ...] = ("yes", "no"),
) -> bool:
    """Check whether every complete first reply allows a deciding plan within the budget."""
    fields, condition, known = _compile(rule, replies)
    impossible = z3.BoolVal(False, ctx=condition.ctx)
    positive = condition if "yes" in licensed else impossible
    negative = z3.Not(condition) if "no" in licensed else impossible
    return _records_cover(fields, positive, negative, known, first, successors)


def answers_after_lookup(
    rule: RecordRule,
    replies: tuple[FactReply, ...],
    requested: tuple[int, ...],
    *,
    first: tuple[int, ...] = (),
) -> tuple[BinaryReply, ...]:
    """Find the polarities a lookup could settle, optionally after an inconclusive first reply."""
    fields, positive, known = _compile(rule, replies)
    return _answers_after_lookup(fields, positive, z3.Not(positive), known, requested, first=first)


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

    pivotal = _pivotal_fields(solver, fields, known, (positive,))
    return None if pivotal is None else UnresolvedRule(pivotal, yes, no)


class DirectionalRules(Record):
    """Paired source conditions that must both license a released outcome."""

    necessary: tuple[RecordRule, RecordRule] | None = None
    sufficient: tuple[RecordRule, RecordRule] | None = None

    def fields(self, width: int) -> tuple[int, ...]:
        return tuple(
            sorted(
                {
                    index
                    for pair in (self.necessary, self.sufficient)
                    if pair is not None
                    for rule in pair
                    for index in _field_indices(rule, width, require_all=False)
                }
            )
        )

    def project(self, width: int) -> tuple[DirectionalRules, tuple[int, ...]]:
        used = self.fields(width)
        indices = {original: compact for compact, original in enumerate(used)}

        def remap(
            pair: tuple[RecordRule, RecordRule] | None,
        ) -> tuple[RecordRule, RecordRule] | None:
            if pair is None:
                return None
            return _remap(pair[0], indices), _remap(pair[1], indices)

        return DirectionalRules(
            necessary=remap(self.necessary), sufficient=remap(self.sufficient)
        ), used

    def _compile_outcomes(
        self, replies: tuple[FactReply, ...]
    ) -> tuple[tuple[z3.BoolRef, ...], z3.BoolRef, z3.BoolRef, dict[int, z3.BoolRef]]:
        if self.necessary is None and self.sufficient is None:
            raise ValueError("directional proof requires a jointly reviewed condition")
        ctx = z3.Context()
        compiled = [
            tuple(_compile(rule, replies, require_all=False, context=ctx) for rule in pair)
            if pair is not None
            else ()
            for pair in (self.sufficient, self.necessary)
        ]
        sufficient, necessary = compiled
        fields, _, known = (sufficient or necessary)[0]
        # Both sufficient conditions must hold for YES. Both necessary
        # conditions must fail for NO. An absent direction licenses neither.
        impossible = z3.BoolVal(False, ctx=ctx)
        positive = z3.And([formula for _, formula, _ in sufficient]) if sufficient else impossible
        negative = (
            z3.And([z3.Not(formula) for _, formula, _ in necessary]) if necessary else impossible
        )
        return fields, positive, negative, known

    def has_reachable_outcome(self, width: int) -> bool:
        """Check that the paired conditions define consistent nonconstant proof claims."""
        unknown: tuple[FactReply, ...] = tuple("unknown" for _ in range(width))
        _, positive, negative, _ = self._compile_outcomes(unknown)
        solver = z3.Solver(ctx=positive.ctx)
        if solver.check(positive, negative) != z3.unsat:
            raise ValueError("directional rules must not license conflicting answers")
        if any(solver.check(z3.Not(claim)) != z3.sat for claim in (positive, negative)):
            raise ValueError("a directional proof must depend on record evidence")
        return bool(solver.check(z3.Or(positive, negative)) == z3.sat)

    def prove(self, replies: tuple[FactReply, ...]) -> RuleProof | None:
        _, positive, negative, known = self._compile_outcomes(replies)
        solver = z3.Solver(ctx=positive.ctx)
        claims: tuple[tuple[BinaryReply, z3.BoolRef], ...] = (("yes", positive), ("no", negative))
        invariants = []
        for answer, claim in claims:
            other = z3.Not(claim)
            if solver.check(other, *known.values()) == z3.unsat:
                invariants.append((answer, other))
        if len(invariants) != 1:
            return None
        answer, other = invariants[0]
        return _proof_support(solver, answer, other, known)

    def answers_after_lookup(
        self,
        replies: tuple[FactReply, ...],
        requested: tuple[int, ...],
        *,
        first: tuple[int, ...] = (),
    ) -> tuple[BinaryReply, ...]:
        fields, positive, negative, known = self._compile_outcomes(replies)
        return _answers_after_lookup(fields, positive, negative, known, requested, first=first)

    def records_cover(
        self,
        replies: tuple[FactReply, ...],
        first: tuple[int, ...],
        successors: tuple[tuple[int, ...], ...] = (),
    ) -> bool:
        fields, positive, negative, known = self._compile_outcomes(replies)
        return _records_cover(fields, positive, negative, known, first, successors)

    def find_unresolved(self, replies: tuple[FactReply, ...]) -> UnresolvedDirections | None:
        fields, positive, negative, known = self._compile_outcomes(replies)
        solver = z3.Solver(ctx=positive.ctx)
        completions = [
            _completion(solver.model(), fields)
            if solver.check(claim, *known.values()) == z3.sat
            else None
            for claim in (positive, negative)
        ]
        pivotal = _pivotal_fields(solver, fields, known, (positive, negative))
        if not pivotal:
            return None
        return UnresolvedDirections(pivotal, completions[0], completions[1])
