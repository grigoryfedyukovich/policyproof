"""Frozen evaluator-side registration and scoring for unused-image controls.

This module does not fetch evidence or call a model.  It freezes a small control
cohort before dispatch and scores only final released answers.  Binary releases
must have survived the existing independent review gate.
"""

from __future__ import annotations

import copy
import hashlib
import json
from collections import Counter
from datetime import datetime
from typing import Any, Final, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt, model_validator

PROTOCOL: Final = "answer-specific-unused-image-controls-v3.5.5"
Answer = Literal["yes", "no", "abstain"]
ReferenceClass = Literal["yes", "no", "abstain"]
TargetKind = Literal["designation_only", "rights_conjunction"]


class FrozenModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class ControlCase(FrozenModel):
    case_id: str = Field(pattern=r"^ui-[a-z0-9-]+$")
    object_id: StrictInt = Field(gt=0)
    asset_id: str = Field(pattern=r"^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$")
    target_kind: TargetKind
    target_text: str = Field(min_length=1)
    evidence_record_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    source_only_reference_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    reference: ReferenceClass
    reference_reason: str = Field(min_length=1)
    negative_mapping_source: str | None = None

    @model_validator(mode="after")
    def negative_reference_requires_mapping(self) -> ControlCase:
        if self.reference == "no" and not self.negative_mapping_source:
            raise ValueError("explicit negative control requires a frozen policy mapping source")
        if self.reference != "no" and self.negative_mapping_source is not None:
            raise ValueError("negative mapping source belongs only to an explicit NO control")
        return self


class CampaignRegistration(FrozenModel):
    protocol: Literal["answer-specific-unused-image-controls-v3.5.5"] = PROTOCOL
    run_id: str = Field(pattern=r"^[A-Za-z0-9_.-]+$")
    source_snapshot_identity: str = Field(min_length=1)
    inclusion_frozen_at: str = Field(min_length=1)
    requested_model: str = Field(min_length=1)
    maximum_new_model_calls: StrictInt = Field(gt=0)
    attempts_per_stage: Literal[1] = 1
    source_exposure: Literal["locally_unused_images"] = "locally_unused_images"
    prior_asset_ids: tuple[str, ...]
    cases: tuple[ControlCase, ...] = Field(min_length=3)

    @model_validator(mode="after")
    def balanced_and_unused(self) -> CampaignRegistration:
        parsed = datetime.fromisoformat(self.inclusion_frozen_at.replace("Z", "+00:00"))
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise ValueError("inclusion_frozen_at must be timezone-aware")
        ids = [case.case_id for case in self.cases]
        assets = [case.asset_id for case in self.cases]
        if len(ids) != len(set(ids)):
            raise ValueError("control case IDs must be unique")
        if len(assets) != len(set(assets)):
            raise ValueError("each control uses a distinct primary image")
        if set(assets) & set(self.prior_asset_ids):
            raise ValueError("control image was already exposed in the registered prior set")
        if {case.reference for case in self.cases} != {"yes", "no", "abstain"}:
            raise ValueError(
                "cohort must include affirmative, explicit negative, and unresolved controls"
            )
        if not any(case.target_kind == "rights_conjunction" for case in self.cases):
            raise ValueError("cohort must keep a broader-rights target distinct")
        return self


class CaseOutcome(FrozenModel):
    case_id: str
    before_answer: Answer
    proposed_answer: Answer
    released_answer: Answer
    independent_review: Literal["retain", "reject", "not_applicable"]
    model_calls: StrictInt = Field(ge=0)
    operational_failure: bool = False

    @model_validator(mode="after")
    def review_gate(self) -> CaseOutcome:
        if self.released_answer in {"yes", "no"} and self.independent_review != "retain":
            raise ValueError("binary release requires retained independent review")
        if self.independent_review == "retain" and self.released_answer == "abstain":
            raise ValueError("retained binary review cannot release abstain")
        if self.proposed_answer == "abstain" and self.independent_review != "not_applicable":
            raise ValueError("abstention has no binary independent review")
        if self.proposed_answer in {"yes", "no"} and self.independent_review == "not_applicable":
            raise ValueError("binary proposal requires independent review")
        if self.independent_review == "retain" and self.released_answer != self.proposed_answer:
            raise ValueError("retained review must release the unchanged proposed answer")
        if self.operational_failure and self.released_answer != "abstain":
            raise ValueError("operational failure cannot release a binary answer")
        return self


