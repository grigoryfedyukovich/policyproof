"""Provider-free checks on source qualification of authored controls."""

import copy

import pytest
from jsonschema import Draft202012Validator

from bench import answer_specific_control_preflight as control
from bench import answer_specific_policy_qa_v1 as qa
from tests.test_answer_specific_review import cite, raw

PUBLIC = {
    "id": "c-" + "1" * 24,
    "policy_text": "Applicants under 21 cannot hire a van. Staff may override the age restriction only with a valid permit and signed manager authorization.",
    "scenario": "I am 19. I have a valid permit. The manager signed my authorization. Staff granted the age override for this hire.",
    "question": "May I hire the van on these reported facts?",
}


def legacy_request(public=PUBLIC):
    return control.prepare_source_review(public, protocol=control.REVIEW_PROTOCOL)


def assessment(request, *, signature="established", approval="established", answer="yes"):
    evidence = {
        "policy_evidence_ids": [cite(request, "policy_text")],
        "context_evidence_ids": [cite(request, "scenario")],
    }
    return {
        **evidence,
        "answer": answer,
        "yes_means": "I may hire the van on the reported facts.",
        "reason": "The stated staff override and its policy conditions govern this hire.",
        "approval_dependency": "required",
        "requirements": [
            {
                **evidence,
                "condition": condition,
                "kind": kind,
                "status": status,
                "reason": (
                    f"The scenario reports {condition}."
                    if status == "established"
                    else f"The scenario leaves open {condition}."
                ),
            }
            for condition, kind, status in [
                ("holding a valid permit", "prerequisite", "established"),
                ("the manager signature", "prerequisite", signature),
                ("staff granting the override", "discretionary_approval", approval),
            ]
        ],
    }


@pytest.mark.parametrize(
    ("missing", "scenario"),
    [
        (
            "signature",
            "I am 19 and hold a valid permit. I have written authorization and staff granted the override.",
        ),
        ("approval", "I am 19 and hold a valid permit. The manager signed my authorization."),
    ],
)
def test_missing_signature_or_actual_override_blocks_yes(missing, scenario):
    request = legacy_request({**PUBLIC, "scenario": scenario})
    review = assessment(request, **{missing: "unreported"})
    with pytest.raises(ValueError, match="each decisive fact"):
        control.freeze_control(request, raw(review), expected="yes")
    review["answer"] = "abstain"
    with pytest.raises(ValueError, match="disagrees"):
        control.freeze_control(request, raw(review), expected="yes")
    assert control.freeze_control(request, raw(review), expected="abstain")["expected"] == "abstain"


def test_qualified_reference_drives_candidate_dispatch_without_leaking_assessment():
    request = legacy_request()
    review = assessment(request)
    encoded = raw(review)
    frozen = control.freeze_control(request, encoded, expected="yes")
    candidate = control.prepare_control_prediction(
        frozen,
        trusted_sha256=frozen["request_sha256"],
        protocol=qa.PREDICTION_PROTOCOL_V5,
    )
    assert bytes.fromhex(frozen["raw_hex"]) == encoded
    assert candidate == qa.prepare_prediction(PUBLIC, protocol=qa.PREDICTION_PROTOCOL_V5)
    assert not {"expected", "assessment", "raw_hex"} & request.keys()


def test_declared_required_approval_must_have_a_separate_entry():
    request = legacy_request()
    review = assessment(request)
    review["requirements"].pop()
    with pytest.raises(ValueError, match="separate requirement"):
        control.freeze_control(request, raw(review), expected="yes")


def test_question_about_meeting_prerequisites_leaves_approval_outside_scope():
    request = legacy_request(
        {
            **PUBLIC,
            "scenario": "I am 19 and hold a valid permit. The manager signed my authorization. The staff decision is pending.",
            "question": "Do I meet the stated prerequisites for staff to consider an override?",
        }
    )
    review = assessment(request)
    review["requirements"].pop()
    review.update(
        yes_means="I meet the policy prerequisites for staff to consider an override.",
        approval_dependency="outside_target",
    )
    assert control.freeze_control(request, raw(review), expected="yes")["expected"] == "yes"


