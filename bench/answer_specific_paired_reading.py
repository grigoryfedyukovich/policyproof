"""Source-only adjudication of two registered, polarity-free question readings."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import Field, model_validator

from bench import answer_specific_experiment_io as io
from bench import answer_specific_policy_qa_v1 as qa
from bench import answer_specific_source_audit as source

PROTOCOL = "policy-qa-paired-reading-v1"
SHARED_FRAME_PROTOCOL = "policy-qa-paired-reading-v2-shared-frame"
BRANCH_PROTOCOL = "policy-qa-paired-reading-v3-branch-assumptions"
ORIGINAL_QUESTION_PROTOCOL = "policy-qa-paired-reading-v4-original-question"
PROTOCOLS = frozenset(
    {PROTOCOL, SHARED_FRAME_PROTOCOL, BRANCH_PROTOCOL, ORIGINAL_QUESTION_PROTOCOL}
)
VARIANT_SLOT = "[VARIANT]"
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

SHARED_FRAME_GUIDANCE = """
Read the two complete propositions in readings. They were built from one
shared frame by substituting exactly one value. Use varying_dimension to
identify the proposed distinction. Check the shared text itself against the
literal question and reported facts. A common change to the actor, purpose,
timing, or conditions can make both readings unfit. Exclude an unsupported
change outside the named difference even if the resulting narrower claim is
easy to answer. Check the wording inside each substitution as well. A
plausible reading whose prerequisite remains unknown is not excluded for
lack of an answer. Use abstain for that reading. Do not silently restate an
actual-case question as a conditional rule.
"""

BRANCH_GUIDANCE = """
The request distinguishes case_completion from question_reading. For
case_completion, the substitution is a hypothetical value of the one case
fact, not a fact we claim was reported. First test whether that value is
compatible with the original question and facts. Exclude a value that
contradicts what is reported. If viable, enter the exact substitution as
assumed_value and answer with that value stipulated. Do not abstain merely
because that one value was not actually reported. Preserve all other
unknowns. Set assumed_value to null for an excluded or uncertain branch
and for every question_reading. In question_reading, a missing prerequisite
remains missing and may leave the actual-case answer unresolved.

