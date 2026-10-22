"""Classify target availability without guessing a natural-language claim."""

from enum import StrEnum

from pydantic import BaseModel, ConfigDict

from app.dsl.ast import Expr


class TargetStatus(StrEnum):
    MATCHED = "MATCHED"
    DIAGNOSTIC_ONLY = "DIAGNOSTIC_ONLY"
    NO_TARGET = "NO_TARGET"
    UNSUPPORTED_QUESTION_FORM = "UNSUPPORTED_QUESTION_FORM"


class TargetResolution(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    status: TargetStatus
    verifier_eligible: bool
    reason: str


def resolve_target(*, conclusion: Expr, matched: bool, question_kind: str,
                   audit_ok: bool) -> TargetResolution:
    """An unmatched literal is a transport placeholder, never a solver query.

    Explicitly matched constants retain the existing verifier semantics. A
    meaningful candidate rejected by a translation audit remains diagnostic.
    OTHER is a translator classification, not an English-language heuristic.
    """
    if not matched and conclusion.op.value == "bool":
        status = (TargetStatus.UNSUPPORTED_QUESTION_FORM if question_kind == "OTHER"
                  else TargetStatus.NO_TARGET)
        return TargetResolution(status=status, verifier_eligible=False,
                                reason="Unmatched constant has no question target; verifier skipped")
    if not matched or not audit_ok:
        return TargetResolution(status=TargetStatus.DIAGNOSTIC_ONLY, verifier_eligible=True,
                                reason="Typed candidate retained for diagnostics; release remains gated")
    return TargetResolution(status=TargetStatus.MATCHED, verifier_eligible=True,
                            reason="Matched typed candidate available for verification")
