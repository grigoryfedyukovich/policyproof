"""Qualify complete-record routing, release, and legacy fallback."""

import copy
import subprocess

import pytest

from bench import answer_specific_complete_record as complete
from bench import answer_specific_experiment_io as io
from bench import answer_specific_policy_qa_v1 as qa
from bench import answer_specific_prediction_recovery as runner
from bench import answer_specific_record_qa_v1 as record
from bench import repair_evaluation_v2 as evaluation
from tests.test_answer_specific_policy_qa_v1 import challenge
from tests.test_answer_specific_prediction_recovery import START, forbid_dispatch, stream
from tests.test_answer_specific_review import PUBLIC, proposal, raw

SCOPE = "the room register for November 20, 2026"


def initial(*, scope=SCOPE):
    public = {
        **PUBLIC,
        "id": "c-" + "b" * 24,
        "policy_text": "Members may reserve the room if it is open and they are not suspended.",
        "scenario": f"I am a member. The applicable record is {SCOPE}.",
    }
    target = evaluation.seal_target(
        public,
        {
            "meaning": "The questioner may reserve this room on November 20, 2026.",
            "actor_description": "The member asking the question.",
            "scope_description": f"This room and the member under {SCOPE}.",
            "identity": {
                "actor": "questioner",
                "composition": "single",
                "parts": [
                    {
                        "part_id": "reservation",
                        "action": {"source": "question", "quote": "reserve the room"},
                        "polarity": "positive",
                        "mode": "permission",
                        "quantifier": "individual",
                        "scope": [{"source": "scenario", "quote": SCOPE}],
                    }
                ],
            },
        },
    )
    fields = [
        {
            "primitive_question": prompt,
            "policy_clause": public["policy_text"],
            "scenario_excerpt": SCOPE,
            "record_identity": {
                "kind": "reservation register",
                "subject": "the stated room and member",
                "field": field,
                "scope": scope,
            },
        }
        for field, prompt in (
            ("open", "Is the room open?"),
            ("suspended", "Is the member suspended?"),
        )
    ]
    return record.prepare_initial(
        public, record_coverage=fields, semantic_target=target, source_snapshot_identity="policy-1"
    )


def lookup_for(request):
    return complete.prepare_lookup(request, snapshot_sha256s=[io._digest(b"snapshot")] * 2)


def completed(lookup, values=("yes", "no"), *, mutate=None):
    fields = [
        {**copy.deepcopy(field), "reply": value}
        for field, value in zip(lookup["fields"], values, strict=True)
    ]
    if mutate is not None:
        mutate(fields)
    encoded = raw({"fields": fields})
    return complete.CompleteRecordCapture(
        request=lookup,
        raw_hex=encoded.hex(),
        receipt=io._capture_receipt(io._digest(io._canonical(lookup)), encoded),
    )


def register(tmp_path, request, capture, *, protocol=None):
    root, cwd = tmp_path / "run", tmp_path / "empty"
    root.mkdir()
    cwd.mkdir()
    digest = record.register(
        root,
        request["public"],
        record_coverage=request["record_coverage"],
        semantic_target=request["semantic_target"],
        source_snapshot_identity=request["source_snapshot_identity"],
        argv=["test-provider"],
        cwd=cwd,
        timeout_seconds=10,
        complete_record=capture,
        protocol=protocol,
    )
    return root, digest


def supported(prepared, answer):
    body = proposal(prepared.request, answer=answer)
    body["interpretation"].update(prepared.target)
    for index, (ids, _) in enumerate(prepared.required_support, 1):
        body["grounds"].append(
            {
                "kind": "observed_fact",
                "claim": f"Use the literal result of lookup {index}.",
                "evidence_ids": [min(ids)],
            }
        )
        body["decisive_ground_indices"].append(len(body["grounds"]) - 1)
    return body


@pytest.mark.parametrize(
    ("reply", "answer", "defect", "reason"),
    [
        (("yes", "no"), "yes", None, "complete_record_supported"),
        (("no", "no"), "no", None, "complete_record_supported"),
        (("yes", "no"), "yes", "target", "complete_record_target_changed"),
        (("yes", "no"), "yes", "support", "complete_record_missing_support"),
        (("yes", "no"), "yes", "uncertainty", "complete_record_unresolved"),
        (("yes", "no"), "yes", "assumption", "complete_record_unresolved"),
        (("yes", "no"), "yes", "invalid", "model_request_failed"),
        (("yes", "no"), "yes", "abstain", "initial_abstain"),
    ],
)
def test_complete_first_response_is_terminal(tmp_path, monkeypatch, reply, answer, defect, reason):
    request = initial()
    capture = completed(lookup_for(request), reply)
    prepared = complete.admit(request, capture)
    assert prepared is not None
    root, digest = register(tmp_path, request, capture)
    body = supported(prepared, answer)
    if defect == "target":
        body["interpretation"]["scope"] = "A different date."
    elif defect == "support":
        body["decisive_ground_indices"].pop()
    elif defect == "uncertainty":
        body["uncertainties"] = [
            {
                "kind": "missing_fact",
                "description": "Whether a conflicting booking exists remains unresolved.",
                "evidence_ids": body["interpretation"]["evidence_ids"],
            }
        ]
    elif defect == "assumption":
        body["assumptions"] = [
            {
                "kind": "stated_basis_scope",
                "description": "Consider the register for the recorded day.",
                "reason": "The scenario states the applicable scope.",
                "policy_evidence_ids": body["grounds"][0]["evidence_ids"],
                "context_evidence_ids": body["interpretation"]["evidence_ids"],
                "affected_ground_indices": [0],
            }
        ]
    elif defect == "invalid":
        body["answer"] = "maybe"
    elif defect == "abstain":
        body["answer"] = "abstain"

    starts = []

    def model(command, *, input, **_):
        starts.append(input)
        assert input == record.PREDICTION_PREFIX + prepared.instructions() + io._canonical(
            prepared.request
        )
        return subprocess.CompletedProcess(command, 0, stream(raw(body)), b"")

    monkeypatch.setattr(runner.subprocess, "run", model)
    pending = record.resume(root, registration_sha256=digest, dispatch=False)
    assert pending["status"] == "pending" and pending["route"] == "complete_record"
    result = record.resume(root, registration_sha256=digest)
    assert result["outcome"]["answer"] == (answer if defect is None else "abstain")
    assert result["outcome"]["reason"] == reason
    assert result["route"] == "complete_record"
    assert set(result["stages"]) == {"complete-record"} and len(starts) == 1
    monkeypatch.setattr(runner.subprocess, "run", forbid_dispatch)
    assert record.resume(root, registration_sha256=digest) == result


