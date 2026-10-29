"""Code-owned repair agendas: review findings, question demands and gap history."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from app.translation.decision import Citation, Record, fingerprint
from app.translation.direct_policy import DocumentGap, DocumentPolicy, validate_policy
from app.translation.direct_service import PROMPTS, ReviewFinding, SourceReview
from app.translation.route_models import TargetIdentity


class FindingDemand(Record):
    agenda_id: str
    finding: ReviewFinding


class TargetDemand(Record):
    agenda_id: str
    question: str
    evidence: tuple[Citation, ...]
    target: TargetIdentity


class RepairAgenda(Record):
    policy_sha256: str
    findings: tuple[FindingDemand, ...] = ()
    target_demands: tuple[TargetDemand, ...] = ()
    previous_gaps: tuple[DocumentGap, ...] = ()


class Resolution(Record):
    agenda_id: str
    disposition: Literal["changed", "retained", "not_supported"]
    rule_ids: tuple[str, ...] = ()
    target_ids: tuple[str, ...] = ()
    gap_ids: tuple[str, ...] = ()
    evidence: tuple[Citation, ...] = Field(min_length=1)
    reason: str = Field(min_length=1)


class GapDisposition(Record):
    gap_id: str
    disposition: Literal["retained_unknown", "scoped", "represented", "unrelated"]
    replacement_gap_ids: tuple[str, ...] = ()
    rule_ids: tuple[str, ...] = ()
    evidence: tuple[Citation, ...] = Field(min_length=1)
    reason: str = Field(min_length=1)


class SourceRevision(Record):
    policy: DocumentPolicy
    resolutions: tuple[Resolution, ...]
    gap_dispositions: tuple[GapDisposition, ...]
    interpretation: str = Field(min_length=1)


def make_agenda(policy, review, questions):
    """Only typed question meanings cross back to source; never reference context.

    `questions` contains (question_text, validated_proposal), not PublicInput.
    Free-form question reasons and scenario facts are deliberately unavailable.
    Exact duplicate demands are grouped by content, without case-ID heuristics.
    """
    findings, demands = {}, {}
    for finding in review.findings:
        key = "finding_" + fingerprint(finding)[:20]
        findings[key] = FindingDemand(agenda_id=key, finding=finding)
    for text, proposal in questions:
        if proposal.status != "missing_target":
            continue
        value = {"question": text, "evidence": proposal.evidence, "target": proposal.missing_target}
        key = (
            "target_"
            + fingerprint(
                {"question": text, "target": proposal.missing_target.model_dump(mode="json")}
            )[:20]
        )
        demands[key] = TargetDemand(agenda_id=key, **value)
    return RepairAgenda(
        policy_sha256=fingerprint(policy),
        findings=tuple(findings[k] for k in sorted(findings)),
        target_demands=tuple(demands[k] for k in sorted(demands)),
        previous_gaps=policy.gaps,
    )


def _exact_cover(values, expected, field):
    keys = [getattr(v, field) for v in values]
    if len(keys) != len(set(keys)) or set(keys) != set(expected):
        raise ValueError("repair must account for every " + field + " exactly once")


def _references(values, available, label):
    if len(values) != len(set(values)) or not set(values) <= available:
        raise ValueError("repair names duplicate or absent " + label)


def validate_revision(text, previous, agenda, response):
    revision = SourceRevision.model_validate(response)
    policy = validate_policy(text, revision.policy.model_dump(mode="json"))
    if agenda.policy_sha256 != fingerprint(previous) or agenda.previous_gaps != previous.gaps:
        raise ValueError("repair agenda belongs to a different source proposal")
    agenda_ids = {v.agenda_id for v in (*agenda.findings, *agenda.target_demands)}
    _exact_cover(revision.resolutions, agenda_ids, "agenda_id")
    _exact_cover(revision.gap_dispositions, {g.gap_id for g in previous.gaps}, "gap_id")
    rules = {r.rule_id for r in policy.rules}
    targets = {t.symbol_id for t in policy.targets}
    gaps = {g.gap_id: g for g in policy.gaps}
    for resolution in revision.resolutions:
        _references(resolution.rule_ids, rules, "rules")
        _references(resolution.target_ids, targets, "targets")
        _references(resolution.gap_ids, gaps.keys(), "gaps")
        for citation in resolution.evidence:
            citation.check(text)
        linked = resolution.rule_ids or resolution.target_ids or resolution.gap_ids
        if resolution.disposition == "changed" and not linked:
            raise ValueError("changed agenda item needs referenced model objects")
        if resolution.disposition == "not_supported" and linked:
            raise ValueError("not-supported disposition cannot claim executable changes")
    for disposition in revision.gap_dispositions:
        _references(disposition.replacement_gap_ids, gaps.keys(), "replacement gaps")
        _references(disposition.rule_ids, rules, "rules")
        for citation in disposition.evidence:
            citation.check(text)
        replacement = [gaps[k] for k in disposition.replacement_gap_ids]
        if disposition.disposition == "retained_unknown":
            if (
                disposition.replacement_gap_ids != (disposition.gap_id,)
                or disposition.rule_ids
                or replacement[0].affected_targets is not None
                or replacement[0].applies_when is not None
            ):
                raise ValueError("retained unknown gap must remain explicitly blocking")
        elif disposition.disposition == "scoped":
            if (
                not replacement
                or disposition.rule_ids
                or any(g.affected_targets is None and g.applies_when is None for g in replacement)
            ):
                raise ValueError("scoped disposition needs source-validated scoped gaps")
        elif disposition.disposition == "represented":
            if not disposition.rule_ids or replacement:
                raise ValueError("represented gap needs executable rule references")
        elif replacement or disposition.rule_ids:
            raise ValueError("unrelated narrative cannot claim replacement model objects")
        if disposition.gap_id in gaps and disposition.gap_id not in disposition.replacement_gap_ids:
            raise ValueError("old gap remains outside its declared disposition")
    return revision


def _request(phase, prompt, payload, schema):
    value = {
        "protocol": "direct-refinement-v2",
        "phase": phase,
        "prompt": prompt,
        "payload": payload,
        "schema": schema.model_json_schema(),
    }
    return {**value, "request_sha256": fingerprint(value)}


def revision_request(text, previous, agenda, *, failed=None, diagnostics=None):
    prompt = (
        PROMPTS["source"]
        + """
