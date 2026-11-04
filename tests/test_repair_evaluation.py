import copy
import json

import pytest
import test_commitment_repair as fixture

from bench import repair_evaluation as evaluation


def target():
    return dict(
        identity=dict(
            actor="questioner",
            actor_anchors=[],
            composition="single",
            parts=[
                dict(
                    part_id="booking",
                    action=dict(source="question", quote="book a room"),
                    polarity="positive",
                    mode="permission",
                    quantifier="individual",
                    scope=[dict(source="question", quote="with my current card")],
                    time=[],
                )
            ],
        ),
        meaning="May this applicant book?",
        actor_description="applicant",
        scope_description="booking",
    )


def reference(case_id="a", answerability="determined_yes", certified=True):
    return dict(
        case_id=case_id,
        answerability=answerability,
        certified=certified,
        adjudication_id="operator-review",
    )


def review(answerability="determined_yes"):
    return dict(
        target=target(),
        answerability=answerability,
        reason="Public-source determination.",
        policy_evidence=[dict(source="policy_text", quote=fixture.PUBLIC["policy_text"])],
        limitations=[] if answerability.startswith("determined") else ["Required fact unknown."],
    )


def test_rephrasing_is_not_disagreement_but_polarity_scope_and_mode_are():
    a, b = review(), review()
    b["target"].update(meaning="Different prose", actor_description="the applicant")
    assert evaluation.reconcile(fixture.PUBLIC, [a, b])["status"] == "agreement"
    assert not evaluation.reconcile(fixture.PUBLIC, [a, b])["certified"]
    for key, value in [
        ("polarity", "negative"),
        ("mode", "obligation"),
        ("scope", [dict(source="question", quote="room")]),
    ]:
        altered = copy.deepcopy(b)
        altered["target"]["identity"]["parts"][0][key] = value
        assert evaluation.reconcile(fixture.PUBLIC, [a, altered])["differences"] == [
            "target_identity"
        ]


def test_conditionals_and_true_reference_conflicts_are_visible():
    assert (
        evaluation.reconcile(fixture.PUBLIC, [review("conditional"), review("conditional")])[
            "answerability"
        ]
        == "conditional"
    )
    assert (
        evaluation.reconcile(fixture.PUBLIC, [review(), review("conditional")])["status"]
        == "needs_adjudication"
    )
    bad = review("conditional")
    bad["limitations"] = []
    with pytest.raises(ValueError):
        evaluation.reconcile(fixture.PUBLIC, [bad, bad])


def test_all_releases_scored_with_unknown_precision_bounds_and_separate_diagnostics():
    refs = [
        reference(),
        reference("b", "conditional"),
        reference("c", "source_insufficient"),
        reference("d", "adjudication_unresolved", False),
    ]
    result = evaluation.score(
        refs,
        dict(a="yes", b="yes", c="no", d="yes"),
        diagnostics=dict(a="yes", b="abstain", c="abstain", d="abstain"),
    )
    assert result["counts"] == dict(correct=1, wrong=2, abstain=0, unresolved=1)
    assert result["precision_bounds"] == [0.25, 0.5]
    assert result["selective_precision"] is None
    assert result["release_coverage"] == 1
    assert result["candidate_diagnostic_coverage"] == 0.25


def test_empty_references_and_zero_answers_have_no_precision():
    assert evaluation.score([], {})["known_correct_yield"] is None
    result = evaluation.score([reference(certified=False)], {"a": "yes"})
    assert result["selective_precision"] is None and result["known_correct_yield"] is None
    assert evaluation.score([reference()], {"a": "abstain"})["selective_precision"] is None


def test_nine_transitions_do_not_hide_unsupported_new_commitment():
    refs = [reference(), reference("b", "conditional")]
    result = evaluation.score(refs, dict(a="abstain", b="no"), before=dict(a="yes", b="abstain"))
    assert len(result["transitions"]) == 9
    assert result["transitions"]["correct_to_abstain"] == 1
    assert result["transitions"]["abstain_to_wrong"] == 1


