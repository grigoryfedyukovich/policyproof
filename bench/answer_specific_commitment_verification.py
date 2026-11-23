"""Bound a focused counterexample review to a captured binary prediction."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import Field, model_validator

from bench import answer_specific_experiment_io as io
from bench import answer_specific_policy_qa_v1 as qa
from bench.answer_specific_source_audit import Nonblank, Sha256

PROTOCOL = "policy-qa-commitment-verification-v1"
PROTOCOL_V2 = "policy-qa-commitment-verification-v2"
PROTOCOL_V3 = "policy-qa-commitment-verification-v3"
PROTOCOLS = frozenset({PROTOCOL, PROTOCOL_V2, PROTOCOL_V3})
PROMPT = """Check the captured binary answer against the literal original question,
reported scenario and supplied policy. A defect must identify one missing case fact
or genuine alternative meaning of the original question. Find two readings or
completions consistent with the same reported scenario. Hold the policy and all
other facts fixed. One branch must support the candidate polarity. The other must
support the opposite polarity or leave the answer unresolved for a cited reason.
Quote the literal question wording and a policy clause that makes the difference
matter. Explain each branch with its own policy and context citations. Preserve any
condition explicit in the question. A narrower route or situation changes the
answer only if the original question and scenario leave that distinction open.
Avoid hypothetical prerequisites that the supplied policy does not make material.
If you cannot establish this counterexample, retain. Retain means this check did
not establish a defect. Never propose a replacement answer. Return only the JSON
object conforming to response_schema."""

SCOPE_GUIDANCE = """
First anchor the subject, action, modality, conditions and time of the literal
question in its reported scenario. Treat the candidate's stated interpretation
as a hypothesis to check against that target. Preserve restrictions and
assumptions the question or scenario already supplies.

For a missing-fact witness, keep that target identical across both branches.
The supplied rule must make the unreported fact operative for that target.
When someone asks about an actual obligation or result, distinguish it from a
claim that the same outcome is required regardless of an unreported election
or exception. Do not let a universal claim substituted by the candidate settle
the actual-case question.

