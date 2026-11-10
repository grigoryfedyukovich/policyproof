"""Answer-specific proposal and review contracts.

This module is additive research machinery.  It prepares sealed model-visible
requests and validates first-response bytes, but it never dispatches a model,
loads evaluator labels, grants publication authority, or changes legacy review
protocols.
"""

from __future__ import annotations

import copy
import hashlib
import json
from typing import Any, Literal, cast

from app.translation.decision import Record as Record
from pydantic import Field, StrictInt, model_validator

from bench import source_fidelity_review_v3 as source_review


def digest(value: Any) -> str:
    return cast(str, source_review.digest(value))


PROPOSAL_PROTOCOL = "answer-specific-proposal-v1"
PROPOSAL_PROTOCOL_V2 = "answer-specific-proposal-v2"
PROPOSAL_PROMPT = """Read the complete frozen policy, literal question and literal scenario.
Propose a cited answer to that exact question without requiring a complete formal policy
inventory.  YES and NO are both allowed; abstain when the source does not support a
categorical answer.  State exactly what YES means, including modality and scope.  Preserve
missing facts as uncertainty instead of defaulting them to false.  Identify the grounds
that actually decide the answer and distinguish policy rules, observed question/scenario
facts and your own inferences.  Cite only local citation handles from citation_catalog.
A citation locates source text; it does not itself prove your interpretation.  Do not
return hashes, provenance bookkeeping, evaluator labels, prior scores, or any fields not
in the response schema.  Return exactly one schema-root AnswerProposal JSON object."""

_ALLOWED_MODES = Literal[
    "permission",
    "obligation",
    "eligibility",
    "available_route",
    "approved_outcome",
    "guidance",
    "fact",
    "unresolved",
]


class PublicCase(Record):
    """The only model-visible public case fields accepted by this path."""

    id: str = Field(pattern=r"^[A-Za-z0-9_-]+$")
    policy_text: str = Field(min_length=1)
    question: str = Field(min_length=1)
    scenario: str


class Interpretation(Record):
    yes_means: str = Field(min_length=1)
    mode: _ALLOWED_MODES
    scope: str = Field(min_length=1)
    evidence_ids: tuple[str, ...] = Field(min_length=1)


class Ground(Record):
    kind: Literal["source_rule", "observed_fact", "inference"]
    claim: str = Field(min_length=1)
    evidence_ids: tuple[str, ...] = Field(min_length=1)


class Uncertainty(Record):
    kind: Literal["missing_fact", "missing_source", "target_meaning", "rule_meaning", "other"]
    description: str = Field(min_length=1)
    affected_ground_indices: tuple[StrictInt, ...] = ()
    evidence_ids: tuple[str, ...] = Field(min_length=1)


class AnswerProposal(Record):
    answer: Literal["yes", "no", "abstain"]
    interpretation: Interpretation
    grounds: tuple[Ground, ...]
    decisive_ground_indices: tuple[StrictInt, ...]
    rationale: str = Field(min_length=1)
    uncertainties: tuple[Uncertainty, ...] = ()

    @model_validator(mode="after")
    def complete(self) -> AnswerProposal:
        if len(set(self.decisive_ground_indices)) != len(self.decisive_ground_indices):
            raise ValueError("duplicate decisive ground index")
        if any(i < 0 or i >= len(self.grounds) for i in self.decisive_ground_indices):
            raise ValueError("decisive ground index is out of range")
        for uncertainty in self.uncertainties:
            if len(set(uncertainty.affected_ground_indices)) != len(
                uncertainty.affected_ground_indices
            ):
                raise ValueError("duplicate affected ground index")
            if any(i < 0 or i >= len(self.grounds) for i in uncertainty.affected_ground_indices):
                raise ValueError("uncertainty ground index is out of range")
        if self.answer in {"yes", "no"}:
            if not self.decisive_ground_indices:
                raise ValueError("binary proposal needs a decisive support set")
            if self.interpretation.mode == "unresolved":
                raise ValueError("binary proposal needs a resolved target mode")
        return self


class InterpretationV2(Interpretation):
    evidence_ids: tuple[str, ...] = Field(
        default=(),
        description="Optional interpretation context from any supplied citation domain, including policy_text. Input identity is bound by code; these citations do not establish target alignment.",
    )


class GroundV2(Ground):
    evidence_ids: tuple[str, ...] = Field(
        min_length=1,
        description="source_rule: policy_text citations only. observed_fact: question/scenario citations only. inference: any supplied citation domain. Copy local handles exactly.",
    )


class AnswerProposalV2(AnswerProposal):
    interpretation: InterpretationV2
    grounds: tuple[GroundV2, ...]


PROPOSAL_PROMPT_V2 = (
    PROPOSAL_PROMPT.replace("AnswerProposal", "AnswerProposalV2")
    + """
target_input_binding is code-owned provenance for the complete literal question and
scenario, not approval of your interpretation. Do not return or recreate it.
interpretation.evidence_ids is optional contextual support; it may include policy
citations or be empty. Keep yes_means, mode and scope precise. For grounds, source_rule
evidence must come only from policy_text; observed_fact evidence only from question or
scenario; inference may use any supplied domain. Target meaning and all answer-sensitive
uncertainty still require independent review."""
)


def proposal_model(protocol: str) -> type[AnswerProposal]:
    if protocol == PROPOSAL_PROTOCOL:
        return AnswerProposal
    if protocol == PROPOSAL_PROTOCOL_V2:
        return AnswerProposalV2
    raise ValueError("unknown proposal protocol")


