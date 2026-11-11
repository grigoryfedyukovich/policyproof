"""Source-only literal-target and reference-polarity qualification for answer review V3.

This module is evaluator-side research machinery. Target qualification is prepared
without a dataset label or any model answer, so a source-only adjudicator cannot
select a reading to favor an experimental arm. The frozen dataset reference is
bound only after the literal target has been sealed. Original labels are preserved
verbatim; a separately versioned literal-reference mapping may agree, reverse, or
remain unresolved.
"""

from __future__ import annotations

import copy
from typing import Any, Literal, cast

from pydantic import Field, model_validator

from bench import answer_specific_review as previous
from bench.answer_specific_review import Record

TARGET_PROTOCOL = "answer-specific-reference-target-v1"
TARGET_PROTOCOL_V2 = "answer-specific-reference-target-v2"
TARGET_PROTOCOL_V3 = "answer-specific-reference-target-v3"
PACK_FORMAT = "answer-specific-reference-pack-v1"
TARGET_PROMPT = """Read only the complete frozen policy, literal question and literal scenario.
Define the proposition answered by literal YES before considering any dataset label or model
answer. Preserve the question's modality, quantifier, time, scope and explicit conditions;
do not narrow an outcome question into route existence, permission to apply, or eligibility.
Use only local citation handles from citation_catalog. Explain the source basis and any
remaining target ambiguity. Return exactly one schema-root SourceTargetQualification JSON
object. Do not return a dataset reference, model answer, score, arm, or prior decision."""
TARGET_PROMPT_V2 = """Read only the complete frozen policy, literal question and literal scenario.
Define the proposition answered by literal YES before considering any dataset label or model
answer. Preserve the question's modality, quantifier, time, scope and explicit conditions;
do not narrow an outcome question into route existence, permission to apply, or eligibility.
Do not silently restrict a broad entitlement, relief or obligation question to one payment,
one route, or one possible legal basis merely because that part is better evidenced. If the
source covers only part of the literal proposition, preserve the broad target and record the
uncovered part in limitations instead of changing what YES means. Use only local citation
handles from citation_catalog. Explain the source basis and any remaining target ambiguity.
Return exactly one schema-root SourceTargetQualification JSON object. Do not return a dataset
reference, model answer, score, arm, or prior decision."""
TARGET_PROMPT_V3 = """Read only the complete frozen policy, literal question and literal scenario.
Define the proposition answered by literal YES before considering any dataset label or model
answer. Preserve the question's modality, quantifier, time, contextual scope and explicit
conditions in BOTH directions. Possibility, route existence, permission to apply, eligibility,
likely outcome, actual approval and guaranteed approval are different propositions. Do not
narrow an actual-outcome question into a route, and do not strengthen a possibility, route or
eligibility question into proof of completed approval, payment or every future procedural step.
Choose answer_mode to agree with yes_means; putting 'possible' into an approved-outcome
description does not resolve a modality mismatch. If wording is ambiguous, explain the natural
contextual reading and competing reading in source_justification and limitations rather than
automatically choosing the strongest mode. This qualification does not decide the answer.
Preserve scope without expanding it: a contextual question about a stated route or status is
not automatically about every other program, legal regime or imaginable charge. Conversely,
do not restrict a genuinely broad question to one better-evidenced route or payment. Distinguish
'any fee' within the asked route from 'fees under every possible route'. Preserve an explicit
causal qualifier such as 'because of this fact' rather than asking about all possible grounds.
Identify which source conditions matter to the chosen proposition. Missing substantive facts,
explicit blockers and genuine source gaps remain limitations; do not assume missing facts
true or false. But unknown future administrative decisions or uncompleted later steps do not
by themselves defeat permission to pursue a route or a possibility proposition. Do not invent
unstated alternative charges or requirements merely to make an answer uncertain. Record real
uncertainty at its actual scope instead of silently widening or strengthening the target.
Use only local citation handles from citation_catalog. Explain the source basis and remaining
target ambiguity. Return exactly one schema-root SourceTargetQualification JSON object. Do not
return a dataset reference, model answer, score, arm, or prior decision."""

