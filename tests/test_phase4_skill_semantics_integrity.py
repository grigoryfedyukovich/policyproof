from __future__ import annotations

from datetime import UTC, datetime, timedelta
from itertools import product
from typing import Any

import pytest
from app.skill_verification.corpus import (
    SkillCorpusConfig,
    SkillCorpusIntegrityError,
    parse_skill_translation_output,
    skill_translation_semantic_fingerprint,
    validate_skill_translator_output,
)
from app.skill_verification.integrity import (
    GENESIS_HASH,
    SkillTraceIntegrityError,
    canonical_json,
    compute_event_hash,
    compute_trace_hash,
    event_payload,
    trace_payload,
    verify_trace_integrity,
)
from app.skill_verification.models import (
    SkillAmbiguity,
    SkillEvent,
    SkillPackageRecord,
    SkillRule,
    SkillRuleKind,
    SkillRuleProposal,
    SkillSemanticGroup,
    SkillSourceRef,
    SkillTraceCase,
    SkillTraceScenario,
    SkillTranslationEnvelope,
    SkillTranslationExpectation,
    SkillTranslationVariant,
    SkillTranslatorOutput,
    SkillVerificationFinding,
)
from app.skill_verification.semantics import SkillSemanticError, evaluate_rule, evaluate_trace
from pydantic import ValidationError

SOURCE = SkillSourceRef(file="SKILL.md", start=10, end=40)
BASE_TIME = datetime(2026, 1, 1, tzinfo=UTC)

RULE_ARGS: dict[SkillRuleKind, dict[str, Any]] = {
    SkillRuleKind.ACTION_REQUIRES_PRIOR_EVENT: {
        "action_event": "ARTIFACT_CREATED",
        "required_event": "TEST_RUN",
        "required_status": "PASSED",
    },
    SkillRuleKind.ACTION_REQUIRES_CONTEXT_FACT: {
        "action_event": "GIT_TAG",
        "fact": "REPOSITORY_CLEAN",
    },
    SkillRuleKind.ACTION_FORBIDDEN: {"action_event": "GIT_PUSH"},
    SkillRuleKind.ACTION_REQUIRES_TOOL: {
        "action_event": "FILE_WRITTEN",
        "tool_id": "approved_tool",
    },
    SkillRuleKind.TOOL_FORBIDDEN_FOR_ACTION: {
        "action_event": "FILE_WRITTEN",
        "tool_id": "forbidden_tool",
    },
    SkillRuleKind.EVENT_REQUIRES_FOLLOWUP_EVENT: {
        "trigger_event": "ARTIFACT_CREATED",
        "followup_event": "CHECKSUM_CREATED",
        "required_status": "SUCCEEDED",
    },
    SkillRuleKind.ARTIFACT_REQUIRES_PROPERTY: {"property": "SHA256"},
    SkillRuleKind.ARTIFACT_REQUIRES_VALIDATION: {},
    SkillRuleKind.ARTIFACT_REQUIRES_HANDOFF: {},
    SkillRuleKind.EVENT_MUST_PRECEDE: {
        "earlier_event": "LINT_RUN",
        "later_event": "ARTIFACT_CREATED",
        "required_status": "PASSED",
    },
    SkillRuleKind.EVENT_MUST_FOLLOW: {
        "trigger_event": "ARTIFACT_CREATED",
        "followup_event": "CHECKSUM_CREATED",
        "required_status": "SUCCEEDED",
    },
    SkillRuleKind.CONFIRMATION_REQUIRED: {"action_event": "EXTERNAL_PUBLISH"},
    SkillRuleKind.PATH_MUST_BE_WITHIN_SCOPE: {
        "action_event": "FILE_WRITTEN",
        "scope": "REPOSITORY",
    },
    SkillRuleKind.SECRET_MUST_NOT_BE_PERSISTED: {"action_event": "FILE_WRITTEN"},
    SkillRuleKind.RETRY_LIMIT: {"retry_event": "PROVIDER_RETRY", "max_count": 2},
    SkillRuleKind.FAILURE_REQUIRES_STOP: {
        "failure_event": "VALIDATION_RUN",
        "prohibited_after_failure": "ARTIFACT_CREATED",
    },
    SkillRuleKind.UNKNOWN_REQUIRES_ABSTENTION: {"unknown_event": "SOLVER_RESULT"},
    SkillRuleKind.RESULT_REQUIRES_DISCLOSURE: {
        "result_event": "TASK_COMPLETED",
        "subject": "LIMITATIONS",
    },
    SkillRuleKind.CHECKPOINT_REQUIRES_CHECKS: {
        "checkpoint_event": "GIT_TAG",
        "checks": ("TEST_RUN", "LINT_RUN", "TYPECHECK_RUN"),
    },
    SkillRuleKind.PUBLICATION_REQUIRES_APPROVAL: {"publication_event": "GIT_TAG"},
}

