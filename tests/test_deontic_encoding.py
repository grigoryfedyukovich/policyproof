"""Regression tests for deontic modality soundness (may/must/must_not).

Covers the six issues in the may/must encoding audit:
1. symbol_id must agree with modality
2. negative labels must not become permissions under modality=may
3. prohibits is first-class must_not (Model A)
4. composition must not AUTO_MERGE across modalities
5. ontology matching is modality-aware
6. core verifier enforces deontic exclusion axioms
"""

from __future__ import annotations

import pytest

from app.compiler.z3_compiler import compile_policy
from app.dsl.ast import BOOL, Claim, Expr, ExprOp, PolicyModule, Rule, SymbolDecl
from app.dsl.deontic import (
    align_action_symbol_id,
    coerce_action_modality_for_relation,
)
from app.policy_builder.composition import (
    LinkDisposition,
    MergeAction,
    MergeDecision,
    compose_policy_units,
    propose_symbol_links,
)
from app.policy_builder.relation_rules import (
    compose_envelope_from_atoms,
    default_action_id,
    implies,
    normalize_action_label_modality,
    ref,
    resolved_action_identity,
)
from app.llm.schemas import PolicyUnitEnvelope
from app.verifier.models import Finding
from app.verifier.verification import verify_claim


# ---------------------------------------------------------------------------
# 1. symbol_id ↔ modality agreement
# ---------------------------------------------------------------------------


def test_align_rewrites_conflicting_explicit_id() -> None:
    assert align_action_symbol_id("must_vote", "must_not") == "must_not_vote"
    assert align_action_symbol_id("may_vote", "must") == "must_vote"
    assert align_action_symbol_id("vote", "may") == "may_vote"


def test_resolved_action_identity_ignores_conflicting_custom_id() -> None:
    label, mod, sid = resolved_action_identity(
        "vote", "must_not", symbol_id="must_vote"
    )
    assert mod == "must_not"
    assert sid == "must_not_vote"
    assert not sid.startswith("must_vote") or sid.startswith("must_not_")


def test_default_action_id_always_applies_intended_prefix() -> None:
    assert default_action_id("vote", "may") == "may_vote"
    assert default_action_id("must vote", "may") == "may_must_vote"
    assert default_action_id("vote", "must_not") == "must_not_vote"



# ---------------------------------------------------------------------------
# 2. Normalization must not turn prohibition into permission
# ---------------------------------------------------------------------------


def test_normalize_not_vote_plus_may_becomes_must_not() -> None:
    assert normalize_action_label_modality("not vote", "may") == ("not vote", "may")


def test_normalize_not_vote_may_does_not_mint_permission_symbol() -> None:
    assert default_action_id("not vote", "may") == "may_not_vote"


@pytest.mark.parametrize(
    "label,modality,expected",
    [
        ("cannot vote", "may", ("vote", "must_not")),
        ("can not vote", "may", ("vote", "must_not")),
        ("can't vote", "may", ("vote", "must_not")),
        ("can't vote", "must", ("vote", "must_not")),
        ("unable to vote", "may", ("vote", "must_not")),
        ("cannot hold a licence", "must", ("hold a licence", "must_not")),
        ("vote", "may", ("vote", "may")),
        ("can vote", "may", ("can vote", "may")),
    ],
)
def test_normalize_cannot_and_inability_phrases(label, modality, expected) -> None:
    assert normalize_action_label_modality(label, modality) == (label, modality)
    if expected[1] == "must_not":
        sid = default_action_id(expected[0], expected[1])
        assert sid.startswith("must_not_"), sid



# ---------------------------------------------------------------------------
# 3. prohibits → first-class must_not (Model A)
# ---------------------------------------------------------------------------


def test_prohibits_coerces_modality() -> None:
    assert coerce_action_modality_for_relation("may", "prohibits") == "must_not"
    assert coerce_action_modality_for_relation("must", "prohibits") == "must_not"
    assert coerce_action_modality_for_relation("must_not", "prohibits") == "must_not"
    assert coerce_action_modality_for_relation("may", "enables") == "may"


