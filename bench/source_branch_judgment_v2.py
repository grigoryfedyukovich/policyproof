"""Registered threshold branches for source-only judgments across quantities.

This additive version binds branch identifiers and quantitative meanings to a
canonical v3 source request. It does not change the frozen care-specific v1 or
the v3 program-review contract, and does not verify policy or measurement truth.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Literal

from pydantic import Field, field_validator, model_validator

from bench import source_branch_judgment as previous

PROTOCOL = "source-branch-judgment-v2"
BRANCH_ID_PATTERN = r"^[a-z][a-z0-9_]{0,31}$"
DECIMAL_PATTERN = r"^-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?$"
RELATION_ORDER = {"lt": 0, "ge": 1}
Record = previous.Record
canonical, digest = previous.canonical, previous.digest
catalog_identity = previous.catalog_identity
_seal, _unique, _evidence = previous._seal, previous._unique, previous._evidence

SOURCE_PROMPT = """Read the complete public policy, scenario and frozen target.
The registered branch_partition identifies one quantity, its unit and exact
threshold, with two complementary relations: lt means less than the threshold;
ge means greater than or equal to it. Read each branch's registered identifier
and meaning. Use the registered quantity and threshold rather than inferring
them from a branch name. Only the registered admitted_branches are candidate
cases for this request. Registration is an operator hypothesis, not verified
policy or measurement truth. Judge the source relation on each branch under its
registered assumption; preserve any source meaning qualification rather than
confusing it with uncertainty about which numerical branch holds.

Judge every admitted branch independently. Do not confuse uncertainty about
which factual branch holds with uncertainty about policy meaning. For each
branch, identify the source-supported route for the factor-only answer and cite
its evidence. Set policy_scope to licensed only when that branch's source
rationale is licensed. An unresolved source meaning or scope must retain its
qualification. Unknown numerical facts alone do not make policy_scope
unresolved. Different licensed routes may support the same answer on different
branches. Do not force an unresolved branch to licensed merely to obtain a
common answer.

