"""Answer-specific proposal/review V3 with claim-material uncertainty handling.

V3 is additive. Frozen V1/V2 requests and replies continue to use
``bench.answer_specific_review`` unchanged. The V3 model response authors each
finding or concern once. Scope judgments, reverse links, and blocker materiality
are derived and checked in code.
"""

from __future__ import annotations

import copy
from typing import Any, Literal, cast

from pydantic import Field, StrictInt, model_validator

from bench import answer_specific_policy_qa_v1 as wire
from bench import answer_specific_reference_v3 as reference
from bench import answer_specific_review as previous
from bench.answer_specific_review import Record

PROPOSAL_PROTOCOL = "answer-specific-proposal-v3"
CHALLENGE_PROTOCOL = "answer-specific-challenge-v3"

PROPOSAL_PROMPT = """Read the complete frozen policy, literal question and literal scenario.
Propose a cited answer to that exact question. YES and NO are both allowed; abstain when
source support is insufficient. State the literal YES proposition and preserve its answer
mode, quantifier, time, scope and explicit conditions. Distinguish route existence,
permission to apply, actual eligibility, likely outcome, approved outcome and guaranteed
approval. Do not narrow the question to a weaker claim. Preserve missing facts as explicit
uncertainty. Cite only local handles from citation_catalog. Return exactly one schema-root
AnswerProposalV3 JSON object and no evaluator labels, prior scores, or provenance fields."""

CHALLENGE_PROMPT = """Independently challenge this exact proposed answer against the complete
policy, literal question and literal scenario. Author each atomic defect or concern once,
using original component IDs and local citation handles. Do not author aggregate judgments,
scope unions, or reverse links; code derives those. For every proposal uncertainty, and for
every answer-sensitive concern you add, assess its effect on the exact frozen claim frame.
An uncertainty about an unclaimed consequence must not defeat the answer. A decisive source
gap may withhold without an invented opposite world, but identify the exact unsupported
step. A concrete defeating completion must preserve the complete fixed claim and every
reported observed fact. Do not silently replace route existence with eligibility, likely
outcome with guaranteed approval, or any other weaker/stronger target. Do not flip polarity.
Return exactly one schema-root AnswerChallengeV3 JSON object."""

AnswerModeV3 = Literal[
    "route_exists",
    "permission",
    "permission_to_apply",
    "obligation",
    "eligibility",
    "likely_outcome",
    "approved_outcome",
    "guaranteed_approval",
    "guidance",
    "fact",
    "unresolved",
]
Quantifier = reference.Quantifier
ScopeName = Literal["target_alignment", "scenario_derivation", "included_commitment_fidelity"]


class ClaimFrame(Record):
    answer_mode: AnswerModeV3
    quantifier: Quantifier
    time: str = Field(min_length=1)
    scope: str = Field(min_length=1)
    explicit_conditions: tuple[str, ...] = ()

    @model_validator(mode="after")
    def unique_conditions(self) -> ClaimFrame:
        if len(self.explicit_conditions) != len(set(self.explicit_conditions)):
            raise ValueError("duplicate explicit condition")
        return self


class InterpretationV3(ClaimFrame):
    yes_means: str = Field(min_length=1)
    evidence_ids: tuple[str, ...] = ()


class GroundV3(previous.GroundV2):
    pass


class UncertaintyV3(previous.Uncertainty):
    pass