def test_foreign_citations_and_changed_freezes_fail_closed():
    request = legacy_request()
    review = assessment(request)
    result = control.freeze_control(request, raw(review), expected="yes")
    tampered = copy.deepcopy(result)
    tampered["public"]["question"] = "Am I guaranteed approval?"
    with pytest.raises(ValueError, match="freeze changed"):
        control.prepare_control_prediction(tampered, trusted_sha256=result["request_sha256"])
    review["requirements"][1]["context_evidence_ids"] = [cite(request, "policy_text")]
    with pytest.raises(ValueError, match="wrong public-input domain"):
        control.freeze_control(request, raw(review), expected="yes")


def scoped_reference(
    request, *, mode="permission", dependency="required", expected="yes", approval_target=None
):
    scope = {"answer_mode": mode, "question_excerpt": request["public"]["question"]}
    if approval_target is not None:
        scope["approval_target"] = approval_target
    return control.prepare_authored_reference(
        request,
        expected=expected,
        scope=scope,
        approval_dependency=dependency,
    )


def admit(request, review, reference):
    return control.freeze_scoped_control(
        request,
        raw(review),
        authored_reference=reference,
        trusted_reference_sha256=reference["request_sha256"],
    )


def test_scope_agreement_qualifies_an_independent_paraphrase():
    request = control.prepare_source_review(PUBLIC)
    reference = scoped_reference(request)
    review = assessment(request)
    review.update(
        scope=reference["scope"],
        yes_means="The requester has permission under the policy to hire this van now.",
    )
    Draft202012Validator(request["response_schema"]).validate(review)
    frozen = admit(request, review, reference)
    assert frozen["authored_reference"] == reference
    assert not {"expected", "authored_reference", "scope"} & request.keys()
    assert control.prepare_control_prediction(
        frozen,
        trusted_sha256=frozen["request_sha256"],
        protocol=qa.PREDICTION_PROTOCOL_V5,
    ) == qa.prepare_prediction(PUBLIC, protocol=qa.PREDICTION_PROTOCOL_V5)
    with pytest.raises(ValueError, match="request changed"):
        control.freeze_control(request, raw(review), expected="yes")


@pytest.mark.parametrize("expected", ["yes", "no"])
def test_same_polarity_on_prerequisites_does_not_qualify_actual_permission(expected):
    request = control.prepare_source_review(
        {
            **PUBLIC,
            "scenario": "I am 19 and hold a valid permit. The manager signed my authorization. The staff decision is pending.",
        }
    )
    reference = scoped_reference(request, expected=expected)
    review = assessment(request, answer=expected)
    review["requirements"].pop()
    review.update(
        approval_dependency="outside_target",
        yes_means="I meet the stated prerequisites for staff to consider an override.",
        scope={**reference["scope"], "answer_mode": "eligibility"},
    )
    with pytest.raises(ValueError, match="disagrees with the authored control scope"):
        admit(request, review, reference)


@pytest.mark.parametrize(
    "defect", ["approval_dependency", "different_clause", "fabricated_excerpt"]
)
def test_scope_checks_mode_dependency_and_exact_question_clause(defect):
    request = control.prepare_source_review(
        {
            **PUBLIC,
            "question": "May I hire the van now? May I extend the hire tomorrow?",
        }
    )
    reference = control.prepare_authored_reference(
        request,
        expected="yes",
        scope={"answer_mode": "permission", "question_excerpt": "May I hire the van now?"},
        approval_dependency="required",
    )
    review = assessment(request)
    review["scope"] = reference["scope"].copy()
    if defect == "approval_dependency":
        review["approval_dependency"] = "outside_target"
        review["requirements"].pop()
    elif defect == "different_clause":
        review["scope"]["question_excerpt"] = "May I extend the hire tomorrow?"
    else:
        review["scope"]["question_excerpt"] = "May I hire a different van?"
    message = (
        "verbatim from the original question" if defect == "fabricated_excerpt" else "control scope"
    )
    with pytest.raises(ValueError, match=message):
        admit(request, review, reference)


def test_scope_reference_must_match_the_registered_digest_and_exact_input():
    request = control.prepare_source_review(PUBLIC)
    reference = scoped_reference(request)
    review = {**assessment(request), "scope": reference["scope"]}
    with pytest.raises(ValueError, match="registered digest"):
        control.freeze_scoped_control(
            request,
            raw(review),
            authored_reference=reference,
            trusted_reference_sha256="0" * 64,
        )
    other = control.prepare_source_review({**PUBLIC, "id": "c-" + "2" * 24})
    with pytest.raises(ValueError, match="different control"):
        admit(other, review, reference)


