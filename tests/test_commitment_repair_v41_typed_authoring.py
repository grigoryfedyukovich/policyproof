"""Typed V4.1 authoring contract regressions.

These are offline schema controls.  They preserve the two rejected live reply
shapes as rejection mechanisms without relabeling either response.
"""

import pytest

from bench import commitment_repair_v40 as repair


def quote(source="policy_text", text="Policy text."):
    return {"source": source, "quote": text}


def declaration_add(symbol="appeal_has_started"):
    return dict(
        operation="add",
        declaration=dict(
            symbol_id=symbol,
            sort="Bool",
            role="fact",
            description="Whether the appeal has started.",
        ),
        reason="Complete the already named unknown without observing its value.",
        evidence=[quote("policy_text")],
    )


def test_declaration_only_retain_none_counterpart_is_in_schema():
    raw = dict(
        action="edit",
        intent="retain",
        defect_kind="none",
        reason="Declare the already named unknown without changing its value.",
        declaration_operations=[declaration_add()],
        uncertainties=None,
        uncertainty_reason=None,
    )
    parsed = repair.validate_typed_reply(raw)
    assert isinstance(parsed, repair.typed_authoring.RetainingEdit)
    assert parsed.uncertainties is None
    assert parsed.uncertainty_reason is None


def test_no_change_retain_none_counterpart_is_in_schema():
    raw = dict(
        action="edit",
        intent="retain",
        defect_kind="none",
        reason="No program or uncertainty change is required.",
        uncertainties=None,
        uncertainty_reason=None,
    )
    parsed = repair.validate_typed_reply(raw)
    assert isinstance(parsed, repair.typed_authoring.RetainingEdit)
    assert not parsed.declaration_operations
    assert not parsed.rule_operations
    assert not parsed.observation_operations


def test_live_appeal_shape_correct_plus_none_is_rejected():
    raw = dict(
        action="edit",
        intent="correct",
        defect_kind="none",
        reason="Add the missing declaration.",
        declaration_operations=[declaration_add()],
    )
    with pytest.raises(ValueError):
        repair.validate_typed_reply(raw)


def test_live_litigation_shape_retain_cannot_revise_boolean_uncertainty_domain():
    raw = dict(
        action="edit",
        intent="retain",
        defect_kind="none",
        reason="Keep the same answer while restating complete Boolean domains.",
        uncertainties=[
            dict(
                kind="primitive_fact",
                uncertainty_id="conflicting_interests_unknown",
                issue="Whether there is a conflict remains unknown.",
                affected_symbol_ids=["no_conflicting_interests"],
                missingness="not_supplied",
                policy_context=[quote("policy_text")],
                domain=dict(
                    expression=dict(
                        op="or",
                        args=[
                            dict(op="ref", symbol_id="no_conflicting_interests"),
                            dict(
                                op="not",
                                arg=dict(op="ref", symbol_id="no_conflicting_interests"),
                            ),
                        ],
                    ),
                    policy_evidence=[quote("policy_text")],
                    justification="The complete Boolean domain is already implicit.",
                ),
            )
        ],
        uncertainty_reason=None,
    )
    with pytest.raises(ValueError):
        repair.validate_typed_reply(raw)


def test_correcting_edit_requires_non_none_defect_and_owned_evidence():
    raw = dict(
        action="edit",
        intent="correct",
        defect_kind="observation_support",
        reason="Withdraw an unsupported definite threshold observation.",
        evidence=[quote("scenario", "Approximately 30 hours.")],
    )
    parsed = repair.validate_typed_reply(raw)
    assert isinstance(parsed, repair.typed_authoring.CorrectingEdit)
    assert parsed.defect_kind == "observation_support"


def test_reply_contract_binds_family_version_and_exact_schema():
    contract = repair.typed_reply_contract()
    assert contract["family"] == repair.REPLY_FAMILY
    assert contract["version"] == repair.REPLY_VERSION
    assert contract["schema_sha256"] == repair.digest(repair.TYPED_REPLY.json_schema())


def test_scope_guards_are_materialized_through_existing_guarded_edit_helper(monkeypatch):
    raw = dict(
        action="edit",
        intent="correct",
        defect_kind="source_scope",
        reason="Scope one included rule to its source-supported applicability.",
        evidence=[quote("policy_text")],
        scope_guards=[
            dict(
                rule_id="included_rule",
                condition=dict(op="bool", bool_value=True),
                reason="Use the already established guarded-edit operation.",
                evidence=[quote("policy_text")],
            )
        ],
    )
    captured = {}

    def fake_materialize(public, native_request, proposal):
        captured["public"] = public
        captured["native_request"] = native_request
        captured["proposal"] = proposal
        return {**proposal, "scope_guards": []}

    monkeypatch.setattr(repair.typed_authoring, "materialize_scope_guards", fake_materialize)
    result = repair._materialize_typed_reply(
        {"id": "x"},
        {"declarations": [], "rules": [], "premise": {}, "query": {}},
        {"initial": {"uncertainties": []}},
        raw,
    )
    assert captured["proposal"]["scope_guards"][0]["rule_id"] == "included_rule"
    assert captured["native_request"]["payload"]["parent"]["rules"] == []
    assert result["scope_guards"] == []