class AnswerProposalV3(Record):
    answer: Literal["yes", "no", "abstain"]
    interpretation: InterpretationV3
    grounds: tuple[GroundV3, ...]
    decisive_ground_indices: tuple[StrictInt, ...]
    rationale: str = Field(min_length=1)
    uncertainties: tuple[UncertaintyV3, ...] = ()

    @model_validator(mode="after")
    def complete(self) -> AnswerProposalV3:
        if len(set(self.decisive_ground_indices)) != len(self.decisive_ground_indices):
            raise ValueError("duplicate decisive ground index")
        if any(index < 0 or index >= len(self.grounds) for index in self.decisive_ground_indices):
            raise ValueError("decisive ground index is out of range")
        for uncertainty in self.uncertainties:
            if len(set(uncertainty.affected_ground_indices)) != len(
                uncertainty.affected_ground_indices
            ):
                raise ValueError("duplicate affected ground index")
            if any(
                index < 0 or index >= len(self.grounds)
                for index in uncertainty.affected_ground_indices
            ):
                raise ValueError("uncertainty ground index is out of range")
        if self.answer in {"yes", "no"}:
            if not self.decisive_ground_indices:
                raise ValueError("binary proposal needs a decisive support set")
            if self.interpretation.answer_mode == "unresolved":
                raise ValueError("binary proposal needs a resolved answer mode")
        return self


def _claim_frame(proposal: dict[str, Any]) -> dict[str, Any]:
    interpretation = proposal["interpretation"]
    return cast(
        dict[str, Any],
        ClaimFrame(
            answer_mode=interpretation["answer_mode"],
            quantifier=interpretation["quantifier"],
            time=interpretation["time"],
            scope=interpretation["scope"],
            explicit_conditions=tuple(interpretation.get("explicit_conditions", [])),
        ).model_dump(mode="json"),
    )


def prepare_proposal(
    public_case: dict[str, Any] | previous.PublicCase,
    *,
    semantic_target: dict[str, Any] | None = None,
    source_snapshot_identity: str | None = None,
) -> dict[str, Any]:
    public = previous.PublicCase.model_validate(public_case).model_dump(mode="json")
    if semantic_target is not None:
        previous.source_review.evaluation.verify_target(public, semantic_target)
        semantic_target = copy.deepcopy(semantic_target)
    snapshot = source_snapshot_identity or previous._default_snapshot_identity(public)
    if not isinstance(snapshot, str) or not snapshot:
        raise ValueError("source_snapshot_identity must be nonempty")
    catalog = previous._catalog(public)
    body = {
        "protocol": PROPOSAL_PROTOCOL,
        "stage": "proposal",
        "prompt": PROPOSAL_PROMPT,
        "public": public,
        "semantic_target": semantic_target,
        "public_sha256": previous.digest(public),
        "question_scenario_sha256": previous.digest(
            {"question": public["question"], "scenario": public["scenario"]}
        ),
        "citation_catalog": catalog,
        "citation_catalog_sha256": previous._catalog_identity(public, catalog),
        "source_snapshot_identity": snapshot,
        "target_input_binding": previous.target_input_binding(public, catalog),
        "response_schema": AnswerProposalV3.model_json_schema(),
    }
    return previous._seal(body)


def verify_proposal_request(request: dict[str, Any]) -> None:
    if not isinstance(request, dict) or request.get("protocol") != PROPOSAL_PROTOCOL:
        raise ValueError("not an answer-specific V3 proposal request")
    try:
        rebuilt = prepare_proposal(
            request["public"],
            semantic_target=request["semantic_target"],
            source_snapshot_identity=request["source_snapshot_identity"],
        )
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError("V3 proposal request is incomplete or foreign") from error
    if rebuilt != request:
        raise ValueError("V3 proposal request binding or reconstruction changed")


def _validate_proposal_semantics(request: dict[str, Any], proposal: AnswerProposalV3) -> None:
    catalog = previous._citation_map(request)
    previous._check_evidence(catalog, proposal.interpretation.evidence_ids)
    for ground in proposal.grounds:
        allowed = None
        if ground.kind == "source_rule":
            allowed = {"policy_text"}
        elif ground.kind == "observed_fact":
            allowed = {"question", "scenario"}
        previous._check_evidence(catalog, ground.evidence_ids, allowed_sources=allowed)
    for uncertainty in proposal.uncertainties:
        previous._check_evidence(catalog, uncertainty.evidence_ids)