def target_input_binding(public: dict[str, Any], catalog: list[dict[str, Any]]) -> dict[str, Any]:
    """Bind complete inputs, without asserting that an authored meaning is correct."""
    return {
        "public_sha256": digest(public),
        "question_sha256": _bytes_digest(public["question"].encode("utf-8")),
        "scenario_sha256": _bytes_digest(public["scenario"].encode("utf-8")),
        "question_citation_ids": [q["citation_id"] for q in catalog if q["source"] == "question"],
        "scenario_citation_ids": [q["citation_id"] for q in catalog if q["source"] == "scenario"],
        "provenance_only": True,
        "semantic_truth_verified": False,
    }


def _canonical(value: Any) -> bytes:
    return json.dumps(
        value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")


def _bytes_digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _seal(body: dict[str, Any]) -> dict[str, Any]:
    sealed = copy.deepcopy(body)
    sealed["request_sha256"] = digest(body)
    return sealed


def _strict_json_object(raw: bytes, label: str) -> dict[str, Any]:
    if not isinstance(raw, bytes):
        raise TypeError(label + " must be raw bytes")
    try:
        decoded = raw.decode("utf-8")
        value = json.loads(decoded)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError(label + " is not one strict JSON object") from error
    if not isinstance(value, dict):
        raise ValueError(label + " root must be a JSON object")
    return value


def _catalog(public: dict[str, Any]) -> list[dict[str, Any]]:
    # Reuse the exact V3 short-handle construction; do not create a parallel
    # citation namespace for the answer-specific path.
    return cast(list[dict[str, Any]], source_review.citation_catalog(public))


def _catalog_identity(public: dict[str, Any], catalog: list[dict[str, Any]]) -> str:
    return cast(str, source_review.catalog_identity(public, catalog))


def _default_snapshot_identity(public: dict[str, Any]) -> str:
    return digest(
        {
            "kind": "answer-specific-inline-policy-snapshot-v1",
            "policy_text_sha256": _bytes_digest(public["policy_text"].encode("utf-8")),
        }
    )


def prepare_proposal(
    public_case: dict[str, Any] | PublicCase,
    *,
    semantic_target: dict[str, Any] | None = None,
    source_snapshot_identity: str | None = None,
    protocol: str = PROPOSAL_PROTOCOL,
) -> dict[str, Any]:
    """Prepare one sealed proposal request without any source-admission gate."""

    model = proposal_model(protocol)
    public = PublicCase.model_validate(public_case).model_dump(mode="json")
    if semantic_target is not None:
        # A pre-existing target is an interpretation hypothesis, not an admission
        # gate.  If supplied, however, it must bind exactly to this public case.
        source_review.evaluation.verify_target(public, semantic_target)
        semantic_target = copy.deepcopy(semantic_target)
    snapshot = source_snapshot_identity or _default_snapshot_identity(public)
    if not isinstance(snapshot, str) or not snapshot:
        raise ValueError("source_snapshot_identity must be nonempty")
    catalog = _catalog(public)
    body = {
        "protocol": protocol,
        "stage": "proposal",
        "prompt": PROPOSAL_PROMPT if protocol == PROPOSAL_PROTOCOL else PROPOSAL_PROMPT_V2,
        "public": public,
        "semantic_target": semantic_target,
        "public_sha256": digest(public),
        "question_scenario_sha256": digest(
            {"question": public["question"], "scenario": public["scenario"]}
        ),
        "citation_catalog": catalog,
        "citation_catalog_sha256": _catalog_identity(public, catalog),
        "source_snapshot_identity": snapshot,
        "response_schema": model.model_json_schema(),
    }
    if protocol == PROPOSAL_PROTOCOL_V2:
        body["target_input_binding"] = target_input_binding(public, catalog)
    return _seal(body)


def verify_proposal_request(request: dict[str, Any]) -> None:
    """Reject a resealed substitution by exact deterministic reconstruction."""

    if not isinstance(request, dict) or request.get("protocol") not in {
        PROPOSAL_PROTOCOL,
        PROPOSAL_PROTOCOL_V2,
    }:
        raise ValueError("not an answer-specific proposal request")
    try:
        rebuilt = prepare_proposal(
            request["public"],
            semantic_target=request["semantic_target"],
            source_snapshot_identity=request["source_snapshot_identity"],
            protocol=request["protocol"],
        )
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError("proposal request is incomplete or foreign") from error
    if request != rebuilt:
        raise ValueError("proposal request binding or reconstruction changed")


def _citation_map(request: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {entry["citation_id"]: entry for entry in request["citation_catalog"]}


def _unique(values: tuple[str, ...], label: str) -> None:
    if len(values) != len(set(values)):
        raise ValueError("duplicate " + label)


def _check_evidence(
    catalog: dict[str, dict[str, Any]],
    evidence_ids: tuple[str, ...],
    *,
    allowed_sources: set[str] | None = None,
) -> None:
    _unique(evidence_ids, "citation identity")
    if not set(evidence_ids) <= set(catalog):
        raise ValueError("unknown or foreign citation identity")
    if allowed_sources is not None and any(
        catalog[citation_id]["source"] not in allowed_sources for citation_id in evidence_ids
    ):
        raise ValueError("citation belongs to the wrong public-input domain")


def _validate_proposal_semantics(request: dict[str, Any], proposal: AnswerProposal) -> None:
    catalog = _citation_map(request)
    _check_evidence(
        catalog,
        proposal.interpretation.evidence_ids,
        allowed_sources={"question", "scenario"}
        if request["protocol"] == PROPOSAL_PROTOCOL
        else None,
    )
    for ground in proposal.grounds:
        allowed = None
        if ground.kind == "source_rule":
            allowed = {"policy_text"}
        elif ground.kind == "observed_fact":
            allowed = {"question", "scenario"}
        _check_evidence(catalog, ground.evidence_ids, allowed_sources=allowed)
    for uncertainty in proposal.uncertainties:
        _check_evidence(catalog, uncertainty.evidence_ids)


def verify_proposal_binding(request: dict[str, Any], bound: dict[str, Any]) -> None:
    """Verify that a parsed/captured artifact belongs to this exact request."""

    verify_proposal_request(request)
    if (
        not isinstance(bound, dict)
        or bound.get("request_sha256") != request["request_sha256"]
        or bound.get("citation_catalog_sha256") != request["citation_catalog_sha256"]
    ):
        raise ValueError("proposal artifact belongs to a different request or citation catalog")


def _bound_semantic(proposal: AnswerProposal) -> dict[str, Any]:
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
    """Validate immutable first-response bytes into a bound proposal or typed failure."""

    verify_proposal_request(request)
    raw_sha256 = _bytes_digest(raw_bytes) if isinstance(raw_bytes, bytes) else None
    base = {
        "request_sha256": request["request_sha256"],
        "citation_catalog_sha256": request["citation_catalog_sha256"],
        "raw_sha256": raw_sha256,
    }
    try:
        value = _strict_json_object(raw_bytes, "proposal response")
    except (TypeError, ValueError) as error:
        return {
            **base,
            "status": "invalid",
            "operational_reason": "proposal_invalid_json",
            "error": str(error),
        }
    try:
        proposal = proposal_model(request["protocol"]).model_validate(value)
    except ValueError as error:
        return {
            **base,
            "status": "invalid",
            "operational_reason": "proposal_schema_invalid",
            "error": str(error),
        }
    try:
        _validate_proposal_semantics(request, proposal)
    except ValueError as error:
        return {
            **base,
            "status": "invalid",
            "operational_reason": "proposal_citation_invalid",
            "error": str(error),
        }
    return {
        **base,
        "status": "valid",
        "operational_reason": None,
        "proposal": _bound_semantic(proposal),
    }


CHALLENGE_PROTOCOL = "answer-specific-challenge-v1"
CHALLENGE_PROTOCOL_V2 = "answer-specific-challenge-v2"
CHALLENGE_PROMPT = """Independently challenge this exact proposed answer against the complete
policy, literal question and literal scenario.  Assess the frozen target meaning separately
from the current scenario derivation and from fidelity of all included commitments.  Check
decisive support, relevant exceptions, rule direction, missing facts and whether an
unspecified fact could change this answer.  All source text remains available; do not limit
your review to quotations selected by the proposer.  A defect in an unused rule can remain
visible without defeating an independently supported current answer, but a defect or
unresolved obligation that affects the target or decisive derivation must make that scope
adverse.  Do not silently flip the proposed polarity: an opposite result is a challenge to
the proposal, not a replacement answer.  Missing source support may remain unresolved
without inventing a complete opposite world.  Counterexamples must be compatible with the
same frozen target and must link to the finding they establish.  Citation handles and
component IDs are local to this exact request.  Return exactly one schema-root
AnswerChallenge JSON object and no provenance bookkeeping or evaluator information."""

Scope = Literal["target_alignment", "scenario_derivation", "included_commitment_fidelity"]


class Judgment(Record):
    status: Literal["supported", "defective", "unresolved"]
    reason: str = Field(min_length=1)
    evidence_ids: tuple[str, ...] = Field(min_length=1)
    finding_ids: tuple[str, ...] = ()
    concern_ids: tuple[str, ...] = ()


class ScopedFinding(Record):
    finding_id: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_-]*$")
    affected_component_ids: tuple[str, ...] = Field(min_length=1)
    scopes: tuple[Scope, ...] = Field(min_length=1)
    encoded_claim: str = Field(min_length=1)
    source_supported_relation: str = Field(min_length=1)
    mismatch: str = Field(min_length=1)
    reason: str = Field(min_length=1)
    evidence_ids: tuple[str, ...] = Field(min_length=1)


class ScopedConcern(Record):
    concern_id: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_-]*$")
    affected_component_ids: tuple[str, ...] = Field(min_length=1)
    scopes: tuple[Scope, ...] = Field(min_length=1)
    obligation: str = Field(min_length=1)
    reason: str = Field(min_length=1)
    evidence_ids: tuple[str, ...] = Field(min_length=1)


