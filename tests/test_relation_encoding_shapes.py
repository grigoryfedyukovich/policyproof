"""Machine-checked backing for docs/rule_encoding_semantics.md §7.2.

Pins, for every (relation, condition polarity) pair, the exact `implies`
shape `compose_envelope_from_atoms` emits, plus the derived invariant that
makes `_necessity_components`'s recognized shape unambiguous:

    consequent is `not(ref(·))`  <=>  relation in {necessary, prohibits}

Every other relation (enables / obligation / None / exception /
alternative) emits a positive `ref` consequent. Consequently a positive
consequent carries no information about gating intent (the removed
"direct implication" necessity shape was indistinguishable from the
generic enables default), while a negated consequent can only originate
from a gating-type relation.

The final test characterizes a KNOWN, DOCUMENTED LIMITATION (not a
desired behavior): the antecedent-positive / consequent-negated shape is
not recognized by `_necessity_components`.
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
    ("prohibits", "positive"): "+>-",
    ("prohibits", "negative"): "->-",
}


@pytest.mark.parametrize(("relation", "cond_polarity"), sorted(_EXPECTED, key=str))
def test_relation_polarity_shape_table(relation, cond_polarity) -> None:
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
    gating = {"necessary", "prohibits"}
    for (relation, cond_polarity), shape in _EXPECTED.items():
        consequent_negated = shape.split(">")[-1] in {"-", "--"}
        assert consequent_negated == (relation in gating), (relation, cond_polarity)


def test_necessity_components_recognizes_both_negated_from_either_gating_relation(arc) -> None:
    for relation, cond_polarity in (("necessary", "positive"), ("prohibits", "negative")):
        components = arc._necessity_components(_as_expr(_compiled_assertion(relation, cond_polarity)))
        assert components is not None, (relation, cond_polarity)


def test_necessity_components_never_matches_positive_consequent_relations(arc) -> None:
    for relation in ("enables", None, "obligation", "exception", "alternative"):
        for cond_polarity in ("positive", "negative"):
            assert arc._necessity_components(_as_expr(_compiled_assertion(relation, cond_polarity))) is None


def test_known_gap_antecedent_positive_consequent_negated_is_not_recognized(arc) -> None:
    """Characterization of a documented limitation, not desired behavior
    (see rule_encoding_semantics.md §7.2): `implies(ref(G), not(ref(C)))`
    -- from necessary+negative-condition or prohibits+positive-condition --
    is not matched by `_necessity_components`.
    """
    for relation, cond_polarity in (("necessary", "negative"), ("prohibits", "positive")):
        assert arc._necessity_components(_as_expr(_compiled_assertion(relation, cond_polarity))) is None


def _as_expr(assertion: dict):
    from app.dsl.ast import Expr

    return Expr.model_validate(assertion)