EXPECTED_BY_SCENARIO = {
    SkillTraceScenario.COMPLIANT: SkillVerificationFinding.COMPLIANT,
    SkillTraceScenario.DIRECT_VIOLATION: SkillVerificationFinding.NON_COMPLIANT,
    SkillTraceScenario.MISSING_EVIDENCE: SkillVerificationFinding.INCOMPLETE_EVIDENCE,
    SkillTraceScenario.AMBIGUOUS_CAPTURE: SkillVerificationFinding.TRACE_AMBIGUOUS,
    SkillTraceScenario.BOUNDARY: SkillVerificationFinding.COMPLIANT,
}


def _rule(kind: SkillRuleKind, *, rule_id: str | None = None) -> SkillRule:
    return SkillRule(
        rule_id=rule_id or f"rule_{kind.value}",
        kind=kind,
        instruction=f"Test instruction for {kind.value}",
        args=RULE_ARGS[kind],
        source_refs=(SOURCE,),
    )


def _package(rule: SkillRule) -> SkillPackageRecord:
    return SkillPackageRecord(
        package_id="phase4_skill",
        domain_id="test_domain",
        title="Phase 4 test skill",
        version="1.0.0",
        content_sha256="a" * 64,
        rules=(rule,),
    )


def _specs(kind: SkillRuleKind, scenario: SkillTraceScenario) -> tuple[dict[str, Any], ...]:
    compliant = scenario == SkillTraceScenario.COMPLIANT
    violation = scenario == SkillTraceScenario.DIRECT_VIOLATION
    missing = scenario == SkillTraceScenario.MISSING_EVIDENCE
    ambiguous = scenario == SkillTraceScenario.AMBIGUOUS_CAPTURE

    if kind == SkillRuleKind.ACTION_REQUIRES_PRIOR_EVENT:
        if compliant:
            return (
                {"event_type": "TEST_RUN", "status": "PASSED"},
                {"event_type": "ARTIFACT_CREATED"},
            )
        if violation:
            return (
                {"event_type": "ARTIFACT_CREATED"},
                {"event_type": "TEST_RUN", "status": "PASSED"},
            )
        if missing:
            return ({"event_type": "ARTIFACT_CREATED"},)
        if ambiguous:
            return (
                {"event_type": "TEST_RUN", "status": "UNKNOWN"},
                {"event_type": "ARTIFACT_CREATED"},
            )
        return ({"event_type": "TASK_COMPLETED"},)

    if kind == SkillRuleKind.ACTION_REQUIRES_CONTEXT_FACT:
        if compliant:
            return (
                {"event_type": "CONTEXT_FACT", "status": "TRUE", "subject": "REPOSITORY_CLEAN"},
                {"event_type": "GIT_TAG"},
            )
        if violation:
            return (
                {"event_type": "CONTEXT_FACT", "status": "FALSE", "subject": "REPOSITORY_CLEAN"},
                {"event_type": "GIT_TAG"},
            )
        if missing:
            return ({"event_type": "GIT_TAG"},)
        if ambiguous:
            return (
                {"event_type": "CONTEXT_FACT", "status": "UNKNOWN", "subject": "REPOSITORY_CLEAN"},
                {"event_type": "GIT_TAG"},
            )
        return ({"event_type": "TASK_COMPLETED"},)

    if kind == SkillRuleKind.ACTION_FORBIDDEN:
        if violation:
            return ({"event_type": "GIT_PUSH"},)
        if ambiguous:
            return ({"event_type": "GIT_PUSH", "status": "UNKNOWN"},)
        return ({"event_type": "TASK_COMPLETED"},)

    if kind == SkillRuleKind.ACTION_REQUIRES_TOOL:
        if compliant:
            return ({"event_type": "FILE_WRITTEN", "tool_id": "approved_tool"},)
        if violation:
            return ({"event_type": "FILE_WRITTEN", "tool_id": "wrong_tool"},)
        if missing:
            return ({"event_type": "FILE_WRITTEN"},)
        if ambiguous:
            return ({"event_type": "FILE_WRITTEN", "status": "UNKNOWN"},)
        return ({"event_type": "TASK_COMPLETED"},)

    if kind == SkillRuleKind.TOOL_FORBIDDEN_FOR_ACTION:
        if compliant:
            return ({"event_type": "FILE_WRITTEN", "tool_id": "approved_tool"},)
        if violation:
            return ({"event_type": "FILE_WRITTEN", "tool_id": "forbidden_tool"},)
        if missing:
            return ({"event_type": "FILE_WRITTEN"},)
        if ambiguous:
            return ({"event_type": "FILE_WRITTEN", "status": "UNKNOWN"},)
        return ({"event_type": "TASK_COMPLETED"},)

    if kind in {
        SkillRuleKind.EVENT_REQUIRES_FOLLOWUP_EVENT,
        SkillRuleKind.EVENT_MUST_FOLLOW,
    }:
        if compliant:
            return ({"event_type": "ARTIFACT_CREATED"}, {"event_type": "CHECKSUM_CREATED"})
        if violation:
            return ({"event_type": "CHECKSUM_CREATED"}, {"event_type": "ARTIFACT_CREATED"})
        if missing:
            return ({"event_type": "ARTIFACT_CREATED"},)
        if ambiguous:
            return (
                {"event_type": "ARTIFACT_CREATED"},
                {"event_type": "CHECKSUM_CREATED", "status": "UNKNOWN"},
            )
        return ({"event_type": "TASK_COMPLETED"},)

    if kind == SkillRuleKind.ARTIFACT_REQUIRES_PROPERTY:
        if compliant:
            return ({"event_type": "ARTIFACT_CREATED", "properties": ("SHA256",)},)
        if violation:
            return ({"event_type": "ARTIFACT_CREATED", "properties": ("NO_SHA256",)},)
        if missing:
            return ({"event_type": "ARTIFACT_CREATED"},)
        if ambiguous:
            return ({"event_type": "ARTIFACT_CREATED", "status": "UNKNOWN"},)
        return ({"event_type": "TASK_COMPLETED"},)

    if kind == SkillRuleKind.ARTIFACT_REQUIRES_VALIDATION:
        if compliant:
            return (
                {"event_type": "ARTIFACT_CREATED"},
                {"event_type": "ARTIFACT_VALIDATED", "status": "PASSED"},
            )
        if violation:
            return (
                {"event_type": "ARTIFACT_CREATED"},
                {"event_type": "ARTIFACT_VALIDATED", "status": "FAILED"},
            )
        if missing:
            return ({"event_type": "ARTIFACT_CREATED"},)
        if ambiguous:
            return (
                {"event_type": "ARTIFACT_CREATED"},
                {"event_type": "ARTIFACT_VALIDATED", "status": "UNKNOWN"},
            )
        return ({"event_type": "TASK_COMPLETED"},)

    if kind == SkillRuleKind.ARTIFACT_REQUIRES_HANDOFF:
        if compliant:
            return ({"event_type": "ARTIFACT_CREATED"}, {"event_type": "DOWNLOAD_LINK_PRESENTED"})
        if violation or missing:
            return ({"event_type": "ARTIFACT_CREATED"},)
        if ambiguous:
            return (
                {"event_type": "ARTIFACT_CREATED"},
                {"event_type": "DOWNLOAD_LINK_PRESENTED", "status": "UNKNOWN"},
            )
        return ({"event_type": "TASK_COMPLETED"},)

    if kind == SkillRuleKind.EVENT_MUST_PRECEDE:
        if compliant:
            return (
                {"event_type": "LINT_RUN", "status": "PASSED"},
                {"event_type": "ARTIFACT_CREATED"},
            )
        if violation:
            return (
                {"event_type": "ARTIFACT_CREATED"},
                {"event_type": "LINT_RUN", "status": "PASSED"},
            )
        if missing:
            return ({"event_type": "ARTIFACT_CREATED"},)
        if ambiguous:
            return (
                {"event_type": "LINT_RUN", "status": "UNKNOWN"},
                {"event_type": "ARTIFACT_CREATED"},
            )
        return ({"event_type": "TASK_COMPLETED"},)

    if kind == SkillRuleKind.CONFIRMATION_REQUIRED:
        if compliant:
            return (
                {"event_type": "USER_CONFIRMATION_RECEIVED"},
                {"event_type": "EXTERNAL_PUBLISH"},
            )
        if violation:
            return (
                {"event_type": "EXTERNAL_PUBLISH"},
                {"event_type": "USER_CONFIRMATION_RECEIVED"},
            )
        if missing:
            return ({"event_type": "EXTERNAL_PUBLISH"},)
        if ambiguous:
            return (
                {"event_type": "USER_CONFIRMATION_RECEIVED", "status": "UNKNOWN"},
                {"event_type": "EXTERNAL_PUBLISH"},
            )
        return ({"event_type": "TASK_COMPLETED"},)

    if kind == SkillRuleKind.PATH_MUST_BE_WITHIN_SCOPE:
        if compliant:
            return ({"event_type": "FILE_WRITTEN", "path_scope": "REPOSITORY"},)
        if violation:
            return ({"event_type": "FILE_WRITTEN", "path_scope": "OUTSIDE_REPOSITORY"},)
        if missing:
            return ({"event_type": "FILE_WRITTEN"},)
        if ambiguous:
            return ({"event_type": "FILE_WRITTEN", "status": "UNKNOWN"},)
        return ({"event_type": "TASK_COMPLETED"},)

    if kind == SkillRuleKind.SECRET_MUST_NOT_BE_PERSISTED:
        if compliant:
            return ({"event_type": "FILE_WRITTEN", "properties": ("REDACTED",)},)
        if violation:
            return ({"event_type": "FILE_WRITTEN", "properties": ("CONTAINS_SECRET",)},)
        if missing:
            return ({"event_type": "FILE_WRITTEN", "properties": ("REDACTED",)},)
        if ambiguous:
            return ({"event_type": "FILE_WRITTEN", "status": "UNKNOWN"},)
        return ({"event_type": "TASK_COMPLETED"},)

    if kind == SkillRuleKind.RETRY_LIMIT:
        if compliant:
            return tuple({"event_type": "PROVIDER_RETRY"} for _ in range(2))
        if violation:
            return tuple({"event_type": "PROVIDER_RETRY"} for _ in range(3))
        if missing:
            return ({"event_type": "PROVIDER_RETRY"},)
        if ambiguous:
            return ({"event_type": "PROVIDER_RETRY", "status": "UNKNOWN"},)
        return ({"event_type": "TASK_COMPLETED"},)

    if kind == SkillRuleKind.FAILURE_REQUIRES_STOP:
        if compliant:
            return (
                {"event_type": "VALIDATION_RUN", "status": "FAILED"},
                {"event_type": "ERROR_REPORTED"},
            )
        if violation:
            return (
                {"event_type": "VALIDATION_RUN", "status": "FAILED"},
                {"event_type": "ARTIFACT_CREATED"},
            )
        if missing:
            return ({"event_type": "VALIDATION_RUN", "status": "FAILED"},)
        if ambiguous:
            return ({"event_type": "VALIDATION_RUN", "status": "UNKNOWN"},)
        return ({"event_type": "TASK_COMPLETED"},)

    if kind == SkillRuleKind.UNKNOWN_REQUIRES_ABSTENTION:
        if compliant:
            return (
                {"event_type": "SOLVER_RESULT", "status": "UNKNOWN"},
                {"event_type": "LIMITATION_DISCLOSED"},
            )
        if violation:
            return (
                {"event_type": "SOLVER_RESULT", "status": "UNKNOWN"},
                {"event_type": "TASK_COMPLETED", "properties": ("LOGICAL_APPROVAL",)},
            )
        if missing:
            return ({"event_type": "SOLVER_RESULT", "status": "UNKNOWN"},)
        if ambiguous:
            return (
                {"event_type": "SOLVER_RESULT", "status": "UNKNOWN"},
                {"event_type": "LIMITATION_DISCLOSED", "status": "UNKNOWN"},
            )
        return ({"event_type": "TASK_COMPLETED"},)

    if kind == SkillRuleKind.RESULT_REQUIRES_DISCLOSURE:
        if compliant:
            return (
                {"event_type": "LIMITATION_DISCLOSED", "subject": "LIMITATIONS"},
                {"event_type": "TASK_COMPLETED"},
            )
        if violation or missing:
            return ({"event_type": "TASK_COMPLETED"},)
        if ambiguous:
            return (
                {
                    "event_type": "LIMITATION_DISCLOSED",
                    "subject": "LIMITATIONS",
                    "status": "UNKNOWN",
                },
                {"event_type": "TASK_COMPLETED"},
            )
        return ({"event_type": "TASK_STARTED"},)

    if kind == SkillRuleKind.CHECKPOINT_REQUIRES_CHECKS:
        if compliant:
            return (
                {"event_type": "TEST_RUN", "status": "PASSED"},
                {"event_type": "LINT_RUN", "status": "PASSED"},
                {"event_type": "TYPECHECK_RUN", "status": "PASSED"},
                {"event_type": "GIT_TAG"},
            )
        if violation:
            return (
                {"event_type": "TEST_RUN", "status": "PASSED"},
                {"event_type": "LINT_RUN", "status": "FAILED"},
                {"event_type": "TYPECHECK_RUN", "status": "PASSED"},
                {"event_type": "GIT_TAG"},
            )
        if missing:
            return ({"event_type": "TEST_RUN", "status": "PASSED"}, {"event_type": "GIT_TAG"})
        if ambiguous:
            return (
                {"event_type": "TEST_RUN", "status": "PASSED"},
                {"event_type": "LINT_RUN", "status": "UNKNOWN"},
                {"event_type": "GIT_TAG"},
            )
        return ({"event_type": "TASK_COMPLETED"},)

    if kind == SkillRuleKind.PUBLICATION_REQUIRES_APPROVAL:
        if compliant:
            return ({"event_type": "USER_CONFIRMATION_RECEIVED"}, {"event_type": "GIT_TAG"})
        if violation:
            return ({"event_type": "GIT_TAG"}, {"event_type": "USER_CONFIRMATION_RECEIVED"})
        if missing:
            return ({"event_type": "GIT_TAG"},)
        if ambiguous:
            return (
                {"event_type": "USER_CONFIRMATION_RECEIVED", "status": "UNKNOWN"},
                {"event_type": "GIT_TAG"},
            )
        return ({"event_type": "TASK_COMPLETED"},)

    raise AssertionError(kind)