def _bound_semantic(proposal: AnswerProposalV3) -> dict[str, Any]:
    value: dict[str, Any] = proposal.model_dump(mode="json")
    value["grounds"] = [
        {"component_id": f"g{index:03d}", **ground} for index, ground in enumerate(value["grounds"])
    ]
    value["uncertainties"] = [
        {"uncertainty_id": f"u{index:03d}", **uncertainty}
        for index, uncertainty in enumerate(value["uncertainties"])
    ]
    return value


def validate_proposal(request: dict[str, Any], raw_bytes: bytes) -> dict[str, Any]:
    verify_proposal_request(request)
    raw_sha256 = previous._bytes_digest(raw_bytes) if isinstance(raw_bytes, bytes) else None
    base = {
        "request_sha256": request["request_sha256"],
        "citation_catalog_sha256": request["citation_catalog_sha256"],
        "raw_sha256": raw_sha256,
    }
    try:
        if not isinstance(raw_bytes, bytes):
            raise TypeError("V3 proposal response must be raw bytes")
        value = wire._strict(raw_bytes)
        proposal = AnswerProposalV3.model_validate(value)
        _validate_proposal_semantics(request, proposal)
    except (TypeError, ValueError) as error:
        return {
            **base,
            "status": "invalid",
            "operational_reason": "proposal_invalid",
            "error": str(error),
        }
    return {
        **base,
        "status": "valid",
        "operational_reason": None,
        "proposal": _bound_semantic(proposal),
    }


def verify_proposal_binding(request: dict[str, Any], bound: dict[str, Any]) -> None:
    verify_proposal_request(request)
    if (
        not isinstance(bound, dict)
        or bound.get("request_sha256") != request["request_sha256"]
        or bound.get("citation_catalog_sha256") != request["citation_catalog_sha256"]
    ):
        raise ValueError("V3 proposal artifact belongs to a different request")


IssueSeverity = Literal["defect", "concern"]
IssueKind = Literal[
    "target_meaning",
    "source_mismatch",
    "derivation_error",
    "missing_support",
    "other",
]
BlockerEffect = Literal[
    "cannot_change_claim",
    "defeating_completion",
    "decisive_source_gap",
    "unknown",
]


class AtomicIssue(Record):
    issue_id: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_-]*$")
    severity: IssueSeverity
    kind: IssueKind
    affected_component_ids: tuple[str, ...] = Field(min_length=1)
    reason: str = Field(min_length=1)
    evidence_ids: tuple[str, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def coherent_kind(self) -> AtomicIssue:
        if self.kind == "missing_support" and self.severity != "concern":
            raise ValueError("missing support is an unresolved concern, not a demonstrated defect")
        if self.kind == "derivation_error" and self.severity != "defect":
            raise ValueError("a derivation error must be a demonstrated defect")
        return self


class DefeatingCompletion(Record):
    fixed_claim: ClaimFrame
    preserved_reported_fact_component_ids: tuple[str, ...] = ()
    additional_assumptions: tuple[str, ...] = Field(min_length=1)
    opposite_result_reason: str = Field(min_length=1)
    evidence_ids: tuple[str, ...] = Field(min_length=1)


class BlockerAssessment(Record):
    blocker_id: str = Field(pattern=r"^b[0-9]{3}$")
    source_id: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_-]*$|^u[0-9]{3}$")
    affected_component_ids: tuple[str, ...] = Field(min_length=1)
    claim: ClaimFrame
    effect: BlockerEffect
    reason: str = Field(min_length=1)
    evidence_ids: tuple[str, ...] = Field(min_length=1)
    unsupported_step: str | None = None
    defeating_completion: DefeatingCompletion | None = None

    @model_validator(mode="after")
    def effect_shape(self) -> BlockerAssessment:
        if self.effect == "defeating_completion":
            if self.defeating_completion is None:
                raise ValueError("defeating completion effect requires a concrete completion")
            if self.unsupported_step is not None:
                raise ValueError("defeating completion cannot also be a source-gap blocker")
        elif self.effect == "decisive_source_gap":
            if not self.unsupported_step:
                raise ValueError("decisive source gap requires the exact unsupported step")
            if self.defeating_completion is not None:
                raise ValueError("decisive source gap does not invent a defeating completion")
        elif self.defeating_completion is not None or self.unsupported_step is not None:
            raise ValueError("non-material/unknown blocker cannot carry decisive proof fields")
        return self