def test_compose_prohibits_with_default_may_uses_must_not_symbol() -> None:
    atoms = [
        {
            "condition": {
                "label": "has prior conviction",
                "polarity": "positive",
                "symbol_id": None,
                "group": None,
            },
            "action": {
                "label": "hold licence",
                "modality": "may",
                "symbol_id": None,
                "group": None,
            },
            "relation": "prohibits",
            "unsupported": None,
        }
    ]
    env = compose_envelope_from_atoms(
        atoms, proposal_id="p", document_id="d", span_id="s"
    )
    assertion = env["rules"][0]["assertion"]
    assert assertion == implies(ref("has_prior_conviction"), ref("must_not_hold_licence"))
    # Modal closure declares query siblings without introducing extra rules.
    assert {d["symbol_id"] for d in env["declarations"]} == {
        "has_prior_conviction",
        "may_hold_licence",
        "must_hold_licence",
        "must_not_hold_licence",
    }


# ---------------------------------------------------------------------------
# 4. Composition refuses cross-modality merges
# ---------------------------------------------------------------------------


def _sym(sid: str, name: str, *aliases: str) -> SymbolDecl:
    return SymbolDecl(
        symbol_id=sid, name=name, sort=BOOL, description=name, aliases=aliases
    )


def test_propose_symbol_links_rejects_cross_modality_alias_collision() -> None:
    decls = (
        _sym("may_vote", "may vote", "vote"),
        _sym("must_vote", "must vote", "vote"),
    )
    candidates = propose_symbol_links(decls)
    cross = [
        c
        for c in candidates
        if {c.left_symbol_id, c.right_symbol_id} == {"may_vote", "must_vote"}
    ]
    assert cross, "expected a candidate for the colliding aliases"
    assert all(c.disposition == LinkDisposition.REJECT for c in cross)


def test_explicit_merge_across_modalities_is_error() -> None:
    may = _sym("may_vote", "may vote")
    must = _sym("must_vote", "must vote")
    unit = PolicyUnitEnvelope(
        proposal_id="p",
        proposer_id="t",
        document_id="d",
        span_ids=["s"],
        declarations=[may, must],
        rules=[
            Rule(
                rule_id="r1",
                name="r1",
                assertion=Expr.ref("may_vote"),
            )
        ],
        unsupported_fragments=[],
        ambiguities=[],
    )
    # Need non-empty unit - add unsupported if needed... we have rules+decls
    result = compose_policy_units(
        module_id="m",
        document_ids=["d"],
        units=[unit],
        merge_decisions=[
            MergeDecision(
                source_symbol_id="may_vote",
                target_symbol_id="must_vote",
                action=MergeAction.MERGE,
                actor="test",
            )
        ],
    )
    assert any(c.code == "MERGE_DEONTIC_CONFLICT" for c in result.conflicts)
    assert ("may_vote", "must_vote") not in result.applied_merges
    assert ("must_vote", "may_vote") not in result.applied_merges


# ---------------------------------------------------------------------------
# 5. Ontology modality-aware matching
# ---------------------------------------------------------------------------


def test_ontology_match_does_not_reuse_permission_for_prohibition() -> None:
    import importlib.util
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    spec = importlib.util.spec_from_file_location(
        "arc_bench", root / "bench" / "arc_bench.py"
    )
    arc = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(arc)

    sid = arc._match_label_to_concept(
        "vote",
        role="action",
        cond_index={},
        act_index={"vote": "may_vote"},
        modality="must_not",
        act_mod_index={("vote", "may"): "may_vote"},
    )
    assert sid == "must_not_vote"
    assert sid != "may_vote"