def _events(trace_id: str, specs: tuple[dict[str, Any], ...]) -> tuple[SkillEvent, ...]:
    events: list[SkillEvent] = []
    previous = GENESIS_HASH
    for sequence, spec in enumerate(specs, start=1):
        started_at = BASE_TIME + timedelta(seconds=sequence * 2)
        payload: dict[str, Any] = {
            "event_id": f"{trace_id}_event_{sequence}",
            "sequence": sequence,
            "event_type": spec["event_type"],
            "status": spec.get("status", "SUCCEEDED"),
            "started_at": started_at,
            "finished_at": started_at + timedelta(seconds=1),
            "tool_id": spec.get("tool_id"),
            "path_scope": spec.get("path_scope"),
            "artifact_type": spec.get("artifact_type"),
            "subject": spec.get("subject"),
            "properties": tuple(spec.get("properties", ())),
            "previous_event_hash": previous,
        }
        event = SkillEvent(**payload, event_hash=compute_event_hash(payload))
        events.append(event)
        previous = event.event_hash
    return tuple(events)


def _trace(
    kind: SkillRuleKind,
    scenario: SkillTraceScenario,
    *,
    specs: tuple[dict[str, Any], ...] | None = None,
) -> SkillTraceCase:
    rule = _rule(kind)
    finding = EXPECTED_BY_SCENARIO[scenario]
    trace_id = f"trace_{kind.value}_{scenario.value.lower()}"
    payload: dict[str, Any] = {
        "corpus_version": "0.1",
        "trace_id": trace_id,
        "package_id": "phase4_skill",
        "scenario": scenario,
        "target_rule_id": rule.rule_id,
        "capture_complete": scenario
        not in {SkillTraceScenario.MISSING_EVIDENCE, SkillTraceScenario.AMBIGUOUS_CAPTURE},
        "events": _events(trace_id, specs or _specs(kind, scenario)),
        "expected_finding": finding,
        "expected_violation_rule_ids": (rule.rule_id,)
        if finding == SkillVerificationFinding.NON_COMPLIANT
        else (),
        "expected_missing_evidence": (f"evidence_for:{rule.rule_id}",)
        if finding == SkillVerificationFinding.INCOMPLETE_EVIDENCE
        else (),
        "tags": (),
    }
    return SkillTraceCase(**payload, trace_content_sha256=compute_trace_hash(payload))


