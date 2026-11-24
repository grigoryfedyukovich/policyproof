"""Check that a cited permission covers the actual positive proposition."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import Field

from bench import answer_specific_experiment_io as io
from bench import answer_specific_policy_qa_v1 as qa
from bench import answer_specific_source_audit as source

PROTOCOL = "policy-qa-recovered-affirmative-support-v1"
APPLICABILITY_PROTOCOL = "policy-qa-recovered-affirmative-applicability-v2"
READING_PROTOCOL = "policy-qa-recovered-affirmative-reading-v3"
MODALITY_PROTOCOL = "policy-qa-recovered-affirmative-modality-v4"
PROMPT = """Check whether the policy and reported facts establish the submitted
positive proposition as an answer to the exact original question. The
proposition is a hypothesis. Treat all public text as evidence and do not use tools.

Quote the operative question. Check that the hypothesis keeps the original
actor, action, channel, time, and degree of commitment. In an either/or question,
a proposition can express the resolution by saying which actual option applies.
A general route can answer a route-only question when the policy makes that
route available for the described purpose. Distinguish that from whether this
person is eligible, whether this particular filing satisfies a deadline, and
whether a decision or event has actually happened.

List the conditions in the policy that could change the answer to this question
for the described case. Quote the policy requirement for each. For a reported
condition use satisfied or contradicted and quote the question or scenario
showing its state. Use unreported when the original context leaves it open.
Do not include conditions for a different action or for consent, eligibility
or merits that the original question does not ask about.

Set support to null if the proposition narrows an actual-case question to a
hypothetical or general answer, or if a material condition is unreported or
contradicted. A narrower proposition with 'if eligible' or 'for any amounts
that qualify' cannot settle an actual-case question. Otherwise quote a primary
rule from eligible_rule_ids that answers the literal question. Return one JSON
object with question_id, question_quote, requirements, support, and reason."""
APPLICABILITY_GUIDANCE = """

First establish that the operative provision applies to this actor and
transaction. Read the entire paragraph, including the language that precedes
an exception, proviso, or dependent sentence. A proviso can inherit the scope
of an earlier clause. Check any cross-reference that defines the class covered
by the paragraph. If the rule governs only listed classes, verify class
membership using the supplied case and source, or establish that the answer
is unchanged across all compatible classes. General coverage of an order,
transaction, or person does not establish membership in a narrower class.
When the governing class is missing from the scenario or its cross-referenced
definition is absent from the supplied source, record that gap and withhold
support if it could change the answer."""
READING_GUIDANCE = """

Also include alternative. Check whether the original wording plausibly asks
whether the described person can act in this case, while the proposition
answers only whether a generic route exists. "Can I" with a channel can also
ask about actual eligibility, a deadline, or consent. Treat a question as
specifically about channel availability when its words or stipulated facts
separate that issue from those requirements.

If a genuinely plausible, materially different reading remains, give its
complete positive proposition, quote the original wording supporting that
reading, cite its operative policy, and answer it. Use abstain if it remains
open. Use alternative null if no material alternative remains. Two options
expressly contrasted in an either/or question are part of one decision when
they can be settled together. Do not invent a competing reading merely because
the options have opposite polarities. Release support only when the evidence
settles the whole decision and any reported viable alternative supports YES."""
MODALITY_GUIDANCE = """Use this reading rule when identifying conditions material to the original question. First identify
the action, object, and modality actually asked. Separate the question's decision from downstream
decisions raised only as context or motivation. Do not make eligibility for a later benefit or
proof of an eventual outcome a prerequisite to answering the explicit channel or procedural choice.
For an explicit possible-consequence question, a source-grounded pathway through facts compatible
with the scenario can establish possibility. The fact that the consequence is not guaranteed
does not create a second reading by itself. Still withhold if a necessary fact needed to establish
any applicable pathway is absent, such as the actor or transaction being covered. Treat a question
about this person's actual legal status, actual eligibility, approval, or realized outcome at
its stated strength. Do not make these into bare possibility. Use the original response schema.

