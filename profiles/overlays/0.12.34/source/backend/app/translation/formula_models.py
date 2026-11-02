"""Shared executable formula reply schema for conversion and refinement."""

from typing import Literal

from pydantic import Field

from app.dsl.ast import Expr
from app.translation.decision import Citation, Record


class FormulaSymbol(Record):
    symbol_id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    sort: Literal["Bool", "Int", "Real"] = "Bool"
    description: str = Field(min_length=1)
    role: Literal["fact", "derived", "decision"] = "fact"


class FormulaRule(Record):
    rule_id: str = Field(min_length=1)
    assertion: Expr
    evidence: tuple[Citation, ...] = ()


class FormulaReply(Record):
    declarations: tuple[FormulaSymbol, ...] = Field(min_length=1)
    rules: tuple[FormulaRule, ...] = ()
    premise: Expr
    query: Expr
    outputs: tuple[str, ...] = ()
    premise_evidence: tuple[Citation, ...] = ()
    question_evidence: tuple[Citation, ...] = ()
    interpretation: str = Field(min_length=1)
    uncertainties: tuple[str, ...] = ()