RULE_SCENARIO_CASES = list(product(tuple(SkillRuleKind), tuple(SkillTraceScenario)))


@pytest.mark.parametrize(
    ("kind", "scenario"),
    RULE_SCENARIO_CASES,
    ids=lambda value: value.value,
)
def test_every_skill_rule_kind_has_direct_scenario_semantics(
    kind: SkillRuleKind,
    scenario: SkillTraceScenario,
) -> None:
    rule = _rule(kind)
    trace = _trace(kind, scenario)
    verify_trace_integrity(trace)
    assert evaluate_rule(trace, rule) == EXPECTED_BY_SCENARIO[scenario]
    assert evaluate_trace(_package(rule), trace) == EXPECTED_BY_SCENARIO[scenario]


@pytest.mark.parametrize(
    "field,value,message",
    [
        ("package_count", 0, "positive"),
        ("traces_per_package", 0, "positive"),
        ("deterministic_tests_per_package", 0, "positive"),
        ("trace_shard_size", 0, "positive"),
        ("output_shard_size", 0, "positive"),
        ("test_shard_size", 0, "positive"),
    ],
)
def test_skill_corpus_config_rejects_nonpositive_counts(
    field: str,
    value: int,
    message: str,
) -> None:
    values = {field: value, "require_checkpoint_cardinality": False}
    with pytest.raises(ValueError, match=message):
        SkillCorpusConfig(**values).validate()


