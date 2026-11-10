"""Frozen failure-mix development gate for answer-specific V3.

This module does not dispatch models. It freezes a development cohort against a
qualified-reference pack before dispatch and enforces equal logical call caps for
the candidate and ordinary-recheck arms. Scoring keeps semantic abstention and
operational attrition separate.
"""

from __future__ import annotations

import copy
from typing import Any, Literal, cast

from pydantic import Field, model_validator

from bench import answer_specific_reference_v3 as reference
from bench import answer_specific_review as legacy
from bench.answer_specific_review import Record

MANIFEST_FORMAT = "answer-specific-development-v3"
FailureCategory = Literal[
    "lost_correct",
    "initial_abstention",
    "retained_wrong",
    "caught_wrong",
    "uncertainty_control",
    "reference_flag",
]
Answer = Literal["yes", "no", "abstain"]
ResultStatus = Literal["semantic", "operational", "terminal"]
ReferenceView = Literal["original", "qualified"]
_REQUIRED_CATEGORIES: set[str] = {
    "lost_correct",
    "initial_abstention",
    "retained_wrong",
    "caught_wrong",
    "uncertainty_control",
    "reference_flag",
}


class DevelopmentCase(Record):
    case_id: str = Field(pattern=r"^[A-Za-z0-9_-]+$")
    categories: tuple[FailureCategory, ...] = Field(min_length=1)
    selection_reason: str = Field(min_length=1)
    candidate_call_cap: int = Field(ge=1, le=2)
    baseline_call_cap: int = Field(ge=1, le=2)

    @model_validator(mode="after")
    def equal_budget(self) -> DevelopmentCase:
        if len(self.categories) != len(set(self.categories)):
            raise ValueError("duplicate failure category")
        if self.candidate_call_cap != self.baseline_call_cap:
            raise ValueError("candidate and baseline logical call caps must be equal")
        if "initial_abstention" in self.categories and self.candidate_call_cap != 2:
            raise ValueError("initial-abstention recovery reserves two calls per arm")
        if "initial_abstention" not in self.categories and self.candidate_call_cap != 1:
            raise ValueError("non-recovery development cases use one call per arm")
        return self


class DevelopmentResult(Record):
    case_id: str = Field(pattern=r"^[A-Za-z0-9_-]+$")
    initial_answer: Answer
    candidate_answer: Answer
    baseline_answer: Answer
    candidate_status: ResultStatus
    baseline_status: ResultStatus

    @model_validator(mode="after")
    def operational_withholding(self) -> DevelopmentResult:
        for arm in ("candidate", "baseline"):
            if (
                getattr(self, arm + "_status") == "operational"
                and getattr(self, arm + "_answer") != "abstain"
            ):
                raise ValueError("operational failure must withhold a categorical answer")
        return self


def _seal(body: dict[str, Any]) -> dict[str, Any]:
    value = copy.deepcopy(body)
    value["sha256"] = legacy.digest(body)
    return value


def freeze_manifest(
    cases: list[dict[str, Any] | DevelopmentCase], reference_pack: dict[str, Any]
) -> dict[str, Any]:
    """Freeze selection, category mix, references, and equal budgets before dispatch."""

    reference.verify_reference_pack(reference_pack)
    parsed = [DevelopmentCase.model_validate(case).model_dump(mode="json") for case in cases]
    ids = [case["case_id"] for case in parsed]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate case id in development cohort")
    reference_rows = {row["case_id"]: row for row in reference_pack["rows"]}
    if not set(ids) <= set(reference_rows):
        raise ValueError("development case is missing from the frozen reference pack")
    coverage = {category for case in parsed for category in case["categories"]}
    missing = _REQUIRED_CATEGORIES - coverage
    if missing:
        raise ValueError(
            "development cohort misses required failure categories: " + ",".join(sorted(missing))
        )
    parsed.sort(key=lambda item: item["case_id"])
    body = {
        "format": MANIFEST_FORMAT,
        "reference_pack_sha256": reference_pack["sha256"],
        "selection_frozen_before_dispatch": True,
        "references_frozen_before_dispatch": True,
        "same_ordinary_recheck_baseline": True,
        "equal_logical_budgets": True,
        "cases": parsed,
    }
    return _seal(body)


def verify_manifest(manifest: dict[str, Any], reference_pack: dict[str, Any]) -> None:
    if not isinstance(manifest, dict) or manifest.get("format") != MANIFEST_FORMAT:
        raise ValueError("not an answer-specific V3 development manifest")
    if manifest.get("reference_pack_sha256") != reference_pack.get("sha256"):
        raise ValueError("development manifest belongs to a different reference pack")
    rebuilt = freeze_manifest(manifest.get("cases", []), reference_pack)
    if rebuilt != manifest:
        raise ValueError("development manifest seal or selection changed")