_TARGET_PROMPTS = {
    TARGET_PROTOCOL: TARGET_PROMPT,
    TARGET_PROTOCOL_V2: TARGET_PROMPT_V2,
    TARGET_PROTOCOL_V3: TARGET_PROMPT_V3,
}

# Opt-in guidance for an independent source reviewer, whose own response schema
# is supplied separately by the experiment. No reference or candidate is added.
TARGET_REVIEW_GUIDANCE_V3 = """Independently compare the proposed literal target with the
complete question, scenario and policy before judging the reference. Check modality and
contextual scope in BOTH directions. Reject an actual-outcome question narrowed into a
route, but also reject a possibility, route or eligibility question strengthened into
completed approval or payment. Match answer_mode to the proposition, not to a descriptive
label that conflicts with its actual wording. A contextual question about a stated route or
status does not automatically range over every other program or hypothetical charge.
Preserve explicit breadth and causal qualifiers where the question really asks for them.
Identify missing conditions that can change this exact proposition. Do not require future
procedural completion or a known administrative decision merely to establish a possibility
or route. Genuine eligibility requirements, explicit blockers and real source gaps must not
be ignored. Where natural language permits competing readings, state that ambiguity instead
of automatically preferring the strongest or broadest interpretation. Source-author agreement
is not proof; do not infer the reference from the target's label or any dataset annotation."""

AnswerMode = Literal[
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
]
Quantifier = Literal["individual", "all", "any", "comparison"]
ReferenceValue = Literal["yes", "no", "undetermined", "unresolved"]
PolarityRelation = Literal["aligned", "reversed", "unresolved"]


class LiteralTarget(Record):
    yes_means: str = Field(min_length=1)
    answer_mode: AnswerMode
    quantifier: Quantifier
    time: str = Field(min_length=1)
    scope: str = Field(min_length=1)
    explicit_conditions: tuple[str, ...] = ()
    question_evidence_ids: tuple[str, ...] = Field(min_length=1)
    context_evidence_ids: tuple[str, ...] = ()

    @model_validator(mode="after")
    def unique_conditions(self) -> LiteralTarget:
        if len(self.explicit_conditions) != len(set(self.explicit_conditions)):
            raise ValueError("duplicate explicit condition")
        return self


class SourceTargetQualification(Record):
    target: LiteralTarget
    source_justification: str = Field(min_length=1)
    policy_evidence_ids: tuple[str, ...] = Field(min_length=1)
    limitations: tuple[str, ...] = ()


class ReferenceMapping(Record):
    original_reference: ReferenceValue
    reference_yes_means: str = Field(min_length=1)
    qualified_literal_reference: ReferenceValue
    mapping_reason: str = Field(min_length=1)
    mapping_evidence_ids: tuple[str, ...] = Field(min_length=1)


class ReferencePackRow(Record):
    case_id: str = Field(pattern=r"^[A-Za-z0-9_-]+$")
    public_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    target_request_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    target_raw_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    target_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    original_reference: ReferenceValue
    qualified_literal_reference: ReferenceValue
    polarity_relation: PolarityRelation
    mapping_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")

    @model_validator(mode="after")
    def consistent_polarity(self) -> ReferencePackRow:
        if self.polarity_relation != _polarity_relation(
            self.original_reference, self.qualified_literal_reference
        ):
            raise ValueError("polarity relation differs from the reference values")
        return self


def _seal(body: dict[str, Any]) -> dict[str, Any]:
    value = copy.deepcopy(body)
    value["sha256"] = previous.digest(body)
    return value


