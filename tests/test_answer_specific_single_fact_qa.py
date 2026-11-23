"""Exercise the one-fact dialogue with its actual capture and replay paths."""

import subprocess
from pathlib import Path

import pytest

from bench import answer_specific_experiment_io as io
from bench import answer_specific_policy_qa_v1 as qa
from bench import answer_specific_prediction_recovery as runner
from bench import answer_specific_record_qa_v1 as record_qa
from tests.test_answer_specific_policy_qa_fact_clarification import missing_fact as missing_fact
from tests.test_answer_specific_policy_qa_fact_clarification import scope_reply
from tests.test_answer_specific_policy_qa_one_sided_fact import one_sided_prediction
from tests.test_answer_specific_policy_qa_provisional_fact import provisional as provisional
from tests.test_answer_specific_prediction_recovery import START, forbid_dispatch, stream
from tests.test_answer_specific_review import cite, proposal, raw


@pytest.fixture
def registered_case(request, tmp_path, missing_fact):
    protocol = getattr(request, "param", record_qa.SINGLE_FACT_PROTOCOL)
    old_request, prediction = missing_fact
    public = {**old_request["public"], "id": "c-" + "a" * 24}
    request = qa.prepare_prediction(
        public, protocol=qa.PREDICTION_PROTOCOL_V17, source_snapshot_identity="snapshot-v1"
    )
    root, cwd = tmp_path / "run", tmp_path / "empty"
    root.mkdir()
    cwd.mkdir()
    argv = ["single-fact-test-provider"]
    digest = record_qa.register(
        root,
        request["public"],
        argv=argv,
        cwd=cwd,
        timeout_seconds=10,
        protocol=protocol,
        source_snapshot_identity=request["source_snapshot_identity"],
    )
    return root, digest, argv, request, prediction


def submit(waiting, answer, **fields):
    body = {"request_sha256": waiting["request_sha256"], "answer": answer, **fields}
    return io.capture_reply(Path(waiting["reply_directory"]), waiting["request_sha256"], raw(body))


def case_record():
    quote = "Current membership status: suspended."
    return {
        "origin": "case_record",
        "attested_by": "case reviewer",
        "record": {
            "record_id": "membership ledger row 72",
            "text": f"Member 72.\n{quote}",
            "start": len("Member 72.\n"),
            "quote": quote,
        },
    }


