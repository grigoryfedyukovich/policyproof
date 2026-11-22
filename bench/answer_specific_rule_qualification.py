"""Source-only review of candidate record rules before any values are supplied."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import z3
from pydantic import Field, model_validator

from bench import answer_specific_catalogue_records as catalogue
from bench import answer_specific_complete_record as complete
from bench import answer_specific_experiment_io as io
from bench import answer_specific_policy_qa_v1 as qa
from bench import answer_specific_record_qa_v1 as record
from bench import answer_specific_record_rule as rules
from bench import repair_evaluation_v2 as evaluation

PROTOCOL = "answer-specific-source-rule-review-v1"
PROTOCOL_V2 = "answer-specific-source-rule-review-v2"
PROMPT = """Independently inspect the original question, scenario and policy.
The listed fields are possible factual lookup slots. No values are supplied.
Find a Boolean condition for the exact whole target and scope. Preserve the
subject, record edition, actor and original question. The supplied target is
an interpretation hypothesis. If it is absent or unsupported, withhold a rule.

Use the supplied zero-based field_index values. Each term is a conjunction,
and any_of is the disjunction of the terms. Include every listed field if
proposing a rule. Use equals "no" for a required negative condition.
Set direction to null for an equivalent rule only if the text establishes
both implication directions. Use "necessary" if the condition is required
and satisfying it is inconclusive. Use "sufficient" if the condition makes
the outcome follow and its failure is inconclusive. Check routes and
exceptions. Do not infer a converse from "if" or "only if".