class AnswerChallengeV3(Record):
    issues: tuple[AtomicIssue, ...] = ()
    blocker_assessments: tuple[BlockerAssessment, ...] = ()


def _component_catalog(bound_proposal: dict[str, Any]) -> dict[str, dict[str, Any]]:
    proposal = bound_proposal["proposal"]
    decisive = {
        proposal["grounds"][index]["component_id"] for index in proposal["decisive_ground_indices"]
    }
    result: dict[str, dict[str, Any]] = {
        "target": {
            "component_kind": "target",
            "claim_frame": _claim_frame(proposal),
            "yes_means": proposal["interpretation"]["yes_means"],
        }
    }
    for ground in proposal["grounds"]:
        result[ground["component_id"]] = {
            **copy.deepcopy(ground),
            "component_kind": "ground",
            "ground_kind": ground["kind"],
            "decisive": ground["component_id"] in decisive,
        }
    for uncertainty in proposal["uncertainties"]:
        affected = [
            proposal["grounds"][index]["component_id"]
            for index in uncertainty["affected_ground_indices"]
        ]
        result[uncertainty["uncertainty_id"]] = {
            **copy.deepcopy(uncertainty),
            "component_kind": "uncertainty",
            "uncertainty_kind": uncertainty["kind"],
            "affected_ground_component_ids": affected,
            "answer_sensitive": uncertainty["kind"] == "target_meaning"
            or bool(decisive & set(affected)),
        }
    return result


def prepare_challenge(
    proposal_request: dict[str, Any], bound_proposal: dict[str, Any]
) -> dict[str, Any]:
    verify_proposal_request(proposal_request)
    verify_proposal_binding(proposal_request, bound_proposal)
    if bound_proposal.get("status") != "valid":
        raise ValueError("V3 challenge requires a valid proposal")
    proposal = bound_proposal["proposal"]
    if proposal["answer"] not in {"yes", "no"}:
        raise ValueError("V3 challenge is only prepared for a binary proposal")
    body = {
        "protocol": CHALLENGE_PROTOCOL,
        "stage": "challenge",
        "prompt": CHALLENGE_PROMPT,
        "public": copy.deepcopy(proposal_request["public"]),
        "semantic_target": copy.deepcopy(proposal_request["semantic_target"]),
        "source_snapshot_identity": proposal_request["source_snapshot_identity"],
        "proposal_request_sha256": proposal_request["request_sha256"],
        "proposal_raw_sha256": bound_proposal["raw_sha256"],
        "citation_catalog": copy.deepcopy(proposal_request["citation_catalog"]),
        "citation_catalog_sha256": proposal_request["citation_catalog_sha256"],
        "target_input_binding": copy.deepcopy(proposal_request["target_input_binding"]),
        "frozen_proposal": copy.deepcopy(proposal),
        "claim_frame": _claim_frame(proposal),
        "component_catalog": _component_catalog(bound_proposal),
        "reported_fact_component_ids": [
            ground["component_id"]
            for ground in proposal["grounds"]
            if ground["kind"] == "observed_fact"
        ],
        "response_schema": AnswerChallengeV3.model_json_schema(),
    }
    return previous._seal(body)


