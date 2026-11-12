"""Target coverage and paired uncertainty review, with one optional reconsideration.

This is an opt-in development protocol. It never turns an unresolved concern or
missing graph into a veto on the frozen ordinary answer. A revision replaces that
answer only after a separate, complete source review. Structural validation is
not a proof of natural-language entailment.
"""

from __future__ import annotations

import copy
from typing import Any, Literal

from pydantic import Field, model_validator

from bench import answer_specific_applicability_qualification_v333 as applicability_qualification
from bench import answer_specific_policy_qualification_v32 as answers
from bench import answer_specific_prediction as predictions
from bench import answer_specific_review as legacy
from bench.answer_specific_review import Record

PROTOCOL = "answer-specific-revalidation-v3.3"
PROTOCOL_V331 = "answer-specific-revalidation-v3.3.1"
PROTOCOL_V332 = "answer-specific-revalidation-v3.3.2"
PROTOCOL_V333 = "answer-specific-revalidation-v3.3.3"
BUNDLE_FORMAT = "answer-specific-revalidation-bundle-v3.3"
REVISION_PROTOCOL = "answer-specific-reconsideration-v3.3"
REVISION_PROTOCOL_V331 = "answer-specific-reconsideration-v3.3.1"
REVISION_PROTOCOL_V332 = "answer-specific-reconsideration-v3.3.2"
REVISION_PROTOCOL_V333 = "answer-specific-reconsideration-v3.3.3"
REVISION_FORMAT = "answer-specific-reconsideration-bundle-v3.3"
TARGET_FIELDS = (
    "yes_means",
    "answer_mode",
    "quantifier",
    "time",
    "scope",
    "explicit_conditions",
)
PROMPT = """Revalidate this exact frozen answer against the complete original source and
code-owned literal target. Return only the schema-root review object. No replacement answer,
interpretation, labels or bookkeeping. Review each required target field and uncertainty key
exactly once. Link target coverage to the decisive grounds that actually support the full
field. Check every included ground and the rationale for source fidelity, even if a ground
is not decisive. A rationale can narrow the target even when its packet copies the right target. A
negative answer about an entity's obligation must cover relevant source-supported bases of
obligation, not just one basis's independent legal force. A positive answer must support the
actual modality, not merely one possible route under an assumed necessary condition.
For each uncertainty (including target-author limitations), distinguish answer-changing
facts from facts that change only amount, procedure or an unclaimed consequence. For a
known effect, state one hypothesis and source-cited conditional answers when it is true and
false, keeping ALL reported observations and the whole literal target fixed. The branches
must concern this uncertainty, not change the policy or invent an exception. For broad
uncertainties, account for their full described scope; do not select a harmless subpart and
ignore a decisive part. Never infer NO solely from absence of a YES rule. A missing provider
arrangement is not the same as an unregistered scheme. A contract that adopts a code is not
the same as that code having independent legal force. Do not claim invariance when a required
condition or alternative legal basis can change the answer. If source support for either
branch is missing, report unresolved instead of inventing the branch. Unsupported concerns
remain visible and do not automatically veto the ordinary answer. Add overlooked uncertainty
only with source evidence and its own assessment. Exact citations establish provenance, not
semantic proof. No graph or formal counterexample contract is required."""
PROMPT_V331 = (
    PROMPT
    + """
This version uses one reason field for coverage findings, including the exact unsupported
step when narrowed; do not return unsupported_step. Code derives uncertainty effects from
conditional answers; do not return an effect label. Conditional evidence_ids may combine
policy and observed case citations but must include policy evidence. If other unsettled
necessary conditions prevent a categorical branch answer, return undetermined for that
branch instead of YES subject to an unverified condition. Do not silently fix other unknown
facts to favorable values. The literal question is already bound in the packet and need not
be cited again in every narrowing row; source-based narrowing still needs policy evidence."""
)
PROMPT_V332 = (
    PROMPT_V331
    + """
This version additionally separates support for the frozen conditional route from proof that
its conditions are presently satisfied. Complete applicability exactly once. target_layer is
conditional_route only when the literal YES proposition itself states a route/rule under
explicit antecedent conditions; it is present_eligibility when YES asserts that the current
case satisfies the substantive requirements. Do not strengthen a conditional route into a
claim of present eligibility. conditional_route_support answers whether the source supports
the frozen conditional route under its stated antecedents. present_eligibility separately
reports whether the observed case establishes those antecedents now; use undetermined or
not_claimed rather than assuming missing facts. Assess every code-owned condition_id from
condition_catalog exactly once and keep its current status explicit. uncertainty_ids on a
condition are fixed by applicability_contract and condition_catalog: copy them exactly;
do not choose new links or a different target_layer. These links concern only whether a
condition is presently satisfied; they do not change the frozen route proposition. The
catalog contains separately bound route antecedents or case requirements, not an automatic
copy of the target's observed context facts. Do not mark a faithful
conditional rationale unsupported merely because present eligibility is unestablished. A
condition may still expose a real target defect if the frozen answer silently drops it. The
review may therefore support a conditional route while retaining visible eligibility
concerns; this is not proof that the current claimant, charity, organization, payment, or
other instance is presently eligible. Uncertainty branches still answer the exact frozen
proposition, not a stronger present-eligibility question. For a rule or document-type target
in the other layer, assess the rule/type rather than certifying a particular presentation.
Conversely, an actual-outcome target in the other layer still requires support for that
outcome; do not weaken it into the existence of a possible route."""
)


PROMPT_V333 = (
    PROMPT_V331
    + """
This version consumes a source_applicability_frame that was independently qualified and
frozen before the candidate answer request. The frame is not a reviewer choice. Copy its
claim_layer exactly and assess every bound condition_id exactly once; do not add, remove,
reorder, reinterpret or relink its code-owned applicability uncertainty identities.
claim_support answers whether the complete original source supports the exact frozen YES
proposition at that claim layer. present_eligibility is separate: for conditional_route it
may remain undetermined without defeating a supported conditional proposition; for
present_eligibility it must assess that same current-eligibility claim; for rule_or_type and
actual_outcome return not_claimed because present eligibility is not the proposition being
reviewed. A rule/type claim is not successful current presentation, and an actual-outcome
claim must not be weakened into rule existence or eligibility. Source-frame conditions are
not mechanically copied target text; they are separately source-qualified requirements.
Known condition status still needs question/scenario evidence, while unknown remains explicit.
Do not report an answer-changing uncertainty while also claiming categorical support for the
unchanged exact proposition; if a genuinely unresolved fact can flip that proposition, report
claim_support as undetermined instead. Concerns about only present satisfaction of a
conditional-route antecedent remain applicability concerns rather than a stronger claim-layer
rewrite."""
)