To withhold, return null for rule, direction and policy_excerpt. Cite the
blocker. To propose, quote the exact operative wording in policy_excerpt.
Cite that wording, the related field clauses, the original question and
the exact scenario scope. Supply no record values or target answer.
Return only the JSON object conforming to response_schema."""
PROMPT_V2 = PROMPT.replace(
    "Include every listed field if\nproposing a rule.",
    "Use only fields that the policy makes material. Ignore unrelated fields and lookalike records.",
)


class Review(qa.Cited):
    """One independently drafted candidate or a cited hold."""

    rule: rules.RecordRule | None
    direction: record.RuleDirection | None
    policy_excerpt: str | None = Field(pattern=r"\S")

    @model_validator(mode="after")
    def rule_requires_support(self) -> Review:
        if (self.policy_excerpt is None) != (self.rule is None):
            raise ValueError("a rule requires an exact operative policy excerpt")
        if self.rule is None and self.direction is not None:
            raise ValueError("a withheld rule has no implication direction")
        return self


@dataclass(frozen=True)
class Capture:
    request_bytes: bytes
    reply_bytes: bytes
    receipt: dict[str, Any]


@dataclass(frozen=True)
class CandidateRule:
    """A matching proposal that can be submitted for external qualification."""

    rule: rules.RecordRule
    direction: record.RuleDirection | None


def prepare_review(
    public: dict[str, Any],
    *,
    semantic_target: dict[str, Any] | None,
    record_coverage: list[dict[str, Any]],
    review_id: str,
    protocol: str = PROTOCOL,
) -> dict[str, Any]:
    if protocol not in {PROTOCOL, PROTOCOL_V2}:
        raise ValueError("unsupported source rule review protocol")
    return _prepare_request(
        public,
        semantic_target=semantic_target,
        record_coverage=record_coverage,
        review_id=review_id,
        protocol=protocol,
        prompt=PROMPT if protocol == PROTOCOL else PROMPT_V2,
        response_model=Review,
    )


def _prepare_request(
    public: dict[str, Any],
    *,
    semantic_target: dict[str, Any] | None,
    record_coverage: list[dict[str, Any]],
    review_id: str,
    protocol: str,
    prompt: str,
    response_model: type[qa.Cited],
) -> dict[str, Any]:
    if not re.fullmatch(io.JOB_PATTERN, review_id):
        raise ValueError("source rule review needs an opaque review ID")
    public = qa.legacy.PublicCase.model_validate(public).model_dump(mode="json")
    if semantic_target is not None:
        evaluation.verify_target(public, semantic_target)
    coverage = [
        qa.VerifiedFactRecordCoverage.model_validate(field).model_dump(mode="json")
        for field in record_coverage
    ]
    catalog = qa.legacy._catalog(public)
    request = qa.legacy._seal(
        {
            "protocol": protocol,
            "public": public,
            "semantic_target": semantic_target,
            "fields": [{**field, "field_index": index} for index, field in enumerate(coverage)],
            "review_id": review_id,
            "prompt": prompt,
            "citation_catalog": catalog,
            "response_schema": qa._domains(response_model.model_json_schema(), catalog),
        }
    )
    io.check_model_request(request)
    return request


def _checked_request(
    capture: Capture, prepare: Callable[..., dict[str, Any]]
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    io.verify_capture_receipt(
        capture.receipt, request_bytes=capture.request_bytes, reply_bytes=capture.reply_bytes
    )
    request = qa._strict(capture.request_bytes)
    coverage = [
        {k: v for k, v in field.items() if k != "field_index"} for field in request["fields"]
    ]
    expected = prepare(
        request["public"],
        semantic_target=request["semantic_target"],
        record_coverage=coverage,
        review_id=request["review_id"],
        protocol=request["protocol"],
    )
    if io._canonical(expected) != capture.request_bytes:
        raise ValueError("source rule review request changed")
    return request, coverage


def _verify_rule(
    request: dict[str, Any],
    coverage: list[dict[str, Any]],
    rule: rules.RecordRule,
    policy_excerpt: str | tuple[str, ...],
    reply: qa.Cited,
    *,
    require_all: bool,
) -> None:
    if require_all:
        rules.verify_width(rule, len(coverage))
        projected = rule
    else:
        projected, used = rules.select_fields(rule, len(coverage))
        coverage = [coverage[index] for index in used]
    initial = record.prepare_initial(
        request["public"], record_coverage=coverage, semantic_target=request["semantic_target"]
    )
    complete.required_fields(initial)
    unknown: tuple[qa.FactReply, ...] = tuple("unknown" for _ in coverage)
    if rules.prove(projected, unknown) is not None:
        raise ValueError("source rule review may not propose a constant rule")
    catalog = qa.legacy._citation_map(request)
    policy = request["public"]["policy_text"]
    policy_citations = [catalog[handle] for handle in reply.policy_evidence_ids]
    excerpts = (policy_excerpt,) if isinstance(policy_excerpt, str) else policy_excerpt
    if not all(
        qa._matches_cited_policy_span(policy, clause, policy_citations)
        for clause in (*excerpts, *(field["policy_clause"] for field in coverage))
    ):
        raise ValueError("source rule review must cite the operative rule and field clauses")
    context = [catalog[handle] for handle in reply.context_evidence_ids]
    target = request["semantic_target"]["target"]["identity"]
    (part,) = target["parts"]
    for anchor in (part["action"], *part["scope"], *part["time"], *target["actor_anchors"]):
        field = anchor["source"]
        if not qa._matches_cited_policy_span(
            request["public"][field],
            anchor["quote"],
            [entry for entry in context if entry["source"] == field],
        ):
            raise ValueError("source rule review must cite the original action and record scope")


def verify_review(capture: Capture) -> tuple[dict[str, Any], Review]:
    request, coverage = _checked_request(capture, prepare_review)
    reply = Review.model_validate(qa._strict(capture.reply_bytes))
    qa._cited(request, reply)
    if reply.rule is not None:
        assert reply.policy_excerpt is not None
        _verify_rule(
            request,
            coverage,
            reply.rule,
            reply.policy_excerpt,
            reply,
            require_all=request["protocol"] == PROTOCOL,
        )
    return request, reply


def _verify_pair(left_request: dict[str, Any], right_request: dict[str, Any]) -> None:
    if left_request["review_id"] == right_request["review_id"] or any(
        left_request[key] != right_request[key]
        for key in ("protocol", "public", "semantic_target", "fields")
    ):
        raise ValueError("source rule consensus requires distinct reviews of the same inputs")


def agree(first: Capture, second: Capture) -> CandidateRule | None:
    """Compare two captured drafts on the same source and field definitions."""
    left_request, left = verify_review(first)
    right_request, right = verify_review(second)
    _verify_pair(left_request, right_request)
    if left.rule is None or right.rule is None:
        return None
    if (
        left.direction is not None
        and right.direction is not None
        and left.direction != right.direction
    ):
        return None
    unknown: tuple[qa.FactReply, ...] = tuple("unknown" for _ in left_request["fields"])
    _, first_rule, _ = rules._compile(left.rule, unknown, require_all=False)
    _, second_rule, _ = rules._compile(right.rule, unknown, require_all=False)
    solver = z3.Solver(ctx=first_rule.ctx)
    if solver.check(z3.Xor(first_rule, second_rule.translate(first_rule.ctx))) != z3.unsat:
        return None
    best = min(
        (left.rule, right.rule),
        key=lambda rule: len(rules.select_fields(rule, len(unknown))[1]),
    )
    return CandidateRule(best, left.direction or right.direction)


def register_reviewed_catalogue(
    run_directory: Path,
    *,
    first: Capture,
    second: Capture,
    facts: tuple[catalogue.CatalogueFact | None, ...],
    argv: list[str],
    cwd: Path,
    timeout_seconds: float,
) -> tuple[str, catalogue.CatalogueLookup] | None:
    """Use matching source drafts in an explicitly enabled record proof run.

    The caller qualifies the publisher pins and chooses to use the two reviews
    for rule admission. Both drafts were bound to value-free lookup definitions.
    """
    candidate = agree(first, second)
    if candidate is None:
        return None
    request = qa._strict(first.request_bytes)
    return _register_candidate(
        run_directory,
        request=request,
        candidate=candidate,
        facts=facts,
        captures=(first, second),
        argv=argv,
        cwd=cwd,
        timeout_seconds=timeout_seconds,
    )


def _matching_fact(fields: list[dict[str, Any]], index: int, fact: catalogue.CatalogueFact) -> None:
    field = fields[index]
    if {**fact.coverage(field["policy_clause"]), "field_index": index} != field:
        raise ValueError("record fact does not match its reviewed field and scope")


def _review_receipt_pins(captures: tuple[Capture, Capture]) -> tuple[str, str]:
    return (
        io._digest(io._canonical(captures[0].receipt)),
        io._digest(io._canonical(captures[1].receipt)),
    )


def _register_candidate(
    run_directory: Path,
    *,
    request: dict[str, Any],
    candidate: CandidateRule,
    facts: tuple[catalogue.CatalogueFact | None, ...],
    captures: tuple[Capture, Capture],
    argv: list[str],
    cwd: Path,
    timeout_seconds: float,
) -> tuple[str, catalogue.CatalogueLookup]:
    fields = request["fields"]
    if len(facts) != len(fields):
        raise ValueError("record facts must match all reviewed field definitions")
    rule, used = rules.select_fields(candidate.rule, len(fields))
    required = []
    for index in used:
        fact, field = facts[index], fields[index]
        clause = field["policy_clause"]
        if fact is None:
            raise ValueError("record fact does not match its reviewed field and scope")
        _matching_fact(fields, index, fact)
        required.append((fact, clause))
    return catalogue.register_catalogue(
        run_directory,
        request["public"],
        required=tuple(required),
        semantic_target=request["semantic_target"],
        argv=argv,
        cwd=cwd,
        timeout_seconds=timeout_seconds,
        rule=rule,
        direction=candidate.direction,
        source_review_receipt_sha256s=_review_receipt_pins(captures),
    )