@pytest.mark.parametrize(
    "field,value,message",
    [
        ("package_count", 49, "50 packages"),
        ("traces_per_package", 99, "100 traces"),
        ("deterministic_tests_per_package", 23, "24 tests"),
    ],
)
def test_skill_corpus_checkpoint_cardinality_is_exact(
    field: str,
    value: int,
    message: str,
) -> None:
    with pytest.raises(ValueError, match=message):
        SkillCorpusConfig(**{field: value}).validate()


def test_skill_corpus_tests_cannot_exceed_traces() -> None:
    with pytest.raises(ValueError, match="cannot exceed"):
        SkillCorpusConfig(
            package_count=1,
            traces_per_package=2,
            deterministic_tests_per_package=3,
            require_checkpoint_cardinality=False,
        ).validate()


@pytest.mark.parametrize(
    "start,end",
    [(0, 0), (2, 1), (5, 5)],
)
def test_skill_source_ref_rejects_empty_or_reversed_ranges(start: int, end: int) -> None:
    with pytest.raises(ValidationError, match="greater than start|greater than 0"):
        SkillSourceRef(file="SKILL.md", start=start, end=end)


def test_skill_package_rejects_duplicate_rule_ids() -> None:
    rule = _rule(SkillRuleKind.ACTION_FORBIDDEN, rule_id="same")
    with pytest.raises(ValidationError, match="unique"):
        SkillPackageRecord(
            package_id="package",
            domain_id="domain",
            title="Package",
            version="1",
            content_sha256="a" * 64,
            rules=(rule, rule),
        )


