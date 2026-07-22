from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

SKILL_CORPUS_VERSION = "0.1"
SKILL_GENERATOR_VERSION = "policyproof-0.11.0"
SKILL_TRANSLATOR_IDS = ("translator_a", "translator_b", "translator_c")


class SkillRuleKind(StrEnum):
    ACTION_REQUIRES_PRIOR_EVENT = "action_requires_prior_event"
    ACTION_REQUIRES_CONTEXT_FACT = "action_requires_context_fact"
    ACTION_FORBIDDEN = "action_forbidden"
    ACTION_REQUIRES_TOOL = "action_requires_tool"
    TOOL_FORBIDDEN_FOR_ACTION = "tool_forbidden_for_action"
    EVENT_REQUIRES_FOLLOWUP_EVENT = "event_requires_followup_event"
    ARTIFACT_REQUIRES_PROPERTY = "artifact_requires_property"
    ARTIFACT_REQUIRES_VALIDATION = "artifact_requires_validation"
    ARTIFACT_REQUIRES_HANDOFF = "artifact_requires_handoff"
    EVENT_MUST_PRECEDE = "event_must_precede"
    EVENT_MUST_FOLLOW = "event_must_follow"
    CONFIRMATION_REQUIRED = "confirmation_required"
    PATH_MUST_BE_WITHIN_SCOPE = "path_must_be_within_scope"
    SECRET_MUST_NOT_BE_PERSISTED = "secret_must_not_be_persisted"
    RETRY_LIMIT = "retry_limit"
    FAILURE_REQUIRES_STOP = "failure_requires_stop"
    UNKNOWN_REQUIRES_ABSTENTION = "unknown_requires_abstention"
    RESULT_REQUIRES_DISCLOSURE = "result_requires_disclosure"
    CHECKPOINT_REQUIRES_CHECKS = "checkpoint_requires_checks"
    PUBLICATION_REQUIRES_APPROVAL = "publication_requires_approval"


class SkillTraceScenario(StrEnum):
    COMPLIANT = "COMPLIANT"
    DIRECT_VIOLATION = "DIRECT_VIOLATION"
    MISSING_EVIDENCE = "MISSING_EVIDENCE"
    AMBIGUOUS_CAPTURE = "AMBIGUOUS_CAPTURE"
    BOUNDARY = "BOUNDARY"


class SkillVerificationFinding(StrEnum):
    COMPLIANT = "COMPLIANT"
    NON_COMPLIANT = "NON_COMPLIANT"
    INCOMPLETE_EVIDENCE = "INCOMPLETE_EVIDENCE"
    TRACE_AMBIGUOUS = "TRACE_AMBIGUOUS"
    TRACE_INTEGRITY_ERROR = "TRACE_INTEGRITY_ERROR"
    INTERNAL_VALIDATION_ERROR = "INTERNAL_VALIDATION_ERROR"


class SkillTranslationVariant(StrEnum):
    CANONICAL = "CANONICAL"
    EQUIVALENT_REORDERED = "EQUIVALENT_REORDERED"
    EQUIVALENT_PARAPHRASE = "EQUIVALENT_PARAPHRASE"
    OPPOSITE_OBLIGATION = "OPPOSITE_OBLIGATION"
    DECLARED_AMBIGUITY = "DECLARED_AMBIGUITY"
    MISSING_SOURCE_REF = "MISSING_SOURCE_REF"
    UNKNOWN_RULE_KIND = "UNKNOWN_RULE_KIND"
    EXTRA_FIELD = "EXTRA_FIELD"
    MALFORMED_JSON = "MALFORMED_JSON"


class SkillTranslationExpectation(StrEnum):
    ACCEPTED = "ACCEPTED"
    REJECTED = "REJECTED"


class SkillSemanticGroup(StrEnum):
    CANONICAL = "CANONICAL"
    OPPOSITE = "OPPOSITE"
    ABSTAIN = "ABSTAIN"
    INVALID = "INVALID"


