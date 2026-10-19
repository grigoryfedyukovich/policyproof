"""Source-independent replay/CAR preprocessing parity and tamper regressions."""

from app.policy_builder.relation_rules import compose_envelope_from_atoms
from bench.b0plus_step3f_rule_witness import recompose_replay_effective_car
from bench.b0plus_step3g_core_review import _matches_replay_rule_listing


def _raw():
    return {"atoms": [
        {
            "condition": {"expression": {"op": "bool", "bool_value": True}},
            "action": {"label": "issue a receipt", "modality": "must"},
            "relation": "enables", "source_quote": "The system usually issues a receipt.",
        },
        {
            "condition": {"expression": {"op": "bool", "bool_value": True}},
            "action": {"label": "use a private card", "modality": "must_not"},
            "relation": "enables", "source_quote": "You cannot use a private card.",
        },
    ]}


def test_initial_safeguard_downgrade_changes_numbering_without_renaming_prohibition():
    source = "The system usually issues a receipt. You cannot use a private card."
    raw = _raw()
    unsafe = compose_envelope_from_atoms(raw["atoms"], proposal_id="p", document_id="d",
                                        span_id="s", source_text=source)
    assert len(unsafe["rules"]) == 2
    assert unsafe["rules"][1]["rule_id"] == "r-002"
    effective, metadata = recompose_replay_effective_car(raw, source)
    assert len(effective["rules"]) == 1
    assert metadata["validated_atom_count"] == 2
    assert metadata["effective_rule_count"] == 1
    assert any(x["type"] == "downgraded_atom" for x in metadata["safeguard_diagnostics"])
    rule = effective["rules"][0]
    assert rule["rule_id"] == "r-001"
    assert rule["source_outcome"]["symbol_id"] == "must_not_use_a_private_card"


def test_replay_listing_must_bind_rule_body_and_not_only_identifier():
    name = 'RULE r-001 "Boolean condition / use a private card"\nWHEN TRUE\nASSERT TRUE IMPLIES must not use a private card'
    candidate = {"rule_id": "r-001", "replay_rendered_rule": name}
    log = f"  [r-001] {name}\nSOURCE frozen-span\n"
    assert _matches_replay_rule_listing(log, candidate)
    assert not _matches_replay_rule_listing(log.replace("WHEN TRUE", "WHEN fee paid"), candidate)
    assert not _matches_replay_rule_listing(log + log, candidate)
    assert not _matches_replay_rule_listing("Rules: r-001\n", candidate)
    assert not _matches_replay_rule_listing(log, {"rule_id": "r-001"})
