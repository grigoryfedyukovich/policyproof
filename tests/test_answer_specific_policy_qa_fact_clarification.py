"""Capture and reply bindings for the opt-in factual clarification action."""

import pytest
from jsonschema import Draft202012Validator

from bench import answer_specific_policy_qa_v1 as qa
from tests.test_answer_specific_policy_qa_capture import capture
from tests.test_answer_specific_review import PUBLIC, cite, proposal, raw


@pytest.fixture
def missing_fact():
    request = qa.prepare_prediction(
        {
            **PUBLIC,
            "scenario": "I am currently a member.",
            "policy_text": (
                "Members may reserve the room. Suspended members may not reserve it.\n"
                "The room closes at 9pm."
            ),
        },
        protocol=qa.PREDICTION_PROTOCOL_V10,
    )
    rule = cite(request, "policy_text")
    context = cite(request, "question")
    clause = "Suspended members may not reserve it."
    body = proposal(request, answer="abstain")
    body["rationale"] = "I need to know whether you are currently suspended."
    body["uncertainties"] = [
        {
            "kind": "missing_fact",
            "description": "The scenario leaves current suspension status open.",
            "evidence_ids": [rule, context],
            "unresolved_exception_clause": clause,
        }
    ]
    body["fact_clarification"] = {
        "primitive_question": "Is your membership currently suspended?",
        "uncertainty_index": 0,
        "policy_clause": clause,
        "reason": "Membership is reported, and the suspension exception can change the result.",
        "policy_evidence_ids": [rule],
        "context_evidence_ids": [context],
        "completions": [
            {
                "value": True,
                "answer": "no",
                "derivation": "The suspension exception applies.",
                "compatibility_reason": "A member can be suspended.",
            },
            {
                "value": False,
                "answer": "yes",
                "derivation": "The reported membership permits reservation.",
                "compatibility_reason": "The scenario does not report suspension.",
            },
        ],
    }
    return request, body


@pytest.fixture
def initial(missing_fact, tmp_path):
    request, body = missing_fact
    Draft202012Validator(request["response_schema"]).validate(body)
    encoded = raw(body)
    receipt = capture(tmp_path, request, encoded)
    checked = qa.validate_prediction(request, encoded, trusted_prediction_receipt=receipt)
    assert checked["status"] == "valid", checked.get("error")
    assert checked["exception_blockers"] == ["u000"]
    return request, checked, {"trusted_prediction_receipt": receipt}


def scope_reply(request):
    judgment = {
        "target_alignment": "aligned",
        "support": "sufficient",
        "reason": "The suspension rule decides reservation on the reported membership.",
        "policy_evidence_ids": [cite(request, "policy_text")],
        "context_evidence_ids": [cite(request, "question")],
    }
    return {
        "question_excerpt": request["public"]["question"],
        "original_proposition": "The member may reserve this room.",
        **{
            part: dict(judgment)
            for part in ("clarification", "yes_branch", "no_branch", "followup")
        },
    }


