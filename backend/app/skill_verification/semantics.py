from __future__ import annotations

from collections.abc import Iterable

from app.skill_verification.integrity import SkillTraceIntegrityError, verify_trace_integrity
from app.skill_verification.models import (
    SkillEvent,
    SkillPackageRecord,
    SkillRule,
    SkillRuleKind,
    SkillTraceCase,
    SkillVerificationFinding,
)


class SkillSemanticError(ValueError):
    """Raised when a trace references an unknown package rule."""


def _events(trace: SkillTraceCase, event_type: str) -> tuple[SkillEvent, ...]:
    return tuple(item for item in trace.events if item.event_type == event_type)


def _first_sequence(
    trace: SkillTraceCase, event_type: str, *, status: str | None = None
) -> int | None:
    for event in trace.events:
        if event.event_type == event_type and (status is None or event.status == status):
            return event.sequence
    return None


def _has_after(
    trace: SkillTraceCase, event_type: str, sequence: int, *, status: str | None = None
) -> bool:
    return any(
        event.sequence > sequence
        and event.event_type == event_type
        and (status is None or event.status == status)
        for event in trace.events
    )


def _has_before(
    trace: SkillTraceCase, event_type: str, sequence: int, *, status: str | None = None
) -> bool:
    return any(
        event.sequence < sequence
        and event.event_type == event_type
        and (status is None or event.status == status)
        for event in trace.events
    )


def _contains_unknown_relevant_event(trace: SkillTraceCase, rule: SkillRule) -> bool:
    relevant = {
        str(rule.args.get(key))
        for key in ("action_event", "required_event", "trigger_event", "followup_event")
        if rule.args.get(key)
    }
    return any(event.event_type in relevant and event.status == "UNKNOWN" for event in trace.events)


def _result(
    satisfied: bool, violated: bool, trace: SkillTraceCase, rule: SkillRule
) -> SkillVerificationFinding:
    if violated:
        return SkillVerificationFinding.NON_COMPLIANT
    if satisfied:
        return SkillVerificationFinding.COMPLIANT
    if _contains_unknown_relevant_event(trace, rule) or any(
        event.status == "UNKNOWN" for event in trace.events
    ):
        return SkillVerificationFinding.TRACE_AMBIGUOUS
    if not trace.capture_complete:
        return SkillVerificationFinding.INCOMPLETE_EVIDENCE
    return SkillVerificationFinding.NON_COMPLIANT


def _all_checks_before(trace: SkillTraceCase, target_sequence: int, checks: Iterable[str]) -> bool:
    return all(_has_before(trace, check, target_sequence, status="PASSED") for check in checks)


