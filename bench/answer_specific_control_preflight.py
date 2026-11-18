"""Source-only reference qualification for authored direct QA controls.

Run the review in a fresh session before candidate dispatch. Authored labels,
scope notes and previous answers belong on the evaluator side of that boundary.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import ConfigDict, Field, StrictInt, model_validator

from bench import answer_specific_experiment_io as io
from bench import answer_specific_policy_qa_v1 as qa
from bench import answer_specific_review as legacy
from bench.answer_specific_reference_v3 import AnswerMode

REVIEW_PROTOCOL = "answer-specific-control-source-review-v1"
REVIEW_PROTOCOL_V2 = "answer-specific-control-source-review-v2"
REVIEW_PROTOCOL_V3 = "answer-specific-control-source-review-v3"
REVIEW_PROTOCOL_V4 = "answer-specific-control-source-review-v4"
REVIEW_PROTOCOL_V5 = "answer-specific-control-source-review-v5"
FREEZE_PROTOCOL = "answer-specific-control-reference-freeze-v1"
FREEZE_PROTOCOL_V2 = "answer-specific-control-reference-freeze-v2"
FREEZE_PROTOCOL_V3 = "answer-specific-control-reference-freeze-v3"
FREEZE_PROTOCOL_V4 = "answer-specific-control-reference-freeze-v4"
FREEZE_PROTOCOL_V5 = "answer-specific-control-reference-freeze-v5"
FREEZE_PROTOCOL_V6 = "answer-specific-control-reference-freeze-v6"
NEGATIVE_CHECK_PROTOCOL = "answer-specific-control-negative-support-check-v1"
_SCOPED_FREEZES = {
    REVIEW_PROTOCOL_V2: FREEZE_PROTOCOL_V2,
    REVIEW_PROTOCOL_V3: FREEZE_PROTOCOL_V3,
    REVIEW_PROTOCOL_V4: FREEZE_PROTOCOL_V4,
    REVIEW_PROTOCOL_V5: FREEZE_PROTOCOL_V6,
}
_FREEZE_REVIEWS = {freeze: review for review, freeze in _SCOPED_FREEZES.items()}
_FREEZE_REVIEWS[FREEZE_PROTOCOL_V5] = REVIEW_PROTOCOL_V5
_NEGATIVE_SUPPORT_REVIEWS = {REVIEW_PROTOCOL_V4, REVIEW_PROTOCOL_V5}
AUTHORED_REFERENCE_PROTOCOL = "answer-specific-authored-control-reference-v1"
Verdict = Literal["yes", "no", "abstain"]
ApprovalDependency = Literal["required", "outside_target"]
PROMPT = """Independently answer the complete question using only the supplied
policy and scenario. State the exact YES proposition and give its answer,
decisive policy citations, and case citations. Keep route availability, meeting
eligibility conditions, and actually receiving an approval distinct.

List each prerequisite material to the affirmative proposition in requirements,
with citations and status established, refuted, or unreported. If the affirmative
proposition depends on a discretionary decision having been made, set
approval_dependency to required and include a separate discretionary_approval
entry. The requirements to receive an approval and the fact of receiving it are
distinct. For example, if a manager must sign an authorization and staff must
grant an override, report each separately. A written authorization does not
establish a signature unless the case says so. A rule phrased as "only if"
provides necessary conditions. An unreported required condition or decision
cannot support YES. For a question solely about eligibility for consideration,
assess the stated eligibility and keep approval outside that scope.

Use the reason field to explain each assessment. Cite the actual reported facts
for established or refuted requirements, and identify the gap for anything
unreported. Review the exact control as supplied. Return just the schema root."""
PROMPT_V2 = (
    PROMPT
    + """
Classify the full question's scope before choosing the answer. In scope, report
answer_mode and copy the complete verbatim clause that asks for the outcome,
including qualifiers. Copy the whole question when it is a single question.
Use route_exists for whether a route is offered, permission_to_apply for
permission to submit a request, eligibility for satisfaction of stated
conditions, approved_outcome for whether approval has been or will be granted,
and permission for whether the person may actually do the stated action.
For example, meeting the criteria for a temporary pass is eligibility, while
permission to enter a room with that pass is permission. Choose unresolved
and abstain when materially different readings leave the intended scope open."""
)
PROMPT_V3 = (
    PROMPT_V2
    + """
