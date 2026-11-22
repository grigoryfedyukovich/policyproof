"""Assess one exact original question under both values of a primitive fact."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import Field, StringConstraints, model_validator

from bench import answer_specific_policy_qa_v1 as qa
from bench import source_branch_judgment as common
from bench import source_fidelity_review_v3 as source

PROTOCOL = "source-branch-judgment-v3"
PROTOCOL_BOUND_SOURCES = "source-branch-judgment-v4"
Branch = Literal["fact_false", "fact_true"]
_BRANCHES: tuple[Branch, Branch] = ("fact_false", "fact_true")
_Nonblank = Annotated[str, StringConstraints(pattern=r"\S")]
_Sha256 = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]
_CitationGroup = Annotated[tuple[str, ...], Field(min_length=1)]
_CitationGroups = Annotated[tuple[_CitationGroup, ...], Field(min_length=1)]

SOURCE_PROMPT = """Read the original policy, scenario and exact target. Evaluate
that same whole target on both branches. In fact_false assume the registered
primitive fact is false. In fact_true assume it is true. Change only that fact.
Keep every other stated fact, subject, time and kind of decision fixed. The
registered fact is a hypothesis about a possible dependency, not evidence that
either branch holds. If an assumption conflicts with reported facts, identify
the conflict and leave the branch unresolved.

For each branch cite the operative source. Give an answer only if that policy
and the stated case facts settle the whole question on the branch. Open
alternatives or a missing source rule leave the branch unresolved. A change
in procedure can leave permission unchanged. Check whether the original
question asks about that procedure, general permission, or an actual outcome.

Return one record for fact_false and one for fact_true with the bound request
and citation catalog hashes. A licensed branch requires a whole YES or NO.
An unresolved branch has answer null and states the gap. Use only the supplied
public evidence. This is a source assessment, with no publication authority."""
BOUND_SOURCE_PROMPT = (
    SOURCE_PROMPT
    + """

The required_sources map lists the operative citation groups for each branch.
For a licensed answer, cite at least one handle from every group on that branch.
If a required source does not settle the branch, explain the gap and leave the
branch unresolved. A source listed for a different branch cannot fill the gap."""
)


class FactCondition(common.Record):
    proposition: _Nonblank
    policy_quote: _Nonblank
    evidence_ids: tuple[str, ...] = Field(min_length=1)


class BranchJudgment(common.Record):
    branch: Branch
    policy_scope: Literal["licensed", "unresolved"]
    answer: Literal["yes", "no"] | None
    reason: _Nonblank
    evidence_ids: tuple[str, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def answer_matches_scope(self) -> BranchJudgment:
        if (self.answer is not None) != (self.policy_scope == "licensed"):
            raise ValueError("only a licensed branch can give a definite whole answer")
        return self


class SourceJudgment(common.Record):
    source_request_sha256: _Sha256
    citation_catalog_sha256: _Sha256
    branches: tuple[BranchJudgment, ...] = Field(min_length=2, max_length=2)


class BranchSources(common.Record):
    fact_false: _CitationGroups
    fact_true: _CitationGroups


def source_request(
    public: dict[str, Any],
    sealed_target: dict[str, Any],
    condition: dict[str, Any],
    *,
    required_sources: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Bind complementary assumptions to one cited primitive fact and whole target."""
    fact = FactCondition.model_validate(condition)
    request: dict[str, Any] = source.source_request(public, sealed_target)
    catalog = qa.legacy._citation_map(request)
    common._evidence(request["citation_catalog"], (fact,))
    citations = [catalog[key] for key in fact.evidence_ids]
    if any(
        row["source"] != "policy_text" for row in citations
    ) or not qa._matches_cited_policy_span(
        request["public"]["policy_text"], fact.policy_quote, citations
    ):
        raise ValueError("primitive fact must quote its cited policy condition")
    request.pop("request_sha256")
    request.update(
        protocol=PROTOCOL,
        stage="source_branch_judgment",
        prompt=SOURCE_PROMPT,
        condition=fact.model_dump(mode="json"),
        admitted_branches=list(_BRANCHES),
        schema=SourceJudgment.model_json_schema(),
    )
    if required_sources is not None:
        binding = BranchSources.model_validate(required_sources)
        for groups in (binding.fact_false, binding.fact_true):
            qa.legacy._check_evidence(
                catalog,
                tuple(citation for group in groups for citation in group),
                allowed_sources={"policy_text"},
            )
        request.update(
            protocol=PROTOCOL_BOUND_SOURCES,
            prompt=BOUND_SOURCE_PROMPT,
            required_sources=binding.model_dump(mode="json"),
        )
    sealed: dict[str, Any] = common._seal(request)
    return sealed


def assess_judgment(request: dict[str, Any], raw: dict[str, Any]) -> dict[str, Any]:
    """Record agreement only when both cited branches settle the original question."""
    try:
        expected = source_request(
            request["public"],
            request["sealed_target"],
            request["condition"],
            required_sources=request.get("required_sources"),
        )
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError("invalid bound source-branch request") from error
    if request != expected:
        raise ValueError("source-branch request differs from the canonical fact or target")
    reply = SourceJudgment.model_validate(raw)
    if (
        reply.source_request_sha256 != request["request_sha256"]
        or reply.citation_catalog_sha256 != request["citation_catalog_sha256"]
    ):
        raise ValueError("source judgment belongs to a different request or citation catalog")
    branches = {row.branch: row for row in reply.branches}
    if set(branches) != set(_BRANCHES):
        raise ValueError("source judgment must cover both complementary branches")
    common._evidence(request["citation_catalog"], reply.branches)
    policy_ids = {
        row["citation_id"] for row in request["citation_catalog"] if row["source"] == "policy_text"
    }
    if any(
        row.policy_scope == "licensed" and policy_ids.isdisjoint(row.evidence_ids)
        for row in reply.branches
    ):
        raise ValueError("licensed branch must cite operative policy text")
    requirements = request.get("required_sources")
    if requirements is not None:
        for row in reply.branches:
            if row.policy_scope == "licensed" and any(
                set(row.evidence_ids).isdisjoint(group) for group in requirements[row.branch]
            ):
                raise ValueError("licensed branch must cite every required source group")

    answers = {row.answer for row in reply.branches}
    status = (
        "source_unresolved"
        if None in answers
        else "determined"
        if len(answers) == 1
        else "fact_undetermined"
    )
    return {
        "status": status,
        "answer": next(iter(answers)) if status == "determined" else None,
        "branches": [branches[name].model_dump(mode="json") for name in _BRANCHES],
        "publication_authority": "none",
        "semantic_truth_verified": False,
    }