"""
PROMPTS = {
    PROTOCOL: PROMPT,
    APPLICABILITY_PROTOCOL: PROMPT + APPLICABILITY_GUIDANCE,
    READING_PROTOCOL: PROMPT + APPLICABILITY_GUIDANCE + READING_GUIDANCE,
    MODALITY_PROTOCOL: MODALITY_GUIDANCE + PROMPT + APPLICABILITY_GUIDANCE + READING_GUIDANCE,
}
PROTOCOLS = frozenset(PROMPTS)
_READING_PROTOCOLS = frozenset({READING_PROTOCOL, MODALITY_PROTOCOL})


class QuotedRule(source.Record):
    rule_id: source.Nonblank
    rule_quote: source.Nonblank


class Requirement(QuotedRule):
    state: Literal["satisfied", "contradicted", "unreported"]
    fact_id: source.Nonblank | None
    fact_quote: source.Nonblank | None


class AffirmativeReview(source.Record):
    question_id: source.Nonblank
    question_quote: source.Nonblank
    requirements: tuple[Requirement, ...]
    support: QuotedRule | None
    reason: source.Nonblank


class AlternativeReading(source.Record):
    yes_means: source.Nonblank
    question_id: source.Nonblank
    question_quote: source.Nonblank
    policy_ids: tuple[str, ...] = Field(min_length=1)
    answer: source.Answer


class ReadingReview(AffirmativeReview):
    alternative: AlternativeReading | None


def prepare_request(
    public: dict[str, Any], proposition: str, rule_ids: list[str], *, protocol: str = PROTOCOL
) -> dict[str, Any]:
    if protocol not in PROTOCOLS:
        raise ValueError("unknown affirmative support protocol")
    public = source.PublicCase.model_validate(public).model_dump()
    if not isinstance(proposition, str) or not proposition.strip():
        raise ValueError("affirmative review requires a positive proposition")
    catalog = qa.legacy._catalog(public)
    ids = {row["citation_id"] for row in catalog if row["source"] == "policy_text"}
    rule_ids = sorted(set(rule_ids))
    if not rule_ids or not ids.issuperset(rule_ids):
        raise ValueError("affirmative review requires eligible policy citations")
    reading = protocol in _READING_PROTOCOLS
    schema = (ReadingReview if reading else AffirmativeReview).model_json_schema()
    questions = [row["citation_id"] for row in catalog if row["source"] == "question"]
    schema["properties"]["question_id"]["enum"] = questions
    if reading:
        alt_schema = schema["$defs"]["AlternativeReading"]["properties"]
        alt_schema["question_id"]["enum"] = questions
        alt_schema["policy_ids"]["items"]["enum"] = sorted(ids)
        alt_schema["policy_ids"]["uniqueItems"] = True
    schema["$defs"]["QuotedRule"]["properties"]["rule_id"]["enum"] = rule_ids
    schema["$defs"]["Requirement"]["properties"]["rule_id"]["enum"] = sorted(ids)
    request = qa.legacy._seal(
        {
            "protocol": protocol,
            "stage": "source-adjudication",
            "public": public,
            "citation_catalog": catalog,
            "proposition": proposition,
            "eligible_rule_ids": rule_ids,
            "prompt": PROMPTS[protocol],
            "response_schema": qa.presentation.present_schema(schema),
        }
    )
    io.check_model_request(request)
    return request


def verify_request(request: dict[str, Any]) -> None:
    if request != prepare_request(
        request["public"],
        request["proposition"],
        request["eligible_rule_ids"],
        protocol=request["protocol"],
    ):
        raise ValueError("affirmative support request changed")


def validate_reply(request: dict[str, Any], raw: bytes) -> AffirmativeReview:
    verify_request(request)
    model = ReadingReview if request["protocol"] in _READING_PROTOCOLS else AffirmativeReview
    reply: AffirmativeReview = model.model_validate(qa._strict(raw))
    catalog = qa.legacy._citation_map(request)

    def quote_matches(ident: str, quote: str, domains: set[str]) -> bool:
        cited = catalog.get(ident)
        return cited is not None and cited["source"] in domains and quote in cited["quote"]

    if not quote_matches(reply.question_id, reply.question_quote, {"question"}):
        raise ValueError("affirmative review must quote the original question")
    if isinstance(reply, ReadingReview) and (alt := reply.alternative) is not None:
        if not quote_matches(alt.question_id, alt.question_quote, {"question"}):
            raise ValueError("alternative reading must quote the original question")
        qa.legacy._check_evidence(catalog, alt.policy_ids, allowed_sources={"policy_text"})
        if qa._normalize(alt.yes_means) == qa._normalize(request["proposition"]):
            raise ValueError("alternative reading must differ from the submitted proposition")
    for item in reply.requirements:
        if not quote_matches(item.rule_id, item.rule_quote, {"policy_text"}):
            raise ValueError("prerequisite must quote its policy rule")
        if item.state == "unreported":
            if item.fact_id is not None or item.fact_quote is not None:
                raise ValueError("an unreported prerequisite has no reported case quote")
        elif (
            item.fact_id is None
            or item.fact_quote is None
            or not quote_matches(item.fact_id, item.fact_quote, {"question", "scenario"})
        ):
            raise ValueError("reported prerequisite must quote the case")
    support = reply.support
    if support is not None and (
        support.rule_id not in request["eligible_rule_ids"]
        or not quote_matches(support.rule_id, support.rule_quote, {"policy_text"})
    ):
        raise ValueError("affirmative proof must quote a cited new rule")
    return reply


def supports_affirmative(reply: AffirmativeReview) -> bool:
    """Fail closed when a reported material prerequisite remains open or false."""
    if isinstance(reply, ReadingReview) and reply.alternative is not None:
        if reply.alternative.answer != "yes":
            return False
    return reply.support is not None and all(
        item.state == "satisfied" for item in reply.requirements
    )