@pytest.mark.parametrize(
    "registered_case",
    [record_qa.SINGLE_FACT_PROTOCOL, record_qa.SINGLE_FACT_PROTOCOL_V2],
    indirect=True,
)
@pytest.mark.parametrize(
    ("reply", "expected", "origin"),
    [("yes", "no", "case_record"), ("no", "yes", "questioner_report")],
)
def test_sealed_reply_resumes_original_question_and_replays(
    registered_case, monkeypatch, reply, expected, origin
):
    root, digest, argv, request, prediction = registered_case
    encoded_initial = raw(prediction)
    initial = record_qa.PREDICTION_PREFIX + io._canonical(request)
    primitive = prediction["fact_clarification"]["primitive_question"]
    launches = []
    receipt = None

    def model(command, *, input, **kwargs):
        assert command == argv and input not in launches
        launches.append(input)
        if input == initial:
            body = prediction
        elif input.startswith(record_qa.PREDICTION_PREFIX):
            followup = qa._strict(input.removeprefix(record_qa.PREDICTION_PREFIX))
            assert followup["protocol"] == qa.FACT_FOLLOWUP_PREDICTION_PROTOCOL
            assert followup["public"]["question"] == request["public"]["question"]
            assert followup["public"]["policy_text"] == request["public"]["policy_text"]
            assert followup["source_snapshot_identity"] == request["source_snapshot_identity"]
            assert followup["public"]["scenario"] == (
                f"{request['public']['scenario']}\n\n"
                f"Clarification: “{primitive}” User’s answer: {reply}."
            )
            body = proposal(followup, answer=expected)
            body["grounds"][1].update(
                claim=f"The questioner is a member and answered {reply} about suspension.",
                evidence_ids=[
                    entry["citation_id"]
                    for entry in followup["citation_catalog"]
                    if entry["source"] == "scenario" and "User’s answer" in entry["quote"]
                ],
            )
        else:
            assert input.startswith(record_qa.REVIEW_PREFIX)
            review = qa._strict(input.removeprefix(record_qa.REVIEW_PREFIX))
            assert review["reported_reply"] == reply
            assert review["resumed_prediction"]["answer"] == expected
            body = scope_reply(review)
            body["original_proposition"] = prediction["interpretation"]["yes_means"]
            if review["protocol"] == qa.FACT_SCOPE_REVIEW_PROTOCOL_V9:
                assert review["attested_reply_receipt_sha256"] == io._digest(io._canonical(receipt))
                body["original_scope"] = prediction["interpretation"]["scope"]
                body["original_mode"] = prediction["interpretation"]["mode"]
        return subprocess.CompletedProcess(command, 0, stream(raw(body)), b"")

    monkeypatch.setattr(runner.subprocess, "run", model)
    waiting = record_qa.resume(root, registration_sha256=digest)
    assert waiting["status"] == "waiting_for_reply"
    assert waiting["request"]["protocol"] == record_qa.SINGLE_FACT_REPLY_PROTOCOL
    assert waiting["request"]["parent"] == io._digest(
        io._canonical([request["request_sha256"], io._digest(encoded_initial)])
    )
    assert waiting["request"]["question"] == primitive
    assert record_qa.resume(root, registration_sha256=digest) == waiting
    assert launches == [initial]

    attestation = (
        case_record()
        if origin == "case_record"
        else {"origin": "questioner_report", "attested_by": "questioner"}
    )
    receipt = submit(waiting, reply, attestation=attestation)
    with pytest.raises(FileExistsError):
        submit(waiting, "unknown")
    pending = record_qa.resume(root, registration_sha256=digest, dispatch=False)
    assert pending["status"] == "pending" and pending["stage"] == "followup"
    assert launches == [initial]

    result = record_qa.resume(root, registration_sha256=digest)
    assert result["outcome"] == {"answer": expected, "reason": "fact_clarified"}
    assert result["stages"]["reply"] == {"capture_receipt": receipt, "origin": origin}
    assert set(result["stages"]) == {"initial", "reply", "followup", "scope"}
    assert len(launches) == 3
    monkeypatch.setattr(runner.subprocess, "run", forbid_dispatch)
    assert record_qa.resume(root, registration_sha256=digest) == result


@pytest.mark.parametrize("kind", ["unknown", "foreign_ticket", "incorrect_quote"])
def test_unusable_reply_preserves_abstention(registered_case, monkeypatch, kind):
    root, digest, argv, request, prediction = registered_case

    def initial_only(command, *, input, **kwargs):
        assert command == argv
        assert input == record_qa.PREDICTION_PREFIX + io._canonical(request)
        return subprocess.CompletedProcess(command, 0, stream(raw(prediction)), b"")

    monkeypatch.setattr(runner.subprocess, "run", initial_only)
    waiting = record_qa.resume(root, registration_sha256=digest)
    if kind == "unknown":
        receipt = submit(waiting, "unknown")
        reason = "fact_unresolved"
    else:
        attestation = case_record()
        fields = {"attestation": attestation}
        if kind == "foreign_ticket":
            fields["request_sha256"] = "f" * 64
        else:
            attestation["record"]["start"] = 0
        receipt = submit(waiting, "yes", **fields)
        reason = "fact_reply_invalid"

    monkeypatch.setattr(runner.subprocess, "run", forbid_dispatch)
    result = record_qa.resume(root, registration_sha256=digest)
    assert result["outcome"] == {"answer": "abstain", "reason": reason}
    assert set(result["stages"]) == {"initial", "reply"}
    assert result["stages"]["reply"]["capture_receipt"] == receipt
    assert record_qa.resume(root, registration_sha256=digest) == result


def test_response_free_timeout_spends_only_the_first_attempt(registered_case, monkeypatch):
    root, digest, argv, request, _ = registered_case
    launches = []

    def timeout(command, *, input, timeout, **kwargs):
        assert command == argv
        launches.append(input)
        raise subprocess.TimeoutExpired(command, timeout, output=START)

    monkeypatch.setattr(runner.subprocess, "run", timeout)
    result = record_qa.resume(root, registration_sha256=digest)
    assert result["outcome"]["answer"] == "abstain"
    assert result["outcome"]["operational_failure"]
    assert launches == [record_qa.PREDICTION_PREFIX + io._canonical(request)]
    assert not (root / "initial" / "recovery").exists()
    monkeypatch.setattr(runner.subprocess, "run", forbid_dispatch)
    assert record_qa.resume(root, registration_sha256=digest) == result