def verify_challenge_request(request: dict[str, Any]) -> None:
    if not isinstance(request, dict) or request.get("protocol") != CHALLENGE_PROTOCOL:
        raise ValueError("not an answer-specific V3 challenge request")
    try:
        proposal_request = prepare_proposal(
            request["public"],
            semantic_target=request["semantic_target"],
            source_snapshot_identity=request["source_snapshot_identity"],
        )
        if proposal_request["request_sha256"] != request["proposal_request_sha256"]:
            raise ValueError("proposal request identity changed")
        raw_semantic = copy.deepcopy(request["frozen_proposal"])
        raw_semantic["grounds"] = [
            {key: value for key, value in item.items() if key != "component_id"}
            for item in raw_semantic["grounds"]
        ]
        raw_semantic["uncertainties"] = [
            {key: value for key, value in item.items() if key != "uncertainty_id"}
            for item in raw_semantic["uncertainties"]
        ]
        parsed = AnswerProposalV3.model_validate(raw_semantic)
        _validate_proposal_semantics(proposal_request, parsed)
        bound = {
            "status": "valid",
            "request_sha256": request["proposal_request_sha256"],
            "citation_catalog_sha256": request["citation_catalog_sha256"],
            "raw_sha256": request["proposal_raw_sha256"],
            "proposal": _bound_semantic(parsed),
        }
        rebuilt = prepare_challenge(proposal_request, bound)
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError("V3 challenge request is incomplete or foreign") from error
    if rebuilt != request:
        raise ValueError("V3 challenge request binding or reconstruction changed")


def _component_scopes(request: dict[str, Any], component_id: str) -> set[ScopeName]:
    component = request["component_catalog"][component_id]
    if component["component_kind"] == "target":
        return {"target_alignment"}
    if component["component_kind"] == "ground":
        scopes: set[ScopeName] = {"included_commitment_fidelity"}
        if component["decisive"]:
            scopes.add("scenario_derivation")
        return scopes
    if component["component_kind"] == "uncertainty":
        if component["uncertainty_kind"] == "target_meaning":
            return {"target_alignment"}
        return {"scenario_derivation"}
    raise ValueError("unknown component kind")


def _is_answer_sensitive(request: dict[str, Any], component_ids: tuple[str, ...]) -> bool:
    for component_id in component_ids:
        component = request["component_catalog"][component_id]
        if component["component_kind"] == "target":
            return True
        if component["component_kind"] == "ground" and component["decisive"]:
            return True
        if component["component_kind"] == "uncertainty" and component["answer_sensitive"]:
            return True
    return False


def _expected_blocker_components(
    request: dict[str, Any], source_id: str, issues: dict[str, AtomicIssue]
) -> tuple[str, ...]:
    if source_id in request["component_catalog"]:
        component = request["component_catalog"][source_id]
        if component["component_kind"] != "uncertainty":
            raise ValueError("blocker source component is not an uncertainty")
        return (source_id,)
    if source_id in issues:
        issue = issues[source_id]
        if issue.severity != "concern":
            raise ValueError("demonstrated defect is not a blocker-assessment source")
        return issue.affected_component_ids
    raise ValueError("blocker source identity is unknown")


