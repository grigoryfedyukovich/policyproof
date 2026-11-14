"""Bounded abstention entailment proposal profile (V3.5.4).

This module is additive.  It revisits one already-frozen V3.5.0/V3.5.3
abstention without changing the literal target, source frame, original response,
or V3.5.3 binary review.  A model must classify every selected missing-fact
claim before it may propose a binary answer.  Any binary sub-proposal is then
validated by the existing native proposal validator and remains subject to the
unchanged independent V3.5.3 review.
"""

from __future__ import annotations

import copy
import json
from typing import Any, Final, Literal, cast

from pydantic import Field, model_validator

from bench import answer_specific_original_target_v353 as review_v353
from bench import answer_specific_policy_qualification_v32 as answers
from bench import answer_specific_review as legacy
from bench.answer_specific_review import Record

PROTOCOL: Final = "answer-specific-abstention-entailment-proposal-v3.5.4"
RESULT_FORMAT: Final = "answer-specific-abstention-entailment-result-v3.5.4"
REUSE_MODE: Final = "exact_native_replay_only"

MissingFactStatus = Literal[
    "absent_and_necessary",
    "derivable_from_supplied_evidence",
    "absent_but_not_necessary",
    "unsettled_source_record_correspondence",
]
ObservationRole = Literal[
    "work_status",
    "asset_identity",
    "asset_rights_designation",
    "third_party_clearance",
    "other",
]
ValueType = Literal["string", "boolean", "integer", "number", "null", "array", "object"]

DEFAULT_GUARDRAILS: tuple[str, ...] = (
    "A work/object status proposition is distinct from an asset-level rights designation.",
    "Asset identity, availability, accessibility, manifest presence, or attribution is not itself a license or permission.",
    "A source-issued asset designation is distinct from third-party-rights clearance for a reuse.",
    "Do not turn an unreported fact into falsehood, or an indicator into a necessary condition unless the supplied source makes it necessary.",
)

PROMPT = """Reconsider only the exact frozen abstention below. The public input, literal target,
source applicability frame, assessment basis, typed record observations, and original abstention
are frozen. Do not change the question, target, time, scope, claim layer, source snapshot, or
assessment basis. Do not use evaluator/reference labels and do not infer from prior scores.

For every selected missing-fact claim, classify it independently as: (1) actually absent and
necessary to answer the exact target, (2) already derivable from the supplied policy plus reported
facts, (3) absent but not necessary for the exact target, or (4) unsettled source/record
correspondence. A merely missing label, button, field, or indicator is not automatically a missing
necessary premise. Conversely, identity, image availability, manifest presence, accessibility, or
attribution alone cannot establish a license.

Keep work/object status, asset identity, asset-level rights designation, and third-party clearance
as distinct propositions. Never invent a new observation, CC0 label, permission grant, clearance,
or source fact. If a proposition is derived, mark the supporting proposal ground as inference and
cite the supplied evidence that licenses the derivation. If a genuine new observation is needed,
or source-to-record correspondence remains unsupported, keep the answer abstain and state the
specific evidence request. A positive asset-designation conclusion does not imply all-rights
clearance.

Return one schema-root EntailmentCheckReply object. The nested proposal is a fresh proposal for the
same exact target, not a replacement for the original first response. Any binary proposal will be
sent to unchanged independent V3.5.3 review; this stage cannot release it by itself."""


class AssessmentBasis(Record):
    basis: Literal["supplied_snapshot", "external_verification"]
    reason: str = Field(min_length=1)
    evidence_ids: tuple[str, ...] = Field(min_length=1)