def _citation_map(request: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {entry["citation_id"]: entry for entry in request["citation_catalog"]}


def _check_evidence(
    request: dict[str, Any],
    evidence_ids: tuple[str, ...],
    *,
    allowed_sources: set[str],
) -> None:
    previous._check_evidence(_citation_map(request), evidence_ids, allowed_sources=allowed_sources)


def prepare_target_request(
    public_case: dict[str, Any] | previous.PublicCase,
    *,
    source_snapshot_identity: str | None = None,
    protocol: str = TARGET_PROTOCOL,
) -> dict[str, Any]:
    """Prepare a source-only target request with no label or model-answer fields."""

    if protocol not in _TARGET_PROMPTS:
        raise ValueError("unknown reference-target protocol")
    public = previous.PublicCase.model_validate(public_case).model_dump(mode="json")
    snapshot = source_snapshot_identity or previous._default_snapshot_identity(public)
    if not isinstance(snapshot, str) or not snapshot:
        raise ValueError("source_snapshot_identity must be nonempty")
    catalog = previous._catalog(public)
    body = {
        "protocol": protocol,
        "stage": "reference_target_qualification",
        "prompt": _TARGET_PROMPTS[protocol],
        "public": public,
        "public_sha256": previous.digest(public),
        "question_scenario_sha256": previous.digest(
            {"question": public["question"], "scenario": public["scenario"]}
        ),
        "citation_catalog": catalog,
        "citation_catalog_sha256": previous._catalog_identity(public, catalog),
        "source_snapshot_identity": snapshot,
        "response_schema": SourceTargetQualification.model_json_schema(),
    }
    return previous._seal(body)


def verify_target_request(request: dict[str, Any]) -> None:
    if not isinstance(request, dict) or request.get("protocol") not in _TARGET_PROMPTS:
        raise ValueError("not an answer-specific reference-target request")
    try:
        rebuilt = prepare_target_request(
            request["public"],
            source_snapshot_identity=request["source_snapshot_identity"],
            protocol=request["protocol"],
        )
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError("reference-target request is incomplete or foreign") from error
    if rebuilt != request:
        raise ValueError("reference-target request binding or reconstruction changed")


def validate_target_qualification(request: dict[str, Any], raw_bytes: bytes) -> dict[str, Any]:
    """Validate and bind one immutable source-only literal-target response."""

    verify_target_request(request)
    raw_sha256 = previous._bytes_digest(raw_bytes) if isinstance(raw_bytes, bytes) else None
    base = {
        "request_sha256": request["request_sha256"],
        "citation_catalog_sha256": request["citation_catalog_sha256"],
        "raw_sha256": raw_sha256,
    }
    try:
        value = previous._strict_json_object(raw_bytes, "reference-target response")
        qualification = SourceTargetQualification.model_validate(value)
        _check_evidence(
            request,
            qualification.target.question_evidence_ids,
            allowed_sources={"question"},
        )
        _check_evidence(
            request,
            qualification.target.context_evidence_ids,
            allowed_sources={"question", "scenario"},
        )
        _check_evidence(
            request,
            qualification.policy_evidence_ids,
            allowed_sources={"policy_text"},
        )
    except (TypeError, ValueError) as error:
        return {
            **base,
            "status": "invalid",
            "operational_reason": "reference_target_invalid",
            "error": str(error),
        }
    target = qualification.target.model_dump(mode="json")
    semantic = qualification.model_dump(mode="json")
    return {
        **base,
        "status": "valid",
        "operational_reason": None,
        "target": target,
        "target_sha256": previous.digest(target),
        "qualification": semantic,
    }


def verify_target_binding(request: dict[str, Any], bound: dict[str, Any]) -> None:
    verify_target_request(request)
    if (
        not isinstance(bound, dict)
        or bound.get("status") != "valid"
        or bound.get("request_sha256") != request["request_sha256"]
        or bound.get("citation_catalog_sha256") != request["citation_catalog_sha256"]
        or bound.get("target_sha256") != previous.digest(bound.get("target"))
    ):
        raise ValueError("reference target belongs to a different request or is invalid")
    try:
        reconstructed = validate_target_qualification(
            request, previous._canonical(bound["qualification"])
        )
        if (
            reconstructed["status"] != "valid"
            or reconstructed["target"] != bound["target"]
            or reconstructed["qualification"] != bound["qualification"]
        ):
            raise ValueError("target payload differs from its source qualification")
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError("reference target source-qualification payload is invalid") from error


def _polarity_relation(original: ReferenceValue, qualified: ReferenceValue) -> PolarityRelation:
    if original in {"yes", "no"} and qualified in {"yes", "no"}:
        return "aligned" if original == qualified else "reversed"
    return "unresolved"


def bind_reference(
    request: dict[str, Any],
    bound_target: dict[str, Any],
    mapping_value: dict[str, Any] | ReferenceMapping,
) -> dict[str, Any]:
    """Bind the frozen dataset reference only after the literal target is sealed."""

    verify_target_binding(request, bound_target)
    mapping = ReferenceMapping.model_validate(mapping_value)
    _check_evidence(
        request,
        mapping.mapping_evidence_ids,
        allowed_sources={"policy_text", "question", "scenario"},
    )
    relation = _polarity_relation(mapping.original_reference, mapping.qualified_literal_reference)
    mapping_json = mapping.model_dump(mode="json")
    body = {
        "format": "answer-specific-qualified-reference-v1",
        "case_id": request["public"]["id"],
        "public_sha256": request["public_sha256"],
        "target_request_sha256": request["request_sha256"],
        "target_raw_sha256": bound_target["raw_sha256"],
        "target_sha256": bound_target["target_sha256"],
        "target": copy.deepcopy(bound_target["target"]),
        "mapping": mapping_json,
        "original_reference": mapping.original_reference,
        "qualified_literal_reference": mapping.qualified_literal_reference,
        "polarity_relation": relation,
        "preserves_original_reference": True,
        "model_answer_used_for_target_selection": False,
    }
    return _seal(body)


def verify_reference_binding(
    request: dict[str, Any], bound_target: dict[str, Any], reference: dict[str, Any]
) -> None:
    if (
        not isinstance(reference, dict)
        or reference.get("format") != "answer-specific-qualified-reference-v1"
    ):
        raise ValueError("not a qualified answer-specific reference")
    try:
        mapping = ReferenceMapping.model_validate(reference["mapping"])
        rebuilt = bind_reference(request, bound_target, mapping)
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError("qualified reference is incomplete or foreign") from error
    if rebuilt != reference:
        raise ValueError("qualified reference binding changed")


def build_reference_pack(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Seal a deterministic evaluation-side pack for freezing before dispatch."""

    parsed = [ReferencePackRow.model_validate(row).model_dump(mode="json") for row in rows]
    ids = [row["case_id"] for row in parsed]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate case id in reference pack")
    parsed.sort(key=lambda item: item["case_id"])
    return _seal({"format": PACK_FORMAT, "rows": parsed})


def pack_row(reference: dict[str, Any]) -> dict[str, Any]:
    """Project one full bound reference into the hidden scoring-pack row."""

    mapping = cast(dict[str, Any], reference["mapping"])
    return cast(
        dict[str, Any],
        ReferencePackRow(
            case_id=reference["case_id"],
            public_sha256=reference["public_sha256"],
            target_request_sha256=reference["target_request_sha256"],
            target_raw_sha256=reference["target_raw_sha256"],
            target_sha256=reference["target_sha256"],
            original_reference=reference["original_reference"],
            qualified_literal_reference=reference["qualified_literal_reference"],
            polarity_relation=reference["polarity_relation"],
            mapping_sha256=previous.digest(mapping),
        ).model_dump(mode="json"),
    )


def verify_reference_pack(pack: dict[str, Any]) -> None:
    if not isinstance(pack, dict) or pack.get("format") != PACK_FORMAT:
        raise ValueError("not an answer-specific reference pack")
    rows = pack.get("rows")
    if not isinstance(rows, list):
        raise ValueError("reference pack rows are missing")
    rebuilt = build_reference_pack(rows)
    if rebuilt != pack:
        raise ValueError("reference pack seal or ordering changed")