Set narrower_subtype true when a proposition substitutes one particular
subtype for the general category the question refers to. This includes
changing a broad benefit question into one about a specific payment method.
Such a reading may remain viable or uncertain only if you can quote actual
question or scenario wording that singles out that subtype. Put that exact
quote in scope_quote and cite its context handle. A general term that could
include the subtype, or a mention in the policy alone, is insufficient.
Exclude a narrower subtype without such an anchor. Set scope_quote to
null for an excluded subtype or a reading that does not narrow the category.
"""

ORIGINAL_QUESTION_GUIDANCE = """
If both readings are excluded because each narrows the original question to
a different subtype or route, also answer original_question from the complete
literal question, scenario and policy. Do not assume a rejected branch or
substitute the author’s shared frame. A supported route can settle a broad
YES if it actually applies to the reported case under the question's
modality. A NO requires ruling out the relevant routes. Abstain if the case
facts or policy leave the original answer open. State the exact original
positive proposition and cite the question, relevant facts and operative
policy. In every other case set original_question to null. Report it only
after deciding each branch’s fit.
"""


class Reading(source.Record):
    yes_means: source.Nonblank
    context_evidence_ids: tuple[str, ...] = Field(min_length=1)
    policy_evidence_ids: tuple[str, ...] = Field(min_length=1)


class ReadingPair(source.Record):
    first: Reading
    second: Reading


class ReadingValue(source.Record):
    value: source.Nonblank
    policy_evidence_ids: tuple[str, ...] = Field(min_length=1)


class SharedFrame(source.Record):
    template: source.Nonblank
    varying_dimension: Literal["modality", "case_fact", "action_scope", "referent", "timing"]
    context_evidence_ids: tuple[str, ...] = Field(min_length=1)
    first_value: ReadingValue
    second_value: ReadingValue

    @model_validator(mode="after")
    def distinct_substitutions(self) -> SharedFrame:
        if self.template.count(VARIANT_SLOT) != 1:
            raise ValueError("shared frame needs exactly one [VARIANT] slot")
        if not any(char.isalnum() for char in self.template.replace(VARIANT_SLOT, "")):
            raise ValueError("shared frame needs common proposition text")
        values = (self.first_value.value, self.second_value.value)
        if any(VARIANT_SLOT in value for value in values):
            raise ValueError("reading values cannot introduce another [VARIANT] slot")
        if qa._normalize(values[0]) == qa._normalize(values[1]):
            raise ValueError("reading values must differ")
        return self

    def readings(self) -> ReadingPair:
        return ReadingPair(
            first=self._reading(self.first_value),
            second=self._reading(self.second_value),
        )

    def _reading(self, variant: ReadingValue) -> Reading:
        return Reading(
            yes_means=self.template.replace(VARIANT_SLOT, variant.value),
            context_evidence_ids=self.context_evidence_ids,
            policy_evidence_ids=variant.policy_evidence_ids,
        )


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


class BranchAssessment(Assessment):
    assumed_value: source.Nonblank | None
    narrower_subtype: bool
    scope_quote: source.Nonblank | None

    @model_validator(mode="after")
    def scope_quote_shape(self) -> BranchAssessment:
        needs_quote = self.narrower_subtype and self.fit != "excluded"
        if needs_quote != (self.scope_quote is not None):
            raise ValueError("a non-excluded subtype needs an original-context quote")
        return self


class BranchPairAssessment(PairAssessment):
    first: BranchAssessment
    second: BranchAssessment


class OriginalQuestionAssessment(qa.Cited):
    yes_means: source.Nonblank
    answer: source.Answer


class WholePairAssessment(BranchPairAssessment):
    original_question: OriginalQuestionAssessment | None

    @model_validator(mode="after")
    def require_original_question_on_double_narrowing(self) -> WholePairAssessment:
        both_narrow = all(
            branch.fit == "excluded" and branch.narrower_subtype
            for branch in (self.first, self.second)
        )
        if both_narrow != (self.original_question is not None):
            raise ValueError("original-question assessment requires two excluded narrower readings")
        return self


def _check_anchors(
    catalog: dict[str, dict[str, Any]], context: tuple[str, ...], policy: tuple[str, ...]
) -> None:
    qa.legacy._check_evidence(catalog, context, allowed_sources={"question", "scenario"})
    qa.legacy._check_evidence(catalog, policy, allowed_sources={"policy_text"})
    if not any(catalog[c]["source"] == "question" for c in context):
        raise ValueError("each reading and assessment must cite the original question")


def prepare_request(
    public: dict[str, Any], readings: ReadingPair | SharedFrame, *, protocol: str | None = None
) -> dict[str, Any]:
    public = source.PublicCase.model_validate(public).model_dump()
    catalog = qa.legacy._catalog(public)
    by_id = {item["citation_id"]: item for item in catalog}
    frame = readings if isinstance(readings, SharedFrame) else None
    if protocol is None:
        protocol = SHARED_FRAME_PROTOCOL if frame is not None else PROTOCOL
    if protocol not in PROTOCOLS or (protocol != PROTOCOL) != (frame is not None):
        raise ValueError("paired reading protocol does not match the registered frame")
    whole_contract = protocol == ORIGINAL_QUESTION_PROTOCOL
    branch_contract = protocol in (BRANCH_PROTOCOL, ORIGINAL_QUESTION_PROTOCOL)
    if frame is not None:
        readings = frame.readings()
    if qa._normalize(readings.first.yes_means) == qa._normalize(readings.second.yes_means):
        raise ValueError("registered readings must state distinct propositions")
    for reading in (readings.first, readings.second):
        _check_anchors(by_id, reading.context_evidence_ids, reading.policy_evidence_ids)
    model = {
        BRANCH_PROTOCOL: BranchPairAssessment,
        ORIGINAL_QUESTION_PROTOCOL: WholePairAssessment,
    }.get(protocol, PairAssessment)
    schema = model.model_json_schema()
    assessment = schema["$defs"]["BranchAssessment" if branch_contract else "Assessment"]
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
    prompt = PROMPT + SHARED_FRAME_GUIDANCE if frame is not None else PROMPT
    branch_kind = None
    if branch_contract and frame is not None:
        case_completion = frame.varying_dimension == "case_fact"
        branch_kind = "case_completion" if case_completion else "question_reading"
        prompt += BRANCH_GUIDANCE
        assessment["allOf"].append(
            {
                "if": {
                    "properties": {
                        "narrower_subtype": {"const": True},
                        "fit": {"not": {"const": "excluded"}},
                    }
                },
                "then": {"properties": {"scope_quote": {"type": "string"}}},
                "else": {"properties": {"scope_quote": {"type": "null"}}},
            }
        )
        for name, variant in (("first", frame.first_value), ("second", frame.second_value)):
            schema["properties"][name]["allOf"] = [
                {
                    "if": {"properties": {"fit": {"const": "viable"}}},
                    "then": {
                        "properties": {
                            "assumed_value": {"const": variant.value if case_completion else None}
                        }
                    },
                    "else": {"properties": {"assumed_value": {"type": "null"}}},
                }
            ]
    if whole_contract:
        prompt += ORIGINAL_QUESTION_GUIDANCE
        excluded_narrow = {
            "properties": {"fit": {"const": "excluded"}, "narrower_subtype": {"const": True}}
        }
        schema["allOf"] = [
            {
                "if": {"properties": {"first": excluded_narrow, "second": excluded_narrow}},
                "then": {"properties": {"original_question": {"type": "object"}}},
                "else": {"properties": {"original_question": {"type": "null"}}},
            }
        ]
        schema["$defs"]["OriginalQuestionAssessment"]["properties"]["context_evidence_ids"][
            "contains"
        ] = assessment["properties"]["context_evidence_ids"]["contains"]
    request = qa.legacy._seal(
        {
            "protocol": protocol,
            "stage": "source-adjudication",
            "prompt": prompt,
            "public": public,
            "citation_catalog": catalog,
            "readings": readings.model_dump(mode="json"),
            **({"shared_frame": frame.model_dump(mode="json")} if frame is not None else {}),
            **({"branch_kind": branch_kind} if branch_kind is not None else {}),
            "response_schema": qa._domains(schema, catalog),
        }
    )
    io.check_model_request(request)
    return request


def verify_request(request: dict[str, Any]) -> None:
    readings: ReadingPair | SharedFrame
    protocol = request["protocol"]
    if protocol != PROTOCOL:
        readings = SharedFrame.model_validate(request.get("shared_frame"))
    else:
        readings = ReadingPair.model_validate(request.get("readings"))
    if request != prepare_request(request["public"], readings, protocol=protocol):
        raise ValueError("paired reading request changed")


def validate_reply(request: dict[str, Any], raw: bytes) -> PairAssessment:
    verify_request(request)
    model = {
        BRANCH_PROTOCOL: BranchPairAssessment,
        ORIGINAL_QUESTION_PROTOCOL: WholePairAssessment,
    }.get(request["protocol"], PairAssessment)
    reply: PairAssessment = model.model_validate(qa._strict(raw))
    catalog = qa.legacy._citation_map(request)
    for reading in (reply.first, reply.second):
        _check_anchors(catalog, reading.context_evidence_ids, reading.policy_evidence_ids)
    if isinstance(reply, BranchPairAssessment):
        for name, reading in (("first", reply.first), ("second", reply.second)):
            assumed = (
                request["shared_frame"][f"{name}_value"]["value"]
                if request["branch_kind"] == "case_completion" and reading.fit == "viable"
                else None
            )
            if reading.assumed_value != assumed:
                raise ValueError("assessment must preserve its exact registered case assumption")
            if reading.scope_quote is not None and not any(
                reading.scope_quote in catalog[c]["quote"] for c in reading.context_evidence_ids
            ):
                raise ValueError("subtype quote must match cited question or scenario text")
    if isinstance(reply, WholePairAssessment) and reply.original_question is not None:
        original = reply.original_question
        _check_anchors(catalog, original.context_evidence_ids, original.policy_evidence_ids)
    return reply


def reduce_pair(reply: PairAssessment) -> tuple[source.Answer, str]:
    """Only release a binary when every viable reading supports it."""
    if isinstance(reply, WholePairAssessment) and reply.original_question is not None:
        answer = reply.original_question.answer
        return (
            answer,
            "original_question_unresolved" if answer == "abstain" else "original_question_answered",
        )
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