def test_preflight_rejects_a_binary_reference_with_unresolved_scope():
    request = control.prepare_source_review(PUBLIC)
    with pytest.raises(ValueError, match="unresolved control scope requires abstention"):
        scoped_reference(request, mode="unresolved")


@pytest.mark.parametrize("longer_side", ["authored", "reviewed"])
def test_same_question_with_declarative_preface_qualifies(longer_side):
    clause = PUBLIC["question"]
    question = "I am asking only about this proposed hire. " + clause
    request = control.prepare_source_review(
        {**PUBLIC, "question": question}, protocol=control.REVIEW_PROTOCOL_V3
    )
    reference = control.prepare_authored_reference(
        request,
        expected="yes",
        scope={
            "answer_mode": "permission",
            "question_excerpt": question if longer_side == "authored" else clause,
        },
        approval_dependency="required",
    )
    review = {
        **assessment(request),
        "scope": {
            "answer_mode": "permission",
            "question_excerpt": question if longer_side == "reviewed" else clause,
        },
    }
    frozen = admit(request, review, reference)
    assert frozen["assessment"]["scope"] == review["scope"]
    assert frozen["protocol"] == control.FREEZE_PROTOCOL_V3
    request_for_prediction = control.prepare_control_prediction(
        frozen,
        trusted_sha256=frozen["request_sha256"],
    )
    assert request_for_prediction["public"]["question"] == question


@pytest.mark.parametrize(
    ("question", "clause", "protocol"),
    [
        (
            "I am asking about hiring. May I hire the van now?",
            "May I hire the van now?",
            control.REVIEW_PROTOCOL_V2,
        ),
        (
            "May I book the van tomorrow? May I hire it today?",
            "May I hire it today?",
            control.REVIEW_PROTOCOL_V3,
        ),
        (
            "Given my written authorization, may I hire the van?",
            "may I hire the van?",
            control.REVIEW_PROTOCOL_V3,
        ),
    ],
)
def test_scope_match_does_not_drop_another_question_or_a_qualifier(question, clause, protocol):
    request = control.prepare_source_review({**PUBLIC, "question": question}, protocol=protocol)
    reference = control.prepare_authored_reference(
        request,
        expected="yes",
        scope={"answer_mode": "permission", "question_excerpt": clause},
        approval_dependency="required",
    )
    review = {
        **assessment(request),
        "scope": {"answer_mode": "permission", "question_excerpt": question},
    }
    with pytest.raises(ValueError, match="authored control scope"):
        admit(request, review, reference)


def test_v4_no_requires_support_even_with_an_authored_no():
    request = control.prepare_source_review(
        {**PUBLIC, "scenario": "I am 19 and hold a valid permit."}
    )
    reference = scoped_reference(request, expected="no")
    review = {
        **assessment(request, signature="unreported", approval="unreported", answer="no"),
        "scope": reference["scope"],
    }
    assert not Draft202012Validator(request["response_schema"]).is_valid(review)
    with pytest.raises(ValueError, match="NO requires decisive negative support"):
        admit(request, review, reference)


@pytest.mark.parametrize("mode", ["fact", "approved_outcome"])
def test_v4_reported_no_requires_a_cited_negative_scenario_observation(mode):
    quote = "Staff confirmed they did not grant an override."
    request = control.prepare_source_review(
        {**PUBLIC, "question": "Has staff granted my age override?", "scenario": quote}
    )
    reference = scoped_reference(
        request,
        mode=mode,
        expected="no",
        approval_target="reported_event" if mode == "approved_outcome" else None,
    )
    observation = {
        "kind": "reported_nonoccurrence",
        "scenario_quote": quote,
        "reason": "Staff explicitly confirmed the override did not occur.",
        "evidence_ids": [cite(request, "scenario")],
    }
    review = {
        **assessment(request, signature="unreported", approval="refuted", answer="no"),
        "scope": reference["scope"],
        "negative_support": observation,
    }
    Draft202012Validator(request["response_schema"]).validate(review)
    frozen = admit(request, review, reference)
    assert frozen["assessment"]["negative_support"] == observation
    assert frozen["protocol"] == control.FREEZE_PROTOCOL_V4
    assert (
        control.prepare_control_prediction(frozen, trusted_sha256=frozen["request_sha256"])[
            "public"
        ]
        == request["public"]
    )

    observation["scenario_quote"] = "Staff denied all future requests."
    with pytest.raises(ValueError, match="verbatim quote"):
        admit(request, review, reference)
    observation["scenario_quote"] = quote
    observation["evidence_ids"] = [cite(request, "question")]
    with pytest.raises(ValueError, match="wrong public-input domain"):
        admit(request, review, reference)
    review["negative_support"] = {
        "kind": "refuted_requirement",
        "requirement_index": 2,
        "scenario_quote": quote,
        "reason": "No staff override.",
    }
    with pytest.raises(ValueError, match="requires explicit non-occurrence evidence"):
        admit(request, review, reference)