def _reference_value(row: dict[str, Any], view: ReferenceView) -> str:
    return cast(
        str, row["original_reference"] if view == "original" else row["qualified_literal_reference"]
    )


def _outcome(answer: str, expected: str) -> str:
    if expected == "unresolved":
        return "unscored"
    if expected not in {"yes", "no"}:
        return "control_abstain" if answer == "abstain" else "control_categorical"
    if answer == "abstain":
        return "abstain"
    return "correct" if answer == expected else "wrong"


def score_development(
    manifest: dict[str, Any],
    reference_pack: dict[str, Any],
    result_rows: list[dict[str, Any] | DevelopmentResult],
    *,
    reference_view: ReferenceView = "original",
) -> dict[str, Any]:
    """Score the frozen failure mix with semantic/operational withholding separated."""

    verify_manifest(manifest, reference_pack)
    if reference_view not in {"original", "qualified"}:
        raise ValueError("unknown reference view")
    rows = [DevelopmentResult.model_validate(row).model_dump(mode="json") for row in result_rows]
    by_id = {row["case_id"]: row for row in rows}
    expected_ids = {case["case_id"] for case in manifest["cases"]}
    if len(by_id) != len(rows) or set(by_id) != expected_ids:
        raise ValueError("development results must cover each frozen case exactly once")
    references = {row["case_id"]: row for row in reference_pack["rows"]}

    metrics: dict[str, int] = {
        "correct_gained": 0,
        "correct_lost": 0,
        "wrong_retained": 0,
        "wrong_removed": 0,
        "clean_control_abstentions": 0,
        "control_false_categorical": 0,
        "candidate_operational_attrition": 0,
        "baseline_operational_attrition": 0,
        "candidate_correct": 0,
        "baseline_correct": 0,
        "candidate_wrong": 0,
        "baseline_wrong": 0,
        "candidate_abstain": 0,
        "baseline_abstain": 0,
        "binary_reference_cases": 0,
        "uncertainty_control_cases": 0,
        "unresolved_reference_cases": 0,
    }
    scored_rows: list[dict[str, Any]] = []
    for case in manifest["cases"]:
        row = by_id[case["case_id"]]
        expected = _reference_value(references[case["case_id"]], reference_view)
        if expected in {"yes", "no"}:
            metrics["binary_reference_cases"] += 1
        elif expected == "undetermined":
            metrics["uncertainty_control_cases"] += 1
        else:
            metrics["unresolved_reference_cases"] += 1
        candidate = _outcome(row["candidate_answer"], expected)
        baseline = _outcome(row["baseline_answer"], expected)
        if candidate == "correct":
            metrics["candidate_correct"] += 1
        elif candidate == "wrong":
            metrics["candidate_wrong"] += 1
        elif candidate == "abstain":
            metrics["candidate_abstain"] += 1
        if baseline == "correct":
            metrics["baseline_correct"] += 1
        elif baseline == "wrong":
            metrics["baseline_wrong"] += 1
        elif baseline == "abstain":
            metrics["baseline_abstain"] += 1
        if candidate == "correct" and baseline != "correct":
            metrics["correct_gained"] += 1
        if baseline == "correct" and candidate != "correct":
            metrics["correct_lost"] += 1
        if baseline == "wrong" and candidate == "wrong":
            metrics["wrong_retained"] += 1
        if baseline == "wrong" and candidate != "wrong":
            metrics["wrong_removed"] += 1
        if expected == "undetermined":
            if row["candidate_answer"] == "abstain" and row["candidate_status"] == "semantic":
                metrics["clean_control_abstentions"] += 1
            elif row["candidate_answer"] != "abstain":
                metrics["control_false_categorical"] += 1
        if row["candidate_status"] == "operational":
            metrics["candidate_operational_attrition"] += 1
        if row["baseline_status"] == "operational":
            metrics["baseline_operational_attrition"] += 1
        scored_rows.append(
            {
                "case_id": case["case_id"],
                "categories": case["categories"],
                "reference": expected,
                "candidate_outcome": candidate,
                "baseline_outcome": baseline,
                "candidate_status": row["candidate_status"],
                "baseline_status": row["baseline_status"],
            }
        )
    return {
        "format": "answer-specific-development-score-v1",
        "manifest_sha256": manifest["sha256"],
        "reference_pack_sha256": reference_pack["sha256"],
        "reference_view": reference_view,
        "case_count": len(scored_rows),
        "metrics": metrics,
        "rows": scored_rows,
    }
