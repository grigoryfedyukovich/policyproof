"""B0+ metadata/interface tests that do not require a solver installation."""
from __future__ import annotations

from app.dsl.ast import Expr, PolicyModule
from app.dsl.hashes import module_semantic_hash
from app.llm.services import _coerce_single_atom_dict
from app.policy_builder.b0plus import (
    ACTOR_MISMATCH,
    actor_mismatch_reason,
    locate_source_quote,
    question_actor,
)
from app.policy_builder.relation_rules import compose_envelope_from_atoms


def _module(atoms: list[dict]) -> PolicyModule:
    env = compose_envelope_from_atoms(
        atoms, proposal_id="p", document_id="d", span_id="s"
    )
    return PolicyModule(module_id="b0plus-meta", declarations=env["declarations"], rules=env["rules"])


def test_question_actor_is_subject_anchored_and_handles_role_forms() -> None:
    assert question_actor("Are employers required to keep records?") == "employer"
    assert question_actor("Can the local authority inspect the premises?") == "authority"
    assert question_actor("Do agencies have to register?") == "agency"
    assert question_actor("Can I apply if the court has issued an order?") == "applicant"


def test_other_actor_label_matches_only_in_subject_position() -> None:
    module = _module([
        {
            "condition": {"expression": {"op": "bool", "bool_value": True}},
            "action": {
                "label": "collect gambling duty",
                "modality": "must",
                "actor": "other",
                "actor_label": "gambling operator",
            },
            "relation": "enables",
        }
    ])
    conclusion = Expr.ref("must_gambling_operator_collect_gambling_duty")
    assert actor_mismatch_reason(
        question_text="Does the gambling operator collect gambling duty?",
        conclusion_expr=conclusion,
        module=module,
    ) is None
    mismatch = actor_mismatch_reason(
        question_text="Do I collect gambling duty if a gambling operator approves it?",
        conclusion_expr=conclusion,
        module=module,
    )
    assert mismatch and ACTOR_MISMATCH in mismatch


def test_actor_hash_normalizes_redundant_metadata_but_tracks_conflicts() -> None:
    court = _module([
        {
            "condition": {"expression": {"op": "bool", "bool_value": True}},
            "action": {
                "label": "hand over management",
                "modality": "may",
                "actor": "court",
                "exclusive": True,
            },
            "relation": "enables",
        }
    ])
    stripped = []
    for decl in court.declarations:
        item = decl.model_dump(mode="json")
        item.pop("actor", None)
        item.pop("actor_label", None)
        item.pop("exclusive", None)
        stripped.append(item)
    same = PolicyModule(module_id=court.module_id, declarations=stripped, rules=court.rules)
    assert module_semantic_hash(court) == module_semantic_hash(same)

    applicant = _module([
        {
            "condition": {"expression": {"op": "bool", "bool_value": True}},
            "action": {"label": "claim", "modality": "may"},
            "relation": "enables",
        }
    ])
    changed = tuple(
        decl.model_copy(update={"actor": "court"}) if decl.symbol_id == "may_claim" else decl
        for decl in applicant.declarations
    )
    conflicting = applicant.model_copy(update={"declarations": changed})
    assert module_semantic_hash(applicant) != module_semantic_hash(conflicting)


def test_coercion_preserves_unknown_actor_instead_of_defaulting_to_applicant() -> None:
    fixed = _coerce_single_atom_dict(
        {
            "condition": {"expression": {"op": "bool", "bool_value": True}},
            "action": {"label": "pay duty", "modality": "must", "actor": "customer"},
            "relation": "enables",
        }
    )
    assert fixed["action"]["actor"] == "other"
    assert fixed["action"]["actor_label"] == "customer"


def test_coercion_fails_closed_on_ambiguous_top_level_actor() -> None:
    fixed = _coerce_single_atom_dict(
        {
            "condition": {"label": "approval received", "polarity": "positive"},
            "action": {"label": "claim", "modality": "may"},
            "relation": "enables",
            "actor": "employer",
        }
    )
    assert fixed["unsupported"] is not None
    assert "ambiguous between condition and action" in fixed["unsupported"]["reason"]


def test_source_quote_offsets_are_always_original_source_offsets() -> None:
    source = "You can claim if you are over 18."
    assert locate_source_quote(source, source) == (source, 0, len(source))
    assert locate_source_quote("You can claim", "You  can claim") is None


def test_condition_actor_identity_survives_composition() -> None:
    env = compose_envelope_from_atoms(
        [
            {
                "condition": {
                    "label": "approval received",
                    "polarity": "positive",
                    "actor": "employer",
                },
                "action": {"label": "claim", "modality": "may"},
                "relation": "enables",
            }
        ],
        proposal_id="p",
        document_id="d",
        span_id="s",
    )
    condition = env["rules"][0]["source_condition"]
    assert condition == {"op": "ref", "symbol_id": "has_employer_approval_received"}
    decl = next(d for d in env["declarations"] if d["symbol_id"] == "has_employer_approval_received")
    assert decl["actor"] == "employer"


def test_compound_condition_actor_scopes_each_fact() -> None:
    env = compose_envelope_from_atoms(
        [
            {
                "condition": {
                    "actor": "other",
                    "actor_label": "gambling operator",
                    "expression": {
                        "op": "and",
                        "args": [
                            {"op": "fact", "label": "licensed"},
                            {"op": "fact", "label": "registered"},
                        ],
                    },
                },
                "action": {"label": "offer bets", "modality": "may"},
                "relation": "enables",
            }
        ],
        proposal_id="p",
        document_id="d",
        span_id="s",
    )
    ids = {a["symbol_id"] for a in env["rules"][0]["source_condition"]["args"]}
    assert ids == {
        "has_gambling_operator_licensed",
        "has_gambling_operator_registered",
    }