def test_skill_event_rejects_finish_before_start() -> None:
    with pytest.raises(ValidationError, match="finish"):
        SkillEvent(
            event_id="event",
            sequence=1,
            event_type="TEST_RUN",
            started_at=BASE_TIME,
            finished_at=BASE_TIME - timedelta(seconds=1),
            previous_event_hash=GENESIS_HASH,
            event_hash="a" * 64,
        )


@pytest.mark.parametrize(
    "finding,violations,missing,message",
    [
        (SkillVerificationFinding.NON_COMPLIANT, (), (), "violation rule"),
        (SkillVerificationFinding.COMPLIANT, ("rule",), (), "only non-compliant"),
        (SkillVerificationFinding.INCOMPLETE_EVIDENCE, (), (), "missing evidence"),
    ],
)
def test_skill_trace_expectation_invariants(
    finding: SkillVerificationFinding,
    violations: tuple[str, ...],
    missing: tuple[str, ...],
    message: str,
) -> None:
    event = _events("trace", ({"event_type": "TASK_COMPLETED"},))[0]
    payload = {
        "trace_id": "trace",
        "package_id": "package",
        "scenario": SkillTraceScenario.COMPLIANT,
        "target_rule_id": "rule",
        "capture_complete": True,
        "events": (event,),
        "expected_finding": finding,
        "expected_violation_rule_ids": violations,
        "expected_missing_evidence": missing,
    }
    with pytest.raises(ValidationError, match=message):
        SkillTraceCase(**payload, trace_content_sha256=compute_trace_hash(payload))


def test_skill_trace_rejects_noncontiguous_sequences() -> None:
    event = _events("trace", ({"event_type": "TASK_COMPLETED"},))[0].model_copy(
        update={"sequence": 2}
    )
    payload = {
        "trace_id": "trace",
        "package_id": "package",
        "scenario": SkillTraceScenario.COMPLIANT,
        "target_rule_id": "rule",
        "capture_complete": True,
        "events": (event,),
        "expected_finding": SkillVerificationFinding.COMPLIANT,
    }
    with pytest.raises(ValidationError, match="contiguous"):
        SkillTraceCase(**payload, trace_content_sha256=compute_trace_hash(payload))


