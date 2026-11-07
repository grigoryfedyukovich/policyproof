"""Release-shape controls for the V4.2 proof-backed source-issue boundary."""

import copy

from bench import commitment_repair_v41 as repair


def fake_math_certificate(candidate, answer="yes"):
    engine_body = dict(
        formula_sha256=repair.digest(candidate), answer=answer, timeout_ms=2000, observations=[]
    )
    engine = dict(body=engine_body, sha256=repair.digest(engine_body))
    body = dict(engine_certificate=engine)
    return dict(body=body, sha256=repair.digest(body))


def base_result(candidate, answer="yes"):
    return dict(
        protocol="old",
        answer=answer,
        answer_origin="newly_validated",
        applied=True,
        newly_validated=True,
        disposition="NEW_VALIDATED_RELEASE",
        validation_stage="complete",
        errors=[],
        candidate=copy.deepcopy(candidate),
        certificate=fake_math_certificate(candidate, answer),
    )


def test_blocking_source_issue_withholds_replay_valid_binary(monkeypatch):
    candidate = {"declarations": [], "rules": [], "premise": {}, "query": {}}
    result = base_result(candidate, "no")
    monkeypatch.setattr(repair.historical, "verify_certificate", lambda *a, **k: {"answer": "no"})
    monkeypatch.setattr(
        repair,
        "_source_qualify",
        lambda *a, **k: dict(
            status="blocked",
            blocking_reasons=["source_issue:missing_manual_details"],
            issue_relevance=[
                dict(
                    issue_id="missing_manual_details",
                    status="blocking",
                    proof_kind="none",
                    target_status="undetermined",
                )
            ],
            sha256="1" * 64,
        ),
    )
    monkeypatch.setattr(
        repair,
        "_observation_qualify",
        lambda *a, **k: dict(status="qualified", blocking_reasons=[], sha256="2" * 64),
    )
    blocked = repair._apply_release_boundary(
        result,
        public={"id": "x"},
        sealed_target={"sha256": "3" * 64},
        contract_parent=candidate,
        source_contract={"sha256": "4" * 64},
        observation_contract={"sha256": "5" * 64},
        observations=[],
        uncertainties=[],
    )
    assert blocked["mathematical_answer"] == "no"
    assert blocked["mathematical_certificate_replay_valid"]
    assert blocked["answer"] == "abstain"
    assert blocked["disposition"] == "SOURCE_CONDITION_BLOCKED"
    assert blocked["source_condition_qualification"]["issue_relevance"][0]["issue_id"] == (
        "missing_manual_details"
    )
    assert "certificate" not in blocked


def test_nonblocking_relevance_proof_is_preserved_in_release_certificate(monkeypatch):
    candidate = {"declarations": [], "rules": [], "premise": {}, "query": {}}
    result = base_result(candidate, "no")
    monkeypatch.setattr(repair.historical, "verify_certificate", lambda *a, **k: {"answer": "no"})
    qualification = dict(
        status="qualified",
        blocking_reasons=[],
        issue_relevance=[
            dict(
                issue_id="missing_manual_details",
                status="nonblocking",
                proof_kind="additional_necessary_conditions_only",
                target_status="categorical_negative",
                decisive_condition_ids=["not_video_game"],
            )
        ],
        sha256="6" * 64,
    )
    observation = dict(status="qualified", blocking_reasons=[], sha256="7" * 64)
    monkeypatch.setattr(repair, "_source_qualify", lambda *a, **k: qualification)
    monkeypatch.setattr(repair, "_observation_qualify", lambda *a, **k: observation)
    monkeypatch.setattr(repair, "verify_certificate", lambda *a, **k: {"answer": "no"})
    monkeypatch.setattr(repair, "source_identity", lambda: {"files": {}})
    released = repair._apply_release_boundary(
        result,
        public={"id": "x"},
        sealed_target={"sha256": "8" * 64},
        contract_parent=candidate,
        source_contract={"sha256": "9" * 64},
        observation_contract={"sha256": "a" * 64},
        observations=[],
        uncertainties=[],
    )
    assert released["answer"] == "no"
    assert released["semantic_contract_qualified"]
    assert released["scenario_observation_qualified"]
    assert released["release_qualification"] == "mathematical_source_condition_v2_and_observation"
    semantic = released["certificate"]["body"]["semantic_qualification"]
    assert semantic == qualification
    assert semantic["issue_relevance"][0]["decisive_condition_ids"] == ["not_video_game"]


def test_v42_uses_versioned_v2_contract_without_mutating_v41():
    assert repair.contracts.PROTOCOL == "frozen-source-condition-contract-v2"
    assert repair.PROTOCOL.endswith("v4.2")
    assert repair.POLICY.endswith("v3")