class UncertaintyAssessment(Record):
    uncertainty_id: str = Field(pattern=r"^u[0-9]{3}$")
    effect: Literal["cannot_change_answer", "may_change_answer", "unknown"]
    reason: str = Field(min_length=1)
    evidence_ids: tuple[str, ...] = Field(min_length=1)


class Counterexample(Record):
    finding_ids: tuple[str, ...] = Field(min_length=1)
    affected_component_ids: tuple[str, ...] = Field(min_length=1)
    evidence_ids: tuple[str, ...] = Field(min_length=1)
    completion: str = Field(min_length=1)
    opposite_result_reason: str = Field(min_length=1)
    executable_receipt_id: str | None = None


class NativeBindingAssessment(Record):
    bridge_component_id: str = Field(min_length=1)
    status: Literal["supported", "defective", "unresolved"]
    reason: str = Field(min_length=1)
    evidence_ids: tuple[str, ...] = Field(min_length=1)


class AnswerChallenge(Record):
    target_alignment: Judgment
    scenario_derivation: Judgment
    included_commitment_fidelity: Judgment
    findings: tuple[ScopedFinding, ...] = ()
    concerns: tuple[ScopedConcern, ...] = ()
    uncertainty_assessments: tuple[UncertaintyAssessment, ...] = ()
    counterexamples: tuple[Counterexample, ...] = ()
    native_binding_assessments: tuple[NativeBindingAssessment, ...] = ()