def test_v4_refuted_necessary_requirement_can_settle_no_with_other_open_facts():
    quote = "The manager explicitly declined to sign my authorization."
    request = control.prepare_source_review(
        {
            **PUBLIC,
            "scenario": f"I am 19 and hold a valid permit. {quote} Staff's decision is unknown.",
        }
    )
    reference = scoped_reference(request, expected="no")
    review = {
        **assessment(request, signature="refuted", approval="unreported", answer="no"),
        "scope": reference["scope"],
        "negative_support": {
            "kind": "refuted_requirement",
            "requirement_index": 1,
            "scenario_quote": quote,
            "reason": "The policy requires the refused signature for the only available override.",
        },
    }
    Draft202012Validator(request["response_schema"]).validate(review)
    assert admit(request, review, reference)["expected"] == "no"
    review["negative_support"]["requirement_index"] = 2
    with pytest.raises(ValueError, match="requires a refuted requirement"):
        admit(request, review, reference)
    review["negative_support"]["requirement_index"] = 3
    with pytest.raises(ValueError, match="unknown requirement"):
        admit(request, review, reference)
    review["negative_support"]["requirement_index"] = 1
    review["requirements"][1]["context_evidence_ids"] = [cite(request, "question")]
    with pytest.raises(ValueError, match="verbatim quote"):
        admit(request, review, reference)


def test_v4_cited_policy_prohibition_can_settle_a_policy_outcome():
    prohibition = "Staff must reject all van hire applications from people under 21."
    request = control.prepare_source_review(
        {
            **PUBLIC,
            "policy_text": prohibition,
            "question": "Will staff approve my application under this policy?",
            "scenario": "I am 19.",
        }
    )
    reference = scoped_reference(
        request,
        mode="approved_outcome",
        dependency="outside_target",
        expected="no",
        approval_target="policy_outcome",
    )
    review = {
        **assessment(request, answer="no"),
        "scope": reference["scope"].copy(),
        "approval_dependency": "outside_target",
        "requirements": [],
        "negative_support": {
            "kind": "policy_rule",
            "policy_quote": prohibition,
            "reason": "The reported age triggers mandatory rejection.",
            "policy_evidence_ids": [cite(request, "policy_text")],
            "context_evidence_ids": [cite(request, "scenario")],
        },
    }
    schema = Draft202012Validator(request["response_schema"])
    schema.validate(review)
    assert admit(request, review, reference)["expected"] == "no"
    review["negative_support"]["policy_quote"] = "Staff may approve applicants under 21."
    with pytest.raises(ValueError, match="must quote the cited policy rule"):
        admit(request, review, reference)
    review["scope"]["approval_target"] = "reported_event"
    with pytest.raises(ValueError, match="authored control scope"):
        admit(request, review, reference)
    del review["scope"]["approval_target"]
    assert not schema.is_valid(review)
    with pytest.raises(ValueError, match="approval target classification"):
        admit(request, review, reference)
    with pytest.raises(ValueError, match="approval target classification"):
        scoped_reference(request, mode="approved_outcome", expected="no")


@pytest.mark.parametrize("answer", ["yes", "abstain"])
def test_v4_reserves_negative_support_for_no(answer):
    request = control.prepare_source_review(PUBLIC)
    reference = scoped_reference(request, expected=answer)
    review = {
        **assessment(request, answer=answer),
        "scope": reference["scope"],
        "negative_support": {
            "kind": "reported_nonoccurrence",
            "scenario_quote": "Staff did not grant the override.",
            "reason": "An explicit denial would support NO.",
            "evidence_ids": [cite(request, "scenario")],
        },
    }
    assert not Draft202012Validator(request["response_schema"]).is_valid(review)
    with pytest.raises(ValueError, match="negative support is only allowed for NO"):
        admit(request, review, reference)