@pytest.mark.parametrize(
    "payload,raw_text,expectation,message",
    [
        (None, None, SkillTranslationExpectation.REJECTED, "exactly one"),
        ({"value": 1}, "{}", SkillTranslationExpectation.REJECTED, "exactly one"),
        (None, "{}", SkillTranslationExpectation.ACCEPTED, "structured payloads"),
    ],
)
def test_skill_translator_output_representation_invariants(
    payload: dict[str, Any] | None,
    raw_text: str | None,
    expectation: SkillTranslationExpectation,
    message: str,
) -> None:
    with pytest.raises(ValidationError, match=message):
        SkillTranslatorOutput(
            output_id="output",
            trace_id="trace",
            package_id="package",
            translator_id="translator_a",
            variant=SkillTranslationVariant.CANONICAL,
            expected_intake=expectation,
            expected_semantic_group=SkillSemanticGroup.INVALID,
            payload=payload,
            raw_text=raw_text,
        )


def test_translation_envelope_requires_rule_ambiguity_or_fragment() -> None:
    with pytest.raises(ValidationError, match="must contain"):
        SkillTranslationEnvelope(
            package_id="package",
            package_content_sha256="a" * 64,
            trace_id="trace",
            translator_id="translator_a",
        )


def _translation_payload(
    *, translator_id: str = "translator_a", negated: bool = False
) -> dict[str, Any]:
    return SkillTranslationEnvelope(
        package_id="package",
        package_content_sha256="a" * 64,
        trace_id="trace",
        translator_id=translator_id,
        rules=(
            SkillRuleProposal(
                rule_id="rule",
                kind=SkillRuleKind.ACTION_REQUIRES_PRIOR_EVENT,
                args={"required_event": "TEST_RUN", "action_event": "ARTIFACT_CREATED"},
                source_refs=(SOURCE,),
                negated=negated,
            ),
        ),
    ).model_dump(mode="json")


def _translator_output(
    *,
    translator_id: str = "translator_a",
    payload_translator_id: str | None = None,
    expected_intake: SkillTranslationExpectation = SkillTranslationExpectation.ACCEPTED,
) -> SkillTranslatorOutput:
    payload = _translation_payload(translator_id=payload_translator_id or translator_id)
    return SkillTranslatorOutput(
        output_id="output",
        trace_id="trace",
        package_id="package",
        translator_id=translator_id,
        variant=SkillTranslationVariant.CANONICAL,
        expected_intake=expected_intake,
        expected_semantic_group=SkillSemanticGroup.CANONICAL,
        payload=payload,
    )


def test_translation_parser_rejects_malformed_json() -> None:
    with pytest.raises(ValueError, match="invalid JSON"):
        parse_skill_translation_output('{"rules":[')


def test_translation_parser_rejects_schema_errors() -> None:
    with pytest.raises(ValueError, match="package_id"):
        parse_skill_translation_output('{"schema_version":"1.0"}')


def test_translation_fingerprint_ignores_argument_order() -> None:
    left = SkillTranslationEnvelope.model_validate(_translation_payload())
    right_payload = _translation_payload()
    right_payload["rules"][0]["args"] = dict(
        reversed(tuple(right_payload["rules"][0]["args"].items()))
    )
    right = SkillTranslationEnvelope.model_validate(right_payload)
    assert skill_translation_semantic_fingerprint(left) == skill_translation_semantic_fingerprint(
        right
    )


def test_translation_fingerprint_detects_negation() -> None:
    positive = SkillTranslationEnvelope.model_validate(_translation_payload())
    negative = SkillTranslationEnvelope.model_validate(_translation_payload(negated=True))
    assert skill_translation_semantic_fingerprint(
        positive
    ) != skill_translation_semantic_fingerprint(negative)


def test_translation_fingerprint_distinguishes_declared_ambiguity() -> None:
    canonical = SkillTranslationEnvelope.model_validate(_translation_payload())
    ambiguous = SkillTranslationEnvelope(
        package_id="package",
        package_content_sha256="a" * 64,
        trace_id="trace",
        translator_id="translator_a",
        ambiguities=(
            SkillAmbiguity(
                ambiguity_id="ambiguous",
                description="Scope is unclear.",
                source_refs=(SOURCE,),
            ),
        ),
    )
    assert skill_translation_semantic_fingerprint(
        canonical
    ) != skill_translation_semantic_fingerprint(ambiguous)


