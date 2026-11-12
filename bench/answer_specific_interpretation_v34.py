"""Opt-in question-interpretation qualification before answer generation.

V3.4 is additive research machinery.  It preserves the already-frozen literal
V3 target and qualifies a separate, versioned set of contextual readings before
any candidate answer exists.  The interpretation reviewer never returns an
answer polarity: it records only whether each reading is source-definite or
unresolved.  Candidate generation is authorized only for one contextually
preferred, source-definite reading.  Competing readings remain separate and
cannot become candidate uncertainty about the selected proposition.
"""

from __future__ import annotations

import copy
import json
from typing import Any, Literal, cast

from pydantic import Field, model_validator

from bench import answer_specific_policy_qualification_v32 as answers
from bench import answer_specific_reference_v3 as reference
from bench import answer_specific_review as legacy
from bench import answer_specific_review_v3 as review
from bench.answer_specific_review import Record

PROTOCOL = "answer-specific-question-interpretation-v3.4"
PROTOCOL_V341 = "answer-specific-question-interpretation-v3.4.1"
FORMAT = "answer-specific-question-interpretation-binding-v3.4"
ANSWER_PROTOCOL = "answer-specific-interpretation-aware-answer-v3.4"
ANSWER_BUNDLE_FORMAT = "answer-specific-interpretation-aware-answer-bundle-v3.4"

PROMPT = """Read only the complete frozen policy, literal question, literal scenario and the
already-frozen original literal target.  Before any candidate answer is generated, identify
separate plausible readings of the question.  Do not return YES, NO, a dataset label, a prior
answer, a score or an arm.  This stage qualifies meaning, not polarity.

For each reading, preserve a complete proposition with its own modality, quantifier, time,
scope and explicit conditions.  Classify it as contextually preferred, a plausible alternative,
or a scope/mode mismatch.  Do not merge incompatible readings into one broader or weaker
proposition.  A plausible alternative is not evidence that it is the uniquely preferred reading.
If the question/scenario does not support a unique preference, say so explicitly rather than
choosing whichever reading is easier to resolve from the policy.

Record actual missing facts under each reading separately from interpretation ambiguity.  For
each missing fact, state whether varying only that fact can change the answer to that exact
reading, is answer-invariant, or cannot be resolved from the supplied source.  Do not turn a
missing eligibility fact into an alternative interpretation.  Conversely, do not use uncertainty
about a different reading as a missing fact for the selected reading.

For each reading, report only whether the supplied source supports some definite binary answer
to that exact proposition or leaves it unresolved.  Do not reveal which binary answer it is.
A reading with an answer-changing or unresolved missing fact cannot be marked source-definite.
Source-definite means the answer can be determined for the exact reading while all recorded
unknown facts are either immaterial to that answer or absent.  This does not certify semantic
truth and does not rewrite the frozen original target.

Use only local citation handles from citation_catalog.  Ground interpretation preference in the
question/scenario, and source definiteness in policy plus the contextual proposition.  Return
exactly one QuestionInterpretationQualification schema-root JSON object and no bookkeeping."""

ANSWER_PROMPT = """Answer only selected_literal_target using the complete policy, literal
question and scenario.  The selected target was chosen by a separate source-only contextual
interpretation step that did not return an answer polarity.  Do not answer the frozen original
target unless it is identical to selected_literal_target, and do not change the selected target.

qualified_alternative_readings are separate propositions kept for auditability.  Uncertainty
about an alternative reading must not make you abstain from a source-definite selected reading.
rejected_readings were classified as scope/mode mismatches, not plausible alternatives;
they remain visible for provenance and must not be substituted for the selected proposition.
Only uncertainty that changes the selected proposition can block a categorical answer.  Return
cited YES, NO or abstain with grounds, decisive ground indices, rationale and remaining
selected-reading uncertainties.  Source-rule citations must be policy text; observed-fact
citations must be question/scenario; inference may use any supplied citation domain.  Return
exactly one LiteralAnswer schema-root JSON object and no interpretation, labels or bookkeeping."""

ReadingFit = Literal[
    "preferred_contextual",
    "plausible_alternative",
    "scope_mode_mismatch",
]
PreferenceStatus = Literal["unique_preference", "ambiguous_no_unique_preference"]
MissingFactEffect = Literal["answer_changes", "answer_invariant", "unresolved"]
SupportStatus = Literal["definite", "unresolved"]