def test_complete_recovery_reuses_exact_inputs(tmp_path, monkeypatch):
    request = initial()
    capture = completed(lookup_for(request))
    prepared = complete.admit(request, capture)
    assert prepared is not None
    root, digest = register(tmp_path, request, capture)
    starts = []

    def model(command, *, input, timeout, **_):
        starts.append(input)
        if len(starts) == 1:
            raise subprocess.TimeoutExpired(command, timeout, output=START)
        return subprocess.CompletedProcess(command, 0, stream(raw(supported(prepared, "yes"))), b"")

    monkeypatch.setattr(runner.subprocess, "run", model)
    result = record.resume(root, registration_sha256=digest)
    assert result["outcome"]["answer"] == "yes"
    assert len(starts) == 2 and starts[0] == starts[1]
    assert result["stages"]["complete-record"]["recovery"]["status"] == "recovered"
    monkeypatch.setattr(runner.subprocess, "run", forbid_dispatch)
    assert record.resume(root, registration_sha256=digest) == result


@pytest.mark.parametrize(
    "defect",
    [
        "incomplete",
        "duplicate",
        "unknown",
        "subject",
        "scope",
        "snapshot",
        "receipt",
        "policy",
        "question",
        "target_scope",
    ],
)
def test_unqualified_records_enter_original_dialogue(tmp_path, monkeypatch, defect):
    request = initial()
    lookup = lookup_for(request)

    def mutate(rows):
        if defect == "incomplete":
            rows.pop()
        elif defect == "duplicate":
            rows[0] = rows[1]
        elif defect == "unknown":
            rows[0]["reply"] = "unknown"
        elif defect in {"scope", "subject"}:
            rows[0]["record_identity"][defect] = "another record"
        elif defect == "snapshot":
            rows[0]["snapshot_sha256"] = "d" * 64

    capture = completed(lookup, mutate=mutate)
    if defect == "receipt":
        capture.receipt["raw_sha256"] = "d" * 64
    elif defect == "target_scope":
        request = initial(scope="the room register for November 21, 2026")
    elif defect in {"policy", "question"}:
        public = dict(request["public"])
        target = request["semantic_target"]
        identity = request["source_snapshot_identity"]
        if defect == "policy":
            identity = "policy-2"
        else:
            public["question"] += " I mean an advance booking."
            target = evaluation.seal_target(public, target["target"])
        request = record.prepare_initial(
            public,
            record_coverage=request["record_coverage"],
            source_snapshot_identity=identity,
            semantic_target=target,
        )

    root, digest = register(tmp_path, request, capture)
    monkeypatch.setattr(runner.subprocess, "run", forbid_dispatch)
    result = record.resume(root, registration_sha256=digest, dispatch=False)
    assert result["route"] == "reviewed_dialogue" and result["stage"] == "initial"
    assert not (root / "complete-record").exists()


def test_fallback_runs_v2_independent_challenge(tmp_path, monkeypatch):
    request = initial()
    capture = completed(lookup_for(request), ("unknown", "unknown"))
    root, digest = register(tmp_path, request, capture)
    candidate = raw(proposal(request))
    trusted = io._capture_receipt(io._digest(io._canonical(request)), candidate)
    checked = qa.validate_prediction(request, candidate, trusted_prediction_receipt=trusted)
    review_request = runner.InitialChallengeInputs(request, checked, trusted).prepare()
    responses = {
        record.PREDICTION_PREFIX + io._canonical(request): candidate,
        record.CHALLENGE_PREFIX + io._canonical(review_request): raw(challenge(request, checked)),
    }
    launches = []

    def model(command, *, input, **_):
        launches.append(input)
        return subprocess.CompletedProcess(command, 0, stream(responses[input]), b"")

    monkeypatch.setattr(runner.subprocess, "run", model)
    result = record.resume(root, registration_sha256=digest)
    assert result["route"] == "reviewed_dialogue"
    assert result["outcome"]["reason"] == "retained_prediction"
    assert launches == list(responses)
    monkeypatch.setattr(runner.subprocess, "run", forbid_dispatch)
    assert record.resume(root, registration_sha256=digest) == result