Return exactly one branch record for every admitted branch and no others. The
factor-only answer addresses the frozen target under that branch, not overall
eligibility or complete policy coverage. Use the exact short evidence_ids from
the bound citation_catalog. Copy request_sha256 into source_request_sha256 and
copy citation_catalog_sha256 exactly. This is fallible source-reference
preparation only: no program authorization, semantic certification, historical
relabeling, external sources, candidates or feedback retries."""


class BranchDefinition(Record):
    branch_id: str = Field(pattern=BRANCH_ID_PATTERN)
    relation: Literal["lt", "ge"]
    meaning: str = Field(min_length=1)

    @field_validator("meaning")
    @classmethod
    def meaningful_text(cls, value):
        if not value.strip():
            raise ValueError("branch meaning must contain non-whitespace text")
        return value


class ThresholdPartition(Record):
    quantity_description: str = Field(min_length=1)
    unit: str = Field(min_length=1)
    threshold: str = Field(pattern=DECIMAL_PATTERN)
    threshold_evidence_ids: tuple[str, ...] = Field(min_length=1)
    branches: tuple[BranchDefinition, ...] = Field(min_length=2, max_length=2)

    @field_validator("quantity_description", "unit")
    @classmethod
    def meaningful_text(cls, value):
        if not value.strip():
            raise ValueError("quantity and unit must contain non-whitespace text")
        return value

    @field_validator("threshold")
    @classmethod
    def canonical_decimal(cls, value):
        # Only exact decimal strings are accepted; no binary-float rounding or
        # non-finite/scientific notation is hidden in the registered boundary.
        number = Decimal(value)
        text = format(number, "f").rstrip("0").rstrip(".") if "." in value else value
        return "0" if number == 0 else text

    @model_validator(mode="after")
    def complementary_branches(self):
        _unique([branch.branch_id for branch in self.branches], "registered branch identity")
        if {branch.relation for branch in self.branches} != set(RELATION_ORDER):
            raise ValueError("partition requires exactly complementary lt and ge branches")
        _unique(self.threshold_evidence_ids, "threshold citation identity")
        return self


class BranchJudgment(previous.BranchJudgment):
    branch: str = Field(pattern=BRANCH_ID_PATTERN)


class SourceJudgment(Record):
    source_request_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    citation_catalog_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    branches: tuple[BranchJudgment, ...] = Field(min_length=1)


def _normalize_partition(raw):
    partition = ThresholdPartition.model_validate(raw).model_dump(mode="json")
    partition["branches"].sort(key=lambda branch: RELATION_ORDER[branch["relation"]])
    return partition


def _normalize_admitted(partition, admitted_branches):
    admitted = tuple(admitted_branches)
    if not admitted:
        raise ValueError("at least one registered branch must be admitted")
    _unique(admitted, "admitted branch identity")
    registered = [branch["branch_id"] for branch in partition["branches"]]
    if not set(admitted) <= set(registered):
        raise ValueError("unknown admitted branch identity")
    return [branch_id for branch_id in registered if branch_id in set(admitted)]


def source_request(public, sealed_target, branch_partition, admitted_branches):
    """Bind a two-sided threshold partition to canonical source/target evidence.

    The lt/ge partition is structurally exhaustive over a numeric quantity. Its
    quantity, unit, threshold and admitted subset still require source audit.
    Threshold evidence must identify real policy spans in v3's citation catalog.
    """
    from bench import source_fidelity_review_v3 as v3

    partition = _normalize_partition(branch_partition)
    admitted = _normalize_admitted(partition, admitted_branches)
    request = v3.source_request(public, sealed_target)
    catalog = {entry["citation_id"]: entry for entry in request["citation_catalog"]}
    for evidence_id in partition["threshold_evidence_ids"]:
        if evidence_id not in catalog or catalog[evidence_id]["source"] != "policy_text":
            raise ValueError("threshold evidence must identify a bound policy citation")
    request.pop("request_sha256")
    request.update(
        protocol=PROTOCOL,
        stage="source_branch_judgment",
        prompt=SOURCE_PROMPT,
        branch_partition=partition,
        admitted_branches=admitted,
        schema=SourceJudgment.model_json_schema(),
    )
    return _seal(request)


def _verify_source(request):
    body = {key: value for key, value in request.items() if key != "request_sha256"}
    if digest(body) != request.get("request_sha256"):
        raise ValueError("source branch request binding changed")
    try:
        expected = source_request(
            request["public"],
            request["sealed_target"],
            request["branch_partition"],
            request["admitted_branches"],
        )
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError("invalid canonical source, target or branch partition") from error
    if request != expected:
        raise ValueError("source branch request differs from its canonical source or partition")


def assess_judgment(request, raw):
    """Validate exact registered coverage and aggregate licensed branch answers."""
    _verify_source(request)
    reply = SourceJudgment.model_validate(raw)
    if reply.source_request_sha256 != request["request_sha256"]:
        raise ValueError("source judgment belongs to a different source request")
    if reply.citation_catalog_sha256 != request["citation_catalog_sha256"]:
        raise ValueError("source judgment belongs to a different citation catalog")
    names = [branch.branch for branch in reply.branches]
    _unique(names, "branch identity")
    if set(names) != set(request["admitted_branches"]):
        raise ValueError("branch coverage differs from the exact admitted identities")
    _evidence(request["citation_catalog"], reply.branches)
    records = {branch.branch: branch for branch in reply.branches}
    ordered = [records[name] for name in request["admitted_branches"]]
    if any(branch.policy_scope == "unresolved" for branch in ordered):
        status, answer = "source_unresolved", None
    else:
        answers = {branch.factor_only_answer for branch in ordered}
        status = "determined" if len(answers) == 1 else "fact_undetermined"
        answer = next(iter(answers)) if len(answers) == 1 else None
    return dict(
        publication_authority="none",
        semantic_truth_verified=False,
        status=status,
        factor_only_answer=answer,
        admitted_branches=list(request["admitted_branches"]),
        branches=[
            dict(
                branch=branch.branch,
                supported_route=branch.supported_route,
                factor_only_answer=branch.factor_only_answer,
                policy_scope=branch.policy_scope,
            )
            for branch in ordered
        ],
    )
