"""Source-only adjudication of two registered, polarity-free question readings."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import Field, model_validator

from bench import answer_specific_experiment_io as io
from bench import answer_specific_policy_qa_v1 as qa
from bench import answer_specific_source_audit as source

PROTOCOL = "policy-qa-paired-reading-v1"
PROMPT = """Adjudicate both registered readings using the entire supplied policy,
question and scenario. The readings are hypotheses and neither is authoritative.
For each reading first decide whether the wording and reported facts support it
as a viable reading of the original question. Use excluded for a contradiction,
an unsupported scope change, or a reading that drops an explicit condition.
Use uncertain when you cannot decide its fit. A missing prerequisite for a
natural reading leaves its answer unresolved and does not exclude the reading.

Only for viable readings, answer the exact registered proposition. Use abstain
when supplied policy and reported facts leave its answer open. Distinguish the
existence of a route from whether the subject qualifies. Do not add a missing
fact, change the mode, or prefer a reading because its answer is easier.
Give independent policy and context citations for each assessment and always
cite the original question. Cite separated passages by their individual handles.
Code derives the whole-question result from the two assessments. Return one
JSON object with first and second assessments and no overall answer."""


class Reading(source.Record):
    yes_means: source.Nonblank
    context_evidence_ids: tuple[str, ...] = Field(min_length=1)
    policy_evidence_ids: tuple[str, ...] = Field(min_length=1)


class ReadingPair(source.Record):
    first: Reading
    second: Reading


class Assessment(qa.Cited):
    fit: Literal["viable", "excluded", "uncertain"]
    answer: source.Answer | None

    @model_validator(mode="after")
    def coherent_answer(self) -> Assessment:
        if (self.fit == "viable") != (self.answer is not None):
            raise ValueError("only a viable reading can carry an answer judgment")
        return self


class PairAssessment(source.Record):
    first: Assessment
    second: Assessment


def _check_anchors(
    catalog: dict[str, dict[str, Any]], context: tuple[str, ...], policy: tuple[str, ...]
) -> None:
    qa.legacy._check_evidence(catalog, context, allowed_sources={"question", "scenario"})
    qa.legacy._check_evidence(catalog, policy, allowed_sources={"policy_text"})
    if not any(catalog[c]["source"] == "question" for c in context):
        raise ValueError("each reading and assessment must cite the original question")


def prepare_request(public: dict[str, Any], readings: ReadingPair) -> dict[str, Any]:
    public = source.PublicCase.model_validate(public).model_dump()
    catalog = qa.legacy._catalog(public)
    by_id = {item["citation_id"]: item for item in catalog}
    if qa._normalize(readings.first.yes_means) == qa._normalize(readings.second.yes_means):
        raise ValueError("registered readings must state distinct propositions")
    for reading in (readings.first, readings.second):
        _check_anchors(by_id, reading.context_evidence_ids, reading.policy_evidence_ids)
    schema = PairAssessment.model_json_schema()
    assessment = schema["$defs"]["Assessment"]
    assessment["allOf"] = [
        {
            "if": {"properties": {"fit": {"const": "viable"}}},
            "then": {"properties": {"answer": {"enum": ["yes", "no", "abstain"]}}},
            "else": {"properties": {"answer": {"type": "null"}}},
        }
    ]
    assessment["properties"]["context_evidence_ids"]["contains"] = {
        "enum": [item["citation_id"] for item in catalog if item["source"] == "question"]
    }
    request = qa.legacy._seal(
        {
            "protocol": PROTOCOL,
            "stage": "source-adjudication",
            "prompt": PROMPT,
            "public": public,
            "citation_catalog": catalog,
            "readings": readings.model_dump(mode="json"),
            "response_schema": qa._domains(schema, catalog),
        }
    )
    io.check_model_request(request)
    return request


def verify_request(request: dict[str, Any]) -> None:
    readings = ReadingPair.model_validate(request.get("readings"))
    if request != prepare_request(request["public"], readings):
        raise ValueError("paired reading request changed")


def validate_reply(request: dict[str, Any], raw: bytes) -> PairAssessment:
    verify_request(request)
    reply: PairAssessment = PairAssessment.model_validate(qa._strict(raw))
    catalog = qa.legacy._citation_map(request)
    for reading in (reply.first, reply.second):
        _check_anchors(catalog, reading.context_evidence_ids, reading.policy_evidence_ids)
    return reply


def reduce_pair(reply: PairAssessment) -> tuple[source.Answer, str]:
    """Only release a binary when every viable reading supports it."""
    judgments = (reply.first, reply.second)
    if any(item.fit == "uncertain" for item in judgments):
        return "abstain", "reading_fit_unresolved"
    answers = {item.answer for item in judgments if item.fit == "viable"}
    if not answers:
        return "abstain", "no_viable_reading"
    if "abstain" in answers:
        return "abstain", "viable_reading_unresolved"
    if answers == {"yes"}:
        return "yes", "viable_readings_agree"
    if answers == {"no"}:
        return "no", "viable_readings_agree"
    return "abstain", "viable_readings_disagree"