@pytest.mark.parametrize(("reply", "expected"), [("no", "yes"), ("yes", "no")])
def test_one_case_fact_runs_through_prediction_and_reduction(initial, tmp_path, reply, expected):
    request, checked, trusted = initial
    outcome = qa.reduce_answers(request, checked, **trusted)
    assert outcome["reason"] == "fact_clarification_required"
    assert outcome["direct_prediction"] == outcome["challenged_prediction"] == "abstain"
    assert outcome["fact_clarification"] == {
        "question": "Is your membership currently suspended?",
        "answers": ["yes", "no", "unknown"],
    }

    followup = qa.prepare_fact_followup(request, checked, reply, **trusted)
    assert followup["protocol"] == qa.PREDICTION_PROTOCOL_V7
    assert followup["public"]["question"] == request["public"]["question"]
    assert followup["public"]["policy_text"] == request["public"]["policy_text"]
    assert followup["source_snapshot_identity"] == request["source_snapshot_identity"]
    assert followup["public"]["scenario"].endswith(f"User’s answer: {reply}.")

    body = proposal(followup, answer=expected)
    body["grounds"][1].update(
        claim=f"The user answered {reply} about their current suspension.",
        evidence_ids=[
            c["citation_id"]
            for c in followup["citation_catalog"]
            if c["source"] == "scenario" and "User’s answer" in c["quote"]
        ],
    )
    encoded = raw(body)
    receipt = capture(tmp_path, followup, encoded)
    continuation = {**trusted, "followup_raw": encoded, "trusted_followup_receipt": receipt}
    assert qa.reduce_fact_followup(request, checked, reply, **continuation) == {
        "answer": "abstain",
        "reason": "followup_scope_review_missing",
    }
    review_request = qa.prepare_fact_scope_review(request, checked, reply, **continuation)
    assert review_request["public"]["question"] == request["public"]["question"]
    assert review_request["public"]["scenario"] == request["public"]["scenario"]
    assert review_request["reported_reply"] == reply
    assert review_request["followup_request_sha256"] == followup["request_sha256"]
    reviewed = scope_reply(review_request)
    Draft202012Validator(review_request["response_schema"]).validate(reviewed)
    scope_raw = raw(reviewed)
    scope_receipt = capture(tmp_path, review_request, scope_raw)
    result = qa.reduce_fact_followup(
        request,
        checked,
        reply,
        scope_review_raw=scope_raw,
        trusted_scope_review_receipt=scope_receipt,
        **continuation,
    )
    assert result == {"answer": expected, "reason": "fact_clarified"}
    with pytest.raises(ValueError, match="does not bind"):
        qa.reduce_fact_followup(
            request,
            checked,
            reply,
            scope_review_raw=raw({**reviewed, "original_proposition": "Changed."}),
            trusted_scope_review_receipt=scope_receipt,
            **continuation,
        )
    with pytest.raises(ValueError, match="does not bind"):
        qa.reduce_fact_followup(
            request,
            checked,
            "no" if reply == "yes" else "yes",
            followup_raw=encoded,
            trusted_followup_receipt=receipt,
            **trusted,
        )


@pytest.mark.parametrize(
    ("part", "changes", "answer", "reason"),
    [
        (
            "clarification",
            {"target_alignment": "unresolved"},
            "abstain",
            "followup_scope_unconfirmed",
        ),
        ("yes_branch", {"target_alignment": "changed"}, "abstain", "followup_scope_unconfirmed"),
        ("no_branch", {"target_alignment": "changed"}, "abstain", "followup_scope_unconfirmed"),
        ("followup", {"target_alignment": "unresolved"}, "abstain", "followup_scope_unconfirmed"),
        ("yes_branch", {"support": "insufficient"}, "abstain", "followup_support_unconfirmed"),
        ("followup", {"support": "insufficient"}, "abstain", "followup_support_unconfirmed"),
        ("no_branch", {"support": "insufficient"}, "no", "fact_clarified"),
        ("clarification", {"support": "insufficient"}, "no", "fact_clarified"),
        (
            "followup",
            {"context_evidence_ids": ["c999"]},
            "abstain",
            "followup_scope_review_invalid",
        ),
    ],
)
def test_scope_and_support_have_separate_release_conditions(
    initial, tmp_path, part, changes, answer, reason
):
    request, checked, trusted = initial
    followup = qa.prepare_fact_followup(request, checked, "yes", **trusted)
    body = proposal(followup, answer="no")
    body["grounds"][1].update(
        claim="The member reports currently being suspended.",
        evidence_ids=[
            c["citation_id"] for c in followup["citation_catalog"] if "User’s answer" in c["quote"]
        ],
    )
    encoded = raw(body)
    continuation = {
        **trusted,
        "followup_raw": encoded,
        "trusted_followup_receipt": capture(tmp_path, followup, encoded),
    }
    review_request = qa.prepare_fact_scope_review(request, checked, "yes", **continuation)
    reviewed = scope_reply(review_request)
    reviewed[part].update(changes)
    scope_raw = raw(reviewed)
    scope_receipt = capture(tmp_path, review_request, scope_raw)
    assert qa.reduce_fact_followup(
        request,
        checked,
        "yes",
        scope_review_raw=scope_raw,
        trusted_scope_review_receipt=scope_receipt,
        **continuation,
    ) == {"answer": answer, "reason": reason}