A declarative preface may accompany a single, intact question clause. Copy the
clause exactly with all of its qualifiers. A quote covering one question does
not stand for a different question in the same input."""
)
PROMPT_V4 = (
    PROMPT_V3
    + """
An unreported condition or decision means unknown. It does not establish NO.
Provide negative_support only for NO. For a factual NO, use
reported_nonoccurrence and quote the exact scenario observation that
establishes the negative answer. Reporting no information about issuance
is not a report that issuance did not occur. For approved_outcome, classify
approval_target as reported_event if asking what decision actually occurred,
or policy_outcome if asking what outcome the policy determines. Omit
approval_target in other modes.

For a policy-derived NO, use policy_rule with a verbatim cited rule that rules
out the exact proposition on the reported facts, or use refuted_requirement
with the zero-based index of a requirement you marked refuted. For that
requirement, quote the decisive negative fact from its cited scenario evidence.
Explain why the rule or failed requirement settles NO even with any remaining
open facts or alternative routes. A requirement that is merely unreported
cannot be the basis for NO. Choose abstain when decisive support is missing."""
)
NEGATIVE_CHECK_PROMPT = """Determine whether the complete question can be
answered NO from the supplied public inputs. Work out what the question asks
and what would make YES possible before evaluating the proposed NO claim.
The claim is unverified. Use only the supplied policy, scenario and question.

Return decisive_no only if the cited claim establishes NO for the exact
proposition on the reported facts. For an observed event or state, the scenario
must establish the negative answer. A statement that an event is unreported or
unknown is not an observation that it did not occur.

