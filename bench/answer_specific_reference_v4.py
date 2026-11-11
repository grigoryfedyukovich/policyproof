"""Mode-aware reference qualification for answer-specific binary evaluation.

This evaluator-side successor leaves every V3 target/reference protocol and byte
identity unchanged.  It adds a separately versioned mapping that records what
proposition an original dataset YES denotes, including its answer mode, before
that label is compared with the already-sealed literal target.  Mode conflict is
metadata, not a reason to rewrite either target or historical label.
"""

from __future__ import annotations

import copy
from typing import Any, Literal, cast

from pydantic import Field, model_validator

from bench import answer_specific_reference_v3 as previous
from bench.answer_specific_review import Record

FORMAT = "answer-specific-qualified-reference-v2"
PACK_FORMAT = "answer-specific-reference-pack-v2"

ReferenceValue = previous.ReferenceValue
PolarityRelation = previous.PolarityRelation
AnswerMode = previous.AnswerMode
ReferenceAnswerMode = Literal[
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
ModeRelation = Literal["aligned", "conflict", "unresolved"]


class ReferenceProposition(Record):
    """The proposition that a historical dataset YES is understood to denote."""

    yes_means: str = Field(min_length=1)
    answer_mode: ReferenceAnswerMode
    time: str = Field(min_length=1)
    scope: str = Field(min_length=1)
    evidence_ids: tuple[str, ...] = Field(min_length=1)
    limitations: tuple[str, ...] = ()


class ReferenceMapping(Record):
    original_reference: ReferenceValue
    reference_proposition: ReferenceProposition
    qualified_literal_reference: ReferenceValue
    mapping_reason: str = Field(min_length=1)
    mapping_evidence_ids: tuple[str, ...] = Field(min_length=1)


class ReferencePackRow(Record):
    case_id: str = Field(pattern=r"^[A-Za-z0-9_-]+$")
    public_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    target_request_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    target_raw_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    target_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    target_answer_mode: AnswerMode
    reference_answer_mode: ReferenceAnswerMode
    mode_relation: ModeRelation
    original_reference: ReferenceValue
    qualified_literal_reference: ReferenceValue
    polarity_relation: PolarityRelation
    reference_coherent: bool
    mapping_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")

    @model_validator(mode="after")
    def consistent_relations(self) -> ReferencePackRow:
        expected_polarity = previous._polarity_relation(
            self.original_reference, self.qualified_literal_reference
        )
        if self.polarity_relation != expected_polarity:
            raise ValueError("polarity relation differs from the reference values")
        expected_mode = _mode_relation(self.target_answer_mode, self.reference_answer_mode)
        if self.mode_relation != expected_mode:
            raise ValueError("mode relation differs from the target/reference modes")
        expected_coherence = _reference_coherent(
            self.original_reference,
            self.qualified_literal_reference,
            expected_mode,
        )
        if self.reference_coherent != expected_coherence:
            raise ValueError("reference coherence differs from the frozen mapping")
        return self


def _mode_relation(target: AnswerMode, reference: ReferenceAnswerMode) -> ModeRelation:
    if reference == "unresolved":
        return "unresolved"
    return "aligned" if target == reference else "conflict"


def _reference_coherent(
    original: ReferenceValue,
    qualified: ReferenceValue,
    mode_relation: ModeRelation,
) -> bool:
    return (
        original in {"yes", "no"}
        and qualified in {"yes", "no"}
        and mode_relation == "aligned"
    )


def bind_reference(
    request: dict[str, Any],
    bound_target: dict[str, Any],
    mapping_value: dict[str, Any] | ReferenceMapping,
) -> dict[str, Any]:
    """Bind a historical label with explicit proposition/mode metadata.

    The literal target must already be source-qualified and sealed by V3.  This
    function records a distinct reference proposition and never changes the
    target, the original label, or the V3 reference artifacts.
    """

    previous.verify_target_binding(request, bound_target)
    mapping = ReferenceMapping.model_validate(mapping_value)
    previous._check_evidence(
        request,
        mapping.reference_proposition.evidence_ids,
        allowed_sources={"policy_text", "question", "scenario"},
    )
    previous._check_evidence(
        request,
        mapping.mapping_evidence_ids,
        allowed_sources={"policy_text", "question", "scenario"},
    )
    target_mode = cast(AnswerMode, bound_target["target"]["answer_mode"])
    reference_mode = mapping.reference_proposition.answer_mode
    mode_relation = _mode_relation(target_mode, reference_mode)
    polarity_relation = previous._polarity_relation(
        mapping.original_reference, mapping.qualified_literal_reference
    )
    mapping_json = mapping.model_dump(mode="json")
    body = {
        "format": FORMAT,
        "case_id": request["public"]["id"],
        "public_sha256": request["public_sha256"],
        "target_request_sha256": request["request_sha256"],
        "target_raw_sha256": bound_target["raw_sha256"],
        "target_sha256": bound_target["target_sha256"],
        "target": copy.deepcopy(bound_target["target"]),
        "mapping": mapping_json,
        "target_answer_mode": target_mode,
        "reference_answer_mode": reference_mode,
        "mode_relation": mode_relation,
        "original_reference": mapping.original_reference,
        "qualified_literal_reference": mapping.qualified_literal_reference,
        "polarity_relation": polarity_relation,
        "reference_coherent": _reference_coherent(
            mapping.original_reference,
            mapping.qualified_literal_reference,
            mode_relation,
        ),
        "preserves_original_reference": True,
        "preserves_literal_target": True,
        "model_answer_used_for_target_selection": False,
    }
    return previous._seal(body)


def verify_reference_binding(
    request: dict[str, Any], bound_target: dict[str, Any], reference: dict[str, Any]
) -> None:
    if not isinstance(reference, dict) or reference.get("format") != FORMAT:
        raise ValueError("not a mode-aware qualified answer-specific reference")
    try:
        mapping = ReferenceMapping.model_validate(reference["mapping"])
        rebuilt = bind_reference(request, bound_target, mapping)
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError("mode-aware qualified reference is incomplete or foreign") from error
    if rebuilt != reference:
        raise ValueError("mode-aware qualified reference binding changed")


def pack_row(reference: dict[str, Any]) -> dict[str, Any]:
    """Project one full V4 binding into a hidden scoring-pack row."""

    mapping = cast(dict[str, Any], reference["mapping"])
    return cast(
        dict[str, Any],
        ReferencePackRow(
            case_id=reference["case_id"],
            public_sha256=reference["public_sha256"],
            target_request_sha256=reference["target_request_sha256"],
            target_raw_sha256=reference["target_raw_sha256"],
            target_sha256=reference["target_sha256"],
            target_answer_mode=reference["target_answer_mode"],
            reference_answer_mode=reference["reference_answer_mode"],
            mode_relation=reference["mode_relation"],
            original_reference=reference["original_reference"],
            qualified_literal_reference=reference["qualified_literal_reference"],
            polarity_relation=reference["polarity_relation"],
            reference_coherent=reference["reference_coherent"],
            mapping_sha256=previous.previous.digest(mapping),
        ).model_dump(mode="json"),
    )


def build_reference_pack(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Seal a deterministic V4 pack without mutating historical V3 packs."""

    parsed = [ReferencePackRow.model_validate(row).model_dump(mode="json") for row in rows]
    ids = [row["case_id"] for row in parsed]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate case id in reference pack")
    parsed.sort(key=lambda item: item["case_id"])
    return previous._seal({"format": PACK_FORMAT, "rows": parsed})


def verify_reference_pack(pack: dict[str, Any]) -> None:
    if not isinstance(pack, dict) or pack.get("format") != PACK_FORMAT:
        raise ValueError("not a mode-aware answer-specific reference pack")
    rows = pack.get("rows")
    if not isinstance(rows, list):
        raise ValueError("reference pack rows are missing")
    if build_reference_pack(rows) != pack:
        raise ValueError("reference pack seal or ordering changed")