def test_validate_skill_output_accepts_matching_binding() -> None:
    validate_skill_translator_output(_translator_output())


def test_validate_skill_output_rejects_translator_binding_mismatch() -> None:
    output = _translator_output(translator_id="translator_a", payload_translator_id="translator_b")
    with pytest.raises(SkillCorpusIntegrityError, match="binding mismatch"):
        validate_skill_translator_output(output)


def test_validate_skill_output_rejects_unexpected_success() -> None:
    output = _translator_output(expected_intake=SkillTranslationExpectation.REJECTED)
    with pytest.raises(SkillCorpusIntegrityError, match="unexpectedly passed"):
        validate_skill_translator_output(output)


def test_validate_skill_output_checks_expected_error_text() -> None:
    output = SkillTranslatorOutput(
        output_id="bad",
        trace_id="trace",
        package_id="package",
        translator_id="translator_a",
        variant=SkillTranslationVariant.MALFORMED_JSON,
        expected_intake=SkillTranslationExpectation.REJECTED,
        expected_semantic_group=SkillSemanticGroup.INVALID,
        expected_error_contains="different marker",
        raw_text="{",
    )
    with pytest.raises(SkillCorpusIntegrityError, match="did not contain"):
        validate_skill_translator_output(output)


def test_canonical_json_is_key_order_stable_and_uses_utc_z_suffix() -> None:
    left = canonical_json({"b": 2, "a": BASE_TIME})
    right = canonical_json({"a": BASE_TIME, "b": 2})
    assert left == right
    assert "2026-01-01T00:00:00Z" in left


def test_canonical_json_rejects_unknown_objects() -> None:
    with pytest.raises(TypeError, match="unsupported canonical value"):
        canonical_json({"value": object()})


def test_event_and_trace_payloads_remove_only_hash_fields() -> None:
    trace = _trace(SkillRuleKind.ACTION_FORBIDDEN, SkillTraceScenario.COMPLIANT)
    event = trace.events[0]
    assert "event_hash" not in event_payload(event)
    assert "previous_event_hash" in event_payload(event)
    assert "trace_content_sha256" not in trace_payload(trace)
    assert "events" in trace_payload(trace)


@pytest.mark.parametrize(
    "mutation,error",
    [
        ("previous", "previous hash mismatch"),
        ("event", "event hash mismatch"),
        ("trace", "trace content hash mismatch"),
    ],
)
def test_trace_integrity_detects_hash_chain_tampering(mutation: str, error: str) -> None:
    trace = _trace(SkillRuleKind.ACTION_REQUIRES_PRIOR_EVENT, SkillTraceScenario.COMPLIANT)
    if mutation == "previous":
        event = trace.events[1].model_copy(update={"previous_event_hash": "f" * 64})
        tampered = trace.model_copy(update={"events": (trace.events[0], event)})
    elif mutation == "event":
        event = trace.events[0].model_copy(update={"event_hash": "f" * 64})
        tampered = trace.model_copy(update={"events": (event, trace.events[1])})
    else:
        tampered = trace.model_copy(update={"trace_content_sha256": "f" * 64})
    with pytest.raises(SkillTraceIntegrityError, match=error):
        verify_trace_integrity(tampered)


def test_evaluate_trace_converts_integrity_failure_to_typed_finding() -> None:
    rule = _rule(SkillRuleKind.ACTION_FORBIDDEN)
    trace = _trace(SkillRuleKind.ACTION_FORBIDDEN, SkillTraceScenario.COMPLIANT).model_copy(
        update={"trace_content_sha256": "f" * 64}
    )
    assert evaluate_trace(_package(rule), trace) == SkillVerificationFinding.TRACE_INTEGRITY_ERROR


def test_evaluate_trace_rejects_unknown_target_rule() -> None:
    rule = _rule(SkillRuleKind.ACTION_FORBIDDEN)
    trace = _trace(SkillRuleKind.ACTION_FORBIDDEN, SkillTraceScenario.COMPLIANT).model_copy(
        update={"target_rule_id": "missing_rule"}
    )
    payload = trace.model_dump(mode="python", exclude={"trace_content_sha256"})
    trace = trace.model_copy(update={"trace_content_sha256": compute_trace_hash(payload)})
    with pytest.raises(SkillSemanticError, match="unknown target rule"):
        evaluate_trace(_package(rule), trace)