def test_provisional_question_with_a_remaining_dependency_stays_on_hold(
    tmp_path, provisional, monkeypatch
):
    request, prediction = provisional
    public = {**request["public"], "id": "c-" + "b" * 24}
    cwd = tmp_path / "empty"
    cwd.mkdir()
    digest = record_qa.register(
        tmp_path,
        public,
        argv=["single-fact-test-provider"],
        cwd=cwd,
        timeout_seconds=10,
        protocol=record_qa.SINGLE_FACT_PROTOCOL,
    )

    def model(command, *, input, **kwargs):
        captured_request = qa._strict(input.removeprefix(record_qa.PREDICTION_PREFIX))
        assert captured_request["public"] == public
        return subprocess.CompletedProcess(command, 0, stream(raw(prediction)), b"")

    monkeypatch.setattr(runner.subprocess, "run", model)
    result = record_qa.resume(tmp_path, registration_sha256=digest)
    assert result["outcome"] == {
        "answer": "abstain",
        "reason": "no_single_fact_clarification",
        "initial_prediction": "abstain",
        "initial_reason": "fact_clarification_required",
        "operational_failure": False,
    }
    assert set(result["stages"]) == {"initial"}


@pytest.mark.parametrize(
    ("field", "wrong"),
    [
        ("original_proposition", "The regulator approved an unrelated licence application."),
        ("original_scope", "The same person in another setting."),
        ("original_mode", "approved_outcome"),
    ],
)
def test_fresh_scope_capture_with_inconsistent_bound_target_holds(registered_case, field, wrong):
    _, _, _, request, body = registered_case

    def receipt(prepared, encoded):
        return io._capture_receipt(io._digest(io._canonical(prepared)), encoded)

    initial = raw(body)
    prediction_receipt = receipt(request, initial)
    checked = qa.validate_prediction(
        request, initial, trusted_prediction_receipt=prediction_receipt
    )
    args = request, checked, "yes"
    trust = dict(
        trusted_prediction_receipt=prediction_receipt,
        attested_reply_receipt_sha256="a" * 64,
    )
    followup = qa.prepare_fact_followup(*args, **trust)
    alternate = qa.prepare_fact_followup(
        *args, **{**trust, "attested_reply_receipt_sha256": "b" * 64}
    )
    assert alternate["public"]["id"] != followup["public"]["id"]
    candidate = proposal(followup, answer="no")
    candidate["grounds"][1].update(
        claim="The questioner reported a current suspension.",
        evidence_ids=[
            row["citation_id"]
            for row in followup["citation_catalog"]
            if "User’s answer" in row["quote"]
        ],
    )
    candidate["assumptions"] = [
        {
            "kind": "stated_basis_scope",
            "description": "The cited policy applies to this reservation.",
            "reason": "The question and operative rule both concern the same room.",
            "affected_ground_indices": [0],
            "policy_evidence_ids": [cite(followup, "policy_text")],
            "context_evidence_ids": [cite(followup, "question")],
        }
    ]
    candidate["uncertainties"] = [
        {
            "kind": "missing_source",
            "description": "A separate room policy could govern this reservation.",
            "affected_ground_indices": [0],
            "evidence_ids": [cite(followup, "question")],
        }
    ]
    encoded = raw(candidate)
    trust.update(followup_raw=encoded, trusted_followup_receipt=receipt(followup, encoded))
    scope = qa.prepare_fact_scope_review(*args, **trust)
    disclosures = scope["resumed_prediction"]
    assert (
        disclosures["assumptions"][0]["description"] == candidate["assumptions"][0]["description"]
    )
    assert (
        disclosures["uncertainties"][0]["description"]
        == candidate["uncertainties"][0]["description"]
    )
    assert disclosures["uncertainties"][0]["affected_ground_claims"] == [
        candidate["grounds"][0]["claim"]
    ]
    assert disclosures["uncertainties"][0]["evidence"] == [request["public"]["question"]]
    target = checked["proposal"]["interpretation"]
    review = {
        **scope_reply(scope),
        "original_proposition": target["yes_means"],
        "original_scope": target["scope"],
        "original_mode": target["mode"],
    }
    original = raw(review)
    changed = raw({**review, field: wrong})
    assert (
        qa.reduce_fact_followup(
            *args,
            **trust,
            scope_review_raw=original,
            trusted_scope_review_receipt=receipt(scope, original),
        )["answer"]
        == "no"
    )
    assert qa.reduce_fact_followup(
        *args,
        **trust,
        scope_review_raw=changed,
        trusted_scope_review_receipt=receipt(scope, changed),
    ) == {"answer": "abstain", "reason": "followup_review_target_mismatch"}
    with pytest.raises(ValueError, match="does not bind"):
        qa.reduce_fact_followup(
            *args,
            **trust,
            scope_review_raw=changed,
            trusted_scope_review_receipt=receipt(scope, original),
        )