class TypedRecordObservation(Record):
    observation_id: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_.-]*$")
    proposition_role: ObservationRole
    subject: str = Field(min_length=1)
    field: str = Field(min_length=1)
    value_type: ValueType
    value: Any
    evidence_ids: tuple[str, ...] = Field(min_length=1)
    source_locator: str = Field(min_length=1)

    @model_validator(mode="after")
    def value_matches_declared_type(self) -> TypedRecordObservation:
        value = self.value
        ok = {
            "string": isinstance(value, str),
            "boolean": isinstance(value, bool),
            "integer": isinstance(value, int) and not isinstance(value, bool),
            "number": isinstance(value, (int, float)) and not isinstance(value, bool),
            "null": value is None,
            "array": isinstance(value, list),
            "object": isinstance(value, dict),
        }[self.value_type]
        if not ok:
            raise ValueError("typed record observation value does not match value_type")
        return self


class MissingFactAssessment(Record):
    uncertainty_id: str = Field(pattern=r"^u[0-9]{3}$")
    status: MissingFactStatus
    reason: str = Field(min_length=1)
    evidence_ids: tuple[str, ...] = Field(min_length=1)
    record_observation_ids: tuple[str, ...] = ()
    derivation_ground_indices: tuple[int, ...] = ()
    evidence_request: str | None = None

    @model_validator(mode="after")
    def status_shape(self) -> MissingFactAssessment:
        if len(set(self.record_observation_ids)) != len(self.record_observation_ids):
            raise ValueError("duplicate record observation id")
        if len(set(self.derivation_ground_indices)) != len(self.derivation_ground_indices):
            raise ValueError("duplicate derivation ground index")
        if self.status == "derivable_from_supplied_evidence":
            if not self.derivation_ground_indices:
                raise ValueError("derivable missing fact requires cited derivation grounds")
            if self.evidence_request is not None:
                raise ValueError("derivable missing fact cannot request new evidence")
        elif self.status in {"absent_and_necessary", "unsettled_source_record_correspondence"}:
            if not self.evidence_request:
                raise ValueError(
                    "unresolved necessary/correspondence fact requires evidence request"
                )
            if self.derivation_ground_indices:
                raise ValueError(
                    "unresolved missing fact cannot claim completed derivation grounds"
                )
        else:
            if self.evidence_request is not None:
                raise ValueError("answer-irrelevant absence cannot request evidence as a blocker")
            if self.derivation_ground_indices:
                raise ValueError("answer-irrelevant absence does not claim a derivation")
        return self


class EntailmentCheckReply(Record):
    missing_fact_assessments: tuple[MissingFactAssessment, ...] = Field(min_length=1)
    proposal: answers.LiteralAnswer


def _canonical(value: Any) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")


