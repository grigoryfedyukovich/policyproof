"""Release boundary for V4 trusts only the composed proof qualification."""

from __future__ import annotations

from app.translation import source_frontend_scoped as native
from app.translation import source_primitive_preservation_v4 as v4
from app.translation import source_quantity_role_binding as roles
from test_source_measurement_binding import typed_context

from bench import source_primitive_preservation_observation_v4 as observation


def test_v4_decision_releases_no_only_when_proof_and_observation_are_qualified(monkeypatch):
    context = typed_context()
    rb = roles.make_binding_set(
        context, [dict(measurement_id="age", target_role="age_at_reference_time")]
    )
    proof = dict(
        source_hypothesis_qualified=True,
        mathematical_answer="no",
        base_preservation_proof={"sha256": "a" * 64},
        sha256="b" * 64,
    )
    monkeypatch.setattr(v4, "verify_case", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(v4, "projected_base_review", lambda *_args, **_kwargs: b"{}")
    base_decision = dict(
        sha256="c" * 64,
        public={"id": "age11", "scenario": '{"age":11}'},
        observation_target={"target": "fixture"},
        observation_contract={"contract": "fixture"},
        observation_qualification={"status": "qualified"},
        observations={"age": 11},
        uncertainties=[],
    )
    monkeypatch.setattr(
        observation.observation_v2,
        "qualify_structured_case",
        lambda *_args, **_kwargs: base_decision,
    )
    decision = observation.qualify_structured_case(
        context,
        proof,
        b'{"age":11}',
        case_id="age11",
        quantifier="individual",
        role_binding=rb,
        raw_review=b"combined",
    )
    assert decision["answer"] == "no" and decision["release_authority"]
    assert not decision["candidate_dispatch_authorized"]

    blocked_proof = {**proof, "source_hypothesis_qualified": False}
    blocked = observation.qualify_structured_case(
        context,
        blocked_proof,
        b'{"age":11}',
        case_id="age11",
        quantifier="individual",
        role_binding=rb,
        raw_review=b"combined",
    )
    assert blocked["answer"] == "abstain" and not blocked["release_authority"]
