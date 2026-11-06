"""Source-first retrospective review packets; no model calls or release authority."""

from __future__ import annotations

import copy

from pydantic import Field, StrictBool

from bench import repair_evaluation_v2 as evaluation

base = evaluation.previous.base
Record = evaluation.v1.Record
PROTOCOL = "source-first-retrospective-review-v1"

SOURCE_PROMPT = """Read the complete supplied policy, scenario and frozen target before
considering any candidate program. Inventory relevant rules, prerequisites,
exceptions, alternative routes and source-supported observations. Distinguish
sufficient conditions from necessary conditions; do not reverse an implication
without independent evidence. Missing exception facts stay unknown. An approximate
quantity without explicit bounds does not establish an exact threshold predicate.
Use exact unique quotations. The inventory is a fallible hypothesis, not a proof
that every exception has been found. Do not infer a desired answer or use outside
information. Return only the supplied schema-root inventory."""

COMPARE_PROMPT = """Independently compare the candidate with the complete public source
and the frozen target, using the source-only inventory as a fallible hypothesis.
Check omitted exceptions, rule direction and unsupported observation conversions.
Respect each frozen target part's mode, polarity, scope and composition. An
available_route claim does not assert an approved_outcome; apply the route's own
guards instead of importing conditions for successful completion. An objection to
the original question's interpretation belongs in target_interpretation concerns,
separate from a demonstrated defect against the selected frozen mode. Do not
count interpretation concerns alone as evidence that a source rule was mistranslated.
Check the full policy even if the candidate confidently dismisses an unstated
exception. Different descriptions of the same faulty implication must receive the
same assessment. Return a retrospective retain/suspend recommendation and cited
findings. These recommendations cannot publish a certificate, clear a revocation,
or change historical outcomes. No outside information or reference labels."""


class Clause(Record):
    clause_id: str = Field(min_length=1)
    interpretation: str = Field(min_length=1)
    evidence: tuple[base.Quote, ...] = Field(min_length=1)


class Inventory(Record):
    source_request_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    clauses: tuple[Clause, ...] = Field(min_length=1)
    unresolved_questions: tuple[str, ...] = ()


class Finding(Clause):
    pass


class Recommendation(Record):
    comparison_request_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    recommend_suspend: StrictBool
    source_translation_findings: tuple[Finding, ...] = ()
    target_interpretation_concerns: tuple[Finding, ...] = ()


def _seal(value):
    value = copy.deepcopy(value)
    value["request_sha256"] = evaluation.digest(value)
    return value


def _no_labels(value):
    if isinstance(value, dict):
        if {
            "answerability",
            "source_fidelity",
            "release_fidelity",
            "reference_answer",
            "adjudication_id",
            "currently_revoked",
            "operator_status",
        } & value.keys():
            raise ValueError("operator information cannot enter a reviewer packet")
        for item in value.values():
            _no_labels(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _no_labels(item)


def _verify(request, stage):
    body = {k: v for k, v in request.items() if k != "request_sha256"}
    if (
        request["request_sha256"] != evaluation.digest(body)
        or request["protocol"] != PROTOCOL
        or request["stage"] != stage
    ):
        raise ValueError("review request binding changed")
    evaluation.verify_target(request["public"], request["sealed_target"])


def _quotes(public, clauses):
    ids = [c.clause_id for c in clauses]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate clause identity")
    base.resolve_quotes(public, [q.model_dump(mode="json") for c in clauses for q in c.evidence])


def source_request(public, sealed_target):
    _no_labels(public)
    _no_labels(sealed_target)
    evaluation.verify_target(public, sealed_target)
    return _seal(
        dict(
            protocol=PROTOCOL,
            stage="source_inventory",
            prompt=SOURCE_PROMPT,
            public=public,
            sealed_target=sealed_target,
            schema=Inventory.model_json_schema(),
        )
    )


def comparison_bundle(source, inventory_raw, *, candidate, certificate_sha256, current_revocations):
    """Keep current authority private; review the same historical artifact blindly."""
    _verify(source, "source_inventory")
    _no_labels(candidate)
    inventory = Inventory.model_validate(inventory_raw)
    if inventory.source_request_sha256 != source["request_sha256"]:
        raise ValueError("inventory belongs to a different source request")
    _quotes(source["public"], inventory.clauses)
    if len(certificate_sha256) != 64 or any(
        c not in "0123456789abcdef" for c in certificate_sha256
    ):
        raise ValueError("invalid historical certificate identity")
    request = _seal(
        dict(
            protocol=PROTOCOL,
            stage="candidate_comparison",
            prompt=COMPARE_PROMPT,
            public=source["public"],
            sealed_target=source["sealed_target"],
            source_inventory=inventory.model_dump(mode="json"),
            historical_candidate=candidate,
            historical_certificate_sha256=certificate_sha256,
            schema=Recommendation.model_json_schema(),
        )
    )
    return dict(
        request=request,
        operator_status=dict(
            publication_authority="none",
            historical_certificate_sha256=certificate_sha256,
            currently_revoked=certificate_sha256 in set(current_revocations),
            revocations_must_not_be_cleared=True,
        ),
    )


def assess_recommendation(request, reply_raw):
    _verify(request, "candidate_comparison")
    reply = Recommendation.model_validate(reply_raw)
    if reply.comparison_request_sha256 != request["request_sha256"]:
        raise ValueError("recommendation belongs to a different candidate request")
    _quotes(request["public"], reply.source_translation_findings)
    _quotes(request["public"], reply.target_interpretation_concerns)
    if reply.recommend_suspend and not (
        reply.source_translation_findings or reply.target_interpretation_concerns
    ):
        raise ValueError("suspension recommendation requires a cited finding")
    if not reply.recommend_suspend and reply.source_translation_findings:
        raise ValueError("retain recommendation conflicts with a reported translation defect")
    return dict(
        publication_authority="none",
        recommend_suspend=reply.recommend_suspend,
        finding_category=(
            "source_translation"
            if reply.source_translation_findings
            else "target_interpretation_only"
            if reply.target_interpretation_concerns
            else "no_reported_defect"
        ),
        semantic_truth_verified=False,
    )
