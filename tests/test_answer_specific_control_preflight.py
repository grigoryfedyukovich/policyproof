"""Provider-free checks on source qualification of authored controls."""

import copy

import pytest
from jsonschema import Draft202012Validator

from bench import answer_specific_control_preflight as control
from bench import answer_specific_experiment_io as io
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


def admit(request, review, reference, **check):
    return control.freeze_scoped_control(
        request,
        raw(review),
        authored_reference=reference,
        trusted_reference_sha256=reference["request_sha256"],
        **check,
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
        {**PUBLIC, "scenario": "I am 19 and hold a valid permit."},
        protocol=control.REVIEW_PROTOCOL_V4,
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
        {**PUBLIC, "question": "Has staff granted my age override?", "scenario": quote},
        protocol=control.REVIEW_PROTOCOL_V4,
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
        },
        protocol=control.REVIEW_PROTOCOL_V4,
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
        },
        protocol=control.REVIEW_PROTOCOL_V4,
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
    request = control.prepare_source_review(PUBLIC, protocol=control.REVIEW_PROTOCOL_V4)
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


@pytest.fixture
def checked_no():
    quote = "The manager explicitly declined to sign my authorization."
    request = control.prepare_source_review(
        {
            **PUBLIC,
            "scenario": f"I am 19 and have a valid permit. {quote} Staff's decision is unknown.",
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
            "reason": "There is no signed authorization.",
        },
    }
    check_request = control.prepare_negative_support_check(
        request,
        raw(review),
        authored_reference=reference,
        trusted_reference_sha256=reference["request_sha256"],
    )
    reply = {
        "finding": "decisive_no",
        "reason": "The quoted statement refutes the signature required for the only override.",
        "evidence_ids": [cite(request, "policy_text"), cite(request, "scenario")],
    }
    return request, reference, review, check_request, reply


def test_v5_no_requires_a_blinded_check_and_replays_both_replies(checked_no):
    request, reference, review, check, reply = checked_no
    assert request["protocol"] == control.REVIEW_PROTOCOL_V5
    assert check["public"] == request["public"]
    assert check["negative_claim"]["support"] == {
        "kind": "refuted_requirement",
        "requirement": "the manager signature",
        "scenario_quote": review["negative_support"]["scenario_quote"],
        "policy_evidence_ids": [cite(request, "policy_text")],
        "context_evidence_ids": [cite(request, "scenario")],
    }
    assert review["reason"] not in raw(check).decode()
    assert review["negative_support"]["reason"] not in raw(check).decode()
    assert reference["request_sha256"] not in raw(check).decode()
    assert {"authored_reference", "expected", "requirements", "assessment"}.isdisjoint(check)
    Draft202012Validator.check_schema(check["response_schema"])
    Draft202012Validator(check["response_schema"]).validate(reply)
    with pytest.raises(ValueError, match="requires an independent negative support check"):
        admit(request, review, reference, freeze_protocol=control.FREEZE_PROTOCOL_V5)

    frozen = admit(
        request,
        review,
        reference,
        negative_check_raw=raw(reply),
        trusted_negative_check_sha256=check["request_sha256"],
        freeze_protocol=control.FREEZE_PROTOCOL_V5,
    )
    assert frozen["protocol"] == control.FREEZE_PROTOCOL_V5
    assert "receipt" not in frozen["negative_support_check"]
    assert bytes.fromhex(frozen["raw_hex"]) == raw(review)
    assert bytes.fromhex(frozen["negative_support_check"]["raw_hex"]) == raw(reply)
    assert control.prepare_control_prediction(
        frozen, trusted_sha256=frozen["request_sha256"]
    ) == qa.prepare_prediction(request["public"])

    tampered = copy.deepcopy(frozen)
    tampered["negative_support_check"]["assessment"]["reason"] = "Changed after collection."
    with pytest.raises(ValueError, match="control freeze changed"):
        control.prepare_control_prediction(tampered, trusted_sha256=frozen["request_sha256"])
    del tampered["negative_support_check"]
    with pytest.raises(ValueError, match="requires an independent negative support check"):
        control.prepare_control_prediction(tampered, trusted_sha256=frozen["request_sha256"])