def jobs(tmp_path):
    result = []
    for i in range(3):
        request, args = tmp_path / f"request{i}.json", tmp_path / f"args{i}.json"
        request.write_text(json.dumps(dict(payload=dict(public=dict(id=f"a{i}")), i=i)))
        args.write_text(json.dumps(dict(model="no-model-call", i=i)))
        registration = tmp_path / f"registration{i}.json"
        registration.write_text(
            json.dumps(
                dict(
                    source_identity={"code": "frozen"},
                    request_bytes_sha256=evaluation._hash_file(request),
                )
            )
        )
        result.append(dict(tag=f"t{i}", request=request, args=args, registration=registration))
    return result


def test_runner_enforces_admission_order_cap_runtime_attempts_and_capture(tmp_path):
    ledger = evaluation.DispatchLedger(tmp_path / "run")
    records = jobs(tmp_path)
    with pytest.raises(ValueError, match="readiness"):
        ledger.create(records, {"code": "frozen"})
    ledger.create(records, {"code": "frozen"}, diagnostic=True)
    with pytest.raises(ValueError, match="next unused"):
        ledger.reserve("t1", {"code": "frozen"})
    with pytest.raises(ValueError, match="runtime"):
        ledger.reserve("t0", {"code": "other"})
    assert ledger.reserve("t0", {"code": "frozen"})["i"] == 0
    ledger.reserve("t1", {"code": "frozen"})
    with pytest.raises(ValueError, match="active-job"):
        ledger.reserve("t2", {"code": "frozen"})
    ledger.finish("t0")
    with pytest.raises(ValueError, match="no retries"):
        ledger.reserve("t0", {"code": "frozen"})
    ledger.reserve("t2", {"code": "frozen"})
    ledger.finish("t1", records[1]["args"])
    ledger.finish("t2")
    completed = ledger.complete()
    assert completed["diagnostic"]
    assert len(completed["events"]) == 6


def test_changed_outward_bytes_fail_before_reservation(tmp_path):
    ledger = evaluation.DispatchLedger(tmp_path / "run")
    records = jobs(tmp_path)
    ledger.create(records, {"code": "frozen"}, diagnostic=True)
    records[0]["args"].write_text("{}")
    with pytest.raises(ValueError, match="artifact changed"):
        ledger.reserve("t0", {"code": "frozen"})


def test_controller_capture_and_native_collection_must_match(tmp_path):
    ledger = evaluation.DispatchLedger(tmp_path / "run")
    records = jobs(tmp_path)[:1]
    request = dict(payload=dict(public=dict(id="a0")), request_sha256="self-binding")
    records[0]["request"].write_text(json.dumps(request))
    registration = json.loads(records[0]["registration"].read_text())
    registration["request_bytes_sha256"] = evaluation._hash_file(records[0]["request"])
    records[0]["registration"].write_text(json.dumps(registration))
    ledger.create(records, {"code": "frozen"}, diagnostic=True)
    ledger.reserve("t0", {"code": "frozen"})
    response = tmp_path / "response.json"
    response.write_bytes(b"{}")
    ledger.finish("t0", response)
    result = dict(
        raw_response_sha256=evaluation._hash_file(response), request_sha256="self-binding"
    )
    assert ledger.verify_collection("t0", result)
    with pytest.raises(ValueError, match="does not match"):
        ledger.verify_collection("t0", dict(result, raw_response_sha256="foreign"))
    response.write_bytes(b'{"edited":true}')
    with pytest.raises(ValueError, match="response bytes changed"):
        ledger.complete()


def test_target_seal_rejects_changed_context_or_semantics():
    sealed = evaluation.seal_target(fixture.PUBLIC, target())
    changed = dict(fixture.PUBLIC, scenario="Another person.")
    with pytest.raises(ValueError, match="binding"):
        evaluation.verify_target(changed, sealed)
    altered = copy.deepcopy(sealed)
    altered["target"]["identity"]["parts"][0]["polarity"] = "negative"
    with pytest.raises(ValueError):
        evaluation.verify_target(fixture.PUBLIC, altered)


def test_wrong_preparer_or_unregistered_request_fails_before_any_dispatch(tmp_path):
    records = jobs(tmp_path)
    ledger = evaluation.DispatchLedger(tmp_path / "run")
    with pytest.raises(ValueError, match="different source/runtime"):
        ledger.create(records, {"code": "other"}, diagnostic=True)
    assert not ledger.directory.exists()
    records[0]["request"].write_text("{}")
    with pytest.raises(ValueError, match="native registration"):
        ledger.create(records, {"code": "frozen"}, diagnostic=True)
    assert not ledger.directory.exists()
