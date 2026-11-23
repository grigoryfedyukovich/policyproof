"""Revalidate the captured polarity against separately scoped source replies."""

import subprocess
from dataclasses import replace
from datetime import date

import pytest

from bench import answer_specific_cfr_selection as cfr
from bench import answer_specific_challenge_v31 as atomic
from bench import answer_specific_experiment_io as io
from bench import answer_specific_policy_qa_v1 as qa
from bench import answer_specific_prediction_recovery as native
from bench import answer_specific_record_answer as records
from bench import answer_specific_review_v3 as v3
from bench import answer_specific_source_audit as source
from bench import answer_specific_v3_corroboration as corroboration
from bench import answer_specific_v3_veto_confirmation as veto
from tests.test_answer_specific_policy_qa_v1 import prediction
from tests.test_answer_specific_prediction_recovery import START, forbid_dispatch
from tests.test_answer_specific_review_v3 import PUBLIC, cite, proposal_value
from tests.test_answer_specific_v3_first_attempt import prepare_slot

CASE = {**PUBLIC, "id": "c-" + "0" * 24}


def first(answer="yes"):
    request = v3.prepare_proposal(CASE)
    request_bytes = io._canonical(request)
    raw = io._canonical(proposal_value(request, answer=answer))
    return request_bytes, raw, io._capture_receipt(io._digest(request_bytes), raw)


def review(index, *, answer="yes", scope="full_question", evidence_source="policy_text", **changes):
    request = source.prepare_source_review({**CASE, "id": f"c-{index:024x}", **changes})
    evidence_ids = (cite(request, evidence_source),)
    request_bytes = io._canonical(request)
    reply = io._canonical({
        "answer": answer,
        "basis": "decisive",
        "yes_means": "The member is permitted to reserve the room under the stated facts.",
        "reason": "The reported membership satisfies the cited rule.",
        "evidence_ids": evidence_ids,
    })
    receipt = io._capture_receipt(io._digest(request_bytes), reply)
    assessment = source.ScopeAssessment(
        request_sha256=receipt["request_sha256"], raw_sha256=receipt["raw_sha256"],
        scope=scope, reason="This citation was checked against the literal scope.", evidence_ids=evidence_ids,
    )
    return source.SourceReviewCapture(request_bytes, reply, receipt), assessment


def qualify(first_reply, one, two):
    return corroboration.corroborate_proposal(
        *first_reply, reviews=(one[0], two[0]), assessments=[one[1], two[1]]
    )


@pytest.mark.parametrize("answer", ["yes", "no"])
def test_exact_whole_question_corroboration_keeps_original_polarity(answer):
    result = qualify(first(answer), review(1, answer=answer), review(2, answer=answer))
    assert (result["answer"], result["reason"]) == (answer, "source_corroborated")
    assert len(result["source_reviews"]) == 2


def test_binary_cannot_be_replaced_or_promoted_from_an_abstention():
    no = review(1, answer="no"), review(2, answer="no")
    result = qualify(first(), *no)
    assert (result["answer"], result["reason"]) == ("abstain", "source_disagrees")
    assert qualify(first("abstain"), *no)["reason"] == "proposal_abstained"


def test_partial_or_incomplete_agreement_leaves_the_original_hold():
    one, two = review(1), review(2, scope="conditional_subanswer")
    assert qualify(first(), one, two)["reason"] == "source_scope_unresolved"
    assert corroboration.corroborate_proposal(
        *first(), reviews=(one[0], None), assessments=(one[1],)
    )["source_classification"] == "failure"


def test_scope_notes_must_cite_an_operative_policy_passage():
    one, two = review(1), review(2, evidence_source="question")
    result = qualify(first(), one, two)
    assert (result["answer"], result["reason"]) == ("abstain", "policy_evidence_unverified")


def test_foreign_case_and_repeated_review_are_rejected():
    one = review(1)
    with pytest.raises(ValueError, match="changed the original question"):
        qualify(first(), one, review(2, scenario="I was suspended."))
    with pytest.raises(ValueError, match="distinct captures"):
        corroboration.corroborate_proposal(
            *first(), reviews=(one[0], one[0]), assessments=[one[1]]
        )
    with pytest.raises(ValueError, match="separate review identity"):
        qualify(first(), one, review(0))


