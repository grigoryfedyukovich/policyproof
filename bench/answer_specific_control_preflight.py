"""Source-only reference qualification for authored direct QA controls.

Run the review in a fresh session before candidate dispatch. Authored labels,
scope notes and previous answers belong on the evaluator side of that boundary.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import Field

from bench import answer_specific_experiment_io as io
from bench import answer_specific_policy_qa_v1 as qa
from bench import answer_specific_review as legacy
from bench.answer_specific_reference_v3 import AnswerMode

REVIEW_PROTOCOL = "answer-specific-control-source-review-v1"
REVIEW_PROTOCOL_V2 = "answer-specific-control-source-review-v2"
REVIEW_PROTOCOL_V3 = "answer-specific-control-source-review-v3"
FREEZE_PROTOCOL = "answer-specific-control-reference-freeze-v1"
FREEZE_PROTOCOL_V2 = "answer-specific-control-reference-freeze-v2"
FREEZE_PROTOCOL_V3 = "answer-specific-control-reference-freeze-v3"
_SCOPED_FREEZES = {
    REVIEW_PROTOCOL_V2: FREEZE_PROTOCOL_V2,
    REVIEW_PROTOCOL_V3: FREEZE_PROTOCOL_V3,
}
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


class AuthoredReference(legacy.Record):
    expected: Verdict
    scope: ControlScope
    approval_dependency: ApprovalDependency


def prepare_source_review(
    public: dict[str, Any], *, protocol: str = REVIEW_PROTOCOL_V3
) -> dict[str, Any]:
    """Return a sealed request on a blinded control without an expected label."""
    model: type[SourceReview]
    if protocol == REVIEW_PROTOCOL_V3:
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
    if protocol != REVIEW_PROTOCOL_V3:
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
    value = AuthoredReference.model_validate(
        {
            "expected": expected,
            "scope": scope,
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


def freeze_scoped_control(
    request: dict[str, Any],
    raw: bytes,
    *,
    authored_reference: dict[str, Any],
    trusted_reference_sha256: str,
) -> dict[str, Any]:
    """Freeze a scoped reference after agreement on scope and verdict."""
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
    review = ScopedSourceReview.model_validate(qa._strict(raw))
    _check_scope(request, review.scope, review.answer)
    protocol = request["protocol"]
    scope = rebuilt["scope"]
    if (
        review.scope.answer_mode != scope["answer_mode"]
        or not _matching_clause(scope["question_excerpt"], review.scope.question_excerpt, protocol)
        or review.approval_dependency != rebuilt["approval_dependency"]
    ):
        raise ValueError("source review disagrees with the authored control scope")
    return legacy._seal(
        {
            "protocol": _SCOPED_FREEZES[protocol],
            "authored_reference": rebuilt,
            **_checked_assessment(request, raw, review, expected),
        }
    )


def prepare_control_prediction(
    frozen: dict[str, Any], *, trusted_sha256: str, protocol: str = qa.PREDICTION_PROTOCOL
) -> dict[str, Any]:
    """Build a candidate request only from a verified evaluator-side freeze."""
    if frozen.get("request_sha256") != trusted_sha256:
        raise ValueError("control freeze does not match the registered digest")
    raw = bytes.fromhex(frozen["raw_hex"])
    if frozen.get("protocol") == FREEZE_PROTOCOL:
        request = prepare_source_review(frozen["public"], protocol=REVIEW_PROTOCOL)
        replayed = freeze_control(request, raw, expected=frozen["expected"])
    elif frozen.get("protocol") in {FREEZE_PROTOCOL_V2, FREEZE_PROTOCOL_V3}:
        review_protocol = (
            REVIEW_PROTOCOL_V3 if frozen["protocol"] == FREEZE_PROTOCOL_V3 else REVIEW_PROTOCOL_V2
        )
        request = prepare_source_review(frozen["public"], protocol=review_protocol)
        reference = frozen["authored_reference"]
        replayed = freeze_scoped_control(
            request,
            raw,
            authored_reference=reference,
            trusted_reference_sha256=reference["request_sha256"],
        )
    else:
        raise ValueError("unsupported control freeze protocol")
    if replayed != frozen:
        raise ValueError("control freeze changed")
    return qa.prepare_prediction(request["public"], protocol=protocol)