class Coverage(Record):
    status: Literal["covered", "narrowed", "unresolved"]
    ground_ids: tuple[str, ...] = ()
    reason: str = Field(min_length=1)
    evidence_ids: tuple[str, ...] = Field(min_length=1)
    unsupported_step: str | None = None

    @model_validator(mode="after")
    def shape(self) -> Coverage:
        if self.status in {"covered", "narrowed"} and not self.ground_ids:
            raise ValueError("coverage finding needs its decisive grounds")
        if self.status == "narrowed":
            if not self.unsupported_step or not self.unsupported_step.strip():
                raise ValueError("narrowing needs the exact unsupported step")
        elif self.unsupported_step is not None:
            raise ValueError("only narrowing carries an unsupported step")
        return self


class ConditionalAnswer(Record):
    answer: Literal["yes", "no"]
    reason: str = Field(min_length=1)
    policy_evidence_ids: tuple[str, ...] = Field(min_length=1)


class Fidelity(Record):
    status: Literal["supported", "unsupported", "unresolved"]
    reason: str = Field(min_length=1)
    evidence_ids: tuple[str, ...] = Field(min_length=1)


class UncertaintyEffect(Record):
    effect: Literal["answer_changes", "answer_invariant", "unresolved"]
    reason: str = Field(min_length=1)
    evidence_ids: tuple[str, ...] = Field(min_length=1)
    hypothesis: str | None = None
    when_true: ConditionalAnswer | None = None
    when_false: ConditionalAnswer | None = None

    @model_validator(mode="after")
    def shape(self) -> UncertaintyEffect:
        if self.effect == "unresolved":
            if any(x is not None for x in (self.hypothesis, self.when_true, self.when_false)):
                raise ValueError("unresolved effects cannot carry a claimed conditional proof")
            return self
        if (
            not self.hypothesis
            or not self.hypothesis.strip()
            or not self.when_true
            or not self.when_false
        ):
            raise ValueError("known effects require a hypothesis and both conditional answers")
        equal = self.when_true.answer == self.when_false.answer
        if equal != (self.effect == "answer_invariant"):
            raise ValueError("conditional answers disagree with the reported uncertainty effect")
        return self


class NewUncertainty(Record):
    description: str = Field(min_length=1)
    evidence_ids: tuple[str, ...] = Field(min_length=1)
    assessment: UncertaintyEffect


class Review(Record):
    target_coverage: dict[str, Coverage]
    commitment_fidelity: dict[str, Fidelity]
    uncertainty_effects: dict[str, UncertaintyEffect]
    new_uncertainties: tuple[NewUncertainty, ...] = Field(default=(), max_length=16)


class CoverageV331(Record):
    status: Literal["covered", "narrowed", "unresolved"]
    ground_ids: tuple[str, ...] = ()
    reason: str = Field(min_length=1)
    evidence_ids: tuple[str, ...] = Field(min_length=1)


class ConditionalAnswerV331(Record):
    answer: Literal["yes", "no", "undetermined"]
    reason: str = Field(min_length=1)
    evidence_ids: tuple[str, ...] = Field(min_length=1)


class UncertaintyReviewV331(Record):
    reason: str = Field(min_length=1)
    evidence_ids: tuple[str, ...] = Field(min_length=1)
    hypothesis: str | None = None
    when_true: ConditionalAnswerV331 | None = None
    when_false: ConditionalAnswerV331 | None = None

    @model_validator(mode="after")
    def paired(self) -> UncertaintyReviewV331:
        fields = (self.hypothesis, self.when_true, self.when_false)
        if any(x is not None for x in fields) and not all(x is not None for x in fields):
            raise ValueError("conditional analysis needs the hypothesis and both branches")
        if self.hypothesis is not None and not self.hypothesis.strip():
            raise ValueError("conditional hypothesis must be nonempty")
        return self


class NewUncertaintyV331(Record):
    description: str = Field(min_length=1)
    evidence_ids: tuple[str, ...] = Field(min_length=1)
    assessment: UncertaintyReviewV331


class ReviewV331(Record):
    target_coverage: dict[str, CoverageV331]
    commitment_fidelity: dict[str, Fidelity]
    uncertainty_effects: dict[str, UncertaintyReviewV331]
    new_uncertainties: tuple[NewUncertaintyV331, ...] = Field(default=(), max_length=16)