def test_exact_capture_bytes_are_required_on_both_sides():
    one, two = review(1), review(2)
    proposal_request, reply, receipt = first()
    with pytest.raises(ValueError, match="does not bind"):
        qualify((proposal_request, reply + b"\n", receipt), one, two)
    foreign = replace(two[0], raw_reply=two[0].raw_reply + b"\n")
    with pytest.raises(ValueError, match="does not bind"):
        qualify(first(), one, (foreign, two[1]))


@pytest.mark.parametrize(("confirmed", "expected"), [("yes", "yes"), ("no", "no"), (None, "abstain")])
def test_cfr_binary_replacement_requires_augmented_whole_question_support(confirmed, expected):
    expanded = {**CASE, "policy_text": CASE["policy_text"] + "\n\nThe member has an additional condition."}
    supplement = cfr.SelectedPolicy(expanded, "a" * 64, ("100.2",), ())

    def capture(request, answer):
        packet = io._canonical(request)
        raw = bytes.fromhex(prediction(request, answer=answer)["raw_hex"])
        return source.SourceReviewCapture(packet, raw, io._capture_receipt(io._digest(packet), raw))

    direct = capture(qa.prepare_prediction(CASE, protocol=qa.PREDICTION_PROTOCOL), "yes")
    selected = capture(cfr.prepare_compact_supplement_prediction(supplement), "no")
    captures, notes = (None, None), ()
    if confirmed is not None:
        one, two = (review(i, answer=confirmed, policy_text=expanded["policy_text"]) for i in (1, 2))
        captures, notes = (one[0], two[0]), (one[1], two[1])
    result = corroboration.resolve_cfr_supplement(
        direct, selected, supplement, reviews=captures, assessments=notes
    )
    assert (result["direct"], result["selected"], result["answer"]) == ("yes", "no", expected)


def guarded(answer="yes", *, issue=False):
    request, raw, receipt = first(answer)
    decoded = qa._strict(request)
    challenge = atomic.prepare_challenge(decoded, v3.validate_proposal(decoded, raw))
    issues = [{
        "issue_id": "i1",
        "severity": "defect",
        "kind": "source_mismatch",
        "affected_component_ids": ["target"],
        "reason": "The candidate changed the scope.",
        "evidence_ids": [cite(challenge, "question")],
    }] if issue else []
    reply = io._canonical({"issues": issues, "uncertainty_assessments": {}})
    challenge_bytes = io._canonical(challenge)
    return corroboration.GuardedProposalCapture(
        request, raw, receipt, challenge_bytes, reply,
        io._capture_receipt(io._digest(challenge_bytes), reply),
    )


def modal_hold(public=CASE):
    request = v3.prepare_proposal(public)
    request_bytes = io._canonical(request)
    proposal = io._canonical(proposal_value(request))
    receipt = io._capture_receipt(io._digest(request_bytes), proposal)
    challenge = v3.prepare_challenge(
        request, v3.validate_proposal(request, proposal), protocol=v3.MODALITY_PROTOCOL
    )
    reply = io._canonical({"scope_check": {
        "original_target": "The actual reservation.",
        "decision": "narrowed",
        "reason": "The reviewer suspects an unresolved requirement.",
        "evidence_ids": [cite(challenge, "question"), cite(challenge, "policy_text")],
        "scope_difference": "Whether the questioner has a qualifying membership.",
        "modality": "other",
    }})
    packet = io._canonical(challenge)
    return corroboration.GuardedProposalCapture(
        request_bytes, proposal, receipt, packet, reply, io._capture_receipt(io._digest(packet), reply)
    )


