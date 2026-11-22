"""Review necessary and sufficient record conditions independently."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Any

import z3
from pydantic import Field

from bench import answer_specific_catalogue_records as catalogue
from bench import answer_specific_experiment_io as io
from bench import answer_specific_policy_qa_v1 as qa
from bench import answer_specific_record_rule as rules
from bench import answer_specific_rule_qualification as review
from bench.answer_specific_record_qa_v1 import RuleDirection
from bench.answer_specific_rule_qualification import Capture as Capture

PROTOCOL = "answer-specific-source-rule-review-v3"
PROTOCOL_V4 = "answer-specific-source-rule-review-v4"
PROMPT = """Independently read the original policy, question and scenario. No
record values are supplied. Keep the whole original target, including exact
subject, record edition and scope. The supplied target is a hypothesis. If it
is absent or unsupported, leave both conditions null and cite the blocker.

Propose a necessary condition when eligibility implies that condition. A
violation permits NO. Propose a sufficient condition when the condition
implies eligibility. Its satisfaction permits YES. Supply both when each
implication is established. They may use different fields. An equivalent
condition can appear in both. Do not infer the converse of a rule or the
converse of an intermediate check definition. A passed check may establish
an exclusion even when other checks are unresolved.

Use only material field_index values from the offered slots. Every term in
any_of is a conjunction of literals. The condition holds if at least one term
holds. Use equals "no" for a negative record predicate. Omit spare inputs and
wrong-scope records. For each supported direction quote its exact operative
policy excerpt. Cite the operative policy and field clauses and the original
question and scenario scope. Explain the implication briefly. Keep unsupported
directions null. Give no fact values or target answer.
Return one JSON object conforming to response_schema."""
PROMPT_V4 = PROMPT.replace("eligibility", "the target proposition").replace(
    "For each supported direction quote its exact operative\npolicy excerpt.",
    "For each supported direction, copy its operative wording into policy_excerpts. "
    "Each excerpt must be verbatim and covered by its citations. Use separate excerpts "
    "for nonadjacent clauses. Leave intervening, irrelevant text out.",
)


class Condition(qa.legacy.Record):
    rule: rules.RecordRule
    policy_excerpt: str = Field(pattern=r"\S")


class DirectionalReview(qa.Cited):
    necessary: Condition | None
    sufficient: Condition | None


class ConditionV4(qa.legacy.Record):
    rule: rules.RecordRule
    policy_excerpts: tuple[Annotated[str, Field(pattern=r"\S")], ...] = Field(min_length=1)


class DirectionalReviewV4(qa.Cited):
    necessary: ConditionV4 | None
    sufficient: ConditionV4 | None


_FORMATS: dict[str, tuple[str, type[DirectionalReview | DirectionalReviewV4]]] = {
    PROTOCOL: (PROMPT, DirectionalReview),
    PROTOCOL_V4: (PROMPT_V4, DirectionalReviewV4),
}


def prepare_review(
    public: dict[str, Any],
    *,
    semantic_target: dict[str, Any] | None,
    record_coverage: list[dict[str, Any]],
    review_id: str,
    protocol: str = PROTOCOL,
) -> dict[str, Any]:
    if protocol not in _FORMATS:
        raise ValueError("unsupported directional rule review protocol")
    prompt, model = _FORMATS[protocol]
    return review._prepare_request(
        public,
        semantic_target=semantic_target,
        record_coverage=record_coverage,
        review_id=review_id,
        protocol=protocol,
        prompt=prompt,
        response_model=model,
    )


def verify_review(
    capture: Capture,
) -> tuple[dict[str, Any], DirectionalReview | DirectionalReviewV4]:
    request, coverage = review._checked_request(capture, prepare_review)
    _, model = _FORMATS[request["protocol"]]
    result = model.model_validate(qa._strict(capture.reply_bytes))
    qa._cited(request, result)
    for condition in (result.necessary, result.sufficient):
        if condition is not None:
            review._verify_rule(
                request,
                coverage,
                condition.rule,
                condition.policy_excerpts
                if isinstance(condition, ConditionV4)
                else condition.policy_excerpt,
                result,
                require_all=False,
            )
    if result.necessary is not None and result.sufficient is not None:
        unknown: tuple[qa.FactReply, ...] = tuple("unknown" for _ in coverage)
        _, necessity, _ = rules._compile(result.necessary.rule, unknown, require_all=False)
        _, sufficiency, _ = rules._compile(result.sufficient.rule, unknown, require_all=False)
        solver = z3.Solver(ctx=necessity.ctx)
        if solver.check(sufficiency.translate(necessity.ctx), z3.Not(necessity)) != z3.unsat:
            raise ValueError("sufficient condition must imply the necessary condition")
    return request, result


def _supports(
    condition: Condition | ConditionV4 | None,
    facts: tuple[catalogue.CatalogueFact | None, ...],
    fields: list[dict[str, Any]],
    answer: rules.BinaryReply,
) -> tuple[int, ...]:
    if condition is None:
        return ()
    projected, used = rules.select_fields(condition.rule, len(fields))
    values: list[qa.FactReply] = []
    for index in used:
        fact = facts[index]
        if fact is not None:
            review._matching_fact(fields, index, fact)
        values.append("unknown" if fact is None else fact.reply)
    proof = rules.prove(projected, tuple(values))
    if proof is None or proof.answer != answer:
        return ()
    return tuple(used[index] for index in proof.support)


def _certificate(
    left: DirectionalReview | DirectionalReviewV4,
    right: DirectionalReview | DirectionalReviewV4,
    facts: tuple[catalogue.CatalogueFact | None, ...],
    fields: list[dict[str, Any]],
) -> review.CandidateRule | None:
    candidates = []
    condition_pairs: tuple[
        tuple[
            rules.BinaryReply,
            RuleDirection,
            Condition | ConditionV4 | None,
            Condition | ConditionV4 | None,
        ],
        ...,
    ] = (
        ("no", "necessary", left.necessary, right.necessary),
        ("yes", "sufficient", left.sufficient, right.sufficient),
    )
    for answer, direction, a, b in condition_pairs:
        # The observed literals must imply each reviewer's conclusion. A NO
        # certifies a necessary condition equal to the negation of that evidence.
        witnesses = _supports(a, facts, fields, answer), _supports(b, facts, fields, answer)
        if not all(witnesses):
            continue
        literals = []
        for index in sorted(set(witnesses[0]) | set(witnesses[1])):
            fact = facts[index]
            assert fact is not None and fact.reply != "unknown"
            expected = fact.reply if answer == "yes" else ("yes" if fact.reply == "no" else "no")
            literals.append(rules.RecordLiteral(field_index=index, equals=expected))
        formula = (tuple(literals),) if answer == "yes" else tuple((lit,) for lit in literals)
        candidates.append(review.CandidateRule(rules.RecordRule(any_of=formula), direction))
    if len(candidates) != 1:
        return None
    return candidates[0]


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
    """Register a shared, observation-specific proof from two directional reviews."""
    request, left = verify_review(first)
    other_request, right = verify_review(second)
    review._verify_pair(request, other_request)
    fields = request["fields"]
    if len(facts) != len(fields):
        raise ValueError("record facts must match all reviewed field definitions")
    candidate = _certificate(left, right, facts, fields)
    if candidate is None:
        return None
    return review._register_candidate(
        run_directory,
        request=request,
        candidate=candidate,
        facts=facts,
        captures=(first, second),
        argv=argv,
        cwd=cwd,
        timeout_seconds=timeout_seconds,
    )


def register_prospective_catalogue(
    run_directory: Path,
    *,
    first: Capture,
    second: Capture,
    facts: tuple[catalogue.CatalogueFact | None, ...],
    argv: list[str],
    cwd: Path,
    timeout_seconds: float,
) -> tuple[str, catalogue.CatalogueLookup] | None:
    """Admit joint directional rules, including before material facts are observed.

    The caller attests to source provenance as for the observed proof route.
    A missing fact is represented by an exact unknown, bound to a field-specific
    marker identifying the absence of an observation.
    """
    request, left = verify_review(first)
    other_request, right = verify_review(second)
    review._verify_pair(request, other_request)
    fields = request["fields"]
    if len(facts) != len(fields):
        raise ValueError("record facts must match all reviewed field definitions")
    necessary = (
        (left.necessary.rule, right.necessary.rule)
        if left.necessary is not None and right.necessary is not None
        else None
    )
    sufficient = (
        (left.sufficient.rule, right.sufficient.rule)
        if left.sufficient is not None and right.sufficient is not None
        else None
    )
    if necessary is None and sufficient is None:
        return None
    conditions, used = rules.DirectionalRules(necessary=necessary, sufficient=sufficient).project(
        len(fields)
    )
    if not conditions.has_reachable_outcome(len(used)):
        return None
    required = []
    for index in used:
        field = fields[index]
        fact = facts[index]
        if fact is None:
            absence = {"protocol": "answer-specific-unobserved-field-v1", "field": field}
            fact = catalogue.CatalogueFact(
                **field["record_identity"],
                question=field["primitive_question"],
                snapshot_sha256=io._digest(io._canonical(absence)),
                reply="unknown",
            )
        review._matching_fact(fields, index, fact)
        required.append((fact, field["policy_clause"]))
    return catalogue.register_catalogue(
        run_directory,
        request["public"],
        required=tuple(required),
        semantic_target=request["semantic_target"],
        argv=argv,
        cwd=cwd,
        timeout_seconds=timeout_seconds,
        directional_conditions=conditions,
        source_review_receipt_sha256s=review._review_receipt_pins((first, second)),
    )