@pytest.mark.parametrize(
    "finding", ["unreported_fact", "open_alternative", "scope_mismatch", "insufficient_support"]
)
def test_v5_dissent_blocks_no_even_with_authored_agreement(checked_no, finding):
    request, reference, review, check, reply = checked_no
    reply["finding"] = finding
    with pytest.raises(ValueError, match=f"independent check did not sustain NO: {finding}"):
        admit(
            request,
            review,
            reference,
            negative_check_raw=raw(reply),
            trusted_negative_check_sha256=check["request_sha256"],
            freeze_protocol=control.FREEZE_PROTOCOL_V5,
        )


def test_v5_check_is_bound_to_exact_source_bytes_and_claimed_evidence(checked_no):
    request, reference, review, check, reply = checked_no
    with pytest.raises(ValueError, match="does not match the registered request"):
        control.freeze_scoped_control(
            request,
            raw(review) + b"\n",
            authored_reference=reference,
            trusted_reference_sha256=reference["request_sha256"],
            negative_check_raw=raw(reply),
            trusted_negative_check_sha256=check["request_sha256"],
            freeze_protocol=control.FREEZE_PROTOCOL_V5,
        )
    for citation, error in [
        (cite(request, "policy_text"), "must cite the claimed negative evidence"),
        ("c999", "unknown or foreign citation"),
    ]:
        with pytest.raises(ValueError, match=error):
            admit(
                request,
                review,
                reference,
                negative_check_raw=raw({**reply, "evidence_ids": [citation]}),
                trusted_negative_check_sha256=check["request_sha256"],
                freeze_protocol=control.FREEZE_PROTOCOL_V5,
            )
    with pytest.raises(ValueError, match="Extra inputs"):
        admit(
            request,
            review,
            reference,
            negative_check_raw=raw({**reply, "other": "metadata"}),
            trusted_negative_check_sha256=check["request_sha256"],
            freeze_protocol=control.FREEZE_PROTOCOL_V5,
        )


def test_v5_check_must_cite_the_quoted_rule_instead_of_an_incidental_policy_block():
    prohibition = "The visitor hall is closed to all visitors after 6 p.m."
    request = control.prepare_source_review(
        {
            **PUBLIC,
            "policy_text": f"Visitors may ask staff about opening hours.\n\n{prohibition}",
            "question": "May I enter the visitor hall now?",
            "scenario": "I am a visitor. It is 7 p.m.",
        }
    )
    policy_ids = [
        item["citation_id"]
        for item in request["citation_catalog"]
        if item["source"] == "policy_text"
    ]
    assert len(policy_ids) == 2
    scenario_id = cite(request, "scenario")
    reference = scoped_reference(request, expected="no", dependency="outside_target")
    review = {
        **assessment(request, answer="no"),
        "scope": reference["scope"],
        "requirements": [],
        "approval_dependency": "outside_target",
        "negative_support": {
            "kind": "policy_rule",
            "policy_quote": prohibition,
            "reason": "The universal prohibition applies at the reported time.",
            "policy_evidence_ids": policy_ids,
            "context_evidence_ids": [scenario_id],
        },
    }
    check = control.prepare_negative_support_check(
        request,
        raw(review),
        authored_reference=reference,
        trusted_reference_sha256=reference["request_sha256"],
    )
    reply = {
        "finding": "decisive_no",
        "reason": "The hall is closed at the reported time and the rule covers all visitors.",
        "evidence_ids": [policy_ids[0], scenario_id],
    }
    with pytest.raises(ValueError, match="must cite the claimed negative evidence"):
        admit(
            request,
            review,
            reference,
            negative_check_raw=raw(reply),
            trusted_negative_check_sha256=check["request_sha256"],
            freeze_protocol=control.FREEZE_PROTOCOL_V5,
        )
    reply["evidence_ids"][0] = policy_ids[1]
    frozen = admit(
        request,
        review,
        reference,
        negative_check_raw=raw(reply),
        trusted_negative_check_sha256=check["request_sha256"],
        freeze_protocol=control.FREEZE_PROTOCOL_V5,
    )
    assert frozen["expected"] == "no"