def _component_catalog(bound_proposal: dict[str, Any]) -> dict[str, dict[str, Any]]:
    proposal = bound_proposal["proposal"]
    result: dict[str, dict[str, Any]] = {
        "target": {"kind": "target", "interpretation": copy.deepcopy(proposal["interpretation"])}
    }
    for ground in proposal["grounds"]:
        result[ground["component_id"]] = {"kind": "ground", **copy.deepcopy(ground)}
    for uncertainty in proposal["uncertainties"]:
        result[uncertainty["uncertainty_id"]] = {
            "kind": "uncertainty",
            **copy.deepcopy(uncertainty),
        }
    return result


def _native_request_view(native_evidence: dict[str, Any] | None) -> dict[str, Any] | None:
    if native_evidence is None:
        return None
    view = native_evidence.get("request_view")
    if not isinstance(view, dict):
        raise ValueError("native evidence lacks a request-safe view")
    return copy.deepcopy(view)


def prepare_challenge(
    proposal_request: dict[str, Any],
    bound_proposal: dict[str, Any],
    *,
    native_evidence: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Prepare an answer-specific challenge for one valid frozen binary proposal."""

    verify_proposal_request(proposal_request)
    verify_proposal_binding(proposal_request, bound_proposal)
    if bound_proposal.get("status") != "valid":
        raise ValueError("challenge requires a valid proposal")
    proposal = bound_proposal["proposal"]
    if proposal["answer"] not in {"yes", "no"}:
        raise ValueError("challenge is not prepared for an abstaining proposal")
    native_view = _native_request_view(native_evidence)
    bridge_catalog = (
        [] if native_view is None else copy.deepcopy(native_view.get("bridge_catalog", []))
    )
    component_catalog = _component_catalog(bound_proposal)
    for bridge in bridge_catalog:
        component_id = bridge.get("bridge_component_id")
        if (
            not isinstance(component_id, str)
            or not component_id
            or component_id in component_catalog
        ):
            raise ValueError("invalid or duplicate native bridge component identity")
        empirical_components = bridge.get("empirical_component_ids", [])
        if not isinstance(empirical_components, list) or not set(empirical_components) <= set(
            component_catalog
        ):
            raise ValueError("native bridge references an unknown empirical component")
        component_catalog[component_id] = {"kind": "native_bridge", **copy.deepcopy(bridge)}
    v2 = proposal_request["protocol"] == PROPOSAL_PROTOCOL_V2
    body = {
        "protocol": CHALLENGE_PROTOCOL_V2 if v2 else CHALLENGE_PROTOCOL,
        "stage": "challenge",
        "prompt": CHALLENGE_PROMPT,
        "public": copy.deepcopy(proposal_request["public"]),
        "semantic_target": copy.deepcopy(proposal_request["semantic_target"]),
        "source_snapshot_identity": proposal_request["source_snapshot_identity"],
        "proposal_request_sha256": proposal_request["request_sha256"],
        "proposal_raw_sha256": bound_proposal["raw_sha256"],
        "citation_catalog": copy.deepcopy(proposal_request["citation_catalog"]),
        "citation_catalog_sha256": proposal_request["citation_catalog_sha256"],
        "frozen_proposal": copy.deepcopy(proposal),
        "component_catalog": component_catalog,
        "native_evidence": native_view,
        "native_bridge_catalog": bridge_catalog,
        "response_schema": AnswerChallenge.model_json_schema(),
    }
    if v2:
        body["proposal_protocol"] = PROPOSAL_PROTOCOL_V2
        body["target_input_binding"] = copy.deepcopy(proposal_request["target_input_binding"])
    return _seal(body)


def verify_challenge_request(request: dict[str, Any]) -> None:
    if not isinstance(request, dict) or request.get("protocol") not in {
        CHALLENGE_PROTOCOL,
        CHALLENGE_PROTOCOL_V2,
    }:
        raise ValueError("not an answer-specific challenge request")
    try:
        proposal_request = prepare_proposal(
            request["public"],
            semantic_target=request["semantic_target"],
            source_snapshot_identity=request["source_snapshot_identity"],
            protocol=PROPOSAL_PROTOCOL_V2
            if request["protocol"] == CHALLENGE_PROTOCOL_V2
            else PROPOSAL_PROTOCOL,
        )
        if proposal_request["request_sha256"] != request["proposal_request_sha256"]:
            raise ValueError("proposal request identity changed")
        bound = {
            "status": "valid",
            "request_sha256": request["proposal_request_sha256"],
            "citation_catalog_sha256": request["citation_catalog_sha256"],
            "raw_sha256": request["proposal_raw_sha256"],
            "proposal": copy.deepcopy(request["frozen_proposal"]),
        }
        # Revalidate the stored semantic object rather than trusting copied IDs.
        raw_semantic = copy.deepcopy(request["frozen_proposal"])
        raw_semantic["grounds"] = [
            {key: value for key, value in item.items() if key != "component_id"}
            for item in raw_semantic["grounds"]
        ]
        raw_semantic["uncertainties"] = [
            {key: value for key, value in item.items() if key != "uncertainty_id"}
            for item in raw_semantic["uncertainties"]
        ]
        parsed = proposal_model(proposal_request["protocol"]).model_validate(raw_semantic)
        _validate_proposal_semantics(proposal_request, parsed)
        if _bound_semantic(parsed) != request["frozen_proposal"]:
            raise ValueError("frozen proposal component identities changed")
        native = request["native_evidence"]
        evidence = None if native is None else {"request_view": copy.deepcopy(native)}
        rebuilt = prepare_challenge(proposal_request, bound, native_evidence=evidence)
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError("challenge request is incomplete or foreign") from error
    if rebuilt != request:
        raise ValueError("challenge request binding or reconstruction changed")


def _challenge_evidence(request: dict[str, Any], reply: AnswerChallenge) -> None:
    catalog = _citation_map(request)
    records: tuple[Any, ...] = (
        reply.target_alignment,
        reply.scenario_derivation,
        reply.included_commitment_fidelity,
        *reply.findings,
        *reply.concerns,
        *reply.uncertainty_assessments,
        *reply.counterexamples,
        *reply.native_binding_assessments,
    )
    for record in records:
        _check_evidence(catalog, record.evidence_ids)


def _challenge_structure(request: dict[str, Any], reply: AnswerChallenge) -> None:
    finding_ids = [item.finding_id for item in reply.findings]
    concern_ids = [item.concern_id for item in reply.concerns]
    _unique(tuple(finding_ids), "finding identity")
    _unique(tuple(concern_ids), "concern identity")
    components = set(request["component_catalog"])
    proposal = request["frozen_proposal"]
    decisive = {
        proposal["grounds"][index]["component_id"] for index in proposal["decisive_ground_indices"]
    }
    scoped_items: tuple[ScopedFinding | ScopedConcern, ...] = (*reply.findings, *reply.concerns)
    for item in scoped_items:
        _unique(item.affected_component_ids, "affected component identity")
        _unique(item.scopes, "scope")
        if not set(item.affected_component_ids) <= components:
            raise ValueError("unknown affected component identity")
        if "target" in item.affected_component_ids and "target_alignment" not in item.scopes:
            raise ValueError("target issue must affect target alignment")
        if decisive & set(item.affected_component_ids) and not (
            {"target_alignment", "scenario_derivation"} & set(item.scopes)
        ):
            raise ValueError("answer-sensitive issue cannot be filed only as an unused commitment")
    for finding in reply.findings:
        # A demonstrated source mismatch in the current derivation is also a defect
        # of the included commitment, matching the established V3 discipline.
        if (
            "scenario_derivation" in finding.scopes
            and "included_commitment_fidelity" not in finding.scopes
        ):
            raise ValueError("scenario source defect also affects an included commitment")
    by_finding = {item.finding_id: item for item in reply.findings}
    by_concern = {item.concern_id: item for item in reply.concerns}
    for scope in ("target_alignment", "scenario_derivation", "included_commitment_fidelity"):
        judgment = getattr(reply, scope)
        _unique(judgment.finding_ids, "judgment finding identity")
        _unique(judgment.concern_ids, "judgment concern identity")
        expected_findings = {item.finding_id for item in reply.findings if scope in item.scopes}
        expected_concerns = {item.concern_id for item in reply.concerns if scope in item.scopes}
        if (
            set(judgment.finding_ids) != expected_findings
            or set(judgment.concern_ids) != expected_concerns
        ):
            raise ValueError("judgment links differ from scoped findings or concerns")
        expected_status = (
            "defective" if expected_findings else "unresolved" if expected_concerns else "supported"
        )
        if judgment.status != expected_status:
            raise ValueError("judgment status conflicts with scoped findings or concerns")
    expected_uncertainties = {item["uncertainty_id"] for item in proposal["uncertainties"]}
    actual_uncertainties = [item.uncertainty_id for item in reply.uncertainty_assessments]
    if (
        len(actual_uncertainties) != len(set(actual_uncertainties))
        or set(actual_uncertainties) != expected_uncertainties
    ):
        raise ValueError("uncertainty assessment coverage is incomplete or foreign")
    for counterexample in reply.counterexamples:
        _unique(counterexample.finding_ids, "counterexample finding identity")
        _unique(counterexample.affected_component_ids, "counterexample component identity")
        if not set(counterexample.finding_ids) <= set(by_finding):
            raise ValueError("counterexample links an unknown finding")
        linked = [by_finding[item] for item in counterexample.finding_ids]
        if not any(
            {"target_alignment", "scenario_derivation"} & set(item.scopes) for item in linked
        ):
            raise ValueError(
                "answer-changing counterexample is not linked to an adverse answer scope"
            )
        affected = {component for item in linked for component in item.affected_component_ids}
        if set(counterexample.affected_component_ids) != affected:
            raise ValueError("counterexample affected components differ from its linked findings")
    # Referencing an unknown concern/finding from a judgment is already rejected by
    # exact scoped-link equality; retain these maps to make that invariant explicit.
    if any(
        identifier not in by_finding
        for j in (
            reply.target_alignment,
            reply.scenario_derivation,
            reply.included_commitment_fidelity,
        )
        for identifier in j.finding_ids
    ):
        raise ValueError("judgment links an unknown finding")
    if any(
        identifier not in by_concern
        for j in (
            reply.target_alignment,
            reply.scenario_derivation,
            reply.included_commitment_fidelity,
        )
        for identifier in j.concern_ids
    ):
        raise ValueError("judgment links an unknown concern")


def _native_assessment_structure(request: dict[str, Any], reply: AnswerChallenge) -> None:
    required = {
        item["bridge_component_id"]
        for item in request.get("native_bridge_catalog", [])
        if item.get("requires_review", True)
    }
    actual = [item.bridge_component_id for item in reply.native_binding_assessments]
    if len(actual) != len(set(actual)):
        raise ValueError("duplicate native binding assessment")
    if set(actual) != required:
        if required or actual:
            raise ValueError("native binding assessment coverage is incomplete or foreign")


def validate_challenge(request: dict[str, Any], raw_bytes: bytes) -> dict[str, Any]:
    """Validate one immutable challenge response with scoped consistency checks."""

    verify_challenge_request(request)
    raw_sha256 = _bytes_digest(raw_bytes) if isinstance(raw_bytes, bytes) else None
    base = {
        "request_sha256": request["request_sha256"],
        "proposal_request_sha256": request["proposal_request_sha256"],
        "proposal_raw_sha256": request["proposal_raw_sha256"],
        "raw_sha256": raw_sha256,
    }
    try:
        value = _strict_json_object(raw_bytes, "challenge response")
    except (TypeError, ValueError) as error:
        return {
            **base,
            "status": "invalid",
            "operational_reason": "review_invalid_json",
            "error": str(error),
        }
    try:
        reply = AnswerChallenge.model_validate(value)
    except ValueError as error:
        return {
            **base,
            "status": "invalid",
            "operational_reason": "review_schema_invalid",
            "error": str(error),
        }
    try:
        _challenge_evidence(request, reply)
        _challenge_structure(request, reply)
        _native_assessment_structure(request, reply)
    except ValueError as error:
        return {
            **base,
            "status": "invalid",
            "operational_reason": "review_consistency_invalid",
            "error": str(error),
        }
    return {
        **base,
        "status": "valid",
        "operational_reason": None,
        "challenge": reply.model_dump(mode="json"),
        "native_bridge_catalog": copy.deepcopy(request.get("native_bridge_catalog", [])),
    }


def _decisive_components(proposal: dict[str, Any]) -> list[str]:
    return [
        proposal["grounds"][index]["component_id"] for index in proposal["decisive_ground_indices"]
    ]


def _secondary_reasons(proposal: dict[str, Any], challenge: dict[str, Any] | None) -> list[str]:
    reasons: list[str] = []
    if any(item["kind"] == "missing_source" for item in proposal.get("uncertainties", [])):
        reasons.append("missing_source")
    if any(item["kind"] == "target_meaning" for item in proposal.get("uncertainties", [])):
        reasons.append("grounding_or_target_mismatch")
    if challenge and challenge["included_commitment_fidelity"]["status"] != "supported":
        reasons.append("unused_global_blocker_or_commitment_defect")
    return reasons


def reduce_answer(
    proposal_result: dict[str, Any] | None,
    challenge_result: dict[str, Any] | None = None,
    *,
    native_evidence: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Deterministically retain only the original polarity or abstain."""

    proposal = None if not proposal_result else proposal_result.get("proposal")
    proposed_answer = None if proposal is None else proposal.get("answer")
    challenge = (
        challenge_result.get("challenge")
        if challenge_result and challenge_result.get("status") == "valid"
        else None
    )
    native_status = (
        "absent" if native_evidence is None else native_evidence.get("status", "unsupported")
    )
    native_answer = None if native_evidence is None else native_evidence.get("native_answer")
    native_protocol = None if native_evidence is None else native_evidence.get("native_protocol")
    native_identity = None if native_evidence is None else native_evidence.get("evidence_identity")
    decisive_set = set() if proposal is None else set(_decisive_components(proposal))
    native_bridge_blocker, native_target_established = _native_binding_effect(
        challenge_result, native_evidence, decisive_set
    )

    primary_reason: str | None = None
    empirical_answer = "abstain"
    if not proposal_result or proposal_result.get("status") != "valid":
        primary_reason = "proposal_invalid"
    elif proposed_answer == "abstain":
        primary_reason = "proposal_abstain"
    elif native_status == "integrity_failed":
        primary_reason = "integrity_failure"
    elif challenge_result is None:
        primary_reason = "review_missing"
    elif challenge_result.get("status") != "valid":
        primary_reason = "review_invalid"
    elif (
        native_status == "replayed"
        and native_target_established
        and native_answer in {"yes", "no"}
        and native_answer != proposed_answer
    ):
        primary_reason = "native_conflict"
    elif native_bridge_blocker is not None:
        primary_reason = native_bridge_blocker
    elif challenge is None:
        raise ValueError("valid challenge lacks semantic payload")
    elif challenge["target_alignment"]["status"] != "supported":
        primary_reason = "target_mismatch"
    elif challenge["scenario_derivation"]["status"] == "defective":
        primary_reason = "answer_defect"
    elif challenge["scenario_derivation"]["status"] == "unresolved" or any(
        item["effect"] != "cannot_change_answer" for item in challenge["uncertainty_assessments"]
    ):
        primary_reason = "answer_material_uncertainty"
    else:
        assert proposed_answer in {"yes", "no"} and challenge is not None
        empirical_answer = proposed_answer
        primary_reason = "retained"

    formal_qualified = False
    formal_scope = "none"
    if empirical_answer in {"yes", "no"} and challenge is not None:
        included_supported = challenge["included_commitment_fidelity"]["status"] == "supported"
        binding_supported = all(
            item["status"] == "supported" for item in challenge["native_binding_assessments"]
        )
        if (
            included_supported
            and native_status == "replayed"
            and native_evidence is not None
            and native_target_established
            and native_evidence.get("bridge_ready")
            and native_evidence.get("formal_authority")
            and native_answer == empirical_answer
            and binding_supported
        ):
            formal_qualified = True
            formal_scope = native_evidence.get("formal_scope", "structured_native_only")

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
        "target_alignment": None if challenge is None else challenge["target_alignment"]["status"],
        "scenario_derivation": None
        if challenge is None
        else challenge["scenario_derivation"]["status"],
        "included_commitment_fidelity": None
        if challenge is None
        else challenge["included_commitment_fidelity"]["status"],
        "primary_reason": primary_reason,
        "secondary_reasons": [] if proposal is None else _secondary_reasons(proposal, challenge),
        "decisive_component_ids": [] if proposal is None else _decisive_components(proposal),
        "native_status": native_status,
        "native_answer": native_answer,
        "native_protocol": native_protocol,
        "native_evidence_identity": native_identity,
        "formal_evidence_qualified": formal_qualified,
        "formal_evidence_scope": formal_scope,
        "semantic_truth_verified": False,
        "publication_authority": "none",
    }


