from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum
from fractions import Fraction
from types import MappingProxyType
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, computed_field, field_serializer, model_validator

from app.solvers.cvc5_runner import SecondarySolverRecheck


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
    model_config = ConfigDict(extra="forbid", frozen=True)
    sufficient_rule_ids: tuple[str, ...] = ()
    supports_conclusion: Mapping[str, Any] | None = None
    refutes_conclusion: Mapping[str, Any] | None = None
    solver_statuses: Mapping[str, str] = Field(default_factory=dict)
    secondary_solver_recheck: SecondarySolverRecheck | None = None
    suspect_rule_ids: tuple[str, ...] = ()
    # Why each id in suspect_rule_ids didn't fire in the SAT counterexample
    # model (e.g. "guard evaluated FALSE", "premise/antecedent evaluated
    # FALSE"). Populated alongside suspect_rule_ids by
    # verification._find_suspect_rules; empty whenever suspect_rule_ids is.
    suspect_rule_reasons: Mapping[str, str] = Field(default_factory=dict)
    note: str | None = None

    @model_validator(mode="after")
    def freeze_mappings(self) -> Evidence:
        object.__setattr__(
            self,
            "supports_conclusion",
            None
            if self.supports_conclusion is None
            else MappingProxyType(dict(self.supports_conclusion)),
        )
        object.__setattr__(
            self,
            "refutes_conclusion",
            None
            if self.refutes_conclusion is None
            else MappingProxyType(dict(self.refutes_conclusion)),
        )
        object.__setattr__(self, "solver_statuses", MappingProxyType(dict(self.solver_statuses)))
        object.__setattr__(
            self, "suspect_rule_reasons", MappingProxyType(dict(self.suspect_rule_reasons))
        )
        return self

    @field_serializer("supports_conclusion", "refutes_conclusion")
    def serialize_assignment(self, value: Mapping[str, Any] | None) -> dict[str, Any] | None:
        if value is None:
            return None
        return {
            key: (f"{item.numerator}/{item.denominator}" if isinstance(item, Fraction) else item)
            for key, item in value.items()
        }

    @field_serializer("solver_statuses", "suspect_rule_reasons")
    def serialize_statuses(self, value: Mapping[str, str]) -> dict[str, str]:
        return dict(value)


class VerificationResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    finding: Finding
    claim_id: str
    policy_model_id: str
    policy_semantic_hash: str
    evidence: Evidence
    # Legacy compatibility flag: evidence was rechecked, not source translation.
    independently_validated: bool

    @computed_field
    @property
    def validation_scope(self) -> str:
        if not self.independently_validated:
            return "not_validated"
        if self.finding == Finding.SATISFIABLE_BUT_NOT_ENTAILED:
            return "independent_ast_witness_evaluation"
        if self.evidence.secondary_solver_recheck is not None:
            return "solver_core_replay_with_secondary_solver_result"
        return "same_compiler_same_solver_core_replay"

    error: str | None = None