def test_grant_payment_cannot_be_answered_by_eligibility_to_apply(missing_fact, tmp_path):
    _, body = missing_fact
    clause = "Former shareholders may apply for a grant."
    request = qa.prepare_prediction(
        {
            **PUBLIC,
            "question": "Will the trust pay me the grant?",
            "scenario": "I ran the dissolved company and would like to claim its remaining assets.",
            "policy_text": f"{clause}\nThe trust decides awards at its discretion.",
        },
        protocol=qa.PREDICTION_PROTOCOL_V10,
    )
    rule, question = cite(request, "policy_text"), cite(request, "question")
    body.update(
        interpretation={
            "mode": "approved_outcome",
            "scope": "Grant payment.",
            "yes_means": "The trust will pay the grant.",
        },
        grounds=[{"kind": "source_rule", "claim": clause, "evidence_ids": [rule]}],
        uncertainties=[
            {
                "kind": "missing_fact",
                "description": "Former shareholding is unknown.",
                "evidence_ids": [rule, question],
            }
        ],
    )
    body["fact_clarification"].update(
        primitive_question="Were you a shareholder in the company?",
        policy_clause=clause,
        reason="Shareholding governs whether the user can apply.",
        policy_evidence_ids=[rule],
        context_evidence_ids=[question],
    )
    body["fact_clarification"]["completions"] = [
        {
            "value": value,
            "answer": answer,
            "derivation": "Only a former shareholder may apply.",
            "compatibility_reason": "Running the company leaves shareholding open.",
        }
        for value, answer in ((True, "yes"), (False, "no"))
    ]
    encoded = raw(body)
    trusted = {"trusted_prediction_receipt": capture(tmp_path, request, encoded)}
    checked = qa.validate_prediction(request, encoded, **trusted)
    assert checked["status"] == "valid"
    followup = qa.prepare_fact_followup(request, checked, "yes", **trusted)
    altered = proposal(followup)
    altered["interpretation"].update(
        yes_means="I am allowed to apply for the grant.", scope="Application permission."
    )
    altered["rationale"] = "A former shareholder may apply. Payment is discretionary."
    altered["grounds"][0]["claim"] = clause
    altered["grounds"][1].update(
        claim="The user confirmed former shareholding.",
        evidence_ids=[
            c["citation_id"] for c in followup["citation_catalog"] if "User’s answer" in c["quote"]
        ],
    )
    captured = raw(altered)
    continuation = {
        **trusted,
        "followup_raw": captured,
        "trusted_followup_receipt": capture(tmp_path, followup, captured),
    }
    assert qa.prepare_fact_scope_review(request, checked, "yes", **continuation) is None
    assert qa.reduce_fact_followup(request, checked, "yes", **continuation) == {
        "answer": "abstain",
        "reason": "followup_modality_changed",
    }


def test_unknown_reply_does_not_create_a_request_or_commitment(initial):
    request, checked, trusted = initial
    assert qa.prepare_fact_followup(request, checked, "unknown", **trusted) is None
    assert qa.reduce_fact_followup(request, checked, "unknown", **trusted) == {
        "answer": "abstain",
        "reason": "fact_unresolved",
    }
    assert qa.reduce_fact_followup(request, checked, "yes", **trusted)["answer"] == "abstain"
    with pytest.raises(ValueError, match="yes, no or unknown"):
        qa.prepare_fact_followup(request, checked, "not sure, probably", **trusted)
    with pytest.raises(ValueError, match="require a definite reply"):
        qa.reduce_fact_followup(request, checked, "unknown", followup_raw=b"{}", **trusted)


