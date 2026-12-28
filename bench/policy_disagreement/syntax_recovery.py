"""Enumerate bounded repairs of archived expression syntax without executing it."""

from __future__ import annotations

import io
import tokenize
from dataclasses import dataclass

from app.compiler.evaluator import evaluate
from app.dsl.ast import Expr, ExprOp

from bench.policy_authoring_feedback.logic import formula

IGNORED = {tokenize.NEWLINE, tokenize.NL, tokenize.INDENT, tokenize.DEDENT, tokenize.ENDMARKER}
PLACEHOLDER = "__r7_conditional"


@dataclass(frozen=True)
class Insertion:
    offset: int
    text: str
    expression: Expr | None
    error: str | None = None


@dataclass(frozen=True)
class Conditional:
    condition: Expr
    affirmative: Expr
    negative: Expr
    context: Expr
    lowered: Expr
    span: tuple[int, int]

    def branch_value(self, facts):
        """Interpret the original conditional through direct branch selection."""
        branch = self.affirmative if evaluate(self.condition, facts) else self.negative
        return evaluate(self.context, dict(facts) | {PLACEHOLDER: evaluate(branch, facts)})


def tokens(text):
    if not isinstance(text, str) or not text.strip() or len(text) > 2000:
        raise ValueError("expression must be nonempty text within the registered limit")
    lines = text.splitlines(keepends=True)
    offsets = [0]
    for line in lines:
        offsets.append(offsets[-1] + len(line))

    def absolute(location):
        line, column = location
        return offsets[line - 1] + column

    out = []
    try:
        for item in tokenize.generate_tokens(io.StringIO(text).readline):
            if item.type in IGNORED:
                continue
            if item.type in (tokenize.COMMENT, tokenize.STRING, tokenize.ERRORTOKEN):
                raise ValueError("unsupported expression token in recovery")
            out.append((item.string, absolute(item.start), absolute(item.end)))
    except tokenize.TokenError as error:
        if "eof in multi-line statement" not in str(error.args[0]).casefold():
            raise ValueError("unsupported tokenization failure") from error
    return out


def closing_insertions(text, fields):
    """Try one close at each token boundary while preserving all existing bytes."""
    lexical = tokens(text)
    depth = 0
    for word, _, _ in lexical:
        depth += (word == "(") - (word == ")")
        if depth < 0:
            raise ValueError("single closing insertion cannot repair a surplus closer")
    if depth != 1:
        raise ValueError("recovery requires exactly one unmatched opening parenthesis")
    try:
        formula(text, fields)
    except ValueError:
        pass
    else:
        raise ValueError("an executable original is outside syntax recovery")
    boundaries = sorted(
        {position for _, start, end in lexical for position in (start, end)} | {len(text)}
    )
    for offset in boundaries:
        revised = text[:offset] + ")" + text[offset:]
        try:
            parsed = formula(revised, fields)
        except ValueError as error:
            yield Insertion(offset, revised, None, str(error))
        else:
            yield Insertion(offset, revised, parsed)


def _replace(node, replacement):
    if node.op == ExprOp.REF and node.symbol_id == PLACEHOLDER:
        return replacement
    change = {}
    for key in ("arg", "left", "right", "antecedent", "consequent"):
        child = getattr(node, key)
        if child is not None:
            change[key] = _replace(child, replacement)
    if node.args:
        change["args"] = tuple(_replace(child, replacement) for child in node.args)
    return node.model_copy(update=change)


def conditional(text, fields):
    """Lower one complete 'if … then … else …' Boolean subexpression."""
    if PLACEHOLDER in fields:
        raise ValueError("the temporary conditional identifier is reserved")
    lexical = tokens(text)
    words = [item[0] for item in lexical]
    if PLACEHOLDER in words or any(words.count(word) != 1 for word in ("if", "then", "else")):
        raise ValueError("expected one unambiguous conditional")
    start, mid, otherwise = (words.index(word) for word in ("if", "then", "else"))
    if not start < mid < otherwise:
        raise ValueError("conditional delimiters are out of order")
    wrapped = start > 0
    if wrapped and words[start - 1] != "(":
        raise ValueError("an embedded conditional must have an explicit enclosing group")
    depth = 0
    close = len(words)
    for index in range(start + 1, len(words)):
        word = words[index]
        if word in ("then", "else") and depth != 0:
            raise ValueError("conditional delimiters cross grouping boundaries")
        if word == ")" and depth == 0:
            if not wrapped:
                raise ValueError("unexpected conditional closer")
            close = index
            break
        depth += (word == "(") - (word == ")")
    if depth or (wrapped and close == len(words)) or otherwise >= close:
        raise ValueError("conditional branches have unsupported boundaries")
    start_char = lexical[start - 1 if wrapped else start][1]
    end_char = lexical[close][2] if wrapped else len(text)
    e_start = lexical[close][1] if wrapped else len(text)
    condition = formula(text[lexical[start][2] : lexical[mid][1]], fields)
    affirmative = formula(text[lexical[mid][2] : lexical[otherwise][1]], fields)
    negative = formula(text[lexical[otherwise][2] : e_start], fields)
    context = formula(
        text[:start_char] + PLACEHOLDER + text[end_char:], dict(fields) | {PLACEHOLDER: bool}
    )
    yes = Expr(op=ExprOp.AND, args=(condition, affirmative))
    no = Expr(op=ExprOp.AND, args=(Expr(op=ExprOp.NOT, arg=condition), negative))
    return Conditional(
        condition,
        affirmative,
        negative,
        context,
        _replace(context, Expr(op=ExprOp.OR, args=(yes, no))),
        (start_char, end_char),
    )