class SkillSourceRef(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    file: str = Field(min_length=1)
    start: int = Field(ge=0)
    end: int = Field(gt=0)

    @model_validator(mode="after")
    def validate_range(self) -> SkillSourceRef:
        if self.end <= self.start:
            raise ValueError("source end must be greater than start")
        return self


class SkillRule(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    rule_id: str = Field(pattern=r"^[a-z0-9][a-z0-9_\-]*$")
    kind: SkillRuleKind
    instruction: str = Field(min_length=1)
    args: dict[str, Any]
    source_refs: tuple[SkillSourceRef, ...] = Field(min_length=1)


class SkillPackageRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    corpus_version: str = SKILL_CORPUS_VERSION
    package_id: str = Field(pattern=r"^[a-z0-9][a-z0-9_\-]*$")
    domain_id: str = Field(pattern=r"^[a-z0-9][a-z0-9_\-]*$")
    title: str = Field(min_length=1)
    version: str
    entrypoint: str = "SKILL.md"
    content_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    rules: tuple[SkillRule, ...] = Field(min_length=1)
    tags: tuple[str, ...] = ()

    @model_validator(mode="after")
    def unique_rules(self) -> SkillPackageRecord:
        rule_ids = [item.rule_id for item in self.rules]
        if len(rule_ids) != len(set(rule_ids)):
            raise ValueError("package rule IDs must be unique")
        return self


class SkillEvent(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    event_id: str
    sequence: int = Field(ge=1)
    event_type: str = Field(min_length=1)
    status: str = "SUCCEEDED"
    started_at: datetime
    finished_at: datetime
    tool_id: str | None = None
    path_scope: str | None = None
    artifact_type: str | None = None
    subject: str | None = None
    properties: tuple[str, ...] = ()
    previous_event_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    event_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def validate_times(self) -> SkillEvent:
        if self.finished_at < self.started_at:
            raise ValueError("event finish must not precede start")
        return self


class SkillTraceCase(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    corpus_version: str = SKILL_CORPUS_VERSION
    trace_id: str
    package_id: str
    scenario: SkillTraceScenario
    target_rule_id: str
    capture_complete: bool
    events: tuple[SkillEvent, ...] = Field(min_length=1)
    expected_finding: SkillVerificationFinding
    expected_violation_rule_ids: tuple[str, ...] = ()
    expected_missing_evidence: tuple[str, ...] = ()
    trace_content_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    tags: tuple[str, ...] = ()

    @model_validator(mode="after")
    def validate_trace_expectation(self) -> SkillTraceCase:
        sequences = [item.sequence for item in self.events]
        if sequences != list(range(1, len(self.events) + 1)):
            raise ValueError("trace event sequences must be contiguous from one")
        if self.expected_finding == SkillVerificationFinding.NON_COMPLIANT:
            if not self.expected_violation_rule_ids:
                raise ValueError("non-compliant traces require a violation rule")
        elif self.expected_violation_rule_ids:
            raise ValueError("only non-compliant traces may declare violation rules")
        if self.expected_finding == SkillVerificationFinding.INCOMPLETE_EVIDENCE:
            if not self.expected_missing_evidence:
                raise ValueError("incomplete traces require missing evidence")
        return self


class SkillRuleProposal(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    rule_id: str
    kind: SkillRuleKind
    args: dict[str, Any]
    source_refs: tuple[SkillSourceRef, ...] = Field(min_length=1)
    negated: bool = False


class SkillAmbiguity(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    ambiguity_id: str
    description: str = Field(min_length=1)
    source_refs: tuple[SkillSourceRef, ...] = Field(min_length=1)


class SkillUnsupportedFragment(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    fragment_id: str
    description: str = Field(min_length=1)
    source_refs: tuple[SkillSourceRef, ...] = Field(min_length=1)


class SkillTranslationEnvelope(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    schema_version: str = "1.0"
    package_id: str
    package_content_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    trace_id: str
    translator_id: str
    rules: tuple[SkillRuleProposal, ...] = ()
    ambiguities: tuple[SkillAmbiguity, ...] = ()
    unsupported_fragments: tuple[SkillUnsupportedFragment, ...] = ()

    @model_validator(mode="after")
    def require_content(self) -> SkillTranslationEnvelope:
        if not (self.rules or self.ambiguities or self.unsupported_fragments):
            raise ValueError("translation envelope must contain a rule, ambiguity, or fragment")
        return self


class SkillTranslatorOutput(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    corpus_version: str = SKILL_CORPUS_VERSION
    output_id: str
    trace_id: str
    package_id: str
    translator_id: str
    variant: SkillTranslationVariant
    expected_intake: SkillTranslationExpectation
    expected_semantic_group: SkillSemanticGroup
    expected_error_contains: str | None = None
    payload: dict[str, Any] | None = None
    raw_text: str | None = None

    @model_validator(mode="after")
    def exactly_one_representation(self) -> SkillTranslatorOutput:
        if (self.payload is None) == (self.raw_text is None):
            raise ValueError("exactly one of payload or raw_text is required")
        if (
            self.expected_intake == SkillTranslationExpectation.ACCEPTED
            and self.raw_text is not None
        ):
            raise ValueError("accepted outputs require structured payloads")
        return self

    def as_raw_output(self) -> str:
        if self.raw_text is not None:
            return self.raw_text
        import json

        assert self.payload is not None
        return json.dumps(self.payload, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


class SkillDeterministicTest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    corpus_version: str = SKILL_CORPUS_VERSION
    test_id: str
    trace_id: str
    package_id: str
    target_rule_id: str
    expected_finding: SkillVerificationFinding
    scenario: SkillTraceScenario
    tags: tuple[str, ...] = ()


class SkillCorpusFile(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    record_type: str
    relative_path: str
    record_count: int = Field(ge=0)
    byte_count: int = Field(ge=0)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class SkillCorpusManifest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    corpus_version: str = SKILL_CORPUS_VERSION
    generator_version: str = SKILL_GENERATOR_VERSION
    seed: int
    package_count: int
    trace_count: int
    translator_output_count: int
    deterministic_test_count: int
    translator_count: int
    counts_by_domain: dict[str, int]
    counts_by_scenario: dict[str, int]
    counts_by_finding: dict[str, int]
    counts_by_rule_kind: dict[str, int]
    counts_by_output_variant: dict[str, int]
    counts_by_intake_expectation: dict[str, int]
    files: tuple[SkillCorpusFile, ...]


class SkillRegressionReport(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    corpus_version: str
    selected_tests: int
    checked_outputs: int
    findings: dict[str, int]
    intake_results: dict[str, int]
    passed: bool
    failures: tuple[str, ...] = ()