@pytest.mark.parametrize(
    ("reply_answer", "reason"),
    [
        ("yes", "followup_disagrees"),
        ("no", "followup_missing_support"),
        ("abstain", "followup_abstain"),
        (None, "followup_invalid"),
    ],
)
def test_followup_needs_agreement_and_fresh_decisive_evidence(
    initial, tmp_path, reply_answer, reason
):
    request, checked, trusted = initial
    followup = qa.prepare_fact_followup(request, checked, "yes", **trusted)
    encoded = raw(proposal(followup, answer=reply_answer)) if reply_answer else b"malformed"
    receipt = capture(tmp_path, followup, encoded)
    assert qa.reduce_fact_followup(
        request, checked, "yes", followup_raw=encoded, trusted_followup_receipt=receipt, **trusted
    ) == {"answer": "abstain", "reason": reason}


def test_followup_cannot_substitute_an_unrelated_clause(missing_fact, tmp_path):
    request, body = missing_fact
    body["fact_clarification"]["policy_evidence_ids"].append(
        next(
            c["citation_id"]
            for c in request["citation_catalog"]
            if c["quote"] == "The room closes at 9pm."
        )
    )
    initial_raw = raw(body)
    trusted = {"trusted_prediction_receipt": capture(tmp_path, request, initial_raw)}
    initial = qa.validate_prediction(request, initial_raw, **trusted)
    followup = qa.prepare_fact_followup(request, initial, "yes", **trusted)
    answer = proposal(followup, answer="no")
    answer["grounds"][0].update(
        claim="The room closes at 9pm.",
        evidence_ids=[
            c["citation_id"]
            for c in followup["citation_catalog"]
            if c["quote"] == "The room closes at 9pm."
        ],
    )
    answer["grounds"][1].update(
        claim="The user confirmed that their membership is suspended.",
        evidence_ids=[
            c["citation_id"] for c in followup["citation_catalog"] if "User’s answer" in c["quote"]
        ],
    )
    encoded = raw(answer)
    receipt = capture(tmp_path, followup, encoded)
    assert qa.reduce_fact_followup(
        request, initial, "yes", followup_raw=encoded, trusted_followup_receipt=receipt, **trusted
    ) == {"answer": "abstain", "reason": "followup_missing_support"}


@pytest.mark.parametrize(
    ("defect", "error"),
    [
        ("wrong_link", "only unresolved dependency"),
        ("two_missing_facts", "only unresolved dependency"),
        ("missing_rule", "only unresolved dependency"),
        ("same_consequences", "opposite fact values and answer consequences"),
        ("uncited_clause", "quote a cited operative clause"),
        ("original_question", "cannot repeat the original question"),
        ("two_questions", "primitive_question"),
        ("binary", "requires an abstention"),
    ],
)
def test_unqualified_actions_are_unavailable(missing_fact, tmp_path, defect, error):
    request, body = missing_fact
    action = body["fact_clarification"]
    if defect == "wrong_link":
        action["uncertainty_index"] = 1
    elif defect in {"two_missing_facts", "missing_rule"}:
        body["uncertainties"].append(
            {
                "kind": "missing_fact" if defect == "two_missing_facts" else "missing_source",
                "description": "A separate dependency remains.",
                "evidence_ids": [cite(request, "question")],
            }
        )
    elif defect == "same_consequences":
        action["completions"][1]["answer"] = action["completions"][0]["answer"]
    elif defect == "uncited_clause":
        action["policy_clause"] = "Suspended members may reserve it."
    elif defect == "original_question":
        action["primitive_question"] = request["public"]["question"]
    elif defect == "two_questions":
        action["primitive_question"] += " Is the room empty?"
    elif defect == "binary":
        body["answer"] = "yes"
        body["interpretation"]["mode"] = "permission"
        body["decisive_ground_indices"] = [0]
        assert not Draft202012Validator(request["response_schema"]).is_valid(body)
    encoded = raw(body)
    trusted = {"trusted_prediction_receipt": capture(tmp_path, request, encoded)}
    checked = qa.validate_prediction(request, encoded, **trusted)
    assert checked["status"] == "invalid"
    assert error in checked["error"]
    assert "fact_clarification" not in qa.reduce_answers(request, checked, **trusted)
    with pytest.raises(ValueError, match="requires a validated factual clarification"):
        qa.prepare_fact_followup(request, checked, "unknown", **trusted)