PROMPT_V341 = (
    PROMPT
    + """
Per-field citation and preference requirements are explicit in this version:
- If preference_status is ambiguous_no_unique_preference, no reading may have fit
  preferred_contextual and at least two must have fit plausible_alternative. A preferred
  reading is a unique contextual preference, not merely one attractive interpretation.
- unique_preference requires exactly one preferred_contextual reading.
- preference_evidence_ids and every interpretation_evidence_ids must include question
  evidence. Each proposition's question_evidence_ids is question-only; its context IDs
  may use question/scenario only.
- Every support_evidence_ids must explicitly include BOTH question and policy citations,
  even when those passages are cited elsewhere in the same reading.
- Every missing-fact evidence_ids must explicitly include policy and question/scenario
  evidence. Do not infer an unstated case fact from policy text.
These requirements expose the existing native validation rules; they do not change the
meaning of preference, source definiteness, or a missing fact's effect."""
)


class InterpretationMissingFact(Record):
    description: str = Field(min_length=1)
    effect: MissingFactEffect
    reason: str = Field(min_length=1)
    evidence_ids: tuple[str, ...] = Field(min_length=1)


class ReadingQualification(Record):
    fit: ReadingFit
    proposition: reference.LiteralTarget
    interpretation_reason: str = Field(min_length=1)
    interpretation_evidence_ids: tuple[str, ...] = Field(min_length=1)
    missing_facts: tuple[InterpretationMissingFact, ...] = Field(default=(), max_length=32)
    support_status: SupportStatus
    support_reason: str = Field(min_length=1)
    support_evidence_ids: tuple[str, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def coherent_support(self) -> ReadingQualification:
        descriptions = [item.description for item in self.missing_facts]
        if len(descriptions) != len(set(descriptions)):
            raise ValueError("duplicate missing fact within one reading")
        if self.support_status == "definite" and any(
            item.effect != "answer_invariant" for item in self.missing_facts
        ):
            raise ValueError(
                "source-definite reading cannot retain answer-changing or unresolved missing facts"
            )
        return self


class QuestionInterpretationQualification(Record):
    preference_status: PreferenceStatus
    preference_reason: str = Field(min_length=1)
    preference_evidence_ids: tuple[str, ...] = Field(min_length=1)
    readings: tuple[ReadingQualification, ...] = Field(min_length=1, max_length=8)

    @model_validator(mode="after")
    def coherent_preference(self) -> QuestionInterpretationQualification:
        preferred = [item for item in self.readings if item.fit == "preferred_contextual"]
        plausible = [item for item in self.readings if item.fit == "plausible_alternative"]
        if self.preference_status == "unique_preference":
            if len(preferred) != 1:
                raise ValueError(
                    "unique preference requires exactly one preferred contextual reading"
                )
        else:
            if preferred:
                raise ValueError(
                    "ambiguous interpretation cannot name a preferred contextual reading"
                )
            if len(plausible) < 2:
                raise ValueError(
                    "ambiguous interpretation requires at least two plausible readings"
                )

        fingerprints = [
            json.dumps(
                item.proposition.model_dump(
                    mode="json", exclude={"question_evidence_ids", "context_evidence_ids"}
                ),
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            )
            for item in self.readings
        ]
        if len(fingerprints) != len(set(fingerprints)):
            raise ValueError("distinct interpretation rows cannot duplicate one proposition")
        return self


def _citation_sources(request: dict[str, Any], evidence_ids: tuple[str, ...]) -> set[str]:
    catalog = legacy._citation_map(request)
    legacy._check_evidence(catalog, evidence_ids)
    return {catalog[item]["source"] for item in evidence_ids}


def _check_question_grounding(request: dict[str, Any], evidence_ids: tuple[str, ...]) -> None:
    sources = _citation_sources(request, evidence_ids)
    if "question" not in sources:
        raise ValueError("interpretation qualification requires question evidence")
    if not sources <= {"question", "scenario", "policy_text"}:
        raise ValueError("foreign interpretation citation domain")


def _check_missing_fact_grounding(request: dict[str, Any], evidence_ids: tuple[str, ...]) -> None:
    sources = _citation_sources(request, evidence_ids)
    if "policy_text" not in sources or not sources & {"question", "scenario"}:
        raise ValueError("missing fact needs policy and question/scenario evidence")


def _check_support_grounding(request: dict[str, Any], evidence_ids: tuple[str, ...]) -> None:
    sources = _citation_sources(request, evidence_ids)
    if "policy_text" not in sources or "question" not in sources:
        raise ValueError("source support status needs policy and question evidence")


def _qualification_schema(catalog: list[dict[str, Any]], protocol: str) -> dict[str, Any]:
    schema: dict[str, Any] = QuestionInterpretationQualification.model_json_schema()
    if protocol == PROTOCOL:
        return schema
    by_source = {
        source: [row["citation_id"] for row in catalog if row["source"] == source]
        for source in ("question", "scenario", "policy_text")
    }
    all_ids = [row["citation_id"] for row in catalog]

    def evidence(allowed: list[str], *required_groups: list[str]) -> dict[str, Any]:
        result: dict[str, Any] = {"type": "array", "items": {"enum": allowed}}
        if required_groups:
            result["minItems"] = 1
            result["allOf"] = [
                {"contains": {"enum": group}, "minContains": 1} for group in required_groups
            ]
        return result

    question = by_source["question"]
    policy = by_source["policy_text"]
    context = question + by_source["scenario"]
    schema["properties"]["preference_evidence_ids"] = evidence(all_ids, question)
    definitions = schema["$defs"]
    target = definitions["LiteralTarget"]["properties"]
    target["question_evidence_ids"] = evidence(question, question)
    target["context_evidence_ids"] = evidence(context)
    reading = definitions["ReadingQualification"]["properties"]
    reading["interpretation_evidence_ids"] = evidence(all_ids, question)
    reading["support_evidence_ids"] = evidence(all_ids, question, policy)
    definitions["InterpretationMissingFact"]["properties"]["evidence_ids"] = evidence(
        all_ids, policy, context
    )

    def fit(value: str) -> dict[str, Any]:
        return {"properties": {"fit": {"const": value}}, "required": ["fit"]}

    schema["allOf"] = [
        {
            "if": {
                "properties": {"preference_status": {"const": "unique_preference"}},
                "required": ["preference_status"],
            },
            "then": {
                "properties": {
                    "readings": {
                        "contains": fit("preferred_contextual"),
                        "minContains": 1,
                        "maxContains": 1,
                    }
                }
            },
        },
        {
            "if": {
                "properties": {"preference_status": {"const": "ambiguous_no_unique_preference"}},
                "required": ["preference_status"],
            },
            "then": {
                "properties": {
                    "readings": {
                        "contains": fit("plausible_alternative"),
                        "minContains": 2,
                        "items": {
                            "properties": {
                                "fit": {"enum": ["plausible_alternative", "scope_mode_mismatch"]}
                            }
                        },
                    }
                }
            },
        },
    ]
    return schema


def prepare_interpretation_request(
    target_request: dict[str, Any],
    bound_target: dict[str, Any],
    *,
    protocol: str = PROTOCOL,
) -> dict[str, Any]:
    """Prepare one source-only interpretation request for an immutable original target."""

    reference.verify_target_binding(target_request, bound_target)
    if protocol not in {PROTOCOL, PROTOCOL_V341}:
        raise ValueError("unknown question-interpretation protocol")
    body = {
        "protocol": protocol,
        "stage": "question_interpretation_qualification",
        "prompt": PROMPT if protocol == PROTOCOL else PROMPT_V341,
        "public": copy.deepcopy(target_request["public"]),
        "public_sha256": target_request["public_sha256"],
        "citation_catalog": copy.deepcopy(target_request["citation_catalog"]),
        "citation_catalog_sha256": target_request["citation_catalog_sha256"],
        "source_snapshot_identity": target_request["source_snapshot_identity"],
        "original_target_request_sha256": target_request["request_sha256"],
        "original_target_raw_sha256": bound_target["raw_sha256"],
        "original_target_sha256": bound_target["target_sha256"],
        "original_literal_target": copy.deepcopy(bound_target["target"]),
        "response_schema": _qualification_schema(target_request["citation_catalog"], protocol),
    }
    return legacy._seal(body)


def verify_interpretation_request(request: dict[str, Any]) -> None:
    if not isinstance(request, dict) or request.get("protocol") not in {PROTOCOL, PROTOCOL_V341}:
        raise ValueError("not a V3.4 question-interpretation request")
    try:
        if legacy.digest(request["public"]) != request["public_sha256"]:
            raise ValueError("public hash changed")
        if (
            legacy._catalog_identity(request["public"], request["citation_catalog"])
            != request["citation_catalog_sha256"]
        ):
            raise ValueError("citation catalog changed")
        if legacy.digest(request["original_literal_target"]) != request["original_target_sha256"]:
            raise ValueError("original literal target changed")
        for key in (
            "original_target_request_sha256",
            "original_target_raw_sha256",
            "original_target_sha256",
        ):
            value = request[key]
            if (
                not isinstance(value, str)
                or len(value) != 64
                or any(char not in "0123456789abcdef" for char in value)
            ):
                raise ValueError("target binding hash is malformed")
        if not request["source_snapshot_identity"]:
            raise ValueError("source snapshot identity is missing")
        expected = legacy._seal(
            {
                "protocol": request["protocol"],
                "stage": "question_interpretation_qualification",
                "prompt": PROMPT if request["protocol"] == PROTOCOL else PROMPT_V341,
                "public": copy.deepcopy(request["public"]),
                "public_sha256": request["public_sha256"],
                "citation_catalog": copy.deepcopy(request["citation_catalog"]),
                "citation_catalog_sha256": request["citation_catalog_sha256"],
                "source_snapshot_identity": request["source_snapshot_identity"],
                "original_target_request_sha256": request["original_target_request_sha256"],
                "original_target_raw_sha256": request["original_target_raw_sha256"],
                "original_target_sha256": request["original_target_sha256"],
                "original_literal_target": copy.deepcopy(request["original_literal_target"]),
                "response_schema": _qualification_schema(
                    request["citation_catalog"], request["protocol"]
                ),
            }
        )
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError("question-interpretation request is incomplete or foreign") from error
    if expected != request:
        raise ValueError("question-interpretation request binding or reconstruction changed")


def validate_interpretation_qualification(
    target_request: dict[str, Any],
    bound_target: dict[str, Any],
    request: dict[str, Any],
    raw_bytes: bytes,
) -> dict[str, Any]:
    """Validate one polarity-free interpretation qualification and assign stable reading IDs."""

    reference.verify_target_binding(target_request, bound_target)
    verify_interpretation_request(request)
    if request != prepare_interpretation_request(
        target_request, bound_target, protocol=request["protocol"]
    ):
        raise ValueError("question-interpretation request belongs to a different frozen target")

    raw_sha256 = legacy._bytes_digest(raw_bytes) if isinstance(raw_bytes, bytes) else None
    base = {
        "request_sha256": request["request_sha256"],
        "original_target_request_sha256": target_request["request_sha256"],
        "original_target_raw_sha256": bound_target["raw_sha256"],
        "original_target_sha256": bound_target["target_sha256"],
        "raw_sha256": raw_sha256,
    }
    try:
        value = legacy._strict_json_object(raw_bytes, "question-interpretation response")
        qualification = QuestionInterpretationQualification.model_validate(value)
        _check_question_grounding(request, qualification.preference_evidence_ids)
        catalog = legacy._citation_map(request)
        for reading in qualification.readings:
            legacy._check_evidence(
                catalog,
                reading.proposition.question_evidence_ids,
                allowed_sources={"question"},
            )
            legacy._check_evidence(
                catalog,
                reading.proposition.context_evidence_ids,
                allowed_sources={"question", "scenario"},
            )
            _check_question_grounding(request, reading.interpretation_evidence_ids)
            _check_support_grounding(request, reading.support_evidence_ids)
            for missing in reading.missing_facts:
                _check_missing_fact_grounding(request, missing.evidence_ids)
    except (TypeError, ValueError) as error:
        return {
            **base,
            "status": "invalid",
            "operational_reason": "question_interpretation_invalid",
            "error": str(error),
        }

    qualified = qualification.model_dump(mode="json")
    readings: list[dict[str, Any]] = []
    preferred_reading_id: str | None = None
    preferred_support_status: str | None = None
    for index, reading in enumerate(qualification.readings):
        reading_id = f"r{index:03d}"
        row = reading.model_dump(mode="json")
        proposition = row["proposition"]
        row = {
            "reading_id": reading_id,
            **row,
            "proposition_sha256": legacy.digest(proposition),
            "matches_original_target": proposition == bound_target["target"],
        }
        readings.append(row)
        if reading.fit == "preferred_contextual":
            preferred_reading_id = reading_id
            preferred_support_status = reading.support_status

    if qualification.preference_status != "unique_preference":
        disposition = "abstain_without_generation"
        abstention_reason = "question_interpretation_ambiguous"
    elif preferred_support_status != "definite":
        disposition = "abstain_without_generation"
        abstention_reason = "preferred_interpretation_source_unresolved"
    else:
        disposition = "candidate_generation"
        abstention_reason = None

    frame = {
        "format": FORMAT,
        "preference_status": qualification.preference_status,
        "preference_reason": qualification.preference_reason,
        "preference_evidence_ids": list(qualification.preference_evidence_ids),
        "readings": readings,
        "preferred_reading_id": preferred_reading_id,
        "disposition": disposition,
        "abstention_reason": abstention_reason,
    }
    return {
        **base,
        "format": FORMAT,
        "status": "valid",
        "operational_reason": None,
        "qualification": qualified,
        "qualification_raw_hex": raw_bytes.hex(),
        "frame": frame,
        "frame_sha256": legacy.digest(frame),
        "original_target_preserved": True,
        "same_target_repair": False,
        "candidate_answer_seen": False,
        "reference_seen": False,
        "answer_polarity_qualified": False,
        "semantic_truth_verified": False,
        "publication_authority": "none",
    }


def verify_interpretation_binding(
    target_request: dict[str, Any],
    bound_target: dict[str, Any],
    request: dict[str, Any],
    binding: dict[str, Any],
) -> None:
    reference.verify_target_binding(target_request, bound_target)
    verify_interpretation_request(request)
    if (
        not isinstance(binding, dict)
        or binding.get("format") != FORMAT
        or binding.get("status") != "valid"
        or binding.get("request_sha256") != request["request_sha256"]
        or binding.get("original_target_sha256") != bound_target["target_sha256"]
        or binding.get("frame_sha256") != legacy.digest(binding.get("frame"))
    ):
        raise ValueError("question-interpretation binding is invalid or foreign")
    try:
        rebuilt = validate_interpretation_qualification(
            target_request,
            bound_target,
            request,
            bytes.fromhex(binding["qualification_raw_hex"]),
        )
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError("question-interpretation qualification payload is invalid") from error
    if rebuilt != binding:
        raise ValueError("question-interpretation binding changed")


def _reading(binding: dict[str, Any], reading_id: str) -> dict[str, Any]:
    for item in binding["frame"]["readings"]:
        if item["reading_id"] == reading_id:
            return cast(dict[str, Any], item)
    raise ValueError("preferred reading is not present in the interpretation frame")


def _model_visible_reading(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "reading_id": row["reading_id"],
        "fit": row["fit"],
        "proposition": copy.deepcopy(row["proposition"]),
        "interpretation_reason": row["interpretation_reason"],
        "interpretation_evidence_ids": copy.deepcopy(row["interpretation_evidence_ids"]),
        "missing_facts": copy.deepcopy(row["missing_facts"]),
        "support_status": row["support_status"],
    }


def prepare_answer_bundle(
    target_request: dict[str, Any],
    bound_target: dict[str, Any],
    interpretation_request: dict[str, Any],
    interpretation_binding: dict[str, Any],
) -> dict[str, Any]:
    """Prepare the opt-in end-to-end treatment, or a no-call abstention bundle."""

    verify_interpretation_binding(
        target_request, bound_target, interpretation_request, interpretation_binding
    )
    frame = interpretation_binding["frame"]
    preferred_id = frame["preferred_reading_id"]
    body: dict[str, Any] = {
        "format": ANSWER_BUNDLE_FORMAT,
        "target_request": copy.deepcopy(target_request),
        "bound_target": copy.deepcopy(bound_target),
        "interpretation_request": copy.deepcopy(interpretation_request),
        "interpretation_binding": copy.deepcopy(interpretation_binding),
        "disposition": frame["disposition"],
        "abstention_reason": frame["abstention_reason"],
        "same_target_repair": False,
        "original_target_preserved": True,
    }
    if frame["disposition"] != "candidate_generation":
        body["base_proposal_request"] = None
        body["request"] = None
        return legacy._seal(body)

    if preferred_id is None:
        raise ValueError("candidate generation needs one preferred reading")
    selected = _reading(interpretation_binding, preferred_id)
    if selected["support_status"] != "definite":
        raise ValueError("candidate generation requires a source-definite preferred reading")

    base = review.prepare_proposal(
        target_request["public"],
        source_snapshot_identity=target_request["source_snapshot_identity"],
    )
    alternatives = [
        _model_visible_reading(item)
        for item in frame["readings"]
        if item["fit"] == "plausible_alternative"
    ]
    request = legacy._seal(
        {
            "protocol": ANSWER_PROTOCOL,
            "stage": "interpretation_aware_answer_generation",
            "prompt": ANSWER_PROMPT,
            "public": copy.deepcopy(target_request["public"]),
            "citation_catalog": copy.deepcopy(target_request["citation_catalog"]),
            "source_snapshot_identity": target_request["source_snapshot_identity"],
            "original_target_request_sha256": target_request["request_sha256"],
            "original_target_sha256": bound_target["target_sha256"],
            "interpretation_request_sha256": interpretation_request["request_sha256"],
            "interpretation_frame_sha256": interpretation_binding["frame_sha256"],
            "selected_reading_id": preferred_id,
            "selected_literal_target": copy.deepcopy(selected["proposition"]),
            "selected_missing_facts": copy.deepcopy(selected["missing_facts"]),
            "qualified_alternative_readings": alternatives,
            "rejected_readings": [
                _model_visible_reading(item)
                for item in frame["readings"]
                if item["fit"] == "scope_mode_mismatch"
            ],
            "response_schema": answers.LiteralAnswer.model_json_schema(),
        }
    )
    body["base_proposal_request"] = base
    body["request"] = request
    return legacy._seal(body)


def verify_answer_bundle(bundle: dict[str, Any]) -> None:
    try:
        if not isinstance(bundle, dict) or bundle.get("format") != ANSWER_BUNDLE_FORMAT:
            raise ValueError("foreign interpretation-aware answer bundle")
        rebuilt = prepare_answer_bundle(
            bundle["target_request"],
            bundle["bound_target"],
            bundle["interpretation_request"],
            bundle["interpretation_binding"],
        )
        if rebuilt != bundle:
            raise ValueError("interpretation-aware answer bundle changed")
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError("interpretation-aware answer binding or reconstruction changed") from error


def validate_answer(bundle: dict[str, Any], raw_bytes: bytes) -> dict[str, Any]:
    """Validate a candidate against only the selected qualified reading."""

    verify_answer_bundle(bundle)
    if bundle["disposition"] != "candidate_generation" or bundle["request"] is None:
        raise ValueError(
            "this interpretation bundle retains abstention without candidate generation"
        )

    request = bundle["request"]
    target = request["selected_literal_target"]
    base = {
        "request_sha256": request["request_sha256"],
        "raw_sha256": legacy._bytes_digest(raw_bytes),
        "original_target_sha256": bundle["bound_target"]["target_sha256"],
        "selected_target_sha256": legacy.digest(target),
        "selected_reading_id": request["selected_reading_id"],
    }
    try:
        value = legacy._strict_json_object(raw_bytes, "interpretation-aware answer response")
        authored = answers.LiteralAnswer.model_validate(value)
        interpretation = copy.deepcopy(target)
        interpretation["evidence_ids"] = interpretation.pop("question_evidence_ids")
        interpretation.pop("context_evidence_ids")
        parsed = review.AnswerProposalV3.model_validate(
            {
                **authored.model_dump(mode="json"),
                "interpretation": interpretation,
            }
        )
        review._validate_proposal_semantics(bundle["base_proposal_request"], parsed)
    except (KeyError, TypeError, ValueError) as error:
        return {
            **base,
            "status": "invalid",
            "operational_reason": "interpretation_aware_answer_invalid",
            "error": str(error),
        }

    parent = {
        "status": "valid",
        "operational_reason": None,
        "request_sha256": bundle["base_proposal_request"]["request_sha256"],
        "citation_catalog_sha256": bundle["base_proposal_request"]["citation_catalog_sha256"],
        "raw_sha256": base["raw_sha256"],
        "proposal": review._bound_semantic(parsed),
    }
    return {
        **base,
        "status": "valid",
        "operational_reason": None,
        "wire_answer": authored.model_dump(mode="json"),
        "native_parent": parent,
        "selected_target_derived_in_code": True,
        "alternative_readings_preserved": copy.deepcopy(request["qualified_alternative_readings"]),
        "rejected_readings_preserved": copy.deepcopy(request["rejected_readings"]),
        "original_target_preserved": True,
        "same_target_repair": False,
        "semantic_truth_verified": False,
        "publication_authority": "none",
    }