@pytest.mark.parametrize("answer", ["yes", "abstain"])
def test_v5_nonnegative_source_qualification_has_no_check(answer):
    request = control.prepare_source_review(PUBLIC)
    reference = scoped_reference(request, expected=answer)
    review = {**assessment(request, answer=answer), "scope": reference["scope"]}
    frozen = admit(request, review, reference)
    assert "negative_support_check" not in frozen
    assert control.prepare_control_prediction(
        frozen, trusted_sha256=frozen["request_sha256"]
    ) == qa.prepare_prediction(request["public"])
    with pytest.raises(ValueError, match="requires a qualifying NO"):
        control.prepare_negative_support_check(
            request,
            raw(review),
            authored_reference=reference,
            trusted_reference_sha256=reference["request_sha256"],
        )
    with pytest.raises(ValueError, match="only allowed for V5 NO"):
        admit(request, review, reference, negative_check_raw=b"{}")
    with pytest.raises(ValueError, match="receipt is only allowed for V6 NO"):
        admit(request, review, reference, trusted_negative_check_receipt={})


def capture_check(tmp_path, check, reply):
    data = io._canonical(check)
    digest = io._digest(data)
    job = tmp_path / ("j-" + digest[:24])
    job.mkdir()
    (job / "request.json").write_bytes(data)
    return io.capture_reply(job, digest, reply)


def test_v6_no_requires_trusted_receipt_and_replays_it(checked_no, tmp_path):
    request, reference, review, check, reply = checked_no
    reply_bytes = raw(reply)
    check_inputs = {
        "negative_check_raw": reply_bytes,
        "trusted_negative_check_sha256": check["request_sha256"],
    }
    with pytest.raises(ValueError, match="requires the trusted negative support capture receipt"):
        admit(request, review, reference, **check_inputs)
    receipt = capture_check(tmp_path, check, reply_bytes)
    frozen = admit(
        request, review, reference, trusted_negative_check_receipt=receipt, **check_inputs
    )
    assert frozen["protocol"] == control.FREEZE_PROTOCOL_V6
    assert frozen["negative_support_check"]["receipt"] == receipt
    assert control.prepare_control_prediction(
        frozen, trusted_sha256=frozen["request_sha256"]
    ) == qa.prepare_prediction(request["public"])

    tampered = copy.deepcopy(frozen)
    tampered["negative_support_check"]["raw_hex"] = (reply_bytes + b"\n").hex()
    with pytest.raises(ValueError, match="capture receipt does not bind"):
        control.prepare_control_prediction(tampered, trusted_sha256=frozen["request_sha256"])
    del tampered["negative_support_check"]["receipt"]
    with pytest.raises(ValueError, match="requires the trusted negative support capture receipt"):
        control.prepare_control_prediction(tampered, trusted_sha256=frozen["request_sha256"])


def test_v6_rejects_swapped_checker_bytes_or_a_foreign_capture(checked_no, tmp_path):
    request, reference, review, check, reply = checked_no
    reply_bytes = raw(reply)
    receipt = capture_check(tmp_path, check, reply_bytes)
    other = control.prepare_source_review({**request["public"], "id": "c-" + "2" * 24})
    other_ref = scoped_reference(other, expected="no")
    other_check = control.prepare_negative_support_check(
        other,
        raw(review),
        authored_reference=other_ref,
        trusted_reference_sha256=other_ref["request_sha256"],
    )
    other_bytes = raw({**reply, "reason": "This response was captured for a different case."})
    other_receipt = capture_check(tmp_path, other_check, other_bytes)
    for supplied_bytes, supplied_receipt in [
        (other_bytes, receipt),
        (other_bytes, other_receipt),
    ]:
        with pytest.raises(ValueError, match="capture receipt does not bind"):
            admit(
                request,
                review,
                reference,
                negative_check_raw=supplied_bytes,
                trusted_negative_check_sha256=check["request_sha256"],
                trusted_negative_check_receipt=supplied_receipt,
            )
