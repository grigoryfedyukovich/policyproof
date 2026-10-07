"""Machine-checked backing for docs/rule_encoding_semantics.md §7.2.

Pins, for every (relation, condition polarity) pair, the exact `implies`
shape `compose_envelope_from_atoms` emits, plus the derived invariant that
makes `_necessity_components`'s recognized shape unambiguous:

    consequent is `not(ref(·))`  <=>  relation == necessary

`prohibits` is Model A: a first-class must_not action, so it emits a
positive `ref(must_not_Y)` consequent (not Expr-level negation of may_Y).
Every other non-necessary relation also emits a positive `ref` consequent.

The final test pins the important negative-polarity case: its assertion
shape is not structurally recognizable as necessity, but explicit Rule
provenance still recovers the original necessary condition and outcome.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest
from app.policy_builder.relation_rules import compose_envelope_from_atoms

_REPO_ROOT = Path(__file__).resolve().parent.parent
_BACKEND = _REPO_ROOT / "backend"
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))


def _load_arc_bench():
    spec = importlib.util.spec_from_file_location("arc_bench", _REPO_ROOT / "bench" / "arc_bench.py")
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def arc():
    return _load_arc_bench()


def _compiled_assertion(relation: str | None, cond_polarity: str, action_modality: str = "may") -> dict:
    if relation == "exception":
        # B0+ no longer emits a standalone exception rule. The unused
        # relation_expr("exception") encoding is still the historical
        # implies(¬C, A) shape; compose attaches or taints instead.
        from app.policy_builder.relation_rules import relation_expr
        ant = (
            {"op": "ref", "symbol_id": "has_x"}
            if cond_polarity == "positive"
            else {"op": "not", "arg": {"op": "ref", "symbol_id": "has_x"}}
        )
        return relation_expr(ant, {"op": "ref", "symbol_id": "may_y"}, "has_x", "exception", cond_polarity, action_modality)
    atom = {
        "condition": {"label": "X", "polarity": cond_polarity, "symbol_id": None, "group": None},
        "action": {"label": "Y", "modality": action_modality, "symbol_id": None, "group": None},
        "relation": relation,
        "unsupported": None,
    }
    env = compose_envelope_from_atoms([atom], proposal_id="p", document_id="d", span_id="s")
    assert len(env["rules"]) == 1
    return env["rules"][0]["assertion"]


def _shape(assertion: dict) -> str:
    """Compact shape string: antecedent polarity / consequent polarity."""
    assert assertion["op"] == "implies"

    def pol(e: dict) -> str:
        if e["op"] == "ref":
            return "+"
        if e["op"] == "not" and e["arg"]["op"] == "ref":
            return "-"
        if e["op"] == "not" and e["arg"]["op"] == "not":
            return "--"  # composer emits `exception` + negative polarity unsimplified
        raise AssertionError(f"unexpected sub-expression {e}")

    return f"{pol(assertion['antecedent'])}>{pol(assertion['consequent'])}"


# (relation, condition polarity) -> "<antecedent>><consequent>" (+ ref, - not(ref), -- not(not(ref)))
_EXPECTED = {
    ("enables", "positive"): "+>+",
    ("enables", "negative"): "->+",
    (None, "positive"): "+>+",
    (None, "negative"): "->+",
    ("obligation", "positive"): "+>+",
    ("obligation", "negative"): "->+",
    ("exception", "positive"): "->+",
    ("exception", "negative"): "-->+",
    ("alternative", "positive"): "->+",
    ("alternative", "negative"): "->+",
    ("necessary", "positive"): "->-",
    ("necessary", "negative"): "+>-",
    ("prohibits", "positive"): "+>+",
    ("prohibits", "negative"): "->+",
}


@pytest.mark.parametrize(("relation", "cond_polarity"), sorted(_EXPECTED, key=str))
def test_relation_polarity_shape_table(relation, cond_polarity) -> None:
    if relation is None:
        from app.policy_builder.relation_rules import relation_expr
        with pytest.raises(ValueError):
            relation_expr({"op":"bool", "bool_value":True}, {"op":"ref", "symbol_id":"may_vote"}, "g", None, cond_polarity)
        return
    assert _shape(_compiled_assertion(relation, cond_polarity)) == _EXPECTED[(relation, cond_polarity)]




@pytest.mark.parametrize("action_modality", ["may", "must", "must_not"])
@pytest.mark.parametrize("cond_polarity", ["positive", "negative"])
def test_action_modality_never_changes_necessity_shape(action_modality, cond_polarity) -> None:
    """Modality is baked into the action's symbol name, never into an Expr-level negation."""
    assert (
        _shape(_compiled_assertion("necessary", cond_polarity, action_modality))
        == _EXPECTED[("necessary", cond_polarity)]
    )


def test_negated_consequent_iff_gating_relation() -> None:
    gating = {"necessary"}
    for (relation, cond_polarity), shape in _EXPECTED.items():
        consequent_negated = shape.split(">")[-1] in {"-", "--"}
        assert consequent_negated == (relation in gating), (relation, cond_polarity)


@pytest.mark.parametrize("action_modality", ["may", "must", "must_not"])
def test_prohibits_always_compiles_to_must_not_symbol(action_modality) -> None:
    """Model A: prohibits + any modality → must_not_Y, never ¬may_Y."""
    assertion = _compiled_assertion("prohibits", "positive", action_modality)
    cons = assertion["consequent"]
    assert cons["op"] == "ref"
    assert str(cons["symbol_id"]).startswith("must_not_")


def test_necessity_components_recognizes_both_negated_from_either_gating_relation(arc) -> None:
    components = arc._necessity_components(_as_expr(_compiled_assertion("necessary", "positive")))
    assert components is not None


def test_necessity_components_never_matches_positive_consequent_relations(arc) -> None:
    for relation in ("enables", "obligation", "exception", "alternative", "prohibits"):
        for cond_polarity in ("positive", "negative"):
            assert arc._necessity_components(_as_expr(_compiled_assertion(relation, cond_polarity))) is None



def test_negative_polarity_necessity_is_recovered_from_explicit_metadata(arc) -> None:
    atom = {
        "condition": {"label": "X", "polarity": "negative", "symbol_id": None, "group": None},
        "action": {"label": "Y", "modality": "may", "symbol_id": None, "group": None},
        "relation": "necessary",
        "unsupported": None,
    }
    env = compose_envelope_from_atoms([atom], proposal_id="p", document_id="d", span_id="s")
    from app.dsl.ast import Rule

    rule = Rule.model_validate(env["rules"][0])
    # Shape alone is deliberately insufficient: negative guard necessity is X -> ¬Y.
    assert arc._necessity_components(rule.assertion) is None
    assert rule.source_relation == "necessary"
    assert arc._necessity_components_for_rule(rule) == (rule.source_condition, rule.source_outcome)


def _as_expr(assertion: dict):
    from app.dsl.ast import Expr

    return Expr.model_validate(assertion)