def veto_note(challenge, independent, verdict):
    return veto.VetoAssessment(
        challenge_request_sha256=challenge.challenge_receipt["request_sha256"],
        challenge_raw_sha256=challenge.challenge_receipt["raw_sha256"],
        source_request_sha256=independent.trusted_receipt["request_sha256"],
        source_raw_sha256=independent.trusted_receipt["raw_sha256"],
        verdict=verdict,
        reason="Both first responses were checked against the original question.",
        evidence_ids=(cite(qa._strict(independent.request_bytes), "policy_text"),),
    )


def test_blind_whole_question_support_can_rebut_a_bound_modality_veto():
    challenge = modal_hold()
    independent, _ = review(1)
    note = veto_note(challenge, independent, "supports_candidate")
    assert veto.confirm_veto(challenge)["reason"] == "source_review_unavailable"
    assert veto.confirm_veto(challenge, independent=independent)["reason"] == "dependency_unresolved"
    checked = veto.confirm_veto(challenge, independent=independent, assessment=note)
    assert (checked["answer"], checked["reason"]) == ("yes", "veto_rebutted")
    assert checked["original_decision"]["empirical_answer"] == "abstain"


def test_corroborated_veto_keeps_parent_on_hold_and_requires_matching_captures():
    challenge = modal_hold()
    independent, _ = review(1)
    reply = {**qa._strict(independent.raw_reply), "answer": "abstain", "basis": "missing_fact"}
    raw = io._canonical(reply)
    independent = replace(
        independent,
        raw_reply=raw,
        trusted_receipt=io._capture_receipt(io._digest(independent.request_bytes), raw),
    )
    note = veto_note(challenge, independent, "same_dependency")
    checked = veto.confirm_veto(challenge, independent=independent, assessment=note)
    assert (checked["answer"], checked["reason"]) == ("abstain", "veto_confirmed")
    with pytest.raises(ValueError, match="different first captures"):
        veto.confirm_veto(challenge, independent=independent, assessment=note.model_copy(update={
            "challenge_raw_sha256": "a" * 64,
        }))
    with pytest.raises(ValueError, match="independently support the original polarity"):
        veto.confirm_veto(challenge, independent=independent, assessment=note.model_copy(update={
            "verdict": "supports_candidate",
        }))


def test_veto_confirmation_rejects_changed_source_and_unshared_operative_citation():
    policy = CASE["policy_text"] + "\n\nReservations are recorded in the office."
    challenge = modal_hold({**CASE, "policy_text": policy})
    changed, _ = review(1, policy_text=CASE["policy_text"] + " A different policy.")
    with pytest.raises(ValueError, match="exact original case"):
        veto.confirm_veto(challenge, independent=changed)

    independent, _ = review(1, answer="no", policy_text=policy)
    packet = qa._strict(independent.request_bytes)
    reply = qa._strict(independent.raw_reply)
    reply["evidence_ids"] = [
        cite(packet, "question"),
        next(e["citation_id"] for e in packet["citation_catalog"]
             if e["source"] == "policy_text" and e["citation_id"] != cite(packet, "policy_text")),
    ]
    raw = io._canonical(reply)
    independent = replace(
        independent,
        raw_reply=raw,
        trusted_receipt=io._capture_receipt(io._digest(independent.request_bytes), raw),
    )
    note = veto_note(challenge, independent, "same_dependency").model_copy(update={
        "evidence_ids": tuple(reply["evidence_ids"][1:]),
    })
    with pytest.raises(ValueError, match="also be cited"):
        veto.confirm_veto(challenge, independent=independent, assessment=note)


def timeout(index=2, *, event="turn.started", error="request_timeout", **changes):
    request = source.prepare_source_review({**CASE, "id": f"c-{index:024x}", **changes})
    raw = io._canonical(request)
    events = io._canonical({"type": "thread.started"}) + b"\n" + io._canonical({"type": event})
    terminal = io._canonical({
        "status": "failure",
        "error": error,
        "accepted_transport": False,
        "quota": False,
        "tool_activity": [],
        "exit_code": None,
        "event_sha256": io._digest(events),
    })
    return corroboration.SourceReviewTimeout(
        raw, terminal, events, io._digest(raw), io._digest(terminal)
    )


