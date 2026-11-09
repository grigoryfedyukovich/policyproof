"""V3 release authority composes typed measurements with quantity-role review."""

from __future__ import annotations

import copy

import pytest
from app.translation import source_frontend_scoped as native
from app.translation import source_primitive_preservation_v3 as v3
from app.translation import source_quantity_role_binding as roles
from test_source_quantity_role_binding import duration_context, raw_review, role_binding


def fake_base_proof(*, qualified=True, blockers=()):
    body = dict(
        protocol="source-primitive-preservation-proof-v2",
        timeout_ms=2000,
        blocking_reasons=list(blockers),
        observations={"requested_minutes": 20161},
        formula_sha256="1" * 64,
        mathematical_answer="no",
        source_hypothesis_qualified=qualified,
    )
    return {**body, "sha256": native.digest(body)}


def test_actual_use_role_blocks_v3_even_when_base_v2_is_qualified(monkeypatch):
    context = duration_context(operator="le", bound=20160)
    binding = role_binding(context, "requested_duration")
    review = raw_review(context, binding, "actual_use_duration")
    monkeypatch.setattr(v3.preservation, "verify_case", lambda *_args, **_kwargs: None)
    proof = v3._wrap(
        context,
        fake_base_proof(),
        role_binding=binding,
        raw_role_review=review,
        raw_preservation_review=b"{}",
        quantity_target=None,
    )
    assert proof["preservation_v2_qualified"]
    assert not proof["quantity_role_qualified"]
    assert not proof["source_hypothesis_qualified"]
    assert proof["quantity_role_blockers"] == [
        "quantity_role:duration_bound:actual_use_duration->requested_duration"
    ]
    assert proof["answer"] == "abstain" and not proof["release_authority"]


def test_missing_role_review_is_an_explicit_v3_blocker(monkeypatch):
    context = duration_context(operator="le", bound=120)
    binding = role_binding(context, "requested_duration")
    monkeypatch.setattr(v3.preservation, "verify_case", lambda *_args, **_kwargs: None)
    proof = v3._wrap(
        context,
        fake_base_proof(),
        role_binding=binding,
        raw_role_review=None,
        raw_preservation_review=None,
        quantity_target=None,
    )
    assert proof["quantity_role_blockers"] == ["fresh_quantity_role_review_required"]
    assert not proof["source_hypothesis_qualified"]


def test_v3_hash_tamper_rejects_before_solver_replay(monkeypatch):
    context = duration_context(operator="le", bound=120)
    binding = role_binding(context, "requested_duration")
    review = raw_review(context, binding, "requested_duration")
    monkeypatch.setattr(v3.preservation, "verify_case", lambda *_args, **_kwargs: None)
    proof = v3._wrap(
        context,
        fake_base_proof(),
        role_binding=binding,
        raw_role_review=review,
        raw_preservation_review=None,
        quantity_target=None,
    )
    edited = copy.deepcopy(proof)
    edited["source_hypothesis_qualified"] = False
    with pytest.raises(native.Error, match="hash changed"):
        v3.verify_case(
            context,
            edited,
            role_binding=binding,
            raw_role_review=review,
        )