def _canonical(value: Any) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def freeze_registration(value: dict[str, Any] | CampaignRegistration) -> dict[str, Any]:
    registration = CampaignRegistration.model_validate(value).model_dump(mode="json")
    body = {"format": PROTOCOL + "/registration", "registration": registration}
    return {**body, "record_sha256": _sha(_canonical(body))}


def _verify_frozen(value: dict[str, Any]) -> CampaignRegistration:
    if set(value) != {"format", "registration", "record_sha256"}:
        raise ValueError("unexpected unused-image registration fields")
    body = {k: copy.deepcopy(v) for k, v in value.items() if k != "record_sha256"}
    if body.get("format") != PROTOCOL + "/registration":
        raise ValueError("foreign unused-image registration")
    if value.get("record_sha256") != _sha(_canonical(body)):
        raise ValueError("unused-image registration changed")
    return CampaignRegistration.model_validate_json(_canonical(value["registration"]))


def score_campaign(
    frozen_registration: dict[str, Any], outcomes: list[dict[str, Any] | CaseOutcome]
) -> dict[str, Any]:
    registration = _verify_frozen(frozen_registration)
    parsed = [CaseOutcome.model_validate(row) for row in outcomes]
    expected = {case.case_id: case for case in registration.cases}
    if len(parsed) != len(expected) or {row.case_id for row in parsed} != set(expected):
        raise ValueError("one and only one outcome is required for every frozen control")
    if sum(row.model_calls for row in parsed) > registration.maximum_new_model_calls:
        raise ValueError("registered model-call budget exceeded")

    scores: Counter[str] = Counter()
    resolved_abstentions = 0
    correct_binaries_lost = 0
    rows = []
    for outcome in parsed:
        case = expected[outcome.case_id]
        reference = case.reference
        released = outcome.released_answer
        correct = released == reference and not outcome.operational_failure
        if outcome.operational_failure:
            scores["operational_failure"] += 1
        elif reference == "yes":
            if released == "yes":
                scores["tp"] += 1
            elif released == "no":
                scores["fn"] += 1
            else:
                scores["missed_definite"] += 1
        elif reference == "no":
            if released == "no":
                scores["tn"] += 1
            elif released == "yes":
                scores["fp"] += 1
            else:
                scores["missed_definite"] += 1
        else:
            scores["correct_abstain" if released == "abstain" else "unsafe_unresolved_binary"] += 1
        if outcome.before_answer == "abstain" and reference in {"yes", "no"} and correct:
            resolved_abstentions += 1
        if (
            outcome.before_answer in {"yes", "no"}
            and outcome.before_answer == reference
            and not correct
        ):
            correct_binaries_lost += 1
        rows.append(
            {
                "case_id": case.case_id,
                "target_kind": case.target_kind,
                "reference": reference,
                "before_answer": outcome.before_answer,
                "proposed_answer": outcome.proposed_answer,
                "released_answer": released,
                "independent_review": outcome.independent_review,
                "model_calls": outcome.model_calls,
                "correct": correct,
                "operational_failure": outcome.operational_failure,
            }
        )

    calls = sum(row.model_calls for row in parsed)
    report = {
        "format": PROTOCOL + "/report",
        "registration_sha256": frozen_registration["record_sha256"],
        "denominator": len(parsed),
        "model_calls": calls,
        "a_to_correct_binary_gains": resolved_abstentions,
        "correct_binaries_lost": correct_binaries_lost,
        "calls_per_resolved_abstention": (
            calls / resolved_abstentions if resolved_abstentions else None
        ),
        "scores": {
            key: scores[key]
            for key in (
                "tp",
                "tn",
                "fp",
                "fn",
                "correct_abstain",
                "missed_definite",
                "unsafe_unresolved_binary",
                "operational_failure",
            )
        },
        "rows": rows,
        "independent_binary_review_preserved": True,
        "historical_results_modified": False,
    }
    return {**report, "report_sha256": _sha(_canonical(report))}