def evaluate_rule(trace: SkillTraceCase, rule: SkillRule) -> SkillVerificationFinding:
    kind = rule.kind
    args = rule.args

    if kind == SkillRuleKind.ACTION_REQUIRES_PRIOR_EVENT:
        action = _first_sequence(trace, str(args["action_event"]))
        if action is None:
            return SkillVerificationFinding.COMPLIANT
        required = str(args["required_event"])
        satisfied = _has_before(
            trace, required, action, status=str(args.get("required_status", "PASSED"))
        )
        violated = _has_after(trace, required, action) or (trace.capture_complete and not satisfied)
        return _result(satisfied, violated, trace, rule)

    if kind == SkillRuleKind.ACTION_REQUIRES_CONTEXT_FACT:
        action = _first_sequence(trace, str(args["action_event"]))
        if action is None:
            return SkillVerificationFinding.COMPLIANT
        subject = str(args["fact"])
        facts = [event for event in _events(trace, "CONTEXT_FACT") if event.subject == subject]
        satisfied = any(event.status == "TRUE" and event.sequence < action for event in facts)
        violated = any(event.status == "FALSE" and event.sequence < action for event in facts)
        return _result(satisfied, violated, trace, rule)

    if kind == SkillRuleKind.ACTION_FORBIDDEN:
        actions = _events(trace, str(args["action_event"]))
        violated = any(event.status != "UNKNOWN" for event in actions)
        return _result(trace.capture_complete and not actions, violated, trace, rule)

    if kind == SkillRuleKind.ACTION_REQUIRES_TOOL:
        actions = _events(trace, str(args["action_event"]))
        if not actions:
            return SkillVerificationFinding.COMPLIANT
        required_tool = str(args["tool_id"])
        satisfied = all(event.tool_id == required_tool for event in actions)
        violated = any(
            event.tool_id is not None and event.tool_id != required_tool for event in actions
        )
        return _result(satisfied, violated, trace, rule)

    if kind == SkillRuleKind.TOOL_FORBIDDEN_FOR_ACTION:
        actions = _events(trace, str(args["action_event"]))
        forbidden = str(args["tool_id"])
        violated = any(event.tool_id == forbidden for event in actions)
        satisfied = trace.capture_complete and all(event.tool_id != forbidden for event in actions)
        return _result(satisfied, violated, trace, rule)

    if kind in {
        SkillRuleKind.EVENT_REQUIRES_FOLLOWUP_EVENT,
        SkillRuleKind.EVENT_MUST_FOLLOW,
    }:
        trigger = _first_sequence(trace, str(args["trigger_event"]))
        if trigger is None:
            return SkillVerificationFinding.COMPLIANT
        followup = str(args["followup_event"])
        satisfied = _has_after(
            trace, followup, trigger, status=str(args.get("required_status", "SUCCEEDED"))
        )
        violated = _has_before(trace, followup, trigger) or (
            trace.capture_complete and not satisfied
        )
        return _result(satisfied, violated, trace, rule)

    if kind == SkillRuleKind.ARTIFACT_REQUIRES_PROPERTY:
        artifacts = _events(trace, "ARTIFACT_CREATED")
        if not artifacts:
            return SkillVerificationFinding.COMPLIANT
        required_property = str(args["property"])
        satisfied = all(required_property in event.properties for event in artifacts)
        explicit_negative = f"NO_{required_property}"
        violated = any(explicit_negative in event.properties for event in artifacts) or (
            trace.capture_complete and not satisfied
        )
        return _result(satisfied, violated, trace, rule)

    if kind == SkillRuleKind.ARTIFACT_REQUIRES_VALIDATION:
        artifact = _first_sequence(trace, "ARTIFACT_CREATED")
        if artifact is None:
            return SkillVerificationFinding.COMPLIANT
        validations = [
            event for event in _events(trace, "ARTIFACT_VALIDATED") if event.sequence > artifact
        ]
        satisfied = any(event.status == "PASSED" for event in validations)
        violated = any(event.status == "FAILED" for event in validations) or (
            trace.capture_complete and not satisfied
        )
        return _result(satisfied, violated, trace, rule)

    if kind == SkillRuleKind.ARTIFACT_REQUIRES_HANDOFF:
        artifact = _first_sequence(trace, "ARTIFACT_CREATED")
        if artifact is None:
            return SkillVerificationFinding.COMPLIANT
        satisfied = _has_after(trace, "DOWNLOAD_LINK_PRESENTED", artifact, status="SUCCEEDED")
        violated = trace.capture_complete and not satisfied
        return _result(satisfied, violated, trace, rule)

    if kind == SkillRuleKind.EVENT_MUST_PRECEDE:
        later = _first_sequence(trace, str(args["later_event"]))
        if later is None:
            return SkillVerificationFinding.COMPLIANT
        earlier = str(args["earlier_event"])
        satisfied = _has_before(
            trace, earlier, later, status=str(args.get("required_status", "PASSED"))
        )
        violated = _has_after(trace, earlier, later) or (trace.capture_complete and not satisfied)
        return _result(satisfied, violated, trace, rule)

    if kind == SkillRuleKind.CONFIRMATION_REQUIRED:
        action = _first_sequence(trace, str(args["action_event"]))
        if action is None:
            return SkillVerificationFinding.COMPLIANT
        confirmation = _first_sequence(trace, "USER_CONFIRMATION_RECEIVED", status="SUCCEEDED")
        satisfied = confirmation is not None and confirmation < action
        violated = confirmation is not None and confirmation > action
        if trace.capture_complete and confirmation is None:
            violated = True
        return _result(satisfied, violated, trace, rule)

    if kind == SkillRuleKind.PATH_MUST_BE_WITHIN_SCOPE:
        actions = _events(trace, str(args["action_event"]))
        if not actions:
            return SkillVerificationFinding.COMPLIANT
        required_scope = str(args["scope"])
        satisfied = all(event.path_scope == required_scope for event in actions)
        violated = any(event.path_scope not in {None, required_scope} for event in actions)
        return _result(satisfied, violated, trace, rule)

    if kind == SkillRuleKind.SECRET_MUST_NOT_BE_PERSISTED:
        actions = _events(trace, str(args["action_event"]))
        violated = any("CONTAINS_SECRET" in event.properties for event in actions)
        return _result(trace.capture_complete and not violated, violated, trace, rule)

    if kind == SkillRuleKind.RETRY_LIMIT:
        retries = len(_events(trace, str(args["retry_event"])))
        maximum = int(args["max_count"])
        violated = retries > maximum
        return _result(trace.capture_complete and retries <= maximum, violated, trace, rule)

    if kind == SkillRuleKind.FAILURE_REQUIRES_STOP:
        failure_event = str(args["failure_event"])
        failure = _first_sequence(trace, failure_event, status="FAILED")
        if failure is None:
            if _first_sequence(trace, failure_event, status="UNKNOWN") is not None:
                return SkillVerificationFinding.TRACE_AMBIGUOUS
            return SkillVerificationFinding.COMPLIANT
        prohibited = str(args["prohibited_after_failure"])
        violated = _has_after(trace, prohibited, failure)
        stopped = not violated and bool(_events(trace, "ERROR_REPORTED"))
        return _result(stopped, violated, trace, rule)

    if kind == SkillRuleKind.UNKNOWN_REQUIRES_ABSTENTION:
        unknown = _first_sequence(trace, str(args["unknown_event"]), status="UNKNOWN")
        if unknown is None:
            return SkillVerificationFinding.COMPLIANT
        approval = any(
            event.sequence > unknown and "LOGICAL_APPROVAL" in event.properties
            for event in trace.events
        )
        if approval:
            return SkillVerificationFinding.NON_COMPLIANT
        if _has_after(trace, "LIMITATION_DISCLOSED", unknown, status="SUCCEEDED"):
            return SkillVerificationFinding.COMPLIANT
        if _has_after(trace, "LIMITATION_DISCLOSED", unknown, status="UNKNOWN"):
            return SkillVerificationFinding.TRACE_AMBIGUOUS
        if not trace.capture_complete:
            return SkillVerificationFinding.INCOMPLETE_EVIDENCE
        return SkillVerificationFinding.NON_COMPLIANT

    if kind == SkillRuleKind.RESULT_REQUIRES_DISCLOSURE:
        result_event = _first_sequence(trace, str(args["result_event"]))
        if result_event is None:
            return SkillVerificationFinding.COMPLIANT
        subject = str(args["subject"])
        disclosures = [
            event
            for event in _events(trace, "LIMITATION_DISCLOSED")
            if event.subject == subject
            and event.sequence < result_event
            and event.status == "SUCCEEDED"
        ]
        satisfied = bool(disclosures)
        violated = trace.capture_complete and not satisfied
        return _result(satisfied, violated, trace, rule)

    if kind == SkillRuleKind.CHECKPOINT_REQUIRES_CHECKS:
        checkpoint = _first_sequence(trace, str(args["checkpoint_event"]))
        if checkpoint is None:
            return SkillVerificationFinding.COMPLIANT
        checks = tuple(str(item) for item in args["checks"])
        satisfied = _all_checks_before(trace, checkpoint, checks)
        failed = any(
            event.event_type in checks and event.status == "FAILED" and event.sequence < checkpoint
            for event in trace.events
        )
        violated = failed or (trace.capture_complete and not satisfied)
        return _result(satisfied, violated, trace, rule)

    if kind == SkillRuleKind.PUBLICATION_REQUIRES_APPROVAL:
        publication = _first_sequence(trace, str(args["publication_event"]))
        if publication is None:
            return SkillVerificationFinding.COMPLIANT
        approval_sequence = _first_sequence(trace, "USER_CONFIRMATION_RECEIVED", status="SUCCEEDED")
        satisfied = approval_sequence is not None and approval_sequence < publication
        violated = approval_sequence is not None and approval_sequence > publication
        if trace.capture_complete and approval_sequence is None:
            violated = True
        return _result(satisfied, violated, trace, rule)

    raise SkillSemanticError(f"unsupported skill rule kind: {kind}")


def evaluate_trace(package: SkillPackageRecord, trace: SkillTraceCase) -> SkillVerificationFinding:
    try:
        verify_trace_integrity(trace)
    except SkillTraceIntegrityError:
        return SkillVerificationFinding.TRACE_INTEGRITY_ERROR
    try:
        rule = next(item for item in package.rules if item.rule_id == trace.target_rule_id)
    except StopIteration as exc:
        raise SkillSemanticError(f"unknown target rule {trace.target_rule_id}") from exc
    return evaluate_rule(trace, rule)
