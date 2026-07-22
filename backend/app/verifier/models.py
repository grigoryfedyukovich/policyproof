from __future__ import annotations

from enum import StrEnum
from fractions import Fraction
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_serializer


class Finding(StrEnum):
    VALID = "VALID"
    INVALID = "INVALID"
    SATISFIABLE_BUT_NOT_ENTAILED = "SATISFIABLE_BUT_NOT_ENTAILED"
    IMPOSSIBLE_PREMISES = "IMPOSSIBLE_PREMISES"
    TRANSLATION_AMBIGUOUS = "TRANSLATION_AMBIGUOUS"
    NO_TRANSLATION = "NO_TRANSLATION"
    TOO_COMPLEX = "TOO_COMPLEX"
    SOLVER_UNKNOWN = "SOLVER_UNKNOWN"
    POLICY_MODEL_INVALID = "POLICY_MODEL_INVALID"
    INTERNAL_VALIDATION_ERROR = "INTERNAL_VALIDATION_ERROR"


class Evidence(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sufficient_rule_ids: list[str] = Field(default_factory=list)
    supports_conclusion: dict[str, Any] | None = None
    refutes_conclusion: dict[str, Any] | None = None
    solver_statuses: dict[str, str] = Field(default_factory=dict)
    note: str | None = None

    @field_serializer("supports_conclusion", "refutes_conclusion")
    def serialize_assignment(self, value: dict[str, Any] | None) -> dict[str, Any] | None:
        if value is None:
            return None
        return {
            key: (f"{item.numerator}/{item.denominator}" if isinstance(item, Fraction) else item)
            for key, item in value.items()
        }


class VerificationResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    finding: Finding
    claim_id: str
    policy_model_id: str
    policy_semantic_hash: str
    evidence: Evidence
    independently_validated: bool
    error: str | None = None