NATIVE_REVIEWED_SOURCE_CASE = "reviewed_source_case"
NATIVE_PRIMITIVE_V5 = "primitive_v5"


def _integrity_failed(kind: str, error: Exception | str) -> dict[str, Any]:
    message = str(error)
    identity = digest({"kind": kind, "status": "integrity_failed", "error": message})
    request_view: dict[str, Any] = {
        "status": "integrity_failed",
        "kind": kind,
        "native_protocol": None,
        "native_answer": None,
        "evidence_identity": identity,
        "formal_authority": False,
        "same_target": False,
        "target_bridge_candidate": False,
        "bridge_ready": False,
        "bridge_catalog": [],
        "error": message,
    }
    return {**request_view, "request_view": copy.deepcopy(request_view)}


def _unsupported_native(kind: str) -> dict[str, Any]:
    identity = digest({"kind": kind, "status": "unsupported"})
    request_view: dict[str, Any] = {
        "status": "unsupported",
        "kind": kind,
        "native_protocol": None,
        "native_answer": None,
        "evidence_identity": identity,
        "formal_authority": False,
        "same_target": False,
        "target_bridge_candidate": False,
        "bridge_ready": False,
        "bridge_catalog": [],
    }
    return {**request_view, "request_view": copy.deepcopy(request_view)}