def source_answer(one, two=None, *, captured=None, missing=None):
    valid = [item for item in (one, two) if item is not None]
    return corroboration.qualify_source_answer(
        source.PublicCase.model_validate(CASE),
        reviews=(one[0] if one else None, two[0] if two else None),
        assessments=[item[1] for item in valid],
        guarded=captured,
        timeout=missing,
    )


def test_whole_source_answer_can_stand_without_a_captured_proposal():
    value = source_answer(review(1, answer="no"), review(2, answer="no"))
    assert (value["answer"], value["reason"]) == ("no", "source_consensus")
    assert value["public_sha256"] == io._digest(io._canonical(CASE))


@pytest.mark.parametrize("answer", ["yes", "no"])
def test_one_whole_source_and_retained_exact_guard_cover_a_native_timeout(answer):
    timeout_proof = timeout()
    value = source_answer(
        review(1, answer=answer), captured=guarded(answer), missing=timeout_proof
    )
    assert (value["answer"], value["reason"]) == (answer, "one_source_and_bound_challenge")
    assert value["source_timeout_terminal_sha256"] == timeout_proof.terminal_sha256


def test_whole_review_and_guard_cannot_substitute_for_a_completed_disagreement():
    value = source_answer(
        review(1), review(2, answer="no"), captured=guarded(), missing=timeout(3)
    )
    assert value["answer"] == "abstain" and value["source_classification"] == "split"


def test_one_source_cannot_fill_a_scope_failure_or_recover_an_adverse_guard():
    good = review(1)
    assert source_answer(good, captured=guarded())["answer"] == "abstain"
    assert source_answer(
        review(1, scope="conditional_subanswer"), captured=guarded(), missing=timeout()
    )["answer"] == "abstain"
    assert source_answer(
        good, captured=guarded(issue=True), missing=timeout()
    )["reason"] == "guarded_answer_unconfirmed"
    assert source_answer(
        good, captured=guarded("no"), missing=timeout()
    )["reason"] == "guarded_answer_unconfirmed"


def test_only_an_exact_response_free_source_timeout_qualifies_for_fallback():
    for failure in (timeout(event="item.completed"), timeout(error="invalid source reply")):
        assert source_answer(
            review(1), captured=guarded(), missing=failure
        )["reason"] == "source_failure_unqualified"
    for foreign in (timeout(1), timeout(scenario="I was suspended.")):
        with pytest.raises(ValueError, match="distinct source review"):
            source_answer(review(1), captured=guarded(), missing=foreign)
    proof = timeout()
    with pytest.raises(ValueError, match="terminal pin"):
        source_answer(
            review(1), captured=guarded(), missing=replace(proof, event_bytes=b"")
        )


def test_a_rehashed_challenge_for_another_parent_cannot_confirm_the_guard():
    old = guarded()
    opposite = guarded("no")
    swapped = replace(
        old,
        challenge_request=opposite.challenge_request,
        challenge_reply=opposite.challenge_reply,
        challenge_receipt=opposite.challenge_receipt,
    )
    with pytest.raises(ValueError, match="exact guarded proposal"):
        source_answer(review(1), captured=swapped, missing=timeout())