@pytest.mark.parametrize("dependencies", [2, 3])
@pytest.mark.parametrize(
    ("reply", "review_defect", "expected", "calls"),
    [
        ("no", None, "fact_clarified", 3),
        ("no", "independence", "followup_support_unconfirmed", 3),
        ("no", "opposite_branch", "followup_support_unconfirmed", 3),
        ("yes", None, "fact_unresolved", 1),
        ("unknown", None, "fact_unresolved", 1),
    ],
)
def test_bound_one_way_route_review_and_dispatch_budget(
    tmp_path, monkeypatch, provisional, dependencies, reply, review_defect, expected, calls
):
    old_request, initial = provisional if dependencies == 2 else one_sided_prediction("no")
    public = {**old_request["public"], "id": "c-" + "c" * 24}
    cwd = tmp_path / "empty"
    cwd.mkdir()
    argv = ["single-fact-test-provider"]
    digest = record_qa.register(
        tmp_path,
        public,
        argv=argv,
        cwd=cwd,
        timeout_seconds=10,
        protocol=record_qa.SINGLE_FACT_PROTOCOL_V2,
    )
    launches = []

    def model(command, *, input, **kwargs):
        assert command == argv and input not in launches
        launches.append(input)
        _, _, payload = input.partition(b"\n")
        request = qa._strict(payload)
        assert request["public"]["question"] == public["question"]
        assert request["public"]["policy_text"] == public["policy_text"]
        if request["protocol"] == qa.PREDICTION_PROTOCOL_V17:
            body = initial
        elif request["protocol"] == qa.FACT_FOLLOWUP_PREDICTION_PROTOCOL:
            body = proposal(request, answer="no")
            body["grounds"][0]["claim"] = public["policy_text"]
            reported = next(c for c in request["citation_catalog"] if "User’s answer" in c["quote"])
            body["grounds"][1].update(
                claim=reported["quote"], evidence_ids=[reported["citation_id"]]
            )
        else:
            assert request["protocol"] == qa.FACT_SCOPE_REVIEW_PROTOCOL_V9
            assert len(request["remaining_missing_facts"]) == dependencies - 1
            assert "next_fact" not in request["response_schema"]["properties"]
            assert "independence" in request["response_schema"]["required"]
            frozen = request["initial_interpretation"]
            body = {
                **scope_reply(request),
                "original_proposition": frozen["yes_means"],
                "original_scope": frozen["scope"],
                "original_mode": frozen["mode"],
            }
            body["independence"] = dict(body["followup"])
            body["yes_branch"]["support"] = (
                "sufficient" if review_defect == "opposite_branch" else "insufficient"
            )
            if review_defect == "independence":
                body["independence"]["support"] = "insufficient"
        return subprocess.CompletedProcess(command, 0, stream(raw(body)), b"")

    monkeypatch.setattr(runner.subprocess, "run", model)
    waiting = record_qa.resume(tmp_path, registration_sha256=digest)
    fields = (
        {}
        if reply == "unknown"
        else {"attestation": {"origin": "questioner_report", "attested_by": "questioner"}}
    )
    submit(waiting, reply, **fields)
    outcome = record_qa.resume(tmp_path, registration_sha256=digest)
    assert outcome["outcome"] == {
        "answer": "no" if expected == "fact_clarified" else "abstain",
        "reason": expected,
    }
    assert len(launches) == calls and "second-reply" not in outcome["stages"]
    monkeypatch.setattr(runner.subprocess, "run", forbid_dispatch)
    assert record_qa.resume(tmp_path, registration_sha256=digest) == outcome