def _citation_map(request: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {row["citation_id"]: row for row in request["citation_catalog"]}


def _check_evidence(request: dict[str, Any], ids: tuple[str, ...]) -> None:
    legacy._check_evidence(_citation_map(request), ids)


def _proposal_request(bundle: dict[str, Any], lane_id: str) -> dict[str, Any]:
    review_v353.verify_proposal_bundle(bundle)
    try:
        return cast(dict[str, Any], bundle["requests"][lane_id])
    except KeyError as error:
        raise ValueError("entailment proposal lane is not scheduled") from error


def _selected_missing_facts(
    frozen_abstention_result: dict[str, Any], selected_uncertainty_ids: tuple[str, ...] | None
) -> list[dict[str, Any]]:
    native_parent = frozen_abstention_result.get("native_parent")
    if not isinstance(native_parent, dict):
        raise ValueError("frozen abstention lacks native proposal parent")
    proposal = native_parent.get("proposal")
    if not isinstance(proposal, dict):
        raise ValueError("frozen abstention lacks native proposal semantics")
    rows = {
        row["uncertainty_id"]: row
        for row in proposal.get("uncertainties", [])
        if isinstance(row, dict) and row.get("kind") == "missing_fact"
    }
    selected = tuple(rows) if selected_uncertainty_ids is None else selected_uncertainty_ids
    if not selected:
        raise ValueError("entailment check requires at least one frozen missing fact")
    if len(set(selected)) != len(selected):
        raise ValueError("selected missing facts must be unique")
    if any(item not in rows for item in selected):
        raise ValueError("selected uncertainty is not a frozen missing_fact")
    return [copy.deepcopy(rows[item]) for item in selected]


def _qualification_view(bundle: dict[str, Any], lane_id: str) -> dict[str, Any]:
    request = _proposal_request(bundle, lane_id)
    fields = (
        "lane_id",
        "lane_kind",
        "reading_id",
        "fit",
        "lane_literal_target",
        "claim_layer",
        "target_contract",
        "source_applicability_frame",
        "source_facts",
        "ranking_metadata",
    )
    return {key: copy.deepcopy(request.get(key)) for key in fields}


def _qualification_fingerprint(bundle: dict[str, Any], lane_id: str) -> dict[str, Any]:
    request = _proposal_request(bundle, lane_id)
    return {
        "reuse_mode": REUSE_MODE,
        "bundle_request_sha256": bundle["request_sha256"],
        "proposal_request_sha256": request["request_sha256"],
        "public_sha256": legacy.digest(request["public"]),
        "source_snapshot_identity": request["source_snapshot_identity"],
        "literal_target_sha256": legacy.digest(request["lane_literal_target"]),
        "source_applicability_frame_sha256": legacy.digest(request["source_applicability_frame"]),
        "target_contract_sha256": legacy.digest(request["target_contract"])
        if request.get("target_contract") is not None
        else None,
    }


def prepare_request(
    bundle: dict[str, Any],
    lane_id: str,
    frozen_abstention_result: dict[str, Any],
    assessment_basis: dict[str, Any] | AssessmentBasis,
    record_observations: list[dict[str, Any] | TypedRecordObservation]
    | tuple[dict[str, Any] | TypedRecordObservation, ...],
    *,
    selected_uncertainty_ids: tuple[str, ...] | None = None,
    proposition_guardrails: tuple[str, ...] = DEFAULT_GUARDRAILS,
) -> dict[str, Any]:
    """Build one model-visible abstention-resolution request on exact frozen inputs."""

    request = _proposal_request(bundle, lane_id)
    review_v353.verify_proposal_result(bundle, lane_id, frozen_abstention_result)
    if frozen_abstention_result.get("status") != "valid":
        raise ValueError("entailment check requires a valid frozen proposal result")
    wire = frozen_abstention_result.get("wire_answer")
    if not isinstance(wire, dict) or wire.get("answer") != "abstain":
        raise ValueError("entailment check is only for an already-frozen abstention")

    basis = AssessmentBasis.model_validate(assessment_basis)
    if basis.basis != "supplied_snapshot":
        raise ValueError("external verification is not implemented by the entailment profile")
    _check_evidence(request, basis.evidence_ids)
    observations = [TypedRecordObservation.model_validate(row) for row in record_observations]
    if not observations:
        raise ValueError("typed record observations are required")
    if len({row.observation_id for row in observations}) != len(observations):
        raise ValueError("record observation ids must be unique")
    for row in observations:
        _check_evidence(request, row.evidence_ids)
    if not proposition_guardrails or any(
        not isinstance(item, str) or not item.strip() for item in proposition_guardrails
    ):
        raise ValueError("nonempty proposition guardrails are required")
    if len(set(proposition_guardrails)) != len(proposition_guardrails):
        raise ValueError("proposition guardrails must be unique")

    selected = _selected_missing_facts(frozen_abstention_result, selected_uncertainty_ids)
    body = {
        "protocol": PROTOCOL,
        "stage": "bounded_abstention_entailment_proposal",
        "prompt": PROMPT,
        "public": copy.deepcopy(request["public"]),
        "citation_catalog": copy.deepcopy(request["citation_catalog"]),
        "source_snapshot_identity": request["source_snapshot_identity"],
        "lane_id": lane_id,
        "qualification_fingerprint": _qualification_fingerprint(bundle, lane_id),
        "native_qualification": _qualification_view(bundle, lane_id),
        "assessment_basis": basis.model_dump(mode="json"),
        "typed_record_observations": [row.model_dump(mode="json") for row in observations],
        "frozen_abstention": copy.deepcopy(wire),
        "frozen_abstention_raw_sha256": frozen_abstention_result["raw_sha256"],
        "selected_missing_facts": selected,
        "proposition_guardrails": list(proposition_guardrails),
        "response_schema": EntailmentCheckReply.model_json_schema(),
        "reference_labels_supplied": False,
        "publication_authority": "none",
    }
    return legacy._seal(body)


def verify_request(
    bundle: dict[str, Any], frozen_abstention_result: dict[str, Any], request: dict[str, Any]
) -> None:
    if not isinstance(request, dict) or request.get("protocol") != PROTOCOL:
        raise ValueError("not a V3.5.4 abstention entailment request")
    try:
        rebuilt = prepare_request(
            bundle,
            request["lane_id"],
            frozen_abstention_result,
            request["assessment_basis"],
            request["typed_record_observations"],
            selected_uncertainty_ids=tuple(
                row["uncertainty_id"] for row in request["selected_missing_facts"]
            ),
            proposition_guardrails=tuple(request["proposition_guardrails"]),
        )
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError("V3.5.4 abstention entailment request is incomplete or foreign") from error
    if rebuilt != request:
        raise ValueError("V3.5.4 abstention entailment request binding changed")


def _validate_assessment_semantics(request: dict[str, Any], reply: EntailmentCheckReply) -> None:
    expected = [row["uncertainty_id"] for row in request["selected_missing_facts"]]
    actual = [row.uncertainty_id for row in reply.missing_fact_assessments]
    if len(actual) != len(set(actual)) or set(actual) != set(expected):
        raise ValueError("missing-fact assessments must cover exactly the selected frozen facts")
    observation_ids = {row["observation_id"] for row in request["typed_record_observations"]}
    grounds = reply.proposal.grounds
    for assessment in reply.missing_fact_assessments:
        _check_evidence(request, assessment.evidence_ids)
        if any(item not in observation_ids for item in assessment.record_observation_ids):
            raise ValueError("missing-fact assessment names a foreign record observation")
        if any(
            index < 0 or index >= len(grounds) for index in assessment.derivation_ground_indices
        ):
            raise ValueError("missing-fact derivation ground index is out of range")
        if assessment.status == "derivable_from_supplied_evidence":
            linked = [grounds[index] for index in assessment.derivation_ground_indices]
            if not any(ground.kind == "inference" for ground in linked):
                raise ValueError("derived proposition must remain explicitly marked as inference")
            if not any(
                set(ground.evidence_ids) & set(assessment.evidence_ids) for ground in linked
            ):
                raise ValueError(
                    "derived proposition grounds are not citation-linked to its assessment"
                )

    unresolved = {
        "absent_and_necessary",
        "unsettled_source_record_correspondence",
    }
    if reply.proposal.answer in {"yes", "no"}:
        if any(item.status in unresolved for item in reply.missing_fact_assessments):
            raise ValueError("binary proposal cannot bypass a necessary or unsettled missing fact")
    else:
        if not any(item.status in unresolved for item in reply.missing_fact_assessments):
            raise ValueError(
                "abstention requires a specific unresolved necessary/correspondence fact"
            )
        if not reply.proposal.uncertainties:
            raise ValueError("abstention must preserve remaining uncertainty in the proposal")


def validate_reply(
    bundle: dict[str, Any],
    frozen_abstention_result: dict[str, Any],
    request: dict[str, Any],
    raw_bytes: bytes,
) -> dict[str, Any]:
    """Validate one first response and derive a native proposal sub-result.

    The full envelope bytes remain the V3.5.4 capture.  Only the nested LiteralAnswer
    is canonically encoded and passed through the existing V3.5.0/V3.5.3 proposal
    validator.  No repair or retry is performed.
    """

    verify_request(bundle, frozen_abstention_result, request)
    raw_sha256 = legacy._bytes_digest(raw_bytes) if isinstance(raw_bytes, bytes) else None
    base = {
        "format": RESULT_FORMAT,
        "request_sha256": request["request_sha256"],
        "lane_id": request["lane_id"],
        "raw_sha256": raw_sha256,
        "raw_hex": raw_bytes.hex() if isinstance(raw_bytes, bytes) else None,
        "original_abstention_raw_sha256": frozen_abstention_result["raw_sha256"],
    }
    try:
        value = legacy._strict_json_object(raw_bytes, "V3.5.4 abstention entailment response")
        reply = EntailmentCheckReply.model_validate(value)
        _validate_assessment_semantics(request, reply)
        # Preserve the actual nested object; typed parsing must not add defaults or
        # coerce values before the unchanged native validator sees the proposal.
        proposal_raw = _canonical(value["proposal"])
        proposal_result = review_v353.validate_proposal(bundle, request["lane_id"], proposal_raw)
        if proposal_result.get("status") != "valid":
            raise ValueError(
                "nested proposal failed unchanged native validation: "
                + str(proposal_result.get("error", proposal_result.get("operational_reason")))
            )
    except (TypeError, ValueError, UnicodeError) as error:
        return {
            **base,
            "status": "invalid",
            "operational_reason": "v354_entailment_proposal_invalid",
            "error": str(error),
            "review_eligible": False,
            "released_answer": "abstain",
            "publication_authority": "none",
        }

    proposed = proposal_result["wire_answer"]["answer"]
    return {
        **base,
        "status": "valid",
        "operational_reason": None,
        "reply": {**reply.model_dump(mode="json"), "proposal": copy.deepcopy(value["proposal"])},
        "proposal_result": proposal_result,
        "native_proposal_raw_sha256": proposal_result["raw_sha256"],
        "review_eligible": proposed in {"yes", "no"},
        "proposed_answer": proposed,
        "released_answer": "abstain",
        "original_abstention_preserved": True,
        "historical_score_modified": False,
        "replacement_answer_allowed_without_review": False,
        "publication_authority": "none",
    }


def verify_result(
    bundle: dict[str, Any],
    frozen_abstention_result: dict[str, Any],
    request: dict[str, Any],
    result: dict[str, Any],
) -> None:
    verify_request(bundle, frozen_abstention_result, request)
    if (
        not isinstance(result, dict)
        or result.get("format") != RESULT_FORMAT
        or result.get("request_sha256") != request["request_sha256"]
        or not isinstance(result.get("raw_hex"), str)
    ):
        raise ValueError("V3.5.4 entailment result is invalid or foreign")
    try:
        rebuilt = validate_reply(
            bundle, frozen_abstention_result, request, bytes.fromhex(result["raw_hex"])
        )
    except (TypeError, ValueError) as error:
        raise ValueError("V3.5.4 entailment result bytes are invalid") from error
    if rebuilt != result:
        raise ValueError("V3.5.4 entailment result changed")


def prepare_independent_review(
    bundle: dict[str, Any],
    frozen_abstention_result: dict[str, Any],
    request: dict[str, Any],
    result: dict[str, Any],
) -> dict[str, Any]:
    """Hand a validated binary to the unchanged V3.5.3 independent reviewer."""

    verify_result(bundle, frozen_abstention_result, request, result)
    if result.get("status") != "valid" or not result.get("review_eligible"):
        raise ValueError("only a valid binary entailment proposal receives V3.5.3 review")
    review_request = review_v353.prepare_review_request(bundle, result["proposal_result"])
    if review_request.get("protocol") != review_v353.REVIEW_PROTOCOL:
        raise ValueError("independent review protocol changed unexpectedly")
    return review_request