@pytest.mark.parametrize(
    ("first_answer", "expected", "first_state"),
    [
        ("abstain", "no", "abstain"),
        ("timeout", "no", "response_free_timeout"),
        ("no", "abstain", "no"),
        ("invalid", "abstain", "failure"),
    ],
)
def test_source_rescue_uses_the_exact_closed_first_attempt(
    tmp_path, monkeypatch, first_answer, expected, first_state
):
    request = v3.prepare_proposal(CASE)
    initial = first_answer if first_answer in {"no", "abstain"} else "abstain"
    response = io._canonical(proposal_value(request, answer=initial))
    if first_answer == "invalid":
        response = b'{"answer":"no",' + response[1:]
    args, argv = prepare_slot(tmp_path, "5", request, response)
    job = native.PredictionJob(*args)

    def time_out(*args, **kwargs):
        raise subprocess.TimeoutExpired(argv, 10, output=START)

    with monkeypatch.context() as patch:
        if first_answer == "timeout":
            patch.setattr(native.subprocess, "run", time_out)
        outcome = native.resume_first_attempt_batch(
            [job], argv=argv, cwd=tmp_path, timeout_seconds=10, stage="proposal-v3"
        )["slots"][job.original.name]

    sealed = native.RecoveryJob(*args, outcome["terminal_sha256"])
    one, two = review(1, answer="no"), review(2, answer="no")
    before = {path.name: path.read_bytes() for path in job.original.iterdir()}
    monkeypatch.setattr(native.subprocess, "run", forbid_dispatch)
    result = corroboration.recover_proposal_from_sources(
        sealed, reviews=(one[0], two[0]), assessments=(one[1], two[1])
    )
    assert (result["answer"], result["first_state"]) == (expected, first_state)
    assert result["proposal_terminal_sha256"] == outcome["terminal_sha256"]
    assert {path.name: path.read_bytes() for path in job.original.iterdir()} == before
    if expected == "no":
        scoped = two[1].model_copy(update={"scope": "conditional_subanswer"})
        held = corroboration.recover_proposal_from_sources(
            sealed, reviews=(one[0], two[0]), assessments=(one[1], scoped)
        )
        assert held["answer"] == "abstain" and held["reason"] == "source_scope_unresolved"
    with pytest.raises(ValueError, match="frozen bytes changed"):
        corroboration.recover_proposal_from_sources(
            replace(sealed, terminal_sha256="0" * 64),
            reviews=(one[0], two[0]),
            assessments=(one[1], two[1]),
        )


def test_recovery_releases_only_when_both_reviews_use_the_dated_rule(tmp_path):
    request = v3.prepare_proposal(CASE)
    response = io._canonical(proposal_value(request, answer="abstain"))
    args, argv = prepare_slot(tmp_path, "7", request, response)
    job = native.PredictionJob(*args)
    outcome = native.resume_first_attempt_batch(
        [job], argv=argv, cwd=tmp_path, timeout_seconds=10, stage="proposal-v3"
    )["slots"][job.original.name]
    sealed = native.RecoveryJob(*args, outcome["terminal_sha256"])
    text = b"Registered members are expressly allowed to reserve the room."
    day = date(2025, 1, 1)
    edition = records.DatedPolicyText(
        records.DatedSourceText("Reservation Supplement", day, text, io._digest(text), ((0, len(text)),)),
        day,
    )
    augmented, pin = records.prepare_dated_policy_case(CASE, operative_on=day, rules=(edition,))

    def reviewer(index, quote):
        request = source.prepare_source_review({**augmented, "id": f"c-{index:024x}"})
        packet = io._canonical(request)
        evidence = next(x["citation_id"] for x in request["citation_catalog"] if x["quote"] == quote)
        raw = io._canonical({"answer": "yes", "basis": "decisive", "yes_means": "I may reserve the room.",
                            "reason": "The named rule permits this reservation.", "evidence_ids": [evidence]})
        receipt = io._capture_receipt(io._digest(packet), raw)
        return source.SourceReviewCapture(packet, raw, receipt), source.ScopeAssessment(
            request_sha256=receipt["request_sha256"], raw_sha256=receipt["raw_sha256"],
            scope="full_question", reason="The cited source settles the named reservation.",
            evidence_ids=(evidence,),
        )

    one, two = reviewer(1, text.decode()), reviewer(2, text.decode())
    result = corroboration.recover_proposal_from_sources(
        sealed, reviews=(one[0], two[0]), assessments=(one[1], two[1]),
        operative_on=day, rules=(edition,),
    )
    assert (result["answer"], result["first_state"], result["supplement_sha256"]) == ("yes", "abstain", pin)
    header = reviewer(2, "Policy applicable on 2025-01-01")
    held = corroboration.recover_proposal_from_sources(
        sealed, reviews=(one[0], header[0]), assessments=(one[1], header[1]),
        operative_on=day, rules=(edition,),
    )
    assert (held["answer"], held["reason"]) == ("abstain", "supplemental_policy_support_unverified")
