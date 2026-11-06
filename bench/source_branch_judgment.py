"""Branch-aware source judgments for fact-uncertain threshold cases.

This additive source-reference layer separates uncertainty about which factual
branch holds from uncertainty about what the source means on a given branch. It
calls no models, grants no publication authority, and does not alter the v3
program-review contract or historical source-review records.
"""

from __future__ import annotations

import copy
import hashlib
import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

PROTOCOL = "source-branch-judgment-v1"
Branch = Literal["below35", "atleast35"]
BRANCH_ORDER = {"below35": 0, "atleast35": 1}

SOURCE_PROMPT = """Read the complete public policy, scenario and frozen target.
Judge every admitted threshold branch independently. Do not confuse uncertainty
about which factual branch is true with uncertainty about policy meaning.

For each admitted branch, identify the source-supported route used for the
factor-only answer and cite its evidence. Set policy_scope to licensed only when
the source rationale for that branch is licensed. Set it to unresolved when the
source meaning or scope needed for that branch remains unresolved, and state the
unresolved source qualification. Unknown numerical facts alone do not make
policy_scope unresolved. Different licensed routes may support the same answer on
different branches. Do not force an unresolved branch to a licensed status merely
to obtain cross-branch agreement.

Return exactly one branch record for every admitted branch and no others. The
factor-only answer is the answer to the frozen target under that branch, not a
claim of overall eligibility or complete policy coverage. Select evidence_ids
from the bound citation_catalog. Return the exact source request hash and citation
catalog hash. This is source-reference preparation only; it does not authorize a
program, certify English truth, or modify historical results."""


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class BranchJudgment(Record):
    branch: Branch
    supported_route: str = Field(min_length=1)
    factor_only_answer: Literal["yes", "no"]
    policy_scope: Literal["licensed", "unresolved"]
    reason: str = Field(min_length=1)
    unresolved_source_qualification: str | None = None
    evidence_ids: tuple[str, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def scope_qualification_matches_status(self) -> BranchJudgment:
        if self.policy_scope == "licensed" and self.unresolved_source_qualification is not None:
            raise ValueError("licensed branch cannot retain an unresolved source qualification")
        if self.policy_scope == "unresolved" and not self.unresolved_source_qualification:
            raise ValueError("unresolved branch requires an unresolved source qualification")
        return self


class SourceJudgment(Record):
    source_request_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    citation_catalog_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    branches: tuple[BranchJudgment, ...] = Field(min_length=1)


def canonical(value) -> bytes:
    return json.dumps(
        value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    ).encode()


def digest(value) -> str:
    return hashlib.sha256(canonical(value)).hexdigest()


def catalog_identity(public, catalog) -> str:
    return digest(dict(public_sha256=digest(public), entries=catalog))


def _seal(value):
    result = copy.deepcopy(value)
    result["request_sha256"] = digest(result)
    return result


def _unique(values, label):
    if len(values) != len(set(values)):
        raise ValueError("duplicate " + label)


def _evidence(catalog, records):
    known = {entry["citation_id"] for entry in catalog}
    for record in records:
        _unique(record.evidence_ids, "citation identity")
        if not set(record.evidence_ids) <= known:
            raise ValueError("unknown or foreign citation identity")


def _normalize_branches(admitted_branches) -> tuple[Branch, ...]:
    branches = tuple(admitted_branches)
    if not branches:
        raise ValueError("at least one threshold branch must be admitted")
    if len(branches) != len(set(branches)):
        raise ValueError("duplicate admitted threshold branch")
    if not set(branches) <= set(BRANCH_ORDER):
        raise ValueError("unknown admitted threshold branch")
    return tuple(sorted(branches, key=BRANCH_ORDER.__getitem__))


def source_request(public, sealed_target, admitted_branches):
    """Build a branch request from v3's validated public/target and citation catalog.

    Import the v3 stack only when constructing or validating a request. Its public
    and target checks and deterministic citation catalog remain authoritative.
    """
    from bench import source_fidelity_review_v3 as previous

    branches = _normalize_branches(admitted_branches)
    request = previous.source_request(public, sealed_target)
    request = copy.deepcopy(request)
    request.pop("request_sha256")
    request.update(
        protocol=PROTOCOL,
        stage="source_branch_judgment",
        prompt=SOURCE_PROMPT,
        admitted_branches=list(branches),
        schema=SourceJudgment.model_json_schema(),
    )
    return _seal(request)


def _verify_source(request):
    body = {key: value for key, value in request.items() if key != "request_sha256"}
    if digest(body) != request.get("request_sha256"):
        raise ValueError("source branch request binding changed")
    if request.get("protocol") != PROTOCOL or request.get("stage") != "source_branch_judgment":
        raise ValueError("unexpected source branch protocol or stage")
    if (
        request.get("prompt") != SOURCE_PROMPT
        or request.get("schema") != SourceJudgment.model_json_schema()
    ):
        raise ValueError("source branch prompt or schema changed")
    normalized = list(_normalize_branches(request.get("admitted_branches", ())))
    if request.get("admitted_branches") != normalized:
        raise ValueError("admitted threshold branches are not canonical")
    if request.get("citation_catalog_sha256") != catalog_identity(
        request.get("public"), request.get("citation_catalog")
    ):
        raise ValueError("citation catalog binding changed")
    # A recomputed hash binds bytes but does not prove that those bytes contain a
    # valid public input, a sealed target or genuine source spans. Reconstruct the
    # complete canonical request through v3's provenance checks before admission.
    try:
        expected = source_request(request["public"], request["sealed_target"], normalized)
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError("invalid source branch public input or sealed target") from error
    if request != expected:
        raise ValueError("source branch request differs from its canonical source or catalog")


def assess_judgment(request, raw):
    """Validate one branch-aware source judgment and derive its factor status."""
    _verify_source(request)
    reply = SourceJudgment.model_validate(raw)
    if reply.source_request_sha256 != request["request_sha256"]:
        raise ValueError("source judgment belongs to a different source request")
    if reply.citation_catalog_sha256 != request["citation_catalog_sha256"]:
        raise ValueError("source judgment belongs to a different citation catalog")

    branch_names = [record.branch for record in reply.branches]
    _unique(branch_names, "threshold branch")
    expected = set(request["admitted_branches"])
    actual = set(branch_names)
    if actual != expected:
        missing = sorted(expected - actual, key=BRANCH_ORDER.__getitem__)
        foreign = sorted(actual - expected, key=BRANCH_ORDER.__getitem__)
        raise ValueError(f"branch coverage mismatch: missing={missing}, foreign={foreign}")
    _evidence(request["citation_catalog"], reply.branches)

    ordered = sorted(reply.branches, key=lambda record: BRANCH_ORDER[record.branch])
    branch_summary = [
        dict(
            branch=record.branch,
            supported_route=record.supported_route,
            factor_only_answer=record.factor_only_answer,
            policy_scope=record.policy_scope,
        )
        for record in ordered
    ]
    if any(record.policy_scope == "unresolved" for record in ordered):
        status = "source_unresolved"
        factor_answer = None
    else:
        answers = {record.factor_only_answer for record in ordered}
        if len(answers) == 1:
            status = "determined"
            factor_answer = next(iter(answers))
        else:
            status = "fact_undetermined"
            factor_answer = None

    return dict(
        publication_authority="none",
        semantic_truth_verified=False,
        status=status,
        factor_only_answer=factor_answer,
        admitted_branches=list(request["admitted_branches"]),
        branches=branch_summary,
    )