For a policy-derived NO, check whether the cited rule applies and whether its
blocking facts are established. A necessary condition can rule out a route
only when that condition is known to fail. Look for other routes or exceptions
in the full policy. Return open_alternative if another route could still make
YES possible. Return unreported_fact if a fact needed for the claimed blocker
is unknown. An unknown fact unrelated to a decisive blocker need not prevent
NO. Do not rescue the claim using different evidence when its cited basis
fails. Use scope_mismatch when the claim addresses a different question and
insufficient_support for any other failure. Give the reason and cite the
relevant public evidence, including the decisive quoted evidence when retaining
NO. Return just the schema root."""
_QUESTION_STARTERS = frozenset(
    "am are can could did do does had has have how is may might must shall should was were "
    "what when where which who whom whose why will would".split()
)


class Requirement(qa.Cited):
    condition: str = Field(pattern=r"\S")
    kind: Literal["prerequisite", "discretionary_approval"]
    status: Literal["established", "refuted", "unreported"]


class SourceReview(qa.Cited):
    yes_means: str = Field(pattern=r"\S")
    answer: Verdict
    approval_dependency: ApprovalDependency
    requirements: tuple[Requirement, ...]


class ControlScope(legacy.Record):
    answer_mode: AnswerMode | Literal["unresolved"]
    question_excerpt: str = Field(pattern=r"\S")


class ScopedSourceReview(SourceReview):
    scope: ControlScope


class ControlScopeV4(ControlScope):
    model_config = ConfigDict(
        json_schema_extra={
            "if": {
                "properties": {"answer_mode": {"const": "approved_outcome"}},
                "required": ["answer_mode"],
            },
            "then": {
                "required": ["approval_target"],
                "properties": {"approval_target": {"enum": ["reported_event", "policy_outcome"]}},
            },
            "else": {"properties": {"approval_target": {"type": "null"}}},
        }
    )

    approval_target: Literal["reported_event", "policy_outcome"] | None = None

    @model_validator(mode="after")
    def approval_target_matches_mode(self) -> ControlScopeV4:
        if (self.approval_target is not None) != (self.answer_mode == "approved_outcome"):
            raise ValueError("approval target classification is required only for approved_outcome")
        return self


class ReportedNonoccurrence(legacy.Record):
    kind: Literal["reported_nonoccurrence"]
    reason: str = Field(pattern=r"\S")
    scenario_quote: str = Field(pattern=r"\S")
    evidence_ids: tuple[str, ...] = Field(min_length=1)


class NegativePolicyRule(qa.Cited):
    kind: Literal["policy_rule"]
    policy_quote: str = Field(pattern=r"\S")


class RefutedRequirement(legacy.Record):
    kind: Literal["refuted_requirement"]
    reason: str = Field(pattern=r"\S")
    requirement_index: StrictInt = Field(ge=0)
    scenario_quote: str = Field(pattern=r"\S")


NegativeSupport = Annotated[
    ReportedNonoccurrence | NegativePolicyRule | RefutedRequirement, Field(discriminator="kind")
]


class ScopedSourceReviewV4(ScopedSourceReview):
    model_config = ConfigDict(
        json_schema_extra={
            "if": {"properties": {"answer": {"const": "no"}}, "required": ["answer"]},
            "then": {
                "required": ["negative_support"],
                "properties": {"negative_support": {"type": "object"}},
            },
            "else": {"properties": {"negative_support": {"type": "null"}}},
        }
    )

    scope: ControlScopeV4
    negative_support: NegativeSupport | None = None


class AuthoredReference(legacy.Record):
    expected: Verdict
    scope: ControlScope
    approval_dependency: ApprovalDependency


class AuthoredReferenceV4(AuthoredReference):
    scope: ControlScopeV4


class NegativeSupportCheck(legacy.Record):
    finding: Literal[
        "decisive_no",
        "unreported_fact",
        "open_alternative",
        "scope_mismatch",
        "insufficient_support",
    ]
    reason: str = Field(pattern=r"\S")
    evidence_ids: tuple[str, ...] = Field(min_length=1)


def prepare_source_review(
    public: dict[str, Any], *, protocol: str = REVIEW_PROTOCOL_V5
) -> dict[str, Any]:
    """Return a sealed request on a blinded control without an expected label."""
    model: type[SourceReview]
    if protocol in _NEGATIVE_SUPPORT_REVIEWS:
        model, prompt = ScopedSourceReviewV4, PROMPT_V4
    elif protocol == REVIEW_PROTOCOL_V3:
        model, prompt = ScopedSourceReview, PROMPT_V3
    elif protocol == REVIEW_PROTOCOL_V2:
        model, prompt = ScopedSourceReview, PROMPT_V2
    elif protocol == REVIEW_PROTOCOL:
        model, prompt = SourceReview, PROMPT
    else:
        raise ValueError("unsupported control source-review protocol")
    public = legacy.PublicCase.model_validate(public).model_dump(mode="json")
    catalog = legacy._catalog(public)
    request = legacy._seal(
        {
            "protocol": protocol,
            "stage": "control_source_review",
            "prompt": prompt,
            "public": public,
            "citation_catalog": catalog,
            "response_schema": qa._domains(model.model_json_schema(), catalog),
        }
    )
    io.check_model_request(request)
    return request


def _verify_request(request: dict[str, Any], protocol: str) -> None:
    if request != prepare_source_review(request["public"], protocol=protocol):
        raise ValueError("control source-review request changed")


def _check_scope(request: dict[str, Any], scope: ControlScope, answer: Verdict) -> None:
    if scope.question_excerpt not in request["public"]["question"]:
        raise ValueError("scope excerpt must be verbatim from the original question")
    if scope.answer_mode == "unresolved" and answer != "abstain":
        raise ValueError("unresolved control scope requires abstention")


def _matching_clause(authored: str, reviewed: str, protocol: str) -> bool:
    if authored == reviewed:
        return True
    if protocol not in {REVIEW_PROTOCOL_V3, REVIEW_PROTOCOL_V4, REVIEW_PROTOCOL_V5}:
        return False
    shorter, longer = sorted((authored, reviewed), key=len)
    if not longer.endswith(shorter) or shorter.count("?") != 1 or not shorter.endswith("?"):
        return False
    # Both excerpts have already been checked against the same original question.
    preface = longer[: -len(shorter)]
    return (
        preface[-1:].isspace()
        and preface.rstrip().endswith(".")
        and "?" not in preface
        and shorter.split(maxsplit=1)[0].casefold() in _QUESTION_STARTERS
    )


def prepare_authored_reference(
    request: dict[str, Any],
    *,
    expected: Verdict,
    scope: ControlScope | dict[str, Any],
    approval_dependency: ApprovalDependency,
) -> dict[str, Any]:
    """Seal the private reference for registration before dispatching source review."""
    protocol = request.get("protocol")
    if not isinstance(protocol, str) or protocol not in _SCOPED_FREEZES:
        raise ValueError("scoped authored reference requires a scoped source-review protocol")
    _verify_request(request, protocol)
    model = AuthoredReferenceV4 if protocol in _NEGATIVE_SUPPORT_REVIEWS else AuthoredReference
    value = model.model_validate(
        {
            "expected": expected,
            "scope": scope.model_dump(mode="json") if isinstance(scope, ControlScope) else scope,
            "approval_dependency": approval_dependency,
        }
    )
    _check_scope(request, value.scope, value.expected)
    return legacy._seal(
        {
            "protocol": AUTHORED_REFERENCE_PROTOCOL,
            "source_review_request_sha256": request["request_sha256"],
            **value.model_dump(mode="json"),
        }
    )


def _checked_assessment(
    request: dict[str, Any], raw: bytes, review: SourceReview, expected: Verdict
) -> dict[str, Any]:
    if review.answer != expected:
        raise ValueError("source review disagrees with the authored control answer")
    qa._cited(request, review)
    conditions = set()
    approvals = []
    for item in review.requirements:
        qa._cited(request, item)
        condition = qa._normalize(item.condition)
        if not condition or condition in conditions:
            raise ValueError("duplicate or empty control requirement")
        conditions.add(condition)
        if item.kind == "discretionary_approval":
            approvals.append(item)
        if expected == "yes" and item.status != "established":
            raise ValueError("affirmative control requires each decisive fact to be established")
    if bool(approvals) != (review.approval_dependency == "required"):
        raise ValueError("report any required discretionary approval as a separate requirement")
    return {
        "public": request["public"],
        "source_review_request_sha256": request["request_sha256"],
        "raw_sha256": legacy._bytes_digest(raw),
        "raw_hex": raw.hex(),
        "expected": expected,
        "assessment": review.model_dump(mode="json"),
    }


def freeze_control(request: dict[str, Any], raw: bytes, *, expected: Verdict) -> dict[str, Any]:
    """Replay the V1 control-freeze contract."""
    _verify_request(request, REVIEW_PROTOCOL)
    if expected not in {"yes", "no", "abstain"}:
        raise ValueError("invalid authored control answer")
    review = SourceReview.model_validate(qa._strict(raw))
    return legacy._seal(
        {
            "protocol": FREEZE_PROTOCOL,
            **_checked_assessment(request, raw, review, expected),
        }
    )


def _check_negative_support(request: dict[str, Any], review: ScopedSourceReviewV4) -> None:
    support = review.negative_support
    if review.answer != "no":
        if support is not None:
            raise ValueError("negative support is only allowed for NO")
        return
    if support is None:
        raise ValueError("NO requires decisive negative support")
    reported = (
        review.scope.answer_mode == "fact" or review.scope.approval_target == "reported_event"
    )
    if reported and not isinstance(support, ReportedNonoccurrence):
        raise ValueError("NO about a reported event requires explicit non-occurrence evidence")
    if not reported and isinstance(support, ReportedNonoccurrence):
        raise ValueError("policy-derived NO requires a cited rule or refuted requirement")
    catalog = legacy._citation_map(request)
    if isinstance(support, NegativePolicyRule):
        qa._cited(request, support)
        if not qa._matches_cited_policy_span(
            request["public"]["policy_text"],
            support.policy_quote,
            [catalog[c] for c in support.policy_evidence_ids],
        ):
            raise ValueError("NO policy support must quote the cited policy rule")
        return
    if isinstance(support, ReportedNonoccurrence):
        ids = support.evidence_ids
        legacy._check_evidence(catalog, ids, allowed_sources={"scenario"})
    else:
        if support.requirement_index >= len(review.requirements):
            raise ValueError("NO support references an unknown requirement")
        requirement = review.requirements[support.requirement_index]
        if requirement.status != "refuted":
            raise ValueError("NO support requires a refuted requirement, not an unknown one")
        ids = requirement.context_evidence_ids
    if not any(
        catalog[c]["source"] == "scenario" and support.scenario_quote in catalog[c]["quote"]
        for c in ids
    ):
        raise ValueError("NO requires a verbatim quote from the cited negative scenario evidence")


def _scoped_assessment(
    request: dict[str, Any],
    raw: bytes,
    *,
    authored_reference: dict[str, Any],
    trusted_reference_sha256: str,
) -> dict[str, Any]:
    if authored_reference.get("request_sha256") != trusted_reference_sha256:
        raise ValueError("authored reference does not match the registered digest")
    expected = authored_reference["expected"]
    rebuilt = prepare_authored_reference(
        request,
        expected=expected,
        scope=authored_reference["scope"],
        approval_dependency=authored_reference["approval_dependency"],
    )
    if rebuilt != authored_reference:
        raise ValueError("authored reference changed or belongs to a different control")
    protocol = request["protocol"]
    model = ScopedSourceReviewV4 if protocol in _NEGATIVE_SUPPORT_REVIEWS else ScopedSourceReview
    review = model.model_validate(qa._strict(raw))
    _check_scope(request, review.scope, review.answer)
    scope = rebuilt["scope"]
    if (
        review.scope.answer_mode != scope["answer_mode"]
        or not _matching_clause(scope["question_excerpt"], review.scope.question_excerpt, protocol)
        or (
            isinstance(review.scope, ControlScopeV4)
            and review.scope.approval_target != scope["approval_target"]
        )
        or review.approval_dependency != rebuilt["approval_dependency"]
    ):
        raise ValueError("source review disagrees with the authored control scope")
    checked = _checked_assessment(request, raw, review, expected)
    if isinstance(review, ScopedSourceReviewV4):
        _check_negative_support(request, review)
    return {"authored_reference": rebuilt, **checked}


def _negative_support_request(request: dict[str, Any], checked: dict[str, Any]) -> dict[str, Any]:
    assessment = checked["assessment"]
    review_support = assessment["negative_support"]
    support = {
        key: value
        for key, value in review_support.items()
        if key not in {"reason", "requirement_index"}
    }
    if support["kind"] == "refuted_requirement":
        requirement = assessment["requirements"][review_support["requirement_index"]]
        support["requirement"] = requirement["condition"]
        support["policy_evidence_ids"] = requirement["policy_evidence_ids"]
        support["context_evidence_ids"] = requirement["context_evidence_ids"]
    catalog = request["citation_catalog"]
    schema = NegativeSupportCheck.model_json_schema()
    schema["properties"]["evidence_ids"].update(
        items={"enum": [item["citation_id"] for item in catalog]}, uniqueItems=True
    )
    check = legacy._seal(
        {
            "protocol": NEGATIVE_CHECK_PROTOCOL,
            "stage": "control_negative_support_check",
            "prompt": NEGATIVE_CHECK_PROMPT,
            "public": request["public"],
            "citation_catalog": catalog,
            "source_review_request_sha256": request["request_sha256"],
            "source_review_raw_sha256": checked["raw_sha256"],
            "negative_claim": {
                "scope": assessment["scope"],
                "yes_means": assessment["yes_means"],
                "support": support,
            },
            "response_schema": schema,
        }
    )
    io.check_model_request(check)
    return check


def prepare_negative_support_check(
    request: dict[str, Any],
    raw: bytes,
    *,
    authored_reference: dict[str, Any],
    trusted_reference_sha256: str,
) -> dict[str, Any]:
    """Build the blinded checker request for a V5 NO that passed source validation."""
    if request.get("protocol") != REVIEW_PROTOCOL_V5:
        raise ValueError("negative support check requires a V5 source review")
    checked = _scoped_assessment(
        request,
        raw,
        authored_reference=authored_reference,
        trusted_reference_sha256=trusted_reference_sha256,
    )
    if checked["expected"] != "no":
        raise ValueError("negative support check requires a qualifying NO")
    return _negative_support_request(request, checked)


def _checked_negative_support_reply(check: dict[str, Any], raw: bytes) -> dict[str, Any]:
    reply = NegativeSupportCheck.model_validate(qa._strict(raw))
    catalog = legacy._citation_map(check)
    legacy._check_evidence(catalog, reply.evidence_ids)
    if reply.finding != "decisive_no":
        raise ValueError(f"independent check did not sustain NO: {reply.finding}")

    support = check["negative_claim"]["support"]
    cited = set(reply.evidence_ids)
    if support["kind"] == "policy_rule":
        cites_claim = qa._matches_cited_policy_span(
            check["public"]["policy_text"],
            support["policy_quote"],
            [catalog[c] for c in support["policy_evidence_ids"] if c in cited],
        )
    else:
        ids = support.get("evidence_ids", support.get("context_evidence_ids", ()))
        cites_claim = any(
            c in cited
            and catalog[c]["source"] == "scenario"
            and support["scenario_quote"] in catalog[c]["quote"]
            for c in ids
        )
    if not cites_claim:
        raise ValueError("independent check must cite the claimed negative evidence")
    return {
        "request_sha256": check["request_sha256"],
        "raw_sha256": legacy._bytes_digest(raw),
        "raw_hex": raw.hex(),
        "assessment": reply.model_dump(mode="json"),
    }


def freeze_scoped_control(
    request: dict[str, Any],
    raw: bytes,
    *,
    authored_reference: dict[str, Any],
    trusted_reference_sha256: str,
    negative_check_raw: bytes | None = None,
    trusted_negative_check_sha256: str | None = None,
    trusted_negative_check_receipt: dict[str, Any] | None = None,
    freeze_protocol: str | None = None,
) -> dict[str, Any]:
    """Qualify the source review and required checker under the selected freeze protocol."""
    checked = _scoped_assessment(
        request,
        raw,
        authored_reference=authored_reference,
        trusted_reference_sha256=trusted_reference_sha256,
    )
    review_protocol = request["protocol"]
    if freeze_protocol is None:
        freeze_protocol = _SCOPED_FREEZES[review_protocol]
    if _FREEZE_REVIEWS.get(freeze_protocol) != review_protocol:
        raise ValueError("freeze protocol does not match the source review")

    requires_receipt = freeze_protocol == FREEZE_PROTOCOL_V6 and checked["expected"] == "no"
    if requires_receipt and trusted_negative_check_receipt is None:
        raise ValueError("V6 NO requires the trusted negative support capture receipt")
    if not requires_receipt and trusted_negative_check_receipt is not None:
        raise ValueError("negative support capture receipt is only allowed for V6 NO")

    if review_protocol == REVIEW_PROTOCOL_V5 and checked["expected"] == "no":
        if negative_check_raw is None or trusted_negative_check_sha256 is None:
            raise ValueError("V5 NO requires an independent negative support check")
        check = _negative_support_request(request, checked)
        if check["request_sha256"] != trusted_negative_check_sha256:
            raise ValueError("negative support check does not match the registered request")
        if trusted_negative_check_receipt is not None:
            io.verify_capture_receipt(
                trusted_negative_check_receipt,
                request_bytes=io._canonical(check),
                reply_bytes=negative_check_raw,
            )
        check_result = _checked_negative_support_reply(check, negative_check_raw)
        if trusted_negative_check_receipt is not None:
            check_result["receipt"] = trusted_negative_check_receipt
        checked["negative_support_check"] = check_result
    elif negative_check_raw is not None or trusted_negative_check_sha256 is not None:
        raise ValueError("negative support check is only allowed for V5 NO")
    return legacy._seal({"protocol": freeze_protocol, **checked})


def prepare_control_prediction(
    frozen: dict[str, Any], *, trusted_sha256: str, protocol: str = qa.PREDICTION_PROTOCOL_V7
) -> dict[str, Any]:
    """Build a candidate request only from a verified evaluator-side freeze."""
    if frozen.get("request_sha256") != trusted_sha256:
        raise ValueError("control freeze does not match the registered digest")
    raw = bytes.fromhex(frozen["raw_hex"])
    if frozen.get("protocol") == FREEZE_PROTOCOL:
        request = prepare_source_review(frozen["public"], protocol=REVIEW_PROTOCOL)
        replayed = freeze_control(request, raw, expected=frozen["expected"])
    elif frozen.get("protocol") in _FREEZE_REVIEWS:
        request = prepare_source_review(
            frozen["public"], protocol=_FREEZE_REVIEWS[frozen["protocol"]]
        )
        reference = frozen["authored_reference"]
        check = frozen.get("negative_support_check")
        replayed = freeze_scoped_control(
            request,
            raw,
            authored_reference=reference,
            trusted_reference_sha256=reference["request_sha256"],
            negative_check_raw=bytes.fromhex(check["raw_hex"]) if check else None,
            trusted_negative_check_sha256=check["request_sha256"] if check else None,
            trusted_negative_check_receipt=check.get("receipt") if check else None,
            freeze_protocol=frozen["protocol"],
        )
    else:
        raise ValueError("unsupported control freeze protocol")
    if replayed != frozen:
        raise ValueError("control freeze changed")
    return qa.prepare_prediction(request["public"], protocol=protocol)
