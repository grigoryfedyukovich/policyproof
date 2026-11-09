"""Structured V3 decisions cannot bypass quantity-role qualification."""

from __future__ import annotations

from test_source_quantity_role_binding import duration_context, role_binding

from bench import source_primitive_preservation_observation_v3 as observation


def fake_base_decision(status="qualified"):
    return dict(
        sha256="a" * 64,
        public=dict(
            id="case",
            policy_text="policy",
            question="question",
            scenario='{"requested_minutes":20161}',
        ),
        observation_target=dict(identity=dict(parts=[dict(quantifier="all")])),
        observation_contract=dict(protocol="synthetic"),
        observation_qualification=dict(status=status),
        observations=[],
        uncertainties=[],
    )


def test_role_blocked_v3_proof_cannot_inherit_v2_release(monkeypatch):
    context = duration_context(operator="le", bound=20160)
    binding = role_binding(context)
    monkeypatch.setattr(observation.preservation_v3, "verify_case", lambda *_a, **_k: None)
    monkeypatch.setattr(
        observation.observation_v2,
        "qualify_structured_case",
        lambda *_a, **_k: fake_base_decision(),
    )
    proof = dict(
        sha256="b" * 64,
        base_preservation_proof={},
        source_hypothesis_qualified=False,
        mathematical_answer="no",
    )
    decision = observation.qualify_structured_case(
        context,
        proof,
        b'{"requested_minutes":20161}',
        case_id="case",
        quantifier="all",
        role_binding=binding,
    )
    assert decision["answer"] == "abstain"
    assert not decision["release_authority"]


def test_fully_qualified_v3_negative_can_release(monkeypatch):
    context = duration_context(operator="le", bound=120)
    binding = role_binding(context)
    monkeypatch.setattr(observation.preservation_v3, "verify_case", lambda *_a, **_k: None)
    monkeypatch.setattr(
        observation.observation_v2,
        "qualify_structured_case",
        lambda *_a, **_k: fake_base_decision(),
    )
    proof = dict(
        sha256="c" * 64,
        base_preservation_proof={},
        source_hypothesis_qualified=True,
        mathematical_answer="no",
    )
    decision = observation.qualify_structured_case(
        context,
        proof,
        b'{"requested_minutes":121}',
        case_id="case",
        quantifier="all",
        role_binding=binding,
    )
    assert decision["answer"] == "no"
    assert decision["release_authority"]