def _known_citations(request: dict[str, Any], evidence_ids: list[str] | tuple[str, ...]) -> None:
    _check_evidence(_citation_map(request), tuple(evidence_ids))


def _bridge_id(kind: str, value: Any) -> str:
    return "nb-" + kind + "-" + digest(value)[:16]


def _native_bridges(
    proposal_request: dict[str, Any],
    decision: dict[str, Any],
    attachment: dict[str, Any],
) -> tuple[list[dict[str, Any]], bool, bool, bool]:
    public = proposal_request["public"]
    native_public = PublicCase.model_validate(decision["public"]).model_dump(mode="json")
    if native_public["policy_text"] != public["policy_text"]:
        raise ValueError("native decision belongs to a different policy source")

    target_exact = (
        proposal_request["semantic_target"] is not None
        and decision.get("observation_target") == proposal_request["semantic_target"]
    )
    target_bridge = attachment.get("target_bridge")
    target_candidate = target_exact
    target_ready = target_exact
    catalog: list[dict[str, Any]] = []
    if target_exact:
        catalog.append(
            {
                "bridge_component_id": _bridge_id("target", decision["observation_target"]),
                "kind": "target",
                "requires_review": False,
                "bridge_state": "exact_frozen_target",
                "empirical_component_ids": ["target"],
            }
        )
    else:
        target_bridge = target_bridge if isinstance(target_bridge, dict) else None
        supplied = target_bridge is not None
        evidence_ids = [] if target_bridge is None else list(target_bridge.get("evidence_ids", []))
        if target_bridge is not None:
            _known_citations(proposal_request, evidence_ids)
            if not target_bridge.get("claim"):
                raise ValueError("native target bridge needs a nonempty claim")
            target_candidate = True
            target_ready = True
        catalog.append(
            {
                "bridge_component_id": _bridge_id(
                    "target",
                    {"native": decision.get("observation_target"), "public": public["question"]},
                ),
                "kind": "target",
                "requires_review": True,
                "bridge_state": "supplied" if supplied else "missing",
                "bridge_claim": None if target_bridge is None else target_bridge["claim"],
                "bridge_evidence_ids": evidence_ids,
                "empirical_component_ids": ["target"],
            }
        )

    scenario_exact = native_public["scenario"] == public["scenario"]
    supplied_bridges = attachment.get("observation_bridges", {})
    if supplied_bridges is None:
        supplied_bridges = {}
    if not isinstance(supplied_bridges, dict):
        raise ValueError("observation_bridges must be keyed bridge records")
    observations_ready = True
    for index, observation in enumerate(decision.get("observations", [])):
        identity = digest(observation)
        component_id = _bridge_id("observation", {"index": index, "observation": observation})
        if scenario_exact:
            catalog.append(
                {
                    "bridge_component_id": component_id,
                    "kind": "observation",
                    "requires_review": False,
                    "bridge_state": "exact_structured_scenario",
                    "observation_sha256": identity,
                    "empirical_component_ids": [],
                }
            )
            continue
        bridge = supplied_bridges.get(identity)
        bridge = bridge if isinstance(bridge, dict) else None
        supplied = bridge is not None
        evidence_ids = [] if bridge is None else list(bridge.get("evidence_ids", []))
        empirical_components = (
            [] if bridge is None else list(bridge.get("empirical_component_ids", []))
        )
        if bridge is not None:
            _known_citations(proposal_request, evidence_ids)
            if not bridge.get("claim"):
                raise ValueError("native observation bridge needs a nonempty claim")
        else:
            observations_ready = False
        catalog.append(
            {
                "bridge_component_id": component_id,
                "kind": "observation",
                "requires_review": True,
                "bridge_state": "supplied" if supplied else "missing",
                "observation_sha256": identity,
                "bridge_claim": None if bridge is None else bridge["claim"],
                "bridge_evidence_ids": evidence_ids,
                "empirical_component_ids": empirical_components,
            }
        )
    return catalog, target_exact, target_candidate, target_ready and observations_ready


