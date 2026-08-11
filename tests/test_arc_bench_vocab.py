from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
_BACKEND = _REPO_ROOT / "backend"
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))


def _load_arc_bench():
    spec = importlib.util.spec_from_file_location(
        "arc_bench", _REPO_ROOT / "bench" / "arc_bench.py",
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


_arc_bench = _load_arc_bench()


def test_distinct_subject_labels_are_never_batch_merged() -> None:
    """Regression (dev-13): "has reached state pension age" (the claimant)
    and "partner is under State Pension age" (a DIFFERENT person) score
    0.5 token-Jaccard on their shared predicate ("state pension age") once
    stopwords (which strip "your"/"his"/"her"/"their") are removed --
    exactly the in-batch clustering merge threshold. They must never be
    collapsed to the same symbol regardless of score.
    """
    answers = {
        "a1": {"condition": {"label": "has reached state pension age"}, "action": None},
        "a2": {"condition": {"label": "partner is under State Pension age"}, "action": None},
    }
    result = _arc_bench._normalize_vocabulary(answers)
    claimant_sid = result["has reached state pension age"]
    partner_sid = result["partner is under state pension age"]
    assert claimant_sid != partner_sid
    assert result["_metrics"]["batch_merges"] == 0


def test_genuine_same_subject_paraphrases_still_merge() -> None:
    """Sanity check: the distinct-subject guard must not block ordinary
    in-batch paraphrase merging when no distinct-subject marker is
    involved at all.
    """
    answers = {
        "a1": {"condition": {"label": "has paid Income Tax"}, "action": None},
        "a2": {"condition": {"label": "paid Income Tax in that tax year"}, "action": None},
    }
    result = _arc_bench._normalize_vocabulary(answers)
    assert result["has paid income tax"] == result["paid income tax in that tax year"]
    assert result["_metrics"]["batch_merges"] == 1


def test_same_distinct_subject_marker_on_both_sides_still_merges() -> None:
    """Two paraphrases that BOTH explicitly name the same other person
    ("partner") should still be free to merge on Jaccard score -- the
    guard only blocks merges where the marker sets DIFFER.
    """
    answers = {
        "a1": {"condition": {"label": "partner has reached State Pension age"}, "action": None},
        "a2": {"condition": {"label": "partner is over State Pension age"}, "action": None},
    }
    result = _arc_bench._normalize_vocabulary(answers)
    sid1 = result["partner has reached state pension age"]
    sid2 = result["partner is over state pension age"]
    assert sid1 == sid2


def _build_module(rules, decls):
    from app.dsl.ast import PolicyModule
    return PolicyModule(module_id="m-test", declarations=decls, rules=rules)


def test_outcome_candidate_context_surfaces_the_governing_rule() -> None:
    """Regression (dev-28): the compiled conclusion for "I want to pass
    responsibility of being deputy to my brother. Is this allowed?"
    matched must_not_hand_over_management_of_the_account -- a candidate
    that shares "hand over"/"pass" wording with the question, but whose
    actual rule is a narrow prohibition on one unilateral act, not a fact
    about whether the deputy role can be transferred at all.

    outcome_candidate_context must surface each candidate's real
    governing rule(s) (source name + structured English), not just leave
    the question compiler working from the bare symbol_id.
    """
    from app.dsl.ast import Expr, Rule
    from app.policy_builder.relation_rules import bool_symbol_decl

    def ref(sid):
        return Expr(op="ref", symbol_id=sid)

    def notref(sid):
        return Expr(op="not", arg=ref(sid))

    def implies(a, b):
        return Expr(op="implies", antecedent=a, consequent=b)

    r004 = Rule(
        rule_id="r-004",
        name="You cannot hand over management of the account - only the Court "
             "of Protection can appoint a new deputy.",
        assertion=implies(
            ref("authorised_by_the_court_of_protection"),
            notref("must_not_hand_over_management_of_the_account"),
        ),
    )
    decls = [
        bool_symbol_decl("authorised_by_the_court_of_protection", name="authorised by the Court of Protection", description="x", span_id="s"),
        bool_symbol_decl("must_not_hand_over_management_of_the_account", name="must not hand over management of the account", description="x", span_id="s"),
    ]
    module = _build_module([r004], decls)

    ctx = _arc_bench.outcome_candidate_context(
        module, ["must_not_hand_over_management_of_the_account"],
    )
    rendered = ctx["must_not_hand_over_management_of_the_account"]
    assert len(rendered) == 1
    assert "only the Court of Protection can appoint a new deputy" in rendered[0]
    assert "authorised by the Court of Protection" in rendered[0]


def test_outcome_candidate_context_omits_candidates_with_no_rule() -> None:
    """A candidate with no asserting rule (shouldn't normally happen, but
    infer_outcome_symbols and outcome_candidate_context are independent
    passes) must not appear in the context dict at all, rather than as an
    empty/misleading entry.
    """
    from app.policy_builder.relation_rules import bool_symbol_decl

    decls = [bool_symbol_decl("orphan_symbol", name="orphan", description="x", span_id="s")]
    module = _build_module([], decls)
    ctx = _arc_bench.outcome_candidate_context(module, ["orphan_symbol"])
    assert ctx == {}