class ConditionAssessmentV332(Record):
    status: Literal["satisfied", "unsatisfied", "unknown"]
    uncertainty_ids: tuple[str, ...] = ()
    reason: str = Field(min_length=1)
    evidence_ids: tuple[str, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def unique_uncertainties(self) -> ConditionAssessmentV332:
        if len(self.uncertainty_ids) != len(set(self.uncertainty_ids)):
            raise ValueError("condition uncertainty ids must be unique")
        return self


class ConditionBindingV332(Record):
    description: str = Field(min_length=1)
    policy_evidence_ids: tuple[str, ...] = Field(min_length=1)
    uncertainty_ids: tuple[str, ...] = ()

    @model_validator(mode="after")
    def unique_links(self) -> ConditionBindingV332:
        legacy._unique(self.policy_evidence_ids, "condition policy evidence")
        legacy._unique(self.uncertainty_ids, "condition uncertainty")
        return self


class ApplicabilityContractV332(Record):
    """Caller-bound claim layer and conditions; not a source-truth certificate."""

    target_layer: Literal["conditional_route", "present_eligibility", "other"]
    conditions: tuple[ConditionBindingV332, ...] = Field(default=(), max_length=32)

    @model_validator(mode="after")
    def conditional_antecedents(self) -> ApplicabilityContractV332:
        if self.target_layer == "conditional_route" and not self.conditions:
            raise ValueError("conditional-route contract requires explicit antecedents")
        return self


class ApplicabilityReviewV332(Record):
    target_layer: Literal["conditional_route", "present_eligibility", "other"]
    conditional_route_support: Literal["yes", "no", "undetermined", "not_applicable"]
    present_eligibility: Literal["yes", "no", "undetermined", "not_claimed"]
    conditions: dict[str, ConditionAssessmentV332]
    reason: str = Field(min_length=1)
    evidence_ids: tuple[str, ...] = Field(min_length=1)


class ReviewV332(Record):
    target_coverage: dict[str, CoverageV331]
    commitment_fidelity: dict[str, Fidelity]
    uncertainty_effects: dict[str, UncertaintyReviewV331]
    applicability: ApplicabilityReviewV332
    new_uncertainties: tuple[NewUncertaintyV331, ...] = Field(default=(), max_length=16)


class ConditionAssessmentV333(Record):
    status: Literal["satisfied", "unsatisfied", "unknown"]
    reason: str = Field(min_length=1)
    evidence_ids: tuple[str, ...] = Field(min_length=1)


class ApplicabilityReviewV333(Record):
    claim_layer: applicability_qualification.ClaimLayer
    claim_support: Literal["yes", "no", "undetermined"]
    present_eligibility: Literal["yes", "no", "undetermined", "not_claimed"]
    conditions: dict[str, ConditionAssessmentV333]
    reason: str = Field(min_length=1)
    evidence_ids: tuple[str, ...] = Field(min_length=1)


class ReviewV333(Record):
    target_coverage: dict[str, CoverageV331]
    commitment_fidelity: dict[str, Fidelity]
    uncertainty_effects: dict[str, UncertaintyReviewV331]
    applicability: ApplicabilityReviewV333
    new_uncertainties: tuple[NewUncertaintyV331, ...] = Field(default=(), max_length=16)


def _parse_review(
    request: dict[str, Any], raw_review: bytes
) -> tuple[
    Review,
    dict[str, Any],
    ApplicabilityReviewV332 | ApplicabilityReviewV333 | None,
]:
    value = legacy._strict_json_object(raw_review, "revalidation")
    if request["protocol"] == PROTOCOL:
        parsed = Review.model_validate(value)
        return parsed, parsed.model_dump(mode="json"), None
    if request["protocol"] == PROTOCOL_V331:
        parsed_new: ReviewV331 | ReviewV332 | ReviewV333 = ReviewV331.model_validate(value)
        applicability: ApplicabilityReviewV332 | ApplicabilityReviewV333 | None = None
    elif request["protocol"] == PROTOCOL_V332:
        parsed_new = ReviewV332.model_validate(value)
        applicability = parsed_new.applicability
    else:
        parsed_new = ReviewV333.model_validate(value)
        applicability = parsed_new.applicability
    catalog = legacy._citation_map(request)

    def effect(item: UncertaintyReviewV331) -> UncertaintyEffect:
        branches = []
        for branch in (item.when_true, item.when_false):
            if branch is not None:
                legacy._check_evidence(catalog, branch.evidence_ids)
                policy_ids = tuple(
                    c for c in branch.evidence_ids if catalog[c]["source"] == "policy_text"
                )
                if not policy_ids:
                    raise ValueError(
                        "conditional branch needs policy evidence, not case evidence alone"
                    )
                branches.append((branch, policy_ids))
        if not branches or any(branch.answer == "undetermined" for branch, _ in branches):
            return UncertaintyEffect(
                effect="unresolved", reason=item.reason, evidence_ids=item.evidence_ids
            )
        left, right = branches
        return UncertaintyEffect(
            effect="answer_invariant" if left[0].answer == right[0].answer else "answer_changes",
            reason=item.reason,
            evidence_ids=item.evidence_ids,
            hypothesis=item.hypothesis,
            when_true=ConditionalAnswer(
                answer=left[0].answer, reason=left[0].reason, policy_evidence_ids=left[1]
            ),
            when_false=ConditionalAnswer(
                answer=right[0].answer, reason=right[0].reason, policy_evidence_ids=right[1]
            ),
        )

    canonical = Review(
        target_coverage={
            key: Coverage(
                **item.model_dump(),
                unsupported_step=item.reason if item.status == "narrowed" else None,
            )
            for key, item in parsed_new.target_coverage.items()
        },
        commitment_fidelity=parsed_new.commitment_fidelity,
        uncertainty_effects={
            key: effect(item) for key, item in parsed_new.uncertainty_effects.items()
        },
        new_uncertainties=tuple(
            NewUncertainty(
                description=item.description,
                evidence_ids=item.evidence_ids,
                assessment=effect(item.assessment),
            )
            for item in parsed_new.new_uncertainties
        ),
    )
    return canonical, parsed_new.model_dump(mode="json"), applicability


def _raw(hex_bytes: str) -> bytes:
    if not isinstance(hex_bytes, str):
        raise ValueError("raw response must have an exact hexadecimal representation")
    result = bytes.fromhex(hex_bytes)
    if result.hex() != hex_bytes:
        raise ValueError("raw response hexadecimal representation is not canonical")
    return result


def _catalog(parent: dict[str, Any], answer_bundle: dict[str, Any]) -> dict[str, Any]:
    result = {
        u["uncertainty_id"]: {"origin": "answer", **copy.deepcopy(u)}
        for u in parent["uncertainties"]
    }
    for i, limitation in enumerate(answer_bundle["bound_target"]["qualification"]["limitations"]):
        result[f"l{i:03d}"] = {"origin": "target_limitation", "description": limitation}
    return result


def prepare_review_bundle(
    answer_bundle: dict[str, Any],
    raw_answer: bytes,
    *,
    revision_bundle: dict[str, Any] | None = None,
    estimate_bundle: dict[str, Any] | None = None,
    protocol: str | None = None,
    applicability_contract: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Bind a new independent review to exact ordinary or reconsidered first bytes."""

    answers.verify_answer_bundle(answer_bundle)
    if revision_bundle is not None and estimate_bundle is not None:
        raise ValueError("conflicting answer origins")
    protocol = protocol or (
        revision_bundle["review_bundle"]["request"]["protocol"]
        if revision_bundle is not None
        else PROTOCOL_V331
        if estimate_bundle is not None
        else PROTOCOL
    )
    if protocol not in {PROTOCOL, PROTOCOL_V331, PROTOCOL_V332, PROTOCOL_V333}:
        raise ValueError("unknown revalidation protocol")
    if protocol != PROTOCOL_V332 and applicability_contract is not None:
        raise ValueError("applicability contract is only available in V3.3.2")
    if (
        protocol == PROTOCOL_V333
        and answer_bundle.get("format") != answers.ANSWER_BUNDLE_FORMAT_V321
    ):
        raise ValueError("V3.3.3 requires an answer request bound to source qualification")
    if (
        revision_bundle is not None
        and protocol != revision_bundle["review_bundle"]["request"]["protocol"]
    ):
        raise ValueError("confirmation must preserve its original review protocol")
    if estimate_bundle is not None:
        if protocol != PROTOCOL_V331:
            raise ValueError("estimate audits require V3.3.1")
        predictions.verify_estimate_bundle(estimate_bundle)
        if estimate_bundle["answer_bundle"] != answer_bundle:
            raise ValueError("estimate belongs to a different answer bundle")
        validated = predictions.validate_estimate(estimate_bundle, raw_answer)
        origin_request = estimate_bundle["request"]["request_sha256"]
    elif revision_bundle is None:
        validated = answers.validate_answer(answer_bundle, raw_answer)
        origin_request = answer_bundle["request"]["request_sha256"]
    else:
        verify_revision_bundle(revision_bundle)
        if revision_bundle["review_bundle"]["answer_bundle"] != answer_bundle:
            raise ValueError("revision belongs to a different answer bundle")
        validated = validate_revision(revision_bundle, raw_answer)
        origin_request = revision_bundle["request"]["request_sha256"]
    if validated["status"] != "valid":
        raise ValueError("review requires a valid exact answer response")
    native = validated["native_parent"]
    parent = native["proposal"]
    uncertainties = _catalog(parent, answer_bundle)
    if revision_bundle is not None:
        prior = revision_bundle["review_bundle"]["request"]["uncertainty_catalog"]
        for key, item in prior.items():
            if item["origin"] == "answer":
                uncertainties["i_" + key] = {
                    "origin": "inherited_uncertainty",
                    "description": item["description"],
                    "evidence_ids": copy.deepcopy(item["evidence_ids"]),
                }
        prior_review, _, _ = _parse_review(
            revision_bundle["review_bundle"]["request"], _raw(revision_bundle["review_raw_hex"])
        )
        for i, item in enumerate(prior_review.new_uncertainties):
            uncertainties[f"i_new{i:03d}"] = {
                "origin": "inherited_uncertainty",
                "description": item.description,
                "evidence_ids": list(item.evidence_ids),
            }
    commitments = {g["component_id"]: copy.deepcopy(g) for g in parent["grounds"]}
    commitments["rationale"] = {"kind": "rationale", "claim": parent["rationale"]}
    modern_version = protocol in {PROTOCOL_V331, PROTOCOL_V332, PROTOCOL_V333}
    v332 = protocol == PROTOCOL_V332
    v333 = protocol == PROTOCOL_V333
    schema_model = (
        ReviewV333 if v333 else ReviewV332 if v332 else ReviewV331 if modern_version else Review
    )
    schema = schema_model.model_json_schema()
    for field, keys, ref in (
        ("target_coverage", TARGET_FIELDS, "CoverageV331" if modern_version else "Coverage"),
        ("commitment_fidelity", tuple(commitments), "Fidelity"),
        (
            "uncertainty_effects",
            tuple(uncertainties),
            "UncertaintyReviewV331" if modern_version else "UncertaintyEffect",
        ),
    ):
        schema["properties"][field] = {
            "type": "object",
            "properties": {key: {"$ref": f"#/$defs/{ref}"} for key in keys},
            "required": list(keys),
            "additionalProperties": False,
        }
    packet = answer_bundle["request"]
    condition_catalog: dict[str, Any] = {}
    source_applicability_uncertainty_catalog: dict[str, Any] = {}
    source_applicability_frame: dict[str, Any] | None = None
    source_applicability_frame_sha256: str | None = None
    if v332:
        if revision_bundle is not None:
            inherited = copy.deepcopy(
                revision_bundle["review_bundle"]["request"]["applicability_contract"]
            )
            for condition in inherited["conditions"]:
                condition["uncertainty_ids"] = [
                    key if key.startswith("l") else "i_" + key
                    for key in condition["uncertainty_ids"]
                ]
            if applicability_contract is not None and applicability_contract != inherited:
                raise ValueError("confirmation changed the frozen applicability contract")
            applicability_contract = inherited
        if applicability_contract is None:
            raise ValueError("V3.3.2 requires an explicit caller-bound applicability contract")
        contract = ApplicabilityContractV332.model_validate(applicability_contract)
        applicability_contract = contract.model_dump(mode="json")
        catalog = legacy._citation_map(packet)
        for i, condition in enumerate(contract.conditions):
            legacy._check_evidence(
                catalog, condition.policy_evidence_ids, allowed_sources={"policy_text"}
            )
            if not set(condition.uncertainty_ids) <= set(uncertainties):
                raise ValueError("condition contract names an unknown uncertainty")
            condition_catalog[f"c{i:03d}"] = {
                **condition.model_dump(mode="json"),
                "origin": "applicability_contract",
            }
        schema["$defs"]["ApplicabilityReviewV332"]["properties"]["target_layer"] = {
            "type": "string",
            "const": contract.target_layer,
        }
        schema["$defs"]["ApplicabilityReviewV332"]["properties"]["conditions"] = {
            "type": "object",
            "properties": {
                key: {
                    "allOf": [
                        {"$ref": "#/$defs/ConditionAssessmentV332"},
                        {
                            "properties": {"uncertainty_ids": {"const": value["uncertainty_ids"]}},
                            "required": ["uncertainty_ids"],
                        },
                    ]
                }
                for key, value in condition_catalog.items()
            },
            "required": list(condition_catalog),
            "additionalProperties": False,
        }
    elif v333:
        app_request = answer_bundle["applicability_request"]
        app_binding = answer_bundle["applicability_binding"]
        applicability_qualification.verify_applicability_binding(
            answer_bundle["target_request"],
            answer_bundle["bound_target"],
            app_request,
            app_binding,
        )
        if packet.get("source_applicability_frame_sha256") != app_binding["frame_sha256"]:
            raise ValueError("candidate request changed the source-qualified applicability frame")
        source_applicability_frame = copy.deepcopy(app_binding["frame"])
        source_applicability_frame_sha256 = app_binding["frame_sha256"]
        condition_ids: list[str] = []
        uncertainty_ids: list[str] = []
        for condition in source_applicability_frame["conditions"]:
            condition_id = condition["condition_id"]
            uncertainty_id = condition["uncertainty_id"]
            condition_ids.append(condition_id)
            uncertainty_ids.append(uncertainty_id)
            condition_catalog[condition_id] = {
                **copy.deepcopy(condition),
                "origin": "source_applicability_qualification",
            }
            source_applicability_uncertainty_catalog[uncertainty_id] = {
                "origin": "source_applicability_qualification",
                "condition_id": condition_id,
                "description": condition["description"],
                "policy_evidence_ids": copy.deepcopy(condition["policy_evidence_ids"]),
                "context_evidence_ids": copy.deepcopy(condition["context_evidence_ids"]),
            }
        legacy._unique(condition_ids, "source applicability condition")
        legacy._unique(uncertainty_ids, "source applicability uncertainty")
        schema["$defs"]["ApplicabilityReviewV333"]["properties"]["claim_layer"] = {
            "type": "string",
            "const": source_applicability_frame["claim_layer"],
        }
        schema["$defs"]["ApplicabilityReviewV333"]["properties"]["conditions"] = {
            "type": "object",
            "properties": {
                key: {"$ref": "#/$defs/ConditionAssessmentV333"}
                for key in condition_catalog
            },
            "required": list(condition_catalog),
            "additionalProperties": False,
        }
    request_body = {
        "protocol": protocol,
        "prompt": (
            PROMPT_V333
            if v333
            else PROMPT_V332
            if v332
            else PROMPT_V331
            if modern_version
            else PROMPT
        ),
        "public": copy.deepcopy(packet["public"]),
        "citation_catalog": copy.deepcopy(packet["citation_catalog"]),
        "source_snapshot_identity": packet["source_snapshot_identity"],
        "literal_target": copy.deepcopy(packet["literal_target"]),
        "answer_origin_request_sha256": origin_request,
        "answer_raw_sha256": native["raw_sha256"],
        "frozen_answer": copy.deepcopy(parent),
        "required_target_fields": list(TARGET_FIELDS),
        "commitment_catalog": commitments,
        "uncertainty_catalog": uncertainties,
    }
    if v332:
        request_body["applicability_contract"] = applicability_contract
        request_body["condition_catalog"] = condition_catalog
    elif v333:
        request_body["source_applicability_frame"] = source_applicability_frame
        request_body["source_applicability_frame_sha256"] = source_applicability_frame_sha256
        request_body["condition_catalog"] = condition_catalog
        request_body["source_applicability_uncertainty_catalog"] = (
            source_applicability_uncertainty_catalog
        )
    request_body["response_schema"] = schema
    request = legacy._seal(request_body)
    body = {
        "format": BUNDLE_FORMAT,
        "answer_bundle": copy.deepcopy(answer_bundle),
        "answer_raw_hex": raw_answer.hex(),
        "revision_bundle": copy.deepcopy(revision_bundle),
        "request": request,
    }
    if estimate_bundle is not None:
        body["estimate_bundle"] = copy.deepcopy(estimate_bundle)
    return legacy._seal(body)


def verify_review_bundle(bundle: dict[str, Any]) -> None:
    try:
        if (
            bundle.get("format") != BUNDLE_FORMAT
            or prepare_review_bundle(
                bundle["answer_bundle"],
                _raw(bundle["answer_raw_hex"]),
                revision_bundle=bundle["revision_bundle"],
                estimate_bundle=bundle.get("estimate_bundle"),
                protocol=bundle["request"]["protocol"],
                applicability_contract=bundle["request"].get("applicability_contract"),
            )
            != bundle
        ):
            raise ValueError("review reconstruction changed")
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError("revalidation bundle binding changed") from error


def _effects(reply: Review) -> list[UncertaintyEffect]:
    return list(reply.uncertainty_effects.values()) + [
        u.assessment for u in reply.new_uncertainties
    ]


def _validate_semantics(
    request: dict[str, Any],
    reply: Review,
    applicability: ApplicabilityReviewV332 | ApplicabilityReviewV333 | None = None,
) -> None:
    if set(reply.target_coverage) != set(TARGET_FIELDS):
        raise ValueError("coverage must assess exactly all frozen target fields")
    if set(reply.uncertainty_effects) != set(request["uncertainty_catalog"]):
        raise ValueError("uncertainty effects must cover exactly all answer and target limitations")
    if set(reply.commitment_fidelity) != set(request["commitment_catalog"]):
        raise ValueError("fidelity must assess every included ground and the rationale")
    parent = request["frozen_answer"]
    ground_ids = {g["component_id"] for g in parent["grounds"]}
    decisive = {parent["grounds"][i]["component_id"] for i in parent["decisive_ground_indices"]}
    catalog = legacy._citation_map(request)
    for key, fidelity in reply.commitment_fidelity.items():
        allowed = None
        kind = request["commitment_catalog"][key]["kind"]
        if fidelity.status == "supported":
            if kind == "source_rule":
                allowed = {"policy_text"}
            elif kind == "observed_fact":
                allowed = {"question", "scenario"}
        legacy._check_evidence(catalog, fidelity.evidence_ids, allowed_sources=allowed)
    for check in reply.target_coverage.values():
        legacy._unique(check.ground_ids, "coverage ground")
        if not set(check.ground_ids) <= ground_ids:
            raise ValueError("coverage names an unknown ground")
        if check.status in {"covered", "narrowed"} and not set(check.ground_ids) & decisive:
            raise ValueError("coverage does not identify a decisive ground")
        legacy._check_evidence(catalog, check.evidence_ids)
        if check.status == "narrowed":
            sources = {catalog[c]["source"] for c in check.evidence_ids}
            required_sources = (
                {"question", "policy_text"} if request["protocol"] == PROTOCOL else {"policy_text"}
            )
            if not required_sources <= sources:
                raise ValueError("narrowing must cite the literal question and policy")
    for uncertainty in reply.new_uncertainties:
        legacy._check_evidence(catalog, uncertainty.evidence_ids)
    for effect in _effects(reply):
        legacy._check_evidence(catalog, effect.evidence_ids)
        for branch in (effect.when_true, effect.when_false):
            if branch:
                legacy._check_evidence(
                    catalog, branch.policy_evidence_ids, allowed_sources={"policy_text"}
                )

    if request["protocol"] not in {PROTOCOL_V332, PROTOCOL_V333}:
        if applicability is not None:
            raise ValueError("legacy revalidation cannot carry applicability metadata")
        return
    if applicability is None:
        raise ValueError("versioned applicability review is required")
    condition_catalog = request["condition_catalog"]

    if request["protocol"] == PROTOCOL_V332:
        if not isinstance(applicability, ApplicabilityReviewV332):
            raise ValueError("V3.3.2 requires its applicability schema")
        if applicability.target_layer != request["applicability_contract"]["target_layer"]:
            raise ValueError("review changed the code-owned target layer")
        if set(applicability.conditions) != set(condition_catalog):
            raise ValueError("applicability must assess exactly all explicit target conditions")
        legacy._check_evidence(catalog, applicability.evidence_ids)
        applicability_sources = {catalog[c]["source"] for c in applicability.evidence_ids}
        if applicability.target_layer != "other" and "policy_text" not in applicability_sources:
            raise ValueError("applicability needs policy evidence")
        if applicability.target_layer == "conditional_route":
            if not condition_catalog:
                raise ValueError("conditional-route layer requires explicit target conditions")
            if applicability.conditional_route_support == "not_applicable":
                raise ValueError("conditional-route layer must assess route support")
        elif applicability.target_layer == "present_eligibility":
            if applicability.conditional_route_support != "not_applicable":
                raise ValueError(
                    "present-eligibility layer cannot claim conditional-route support"
                )
            if applicability.present_eligibility == "not_claimed":
                raise ValueError("present-eligibility layer must assess present eligibility")
        else:
            if applicability.conditional_route_support != "not_applicable":
                raise ValueError("other target layer cannot claim conditional-route support")
            if applicability.present_eligibility != "not_claimed":
                raise ValueError("other target layer cannot claim present eligibility")

        known_uncertainties = set(request["uncertainty_catalog"])
        for key, condition in applicability.conditions.items():
            legacy._check_evidence(catalog, condition.evidence_ids)
            if not set(condition.uncertainty_ids) <= known_uncertainties:
                raise ValueError("condition names an unknown uncertainty")
            if list(condition.uncertainty_ids) != condition_catalog[key]["uncertainty_ids"]:
                raise ValueError("review changed the code-owned condition uncertainty links")
            if condition.status != "unknown" and not any(
                catalog[c]["source"] in {"question", "scenario"}
                for c in condition.evidence_ids
            ):
                raise ValueError("established condition status needs observed case evidence")
        if applicability.present_eligibility == "yes" and any(
            item.status != "satisfied" for item in applicability.conditions.values()
        ):
            raise ValueError(
                "present eligibility cannot be established with an unestablished condition"
            )
        return

    if not isinstance(applicability, ApplicabilityReviewV333):
        raise ValueError("V3.3.3 requires its source-qualified applicability schema")
    frame = request["source_applicability_frame"]
    if applicability.claim_layer != frame["claim_layer"]:
        raise ValueError("review changed the source-qualified claim layer")
    if set(applicability.conditions) != set(condition_catalog):
        raise ValueError("applicability must assess exactly all source-qualified conditions")
    legacy._check_evidence(catalog, applicability.evidence_ids)
    applicability_sources = {catalog[c]["source"] for c in applicability.evidence_ids}
    if "policy_text" not in applicability_sources:
        raise ValueError("source-qualified applicability review needs policy evidence")

    for key, condition in applicability.conditions.items():
        legacy._check_evidence(catalog, condition.evidence_ids)
        if condition.status != "unknown" and not any(
            catalog[c]["source"] in {"question", "scenario"} for c in condition.evidence_ids
        ):
            raise ValueError("established condition status needs observed case evidence")
        if condition_catalog[key]["condition_id"] != key:
            raise ValueError("source-qualified condition identity changed")

    layer = applicability.claim_layer
    if layer == "conditional_route":
        if not condition_catalog:
            raise ValueError("conditional-route source frame requires antecedent conditions")
        if applicability.present_eligibility == "not_claimed":
            raise ValueError(
                "conditional-route review must assess present eligibility separately"
            )
    elif layer == "present_eligibility":
        if applicability.present_eligibility == "not_claimed":
            raise ValueError("present-eligibility layer must assess present eligibility")
        if applicability.claim_support != applicability.present_eligibility:
            raise ValueError("present eligibility must match support for the exact claim layer")
    elif layer in {"rule_or_type", "actual_outcome"}:
        if applicability.present_eligibility != "not_claimed":
            raise ValueError("non-eligibility claim layers cannot certify present eligibility")

    if applicability.present_eligibility == "yes" and any(
        item.status != "satisfied" for item in applicability.conditions.values()
    ):
        raise ValueError(
            "present eligibility cannot be established with an unestablished condition"
        )
    if layer == "present_eligibility" and applicability.claim_support == "yes" and any(
        item.status != "satisfied" for item in applicability.conditions.values()
    ):
        raise ValueError("eligibility support requires all source-qualified conditions")

    changing_effects = [effect for effect in _effects(reply) if effect.effect == "answer_changes"]
    if changing_effects and applicability.claim_support in {"yes", "no"}:
        raise ValueError(
            "categorical claim support conflicts with an answer-changing unresolved uncertainty"
        )


def _assessment(
    request: dict[str, Any],
    reply: Review,
    applicability: ApplicabilityReviewV332 | ApplicabilityReviewV333 | None = None,
) -> dict[str, Any]:
    parent_answer = request["frozen_answer"]["answer"]
    narrowed = [key for key, check in reply.target_coverage.items() if check.status == "narrowed"]
    unresolved_fields = [
        key for key, check in reply.target_coverage.items() if check.status == "unresolved"
    ]
    effects = dict(reply.uncertainty_effects)
    effects.update({f"new{i:03d}": u.assessment for i, u in enumerate(reply.new_uncertainties)})
    changing = [key for key, effect in effects.items() if effect.effect == "answer_changes"]
    unsupported_parent = [
        key
        for key, effect in effects.items()
        if effect.effect == "answer_invariant"
        and effect.when_true
        and effect.when_true.answer != parent_answer
    ]
    unresolved = [key for key, effect in effects.items() if effect.effect == "unresolved"]
    defective = [
        key for key, check in reply.commitment_fidelity.items() if check.status == "unsupported"
    ]
    unresolved_commitments = [
        key for key, check in reply.commitment_fidelity.items() if check.status == "unresolved"
    ]

    condition_uncertainties: set[str] = set()
    unestablished_conditions: list[str] = []
    eligibility_only_uncertainties: list[str] = []
    exact_layer_result: str | None = None
    source_applicability_uncertainties: list[str] = []
    unestablished_source_uncertainties: list[str] = []
    if request["protocol"] == PROTOCOL_V333:
        if not isinstance(applicability, ApplicabilityReviewV333):
            raise ValueError("V3.3.3 assessment requires source-qualified applicability review")
        for key, condition in applicability.conditions.items():
            uncertainty_id = request["condition_catalog"][key]["uncertainty_id"]
            source_applicability_uncertainties.append(uncertainty_id)
            if condition.status != "satisfied":
                unestablished_conditions.append(key)
                unestablished_source_uncertainties.append(uncertainty_id)
        exact_layer_result = applicability.claim_support
        exact_mismatch = (
            exact_layer_result in {"yes", "no"} and exact_layer_result != parent_answer
        )
        exact_unresolved = exact_layer_result == "undetermined"
        if (
            parent_answer == "abstain"
            or narrowed
            or changing
            or unsupported_parent
            or defective
            or exact_mismatch
            or exact_unresolved
        ):
            action = "reconsider"
        elif (
            unresolved_fields
            or unresolved
            or unresolved_commitments
            or unestablished_conditions
            or (
                applicability.claim_layer == "conditional_route"
                and applicability.present_eligibility in {"no", "undetermined"}
            )
        ):
            action = "retain_with_concerns"
        else:
            action = "retain"
    elif request["protocol"] == PROTOCOL_V332:
        if applicability is None:
            raise ValueError("V3.3.2 assessment requires applicability review")
        for key, condition in applicability.conditions.items():
            condition_uncertainties.update(request["condition_catalog"][key]["uncertainty_ids"])
            if condition.status != "satisfied":
                unestablished_conditions.append(key)
        if applicability.target_layer == "conditional_route":
            exact_layer_result = applicability.conditional_route_support
            eligibility_only_uncertainties = sorted(
                condition_uncertainties & set(changing + unsupported_parent + unresolved)
            )
            driving_changing = [key for key in changing if key not in condition_uncertainties]
            driving_unsupported = [
                key for key in unsupported_parent if key not in condition_uncertainties
            ]
            driving_unresolved = [key for key in unresolved if key not in condition_uncertainties]
            exact_mismatch = (
                exact_layer_result in {"yes", "no"} and exact_layer_result != parent_answer
            )
            exact_unresolved = exact_layer_result == "undetermined"
            if (
                parent_answer == "abstain"
                or narrowed
                or driving_changing
                or driving_unsupported
                or defective
                or exact_mismatch
            ):
                action = "reconsider"
            elif (
                unresolved_fields
                or driving_unresolved
                or unresolved_commitments
                or exact_unresolved
                or unestablished_conditions
                or applicability.present_eligibility in {"no", "undetermined"}
            ):
                action = "retain_with_concerns"
            else:
                action = "retain"
        elif applicability.target_layer == "present_eligibility":
            exact_layer_result = applicability.present_eligibility
            exact_mismatch = (
                exact_layer_result in {"yes", "no"} and exact_layer_result != parent_answer
            )
            exact_unresolved = exact_layer_result == "undetermined"
            if (
                parent_answer == "abstain"
                or narrowed
                or changing
                or unsupported_parent
                or defective
                or exact_mismatch
            ):
                action = "reconsider"
            elif unresolved_fields or unresolved or unresolved_commitments or exact_unresolved:
                action = "retain_with_concerns"
            else:
                action = "retain"
        else:
            if (
                parent_answer == "abstain"
                or narrowed
                or changing
                or unsupported_parent
                or defective
            ):
                action = "reconsider"
            elif unresolved_fields or unresolved or unresolved_commitments:
                action = "retain_with_concerns"
            else:
                action = "retain"
    else:
        if parent_answer == "abstain" or narrowed or changing or unsupported_parent or defective:
            action = "reconsider"
        elif unresolved_fields or unresolved or unresolved_commitments:
            action = "retain_with_concerns"
        else:
            action = "retain"

    result = {
        "action": action,
        "candidate_answer": parent_answer,
        "source_review_complete": action == "retain",
        "narrowed_target_fields": narrowed,
        "unresolved_target_fields": unresolved_fields,
        "reported_defective_commitments": defective,
        "unresolved_commitments": unresolved_commitments,
        "reported_answer_changing_uncertainties": changing,
        "invariant_but_opposite_uncertainties": unsupported_parent,
        "unresolved_uncertainties": unresolved,
        "automatic_veto": False,
        "semantic_truth_verified": False,
        "formal_counterexample_verified": False,
        "publication_authority": "none",
    }
    if isinstance(applicability, ApplicabilityReviewV332):
        result.update(
            target_layer=applicability.target_layer,
            exact_layer_result=exact_layer_result,
            conditional_route_support=applicability.conditional_route_support,
            present_eligibility=applicability.present_eligibility,
            condition_statuses={key: item.status for key, item in applicability.conditions.items()},
            unestablished_condition_ids=unestablished_conditions,
            eligibility_only_uncertainties=eligibility_only_uncertainties,
        )
    elif isinstance(applicability, ApplicabilityReviewV333):
        result.update(
            claim_layer=applicability.claim_layer,
            claim_support=applicability.claim_support,
            exact_layer_result=exact_layer_result,
            present_eligibility=applicability.present_eligibility,
            condition_statuses={key: item.status for key, item in applicability.conditions.items()},
            unestablished_condition_ids=unestablished_conditions,
            source_applicability_uncertainty_ids=source_applicability_uncertainties,
            unestablished_source_applicability_uncertainty_ids=(
                unestablished_source_uncertainties
            ),
            present_applicability_only=(applicability.claim_layer == "conditional_route"),
        )
    return result


def validate_review(bundle: dict[str, Any], raw_review: bytes) -> dict[str, Any]:
    verify_review_bundle(bundle)
    request = bundle["request"]
    base = {
        "request_sha256": request["request_sha256"],
        "answer_raw_sha256": request["answer_raw_sha256"],
        "raw_sha256": legacy._bytes_digest(raw_review),
    }
    try:
        reply, wire, applicability = _parse_review(request, raw_review)
        _validate_semantics(request, reply, applicability)
    except (KeyError, TypeError, ValueError) as error:
        return {
            **base,
            "status": "invalid",
            "operational_reason": "revalidation_invalid",
            "error": str(error),
        }
    payload = {
        **base,
        "status": "valid",
        "operational_reason": None,
        "review": reply.model_dump(mode="json"),
        "assessment": _assessment(request, reply, applicability),
    }
    if request["protocol"] in {PROTOCOL_V331, PROTOCOL_V332, PROTOCOL_V333}:
        payload["wire_review"] = wire
    return payload


def prepare_revision_bundle(bundle: dict[str, Any], raw_review: bytes) -> dict[str, Any]:
    """Open one reconsideration for an abstention or concrete source-review finding."""

    if bundle.get("estimate_bundle") is not None:
        raise ValueError("estimate audits cannot open reconsideration")
    result = validate_review(bundle, raw_review)
    if bundle["revision_bundle"] is not None:
        raise ValueError("at most one reconsideration is allowed")
    if result["status"] != "valid" or result["assessment"]["action"] != "reconsider":
        raise ValueError("reconsideration requires a valid actionable review")
    source = bundle["answer_bundle"]["request"]
    request = legacy._seal(
        {
            "protocol": (
                REVISION_PROTOCOL_V333
                if bundle["request"]["protocol"] == PROTOCOL_V333
                else REVISION_PROTOCOL_V332
                if bundle["request"]["protocol"] == PROTOCOL_V332
                else REVISION_PROTOCOL_V331
                if bundle["request"]["protocol"] == PROTOCOL_V331
                else REVISION_PROTOCOL
            ),
            "prompt": (
                "Reconsider this frozen answer using the complete original source and unchanged code-owned literal target. Address the cited review findings; they are fallible model judgments, not additional policy or facts. Correct the answer if supported, including a polarity change or a resolved abstention. Return abstain if the full target remains unsupported. Do not invent missing facts, policy rules or question conditions. Distinguish answer-changing uncertainty from amount/route-only uncertainty. No graph is required. Return exactly one LiteralAnswer schema-root object, without interpretation or bookkeeping."
                + (
                    " The source-qualified applicability frame is immutable. Preserve its claim layer and substantive conditions. If it is a conditional route, do not strengthen it into proof of present eligibility; if it is present eligibility or an actual outcome, do not weaken it into route or rule existence; and keep rule/type claims distinct from successful current presentation."
                    if bundle["request"]["protocol"] == PROTOCOL_V333
                    else " If the frozen target is a conditional route, preserve its explicit antecedent conditions and do not strengthen it into proof of present eligibility; present-eligibility concerns may remain visible without changing the conditional route answer."
                    if bundle["request"]["protocol"] == PROTOCOL_V332
                    else ""
                )
            ),
            "public": copy.deepcopy(source["public"]),
            "citation_catalog": copy.deepcopy(source["citation_catalog"]),
            "source_snapshot_identity": source["source_snapshot_identity"],
            "literal_target": copy.deepcopy(source["literal_target"]),
            "initial_answer_raw_sha256": bundle["request"]["answer_raw_sha256"],
            "review_raw_sha256": result["raw_sha256"],
            "frozen_answer": copy.deepcopy(bundle["request"]["frozen_answer"]),
            "review_findings": copy.deepcopy(result.get("wire_review", result["review"])),
            **(
                {
                    "applicability_contract": copy.deepcopy(
                        bundle["request"]["applicability_contract"]
                    )
                }
                if bundle["request"]["protocol"] == PROTOCOL_V332
                else {
                    "source_applicability_frame": copy.deepcopy(
                        bundle["request"]["source_applicability_frame"]
                    ),
                    "source_applicability_frame_sha256": bundle["request"][
                        "source_applicability_frame_sha256"
                    ],
                }
                if bundle["request"]["protocol"] == PROTOCOL_V333
                else {}
            ),
            "response_schema": answers.LiteralAnswer.model_json_schema(),
        }
    )
    return legacy._seal(
        {
            "format": REVISION_FORMAT,
            "review_bundle": copy.deepcopy(bundle),
            "review_raw_hex": raw_review.hex(),
            "request": request,
        }
    )


def verify_revision_bundle(bundle: dict[str, Any]) -> None:
    try:
        prior = bundle["review_bundle"]
        if bundle.get("format") != REVISION_FORMAT or prior["revision_bundle"] is not None:
            raise ValueError("foreign or repeated reconsideration")
        if prepare_revision_bundle(prior, _raw(bundle["review_raw_hex"])) != bundle:
            raise ValueError("reconsideration reconstruction changed")
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError("reconsideration bundle binding changed") from error


def validate_revision(bundle: dict[str, Any], raw_answer: bytes) -> dict[str, Any]:
    verify_revision_bundle(bundle)
    validated = answers.validate_answer(bundle["review_bundle"]["answer_bundle"], raw_answer)
    return {
        **validated,
        "request_sha256": bundle["request"]["request_sha256"],
        "derived_answer_request_sha256": validated["request_sha256"],
        "initial_answer_raw_sha256": bundle["request"]["initial_answer_raw_sha256"],
    }


def select_answer(
    bundle: dict[str, Any],
    raw_review: bytes | None,
    *,
    raw_revision: bytes | None = None,
    raw_confirmation: bytes | None = None,
) -> dict[str, Any]:
    """Preserve baseline; select only a separately confirmed binary reconsideration.

    No model dispatch, retries, scores or reference loading occur here. Callers
    must freeze and capture one first response per registered stage themselves.
    Missing/invalid optional stages remain operational attrition in the result.
    """

    if bundle.get("estimate_bundle") is not None:
        raise ValueError("estimate audit does not select or replace predictions")
    if bundle["revision_bundle"] is not None:
        raise ValueError("selection starts from the original answer, not a confirmation")
    verify_review_bundle(bundle)
    review: dict[str, Any] = (
        validate_review(bundle, raw_review)
        if raw_review is not None
        else {
            "status": "missing",
            "raw_sha256": None,
        }
    )
    initial = bundle["request"]["frozen_answer"]["answer"]
    out: dict[str, Any] = {
        "initial_answer": initial,
        "empirical_answer": initial,
        "selected_stage": "initial",
        "review_status": review["status"],
        "revision_status": "not_requested",
        "confirmation_status": "not_requested",
        "selected_answer_source_review_complete": review.get("assessment", {}).get(
            "source_review_complete", False
        ),
        "initial_raw_sha256": bundle["request"]["answer_raw_sha256"],
        "initial_request_sha256": bundle["request"]["answer_origin_request_sha256"],
        "review_raw_sha256": review["raw_sha256"],
        "semantic_truth_verified": False,
        "publication_authority": "none",
    }
    actionable = review["status"] == "valid" and review["assessment"]["action"] == "reconsider"
    if not actionable:
        if raw_revision is not None or raw_confirmation is not None:
            raise ValueError("optional stages supplied without an actionable review")
        return out
    assert raw_review is not None
    out["revision_status"] = "missing"
    if raw_revision is None:
        if raw_confirmation is not None:
            raise ValueError("confirmation cannot exist without a revision")
        return out
    revision_bundle = prepare_revision_bundle(bundle, raw_review)
    revision = validate_revision(revision_bundle, raw_revision)
    out.update(
        revision_status=revision["status"],
        revision_raw_sha256=revision["raw_sha256"],
        revision_request_sha256=revision["request_sha256"],
    )
    binary = revision["status"] == "valid" and revision["native_parent"]["proposal"]["answer"] in {
        "yes",
        "no",
    }
    if not binary:
        if raw_confirmation is not None:
            raise ValueError("only a valid binary revision can receive confirmation")
        if revision["status"] == "valid":
            out["revision_status"] = "valid_abstention"
        return out
    out["confirmation_status"] = "missing"
    if raw_confirmation is None:
        return out
    confirmation_bundle = prepare_review_bundle(
        bundle["answer_bundle"], raw_revision, revision_bundle=revision_bundle
    )
    confirmation = validate_review(confirmation_bundle, raw_confirmation)
    out.update(
        confirmation_status=confirmation["status"],
        confirmation_raw_sha256=confirmation["raw_sha256"],
        confirmation_request_sha256=confirmation["request_sha256"],
    )
    if confirmation["status"] == "valid" and confirmation["assessment"]["source_review_complete"]:
        out.update(
            empirical_answer=revision["native_parent"]["proposal"]["answer"],
            selected_stage="revision",
            selected_answer_source_review_complete=True,
        )
    return out