def adapt_native_evidence(
    proposal_request: dict[str, Any], attachment: dict[str, Any] | None
) -> dict[str, Any]:
    """Replay a recognized optional native attachment and expose only a safe summary.

    Runtime native objects stay outside model-visible requests.  The returned
    ``request_view`` contains only immutable status/bridge metadata.
    """

    verify_proposal_request(proposal_request)
    if attachment is None:
        return _unsupported_native("absent") | {"status": "absent", "request_view": None}
    if not isinstance(attachment, dict):
        return _integrity_failed("malformed", "native attachment must be a mapping")
    kind = attachment.get("type")
    if kind not in {NATIVE_REVIEWED_SOURCE_CASE, NATIVE_PRIMITIVE_V5}:
        return _unsupported_native(str(kind or "unknown"))
    try:
        decision = attachment["decision"]
        proof = attachment["proof"]
        if not isinstance(decision, dict) or not isinstance(proof, dict):
            raise ValueError("native proof and decision must be mappings")
        if kind == NATIVE_REVIEWED_SOURCE_CASE:
            from app.translation import source_case_proof as case_proof

            from bench import source_case_observation_bridge as case_bridge

            context = attachment["context"]
            envelope = attachment["envelope"]
            raw_effect_review = attachment.get("raw_effect_review")
            if decision.get("source_case_proof") != proof:
                raise ValueError("reviewed-source decision embeds a different proof")
            case_proof.verify_reviewed_case(
                context, envelope, proof, raw_effect_review=raw_effect_review
            )
            case_bridge.verify_reviewed_decision(
                context, envelope, decision, raw_effect_review=raw_effect_review
            )
        else:
            from app.translation import source_primitive_preservation_v5 as primitive_v5

            from bench import source_primitive_preservation_observation_v5 as primitive_bridge

            context = attachment["context"]
            role_binding = attachment["role_binding"]
            raw_review = attachment.get("raw_review")
            source_adjudications = attachment.get("source_adjudications")
            quantity_target = attachment.get("quantity_target")
            if decision.get("primitive_preservation_v5_proof") != proof:
                raise ValueError("V5 decision embeds a different proof")
            primitive_v5.verify_case(
                context,
                proof,
                role_binding=role_binding,
                raw_review=raw_review,
                source_adjudications=source_adjudications,
                quantity_target=quantity_target,
            )
            primitive_bridge.verify_decision(
                context,
                decision,
                role_binding=role_binding,
                raw_review=raw_review,
                source_adjudications=source_adjudications,
                quantity_target=quantity_target,
            )
        bridge_catalog, same_target, target_candidate, bridge_ready = _native_bridges(
            proposal_request, decision, attachment
        )
        native_answer = decision.get("answer")
        if native_answer not in {"yes", "no"} or not decision.get("release_authority", False):
            native_answer = None
        protocol = decision.get("protocol")
        evidence_identity = digest(
            {
                "kind": kind,
                "decision_sha256": decision.get("sha256"),
                "proof_sha256": proof.get("sha256"),
                "protocol": protocol,
            }
        )
        request_view: dict[str, Any] = {
            "status": "replayed",
            "kind": kind,
            "native_protocol": protocol,
            "native_answer": native_answer,
            "evidence_identity": evidence_identity,
            "formal_authority": native_answer in {"yes", "no"},
            "same_target": same_target,
            "target_bridge_candidate": target_candidate,
            "bridge_ready": bridge_ready,
            "bridge_catalog": bridge_catalog,
        }
        return {
            **request_view,
            "formal_scope": (
                "structured_native_exact_public"
                if same_target and all(not item["requires_review"] for item in bridge_catalog)
                else "native_with_reviewed_english_bridge"
            ),
            "request_view": copy.deepcopy(request_view),
        }
    except Exception as error:  # Native adapters deliberately translate all replay failures.
        return _integrity_failed(kind, error)


