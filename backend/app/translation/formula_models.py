"""Shared executable formula reply schema.

This module is intentionally lightweight: parsing a prospective model reply or a
neutral dispatch skeleton must not import the solver stack.  Solver execution is
a later concern.  The schema is the native source of truth for formula authoring
surfaces; benchmark controllers should import it rather than maintain copies.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.dsl.ast import Expr


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Citation(Record):
    start: int = Field(ge=0)
    end: int = Field(gt=0)
    quote: str = Field(min_length=1)

    def check(self, text: str) -> None:
        """Retain the native citation API used by historical repair collectors."""
        if not 0 <= self.start < self.end <= len(text) or text[self.start : self.end] != self.quote:
            raise ValueError("citation does not match its bound input")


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