def _validate_challenge_semantics(request: dict[str, Any], reply: AnswerChallengeV3) -> None:
    components = set(request["component_catalog"])
    catalog = previous._citation_map(request)
    issue_ids = [issue.issue_id for issue in reply.issues]
    previous._unique(tuple(issue_ids), "issue identity")
    issues = {issue.issue_id: issue for issue in reply.issues}
    if set(issues) & components:
        raise ValueError("issue identity collides with an original component")
    for issue in reply.issues:
        previous._unique(issue.affected_component_ids, "issue component identity")
        if not set(issue.affected_component_ids) <= components:
            raise ValueError("issue references an unknown component")
        previous._check_evidence(catalog, issue.evidence_ids)
        if issue.kind == "target_meaning" and "target" not in issue.affected_component_ids:
            raise ValueError("target-meaning issue must affect the target component")
        if issue.kind != "target_meaning" and "target" in issue.affected_component_ids:
            raise ValueError("target component requires an explicit target-meaning issue")

    blocker_ids = [blocker.blocker_id for blocker in reply.blocker_assessments]
    sources = [blocker.source_id for blocker in reply.blocker_assessments]
    previous._unique(tuple(blocker_ids), "blocker identity")
    previous._unique(tuple(sources), "blocker source identity")
    by_source = {blocker.source_id: blocker for blocker in reply.blocker_assessments}
    expected_uncertainties = {
        component_id
        for component_id, component in request["component_catalog"].items()
        if component["component_kind"] == "uncertainty"
    }
    required_concerns = {
        issue.issue_id
        for issue in reply.issues
        if issue.severity == "concern"
        and _is_answer_sensitive(request, issue.affected_component_ids)
    }
    required_sources = expected_uncertainties | required_concerns
    if not required_sources <= set(by_source):
        raise ValueError("answer-sensitive concern/uncertainty lacks a blocker assessment")
    extra_sources = set(by_source) - (expected_uncertainties | set(issues))
    if extra_sources:
        raise ValueError("blocker assessment source is foreign")

    claim = ClaimFrame.model_validate(request["claim_frame"])
    reported_facts = set(request["reported_fact_component_ids"])
    for blocker in reply.blocker_assessments:
        expected_components = _expected_blocker_components(request, blocker.source_id, issues)
        if set(blocker.affected_component_ids) != set(expected_components):
            raise ValueError("blocker components differ from their source")
        if blocker.claim != claim:
            raise ValueError("blocker changes the frozen claim frame")
        previous._check_evidence(catalog, blocker.evidence_ids)
        sensitive = _is_answer_sensitive(request, blocker.affected_component_ids)
        if blocker.source_id in expected_uncertainties:
            sensitive = bool(request["component_catalog"][blocker.source_id]["answer_sensitive"])
        if blocker.effect in {"defeating_completion", "decisive_source_gap"} and not sensitive:
            raise ValueError("non-answer-sensitive blocker cannot defeat the claim")
        completion = blocker.defeating_completion
        if completion is not None:
            if completion.fixed_claim != claim:
                raise ValueError("defeating completion narrows or changes the frozen claim")
            if set(completion.preserved_reported_fact_component_ids) != reported_facts:
                raise ValueError("defeating completion does not preserve every reported fact")
            previous._check_evidence(catalog, completion.evidence_ids)


def _scope_statuses(request: dict[str, Any], reply: AnswerChallengeV3) -> dict[str, dict[str, Any]]:
    scopes: dict[str, dict[str, Any]] = {
        name: {
            "status": "supported",
            "defect_issue_ids": [],
            "concern_issue_ids": [],
            "blocker_ids": [],
        }
        for name in ("target_alignment", "scenario_derivation", "included_commitment_fidelity")
    }
    for issue in reply.issues:
        issue_scopes: set[ScopeName] = set()
        for component_id in issue.affected_component_ids:
            issue_scopes |= _component_scopes(request, component_id)
        key = "defect_issue_ids" if issue.severity == "defect" else "concern_issue_ids"
        for scope in issue_scopes:
            scopes[scope][key].append(issue.issue_id)
    for blocker in reply.blocker_assessments:
        if blocker.effect == "cannot_change_claim":
            continue
        blocker_scopes: set[ScopeName] = set()
        for component_id in blocker.affected_component_ids:
            blocker_scopes |= _component_scopes(request, component_id)
        for scope in blocker_scopes:
            scopes[scope]["blocker_ids"].append(blocker.blocker_id)
    for value in scopes.values():
        if value["defect_issue_ids"]:
            value["status"] = "defective"
        elif value["concern_issue_ids"] or value["blocker_ids"]:
            value["status"] = "unresolved"
    return scopes


def validate_challenge(request: dict[str, Any], raw_bytes: bytes) -> dict[str, Any]:
    verify_challenge_request(request)
    raw_sha256 = previous._bytes_digest(raw_bytes) if isinstance(raw_bytes, bytes) else None
    base = {
        "request_sha256": request["request_sha256"],
        "proposal_request_sha256": request["proposal_request_sha256"],
        "proposal_raw_sha256": request["proposal_raw_sha256"],
        "raw_sha256": raw_sha256,
    }
    try:
        if not isinstance(raw_bytes, bytes):
            raise TypeError("V3 challenge response must be raw bytes")
        value = wire._strict(raw_bytes)
        reply = AnswerChallengeV3.model_validate(value)
        _validate_challenge_semantics(request, reply)
    except (TypeError, ValueError) as error:
        return {
            **base,
            "status": "invalid",
            "operational_reason": "review_invalid",
            "error": str(error),
        }
    return {
        **base,
        "status": "valid",
        "operational_reason": None,
        "challenge": reply.model_dump(mode="json"),
        "derived_judgments": _scope_statuses(request, reply),
    }