For an alternative-target witness, both readings must follow naturally from
the original wording in context. Do not add a stronger proposition, convert
permission to impose a condition into permission to impose a later sanction,
or turn a question about planning for an event into a deadline to complete the
underlying action. Do not add a separate procedural hurdle to a question
limited to the operation of a rule. If you cannot cite wording that supports
the alternative at the same level of scope, retain.
"""


class Candidate(qa.legacy.Record):
    answer: Literal["yes", "no"]
    yes_means: Nonblank
    scope: Nonblank
    rationale: Nonblank


class Branch(qa.Cited):
    condition: Nonblank
    outcome: Literal["yes", "no", "unresolved"]


class Counterexample(qa.Cited):
    kind: Literal["missing_case_fact", "alternative_target"]
    question_excerpt: Nonblank
    difference: Nonblank
    policy_clause: Nonblank
    branches: tuple[Branch, Branch]


class Verification(qa.Cited):
    decision: Literal["retain", "withhold"]
    counterexample: Counterexample | None = Field(...)

    @model_validator(mode="after")
    def require_counterexample(self) -> Verification:
        if (self.decision == "withhold") != (self.counterexample is not None):
            raise ValueError("withholding requires a counterexample")
        return self


class Parent(qa.legacy.Record):
    input_sha256: Sha256
    reply_sha256: Sha256


def _request(
    public: dict[str, Any], candidate: Candidate, parent: Parent, *, protocol: object
) -> dict[str, Any]:
    if not isinstance(protocol, str) or protocol not in PROTOCOLS:
        raise ValueError("unsupported commitment verification protocol")
    public = qa.legacy.PublicCase.model_validate(public).model_dump()
    catalog = qa.legacy._catalog(public)
    schema = qa._domains(Verification.model_json_schema(), catalog)
    prompt = PROMPT
    if protocol in (PROTOCOL_V2, PROTOCOL_V3):
        question_ids = [row["citation_id"] for row in catalog if row["source"] == "question"]
        if not question_ids:
            raise ValueError("commitment verification V2 requires a question citation")
        prompt += (
            "\nFor a withhold, include a question citation in the context_evidence_ids of "
            "the counterexample and of each of its two branches. In all three arrays, the "
            "question citation must contain the exact question_excerpt. The available question "
            f"citation IDs are {', '.join(question_ids)}. Also cite relevant scenario facts."
        )
        for name in ("Counterexample", "Branch"):
            schema["$defs"][name]["properties"]["context_evidence_ids"]["contains"] = {
                "enum": question_ids
            }
    if protocol == PROTOCOL_V3:
        prompt += SCOPE_GUIDANCE
    request = qa.legacy._seal(
        {
            "protocol": protocol,
            "stage": "commitment-verification",
            "public": public,
            "prompt": prompt,
            "citation_catalog": catalog,
            "candidate": candidate.model_dump(),
            "parent": parent.model_dump(),
            "response_schema": schema,
        }
    )
    io.check_model_request(request)
    return request


def prepare_verification(
    prediction_input: bytes,
    prediction_reply: bytes,
    receipt: dict[str, Any],
    *,
    protocol: str = PROTOCOL,
) -> dict[str, Any]:
    """Freeze an evaluator-bound review of one exact archived first reply."""
    io.verify_capture_receipt(receipt, request_bytes=prediction_input, reply_bytes=prediction_reply)
    request = qa._strict(prediction_input)
    result = qa.validate_prediction(
        request,
        prediction_reply,
        trusted_prediction_receipt=(
            receipt if request["protocol"] in qa._CAPTURE_BOUND_PREDICTIONS else None
        ),
    )
    if result["status"] != "valid" or result["proposal"]["answer"] not in {"yes", "no"}:
        raise ValueError("commitment verification requires a valid first binary")
    proposal = result["proposal"]
    return _request(
        request["public"],
        Candidate(
            answer=proposal["answer"],
            yes_means=proposal["interpretation"]["yes_means"],
            scope=proposal["interpretation"]["scope"],
            rationale=proposal["rationale"],
        ),
        Parent(input_sha256=receipt["request_sha256"], reply_sha256=receipt["raw_sha256"]),
        protocol=protocol,
    )


def verify_request(request: dict[str, Any]) -> None:
    candidate = Candidate.model_validate(request.get("candidate"))
    parent = Parent.model_validate(request.get("parent"))
    if request != _request(request["public"], candidate, parent, protocol=request.get("protocol")):
        raise ValueError("commitment verification request changed")


def validate_reply(request: dict[str, Any], raw: bytes) -> Verification:
    """Check structural grounding. Semantic support still needs evaluation."""
    verify_request(request)
    result: Verification = Verification.model_validate(qa._strict(raw))
    qa._cited(request, result)
    if (example := result.counterexample) is None:
        return result
    catalog = qa.legacy._citation_map(request)
    for item in (example, *example.branches):
        qa._cited(request, item)
        if not any(
            catalog[c]["source"] == "question" and example.question_excerpt in catalog[c]["quote"]
            for c in item.context_evidence_ids
        ):
            raise ValueError("counterexample and branches must cite the quoted question wording")
    if not qa._matches_cited_policy_span(
        request["public"]["policy_text"],
        example.policy_clause,
        [catalog[c] for c in example.policy_evidence_ids],
    ):
        raise ValueError("counterexample must quote its cited policy clause")
    if qa._normalize(example.difference) in {
        qa._normalize(request["public"]["question"]),
        qa._normalize(request["candidate"]["yes_means"]),
        "yes",
        "no",
    }:
        raise ValueError("the answer itself cannot be the difference between branches")
    if len({qa._normalize(b.condition) for b in example.branches}) != 2:
        raise ValueError("counterexample must contain two distinct conditions")
    outcomes = {b.outcome for b in example.branches}
    if len(outcomes) != 2 or request["candidate"]["answer"] not in outcomes:
        raise ValueError("counterexample must include the candidate outcome and a distinct outcome")
    return result