Use the complete shared repair agenda: all initial source-review findings and all
missing question meanings were collected BEFORE this semantic repair. Questions
identify asked meanings only; no scenario facts or evaluator answers are supplied.
Check every proposed correction against the COMPLETE source, retaining correct rules.
Return SourceRevision: a complete policy, one resolution per agenda_id and one
disposition per previous gap_id. Do not omit an agenda item or silently retain a
gap. Explain retained or not-supported findings with exact source evidence.
A changed resolution names resulting rules, targets or gaps. Not-supported is a
source interpretation, never a guessed negative answer. Metadata-only targets
are permitted without inventing sufficient grants. Review will check all claims.
For every old gap either retain its same ID as explicitly unknown, provide cited
complete target/factual scope, represent it with named rules, or justify unrelated
narrative. Never delete a genuinely governing uncertainty to improve coverage.
There is one semantic repair for this document; structural correction is separate.
"""
    )
    payload = {
        "policy_text": text,
        "previous_policy": previous.model_dump(mode="json"),
        "agenda": agenda.model_dump(mode="json"),
    }
    phase = "source_revision"
    if failed is not None:
        phase += "_repair"
        payload.update(previous_response=failed, diagnostics=diagnostics)
        prompt += "\nCorrect the structural defects in the same complete SourceRevision; no new semantic round."
    return _request(phase, prompt, payload, SourceRevision)


def revision_review_request(text, previous, agenda, revision, fitness):
    return _request(
        "review",
        PROMPTS["review"]
        + """
Also audit every repair resolution and gap disposition against the full source.
The ledger is a proposal, not authority. Check source-supported complete gap scope,
claims that narrative is unrelated, omitted requested meanings and not-supported
claims. Do not suppress a material finding because the repair budget is finite.
No scenario or evaluator is provided. Return SourceReview, not another repair.
""",
        {
            "policy_text": text,
            "policy": revision.policy.model_dump(mode="json"),
            "deterministic_diagnostics": fitness,
            "repair_audit": {
                "previous_policy": previous.model_dump(mode="json"),
                "agenda": agenda.model_dump(mode="json"),
                "resolutions": [r.model_dump(mode="json") for r in revision.resolutions],
                "gap_dispositions": [r.model_dump(mode="json") for r in revision.gap_dispositions],
            },
        },
        SourceReview,
    )
