"""Release-shape tests for the V4.1 source-condition/observation boundary.

Solver/certificate replay is monkeypatched here because executable source controls
live in test_source_condition_contract.py. These tests focus on preserving the
mathematical result separately from release authority.
"""

import copy

from bench import commitment_repair_v40 as repair


def fake_math_certificate(candidate, answer="yes"):
    engine_body = dict(formula_sha256=repair.digest(candidate), answer=answer, timeout_ms=2000, observations=[])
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


def test_replay_valid_math_is_retained_but_public_release_is_withheld_when_source_gate_fails(monkeypatch):
    candidate = {"declarations": [], "rules": [], "premise": {}, "query": {}}
    result = base_result(candidate)
    monkeypatch.setattr(repair.historical, "verify_certificate", lambda *a, **k: {"answer": "yes"})
    monkeypatch.setattr(
        repair,
        "_source_qualify",
        lambda *a, **k: dict(
            status="blocked",
            blocking_reasons=["world:conflicting_interest_counterworld:refute_positive"],
            sha256="0" * 64,
        ),
    )
    monkeypatch.setattr(
        repair,
        "_observation_qualify",
        lambda *a, **k: dict(status="qualified", blocking_reasons=[], sha256="4" * 64),
    )
    blocked = repair._apply_release_boundary(
        result,
        public={"id": "x"},
        sealed_target={"sha256": "1" * 64},
        contract_parent=candidate,
        source_contract={"sha256": "2" * 64},
        observation_contract={"sha256": "3" * 64},
        observations=[],
        uncertainties=[],
    )
    assert blocked["mathematical_answer"] == "yes"
    assert blocked["mathematical_certificate"] == result["certificate"]
    assert blocked["mathematical_certificate_replay_valid"]
    assert blocked["answer"] == "abstain"
    assert blocked["disposition"] == "SOURCE_CONDITION_BLOCKED"
    assert "certificate" not in blocked


def test_binary_release_certificate_exists_only_when_both_gates_pass(monkeypatch):
    candidate = {"declarations": [], "rules": [], "premise": {}, "query": {}}
    result = base_result(candidate, "no")
    monkeypatch.setattr(repair.historical, "verify_certificate", lambda *a, **k: {"answer": "no"})
    qualification = dict(status="qualified", blocking_reasons=[], sha256="3" * 64)
    monkeypatch.setattr(repair, "_source_qualify", lambda *a, **k: qualification)
    observation = dict(status="qualified", blocking_reasons=[], sha256="4" * 64)
    monkeypatch.setattr(repair, "_observation_qualify", lambda *a, **k: observation)
    monkeypatch.setattr(repair, "verify_certificate", lambda *a, **k: {"answer": "no"})
    monkeypatch.setattr(repair, "source_identity", lambda: {"files": {}})
    released = repair._apply_release_boundary(
        result,
        public={"id": "x"},
        sealed_target={"sha256": "1" * 64},
        contract_parent=candidate,
        source_contract={"sha256": "2" * 64},
        observation_contract={"sha256": "5" * 64},
        observations=[],
        uncertainties=[],
    )
    assert released["answer"] == "no"
    assert released["mathematical_answer"] == "no"
    assert released["semantic_contract_qualified"]
    assert released["scenario_observation_qualified"]
    assert released["release_qualification"] == "mathematical_source_condition_and_observation"
    assert released["certificate"]["body"]["mathematical_certificate"] == result["certificate"]
    assert released["certificate"]["body"]["semantic_qualification"] == qualification
    assert released["certificate"]["body"]["observation_qualification"] == observation


def test_transport_preservation_keeps_parent_release_without_applying_rejected_child(monkeypatch):
    candidate = {"declarations": [], "rules": [], "premise": {}, "query": {}}
    math = fake_math_certificate(candidate, "yes")
    v40 = dict(
        body=dict(
            mathematical_certificate=math,
            semantic_qualification={"status": "qualified", "sha256": "3" * 64},
            observation_qualification={"status": "qualified", "sha256": "5" * 64},
            source_condition_contract={"sha256": "2" * 64},
            source_observation_contract={"sha256": "6" * 64},
        ),
        sha256="4" * 64,
    )
    monkeypatch.setattr(
        repair,
        "verify_certificate",
        lambda *a, **k: {"answer": "yes", "candidate": candidate},
    )
    result = repair._preserve_release(
        {"answer": "abstain", "errors": ["transport failure"]},
        {"id": "x"},
        candidate,
        {"sha256": "1" * 64},
        v40,
    )
    assert result["answer"] == "yes"
    assert result["answer_origin"] == "parent_preserved"
    assert result["applied"] is False
    assert result["disposition"] == "REJECTED_CHILD_VALIDATED_PARENT"
    assert result["certificate"] == v40
    assert result["scenario_observation_qualified"] is True


def test_replay_valid_math_is_withheld_when_only_observation_gate_fails(monkeypatch):
    candidate = {"declarations": [], "rules": [], "premise": {}, "query": {}}
    result = base_result(candidate)
    monkeypatch.setattr(repair.historical, "verify_certificate", lambda *a, **k: {"answer": "yes"})
    monkeypatch.setattr(
        repair,
        "_source_qualify",
        lambda *a, **k: dict(status="qualified", blocking_reasons=[], sha256="6" * 64),
    )
    monkeypatch.setattr(
        repair,
        "_observation_qualify",
        lambda *a, **k: dict(
            status="blocked",
            blocking_reasons=["observation:approximate_hours_threshold:positive_possible"],
            sha256="7" * 64,
        ),
    )
    blocked = repair._apply_release_boundary(
        result,
        public={"id": "x"},
        sealed_target={"sha256": "1" * 64},
        contract_parent=candidate,
        source_contract={"sha256": "2" * 64},
        observation_contract={"sha256": "3" * 64},
        observations=[],
        uncertainties=[],
    )
    assert blocked["mathematical_answer"] == "yes"
    assert blocked["semantic_contract_qualified"] is True
    assert blocked["scenario_observation_qualified"] is False
    assert blocked["source_fidelity_qualified"] is False
    assert blocked["answer"] == "abstain"
    assert blocked["disposition"] == "SOURCE_OBSERVATION_BLOCKED"
    assert "certificate" not in blocked