def reduce_answer(
    proposal_result: dict[str, Any] | None,
    challenge_result: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Retain the frozen polarity unless V3 establishes a claim-material blocker."""

    proposal = None if not proposal_result else proposal_result.get("proposal")
    proposed_answer = None if proposal is None else proposal.get("answer")
    primary_reason: str
    empirical_answer = "abstain"
    challenge = None
    judgments = None
    hard_blockers: list[dict[str, Any]] = []
    unknown_blockers: list[dict[str, Any]] = []
    if challenge_result and challenge_result.get("status") == "valid":
        challenge = challenge_result.get("challenge")
        judgments = challenge_result.get("derived_judgments")
        if challenge is not None:
            hard_blockers = [
                blocker
                for blocker in challenge["blocker_assessments"]
                if blocker["effect"] in {"defeating_completion", "decisive_source_gap"}
            ]
            unknown_blockers = [
                blocker
                for blocker in challenge["blocker_assessments"]
                if blocker["effect"] == "unknown"
            ]

    if not proposal_result or proposal_result.get("status") != "valid":
        primary_reason = "proposal_invalid"
    elif proposed_answer == "abstain":
        primary_reason = "proposal_abstain"
    elif challenge_result is None:
        primary_reason = "review_missing"
    elif challenge_result.get("proposal_request_sha256") != proposal_result.get(
        "request_sha256"
    ) or challenge_result.get("proposal_raw_sha256") != proposal_result.get("raw_sha256"):
        primary_reason = "review_parent_mismatch"
    elif challenge_result.get("status") != "valid":
        primary_reason = "review_invalid"
    elif challenge is None or judgments is None:
        raise ValueError("valid V3 challenge lacks semantic payload")
    elif judgments["target_alignment"]["status"] == "defective":
        primary_reason = "target_mismatch"
    elif judgments["target_alignment"]["status"] == "unresolved":
        primary_reason = "target_unresolved"
    elif judgments["scenario_derivation"]["status"] == "defective":
        primary_reason = "answer_defect"
    elif any(blocker["effect"] == "defeating_completion" for blocker in hard_blockers):
        primary_reason = "answer_material_counterexample"
    elif any(blocker["effect"] == "decisive_source_gap" for blocker in hard_blockers):
        primary_reason = "decisive_source_gap"
    else:
        assert proposed_answer in {"yes", "no"}
        empirical_answer = proposed_answer
        primary_reason = "retained"

    return {
        "proposal_request_sha256": None
        if not proposal_result
        else proposal_result.get("request_sha256"),
        "proposal_raw_sha256": None if not proposal_result else proposal_result.get("raw_sha256"),
        "challenge_request_sha256": None
        if not challenge_result
        else challenge_result.get("request_sha256"),
        "challenge_raw_sha256": None
        if not challenge_result
        else challenge_result.get("raw_sha256"),
        "proposed_answer": proposed_answer,
        "empirical_answer": empirical_answer,
        "primary_reason": primary_reason,
        "target_alignment": None if judgments is None else judgments["target_alignment"]["status"],
        "scenario_derivation": None
        if judgments is None
        else judgments["scenario_derivation"]["status"],
        "included_commitment_fidelity": None
        if judgments is None
        else judgments["included_commitment_fidelity"]["status"],
        "hard_blocker_ids": [blocker["blocker_id"] for blocker in hard_blockers],
        "unknown_blocker_ids": [blocker["blocker_id"] for blocker in unknown_blockers],
        "claim_frame": None if proposal is None else _claim_frame(proposal),
        "formal_evidence_qualified": False,
        "formal_evidence_scope": "none",
        "semantic_truth_verified": False,
        "publication_authority": "none",
    }
