"""Group syntactic reconstructions by their finite-domain behavior before scoring."""

from __future__ import annotations

from dataclasses import dataclass

import z3
from app.dsl.ast import Expr

from .syntax_recovery import closing_insertions, conditional, tokens
from .witness import Domain


@dataclass(frozen=True)
class Behavior:
    truth: tuple[bool, ...]
    expression: Expr
    offsets: tuple[int, ...]


@dataclass(frozen=True)
class Reconstruction:
    status: str
    assumption: str
    behavior: tuple[Behavior, ...] = ()
    rejected_offsets: tuple[tuple[int, str], ...] = ()
    distinguishing: tuple[dict, ...] = ()
    reason: str | None = None

    @property
    def expression(self):
        return self.behavior[0].expression if self.status == "unique_behavior" else None

    @property
    def consensus(self):
        return tuple(
            values[0] if all(value == values[0] for value in values) else None
            for values in zip(*(row.truth for row in self.behavior), strict=True)
        )


def compiled_table(domain: Domain, expr: Expr) -> tuple[bool, ...]:
    term = domain.term(expr)
    result = []
    for facts in domain.rows:
        values = tuple(
            (var, z3.BoolVal(facts[key]) if domain.fields[key] is bool else z3.IntVal(facts[key]))
            for key, var in domain.variables.items()
        )
        answer = z3.simplify(z3.substitute(term, *values))
        if not (z3.is_true(answer) or z3.is_false(answer)):
            raise RuntimeError("compiled Boolean decision did not reduce on a complete input")
        result.append(z3.is_true(answer))
    return tuple(result)


def recover(text, domain: Domain) -> Reconstruction:
    """Choose only a unique admissible behavior. No scoring reference is accepted."""
    try:
        if {token[0] for token in tokens(text)} & {"if", "then", "else"}:
            tree = conditional(text, domain.fields)
            interpreter = tuple(tree.branch_value(row) for row in domain.rows)
            if interpreter != domain.table(tree.lowered) or interpreter != compiled_table(
                domain, tree.lowered
            ):
                raise RuntimeError("conditional lowering does not replay in both interpreters")
            return Reconstruction(
                "unique_behavior",
                "explicit_boolean_conditional",
                (Behavior(interpreter, tree.lowered, ()),),
            )

        groups = {}
        rejected = []
        for attempt in closing_insertions(text, domain.fields):
            if attempt.expression is None:
                rejected.append((attempt.offset, attempt.error or "invalid"))
                continue
            truth = domain.table(attempt.expression)
            if truth not in groups:
                groups[truth] = (attempt.expression, [])
            groups[truth][1].append(attempt.offset)

        behaviors = tuple(
            Behavior(truth, expr, tuple(offsets))
            for truth, (expr, offsets) in sorted(groups.items())
        )
        if not behaviors:
            return Reconstruction(
                "unresolved",
                "one_closing_parenthesis",
                rejected_offsets=tuple(rejected),
                reason="no admissible typed insertion",
            )
        if len(behaviors) == 1:
            return Reconstruction(
                "unique_behavior", "one_closing_parenthesis", behaviors, tuple(rejected)
            )
        distinguishing = []
        base = behaviors[0].expression
        for index, value in enumerate(behaviors[1:], 1):
            detail = domain.compare(base, value.expression)
            if detail["status"] == "equivalent":
                raise RuntimeError("domain solver and parse-led decision vectors disagree")
            distinguishing.append({"group": index, **detail})
        return Reconstruction(
            "ambiguous",
            "one_closing_parenthesis",
            behaviors,
            tuple(rejected),
            tuple(distinguishing),
        )
    except (ValueError, SyntaxError, RecursionError) as error:
        return Reconstruction("unresolved", "unsupported_syntax", reason=str(error))