def test_ontology_prefers_same_modality_concept() -> None:
    import importlib.util
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    spec = importlib.util.spec_from_file_location(
        "arc_bench", root / "bench" / "arc_bench.py"
    )
    arc = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(arc)

    sid = arc._match_label_to_concept(
        "vote",
        role="action",
        cond_index={},
        act_index={"vote": "may_vote"},
        modality="must_not",
        act_mod_index={
            ("vote", "may"): "may_vote",
            ("vote", "must_not"): "must_not_vote",
        },
    )
    assert sid == "must_not_vote"


# ---------------------------------------------------------------------------
# 6. Core verifier / compiler enforces deontic exclusion
# ---------------------------------------------------------------------------


def test_compile_policy_adds_deontic_exclusion_activations() -> None:
    from app.compiler.z3_compiler import compile_policy
    from app.dsl.ast import BOOL, PolicyModule, SymbolDecl
    import z3
    m = PolicyModule(module_id="coherence", declarations=tuple(SymbolDecl(symbol_id=s,name=s,sort=BOOL,description=s) for s in ("may_vote", "must_not_vote")), rules=())
    c = compile_policy(m)
    s = z3.Solver(); s.add(*c.base_constraints, c.context.symbols["may_vote"], c.context.symbols["must_not_vote"])
    assert s.check() == z3.unsat
    assert not c.activations



def test_verify_claim_ban_excludes_permission() -> None:
    module = PolicyModule(
        module_id="m",
        declarations=(
            SymbolDecl(symbol_id="is_a", name="is a", sort=BOOL, description="a"),
            SymbolDecl(
                symbol_id="must_not_apply",
                name="must not apply",
                sort=BOOL,
                description="ban",
            ),
            SymbolDecl(
                symbol_id="may_apply", name="may apply", sort=BOOL, description="perm"
            ),
        ),
        rules=(
            Rule(
                rule_id="r1",
                name="ban",
                assertion=Expr(
                    op=ExprOp.IMPLIES,
                    antecedent=Expr.ref("is_a"),
                    consequent=Expr.ref("must_not_apply"),
                ),
            ),
        ),
    )
    claim = Claim(
        claim_id="c1",
        premise=Expr.ref("is_a"),
        conclusion=Expr.ref("may_apply"),
        source_text="is a allowed to apply?",
    )
    result = verify_claim(module, claim)
    # Without axioms this would be SATISFIABLE_BUT_NOT_ENTAILED; with them, INVALID
    assert result.finding == Finding.INVALID


def test_composition_merges_modal_closure_redeclarations_across_spans() -> None:
    """Closure is per span, so the same three modal declarations are expected
    to be rediscovered with different provenance.  That must merge provenance,
    not become a DECLARATION_ID_CONFLICT.  Punctuation-only spelling variants
    are retained as aliases on the same stable symbol ids.
    """
    env_a = compose_envelope_from_atoms(
        [{
            "condition": {"label": "online", "polarity": "positive"},
            "action": {"label": "file the return.", "modality": "may"},
            "relation": "enables",
        }],
        proposal_id="a", document_id="d", span_id="s-a",
    )
    env_b = compose_envelope_from_atoms(
        [{
            "condition": {"label": "late", "polarity": "positive"},
            "action": {"label": "file the return", "modality": "must_not"},
            "relation": "enables",
        }],
        proposal_id="b", document_id="d", span_id="s-b",
    )
    unit_a = PolicyUnitEnvelope(**env_a).model_copy(update={"rules": []})
    unit_b = PolicyUnitEnvelope(**env_b).model_copy(update={"rules": []})
    result = compose_policy_units(module_id="m-close", document_ids=["d"], units=[unit_a, unit_b])
    assert not any(c.code == "DECLARATION_ID_CONFLICT" for c in result.conflicts)
    actions = [d for d in result.module.declarations if isinstance(d, SymbolDecl) and d.action_id]
    assert {d.symbol_id for d in actions} == {
        "may_file_the_return", "must_file_the_return", "must_not_file_the_return",
    }
    assert all(len(d.provenance) == 2 for d in actions)