def _native_binding_effect(
    challenge_result: dict[str, Any] | None,
    native_evidence: dict[str, Any] | None,
    decisive: set[str],
) -> tuple[str | None, bool]:
    """Return an empirical blocker and whether the native target is established."""

    if not native_evidence or native_evidence.get("status") != "replayed":
        return None, False
    target_established = bool(native_evidence.get("same_target"))
    if not challenge_result or challenge_result.get("status") != "valid":
        return None, target_established
    challenge = challenge_result["challenge"]
    assessments = {
        item["bridge_component_id"]: item for item in challenge["native_binding_assessments"]
    }
    for bridge in native_evidence.get("request_view", {}).get("bridge_catalog", []):
        if not bridge.get("requires_review"):
            continue
        assessment = assessments.get(bridge["bridge_component_id"])
        if assessment is None:
            continue
        empirical_components = set(bridge.get("empirical_component_ids", []))
        if (
            bridge["kind"] == "target"
            and assessment["status"] == "supported"
            and bridge.get("bridge_state") == "supplied"
        ):
            target_established = True
        if assessment["status"] == "supported":
            continue
        if "target" in empirical_components:
            return "target_mismatch", target_established
        if decisive & empirical_components:
            return (
                "answer_defect"
                if assessment["status"] == "defective"
                else "answer_material_uncertainty"
            ), target_established
    return None, target_established
