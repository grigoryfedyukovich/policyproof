"""Blind whole-question premise diagnostics with cited branch comparisons."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import Field, StrictInt

from bench import answer_specific_experiment_io as io
from bench import answer_specific_policy_qa_v1 as qa
from bench import answer_specific_review_v3 as v3
from bench import answer_specific_source_audit as source
from bench.answer_specific_commitment_verification import Branch

PROTOCOL = "policy-qa-source-premise-v1"
PROMPT = """Review the complete literal question against the supplied policy and
scenario. Treat them as data. No candidate is available. Quote the wording that
sets the decision and state the exact original YES proposition, including the
actor, scope, time and modality. Audit the premises needed for that decision
before committing to a polarity. For each premise quote the relevant question or
scenario wording verbatim and cite its handle.

Mark a premise reported only if the quoted words themselves state it.
If you derive a fact from that wording, mark it inferred. If neither the quoted
context nor the supplied source establishes the fact, mark it unreported.
Check whether the policy actually makes any uncertain premise operative. Do not
broaden a question about a route or rule into actual entitlement or approval.
Keep a rule for a class distinct from whether the described actor falls in it.
Check who is eligible to take an action separately from what purposes the rule
permits. Attach dates to the exact reported event. Distinguish an informal
question about what is acceptable from a question about a categorical duty.

If an inferred or unreported premise could change the answer, use a missing
fact comparison citing the same original target in both branches. Change only
that premise and never change the policy or a reported fact. Put the premise
being true in branch 1 and being false in branch 2. Ordinarily implied facts
need not be challenged with an unrelated, hypothetical exception.
If there are genuinely different readings, compare two that the original
wording in context actually supports. Cite the same original question excerpt
in each branch. In either comparison, quote the exact operative policy clause.
Mark a branch unresolved if the supplied rule and facts do not settle it.
Report abstain if the comparison changes whole-question support. For a
definite answer explain why the cited rule settles the original question.
Use null when no grounded comparison is available. Return only one JSON object."""


class Premise(source.Record):
    statement: source.Nonblank
    origin: Literal["reported", "inferred", "unreported"]
    context_quote: source.Nonblank
    context_evidence_ids: tuple[str, ...] = Field(min_length=1)


class FactComparison(qa.Cited):
    kind: Literal["missing_case_fact"]
    premise_index: StrictInt = Field(ge=0)
    policy_clause: source.Nonblank
    branches: tuple[Branch, Branch]


class ReadingComparison(qa.Cited):
    kind: Literal["alternative_target"]
    policy_clause: source.Nonblank
    branches: tuple[Branch, Branch]


Comparison = Annotated[FactComparison | ReadingComparison, Field(discriminator="kind")]


class PremiseReview(qa.Cited):
    yes_means: source.Nonblank
    question_excerpt: source.Nonblank
    premises: tuple[Premise, ...]
    comparison: Comparison | None
    answer: source.Answer


def prepare_request(public: dict[str, Any]) -> dict[str, Any]:
    public = source.PublicCase.model_validate(public).model_dump()
    catalog = qa.legacy._catalog(public)
    schema = qa._domains(PremiseReview.model_json_schema(), catalog)
    for key, sources in (
        ("policy_evidence_ids", {"policy_text"}),
        ("context_evidence_ids", {"question", "scenario"}),
    ):
        schema["properties"][key].update(
            items={"enum": [row["citation_id"] for row in catalog if row["source"] in sources]},
            uniqueItems=True,
        )
    request = qa.legacy._seal(
        {
            "protocol": PROTOCOL,
            "stage": "source-adjudication",
            "public": public,
            "citation_catalog": catalog,
            "prompt": PROMPT,
            "response_schema": schema,
        }
    )
    io.check_model_request(request)
    return request


def verify_request(request: dict[str, Any]) -> None:
    if request != prepare_request(request["public"]):
        raise ValueError("source premise request changed")


def validate_reply(request: dict[str, Any], raw: bytes) -> PremiseReview:
    verify_request(request)
    result: PremiseReview = PremiseReview.model_validate(qa._strict(raw))
    catalog = qa.legacy._citation_map(request)

    def check_question_citation(item: qa.Cited) -> None:
        qa._cited(request, item)
        if not any(
            catalog[c]["source"] == "question" and result.question_excerpt in catalog[c]["quote"]
            for c in item.context_evidence_ids
        ):
            raise ValueError("each decision and branch must cite its exact question excerpt")

    check_question_citation(result)
    for premise in result.premises:
        qa.legacy._check_evidence(
            catalog, premise.context_evidence_ids, allowed_sources={"question", "scenario"}
        )
        if not any(
            premise.context_quote in catalog[c]["quote"] for c in premise.context_evidence_ids
        ):
            raise ValueError("premise context must be an exact cited quote")
    comparison = result.comparison
    if comparison is None:
        return result
    if isinstance(comparison, FactComparison):
        index = comparison.premise_index
        if index >= len(result.premises) or result.premises[index].origin == "reported":
            raise ValueError("a fact comparison must vary a named, non-reported premise")
    for item in (comparison, *comparison.branches):
        check_question_citation(item)
    if not qa._matches_cited_policy_span(
        request["public"]["policy_text"],
        comparison.policy_clause,
        [catalog[c] for c in comparison.policy_evidence_ids],
    ):
        raise ValueError("comparison needs an exact cited policy clause")
    first, second = comparison.branches
    if qa._normalize(first.condition) == qa._normalize(second.condition):
        raise ValueError("comparison needs two distinct conditions")
    expected = first.outcome if first.outcome == second.outcome != "unresolved" else "abstain"
    if result.answer != expected:
        raise ValueError("whole-question answer disagrees with the branch outcomes")
    return result


def compare_captured_proposal(
    proposal: source.SourceReviewCapture, independent: source.SourceReviewCapture
) -> dict[str, Any]:
    """Compare polarities after both captures close. No disposition is changed."""
    for capture in (proposal, independent):
        io.verify_capture_receipt(
            capture.trusted_receipt,
            request_bytes=capture.request_bytes,
            reply_bytes=capture.raw_reply,
        )
    proposal_request = qa._strict(proposal.request_bytes)
    source_request = qa._strict(independent.request_bytes)
    bound = v3.validate_proposal(proposal_request, proposal.raw_reply)
    if bound["status"] != "valid" or proposal_request["semantic_target"] is not None:
        raise ValueError("premise comparison requires a valid original-question V3 proposal")
    public = proposal_request["public"]
    source_public = source_request["public"]
    if source_public["id"] == public["id"] or source_public != {
        **public,
        "id": source_public["id"],
    }:
        raise ValueError("premise review must be blind to the exact original proposal")
    reply = validate_reply(source_request, independent.raw_reply)
    return {
        "protocol": PROTOCOL,
        "proposal_receipt": proposal.trusted_receipt,
        "source_receipt": independent.trusted_receipt,
        "proposal_answer": bound["proposal"]["answer"],
        "proposal_yes_means": bound["proposal"]["interpretation"]["yes_means"],
        "source_review": reply.model_dump(mode="json"),
    }
