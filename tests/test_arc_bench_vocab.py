from __future__ import annotations

from _arc_source import arc_bench_source, arc_bench_tree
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


def test_distinct_degree_labels_are_never_batch_merged() -> None:
    """Regression (dev-119, bench trace archive): "pay VAT" (a full-
    exemption fact, modality=must_not) and "pay reduced VAT" (a partial-
    rate fact, modality=must) share every other token ("pay", "vat"), so
    they score 0.667 token-Jaccard once "reduced" is the only difference
    -- well above the 0.5 in-batch merge threshold. _cluster() collapsed
    them onto one symbol_id, and the "must" side (no compensating
    not_ref() logic exists for that direction, unlike the must/must_not
    collision case) then asserted "if over 60, full VAT exemption" for a
    fact that was actually only a partial discount -- a genuine soundness
    bug, not a display issue, since the wrong symbol_id reaches Z3. They
    must never be collapsed to the same symbol regardless of score.
    """
    answers = {
        "a1": {"condition": None, "action": {"label": "pay VAT", "modality": "must_not"}},
        "a2": {"condition": None, "action": {"label": "pay reduced VAT", "modality": "must"}},
    }
    result = _arc_bench._normalize_vocabulary(answers)
    full_sid = result["pay vat"]
    reduced_sid = result["pay reduced vat"]
    assert full_sid != reduced_sid
    assert result["_metrics"]["batch_merges"] == 0


def test_same_distinct_degree_marker_on_both_sides_still_merges() -> None:
    """Two paraphrases that BOTH explicitly name the same degree/amount
    marker ("reduced") should still be free to merge on Jaccard score --
    the guard only blocks merges where the marker sets DIFFER, same as
    the analogous subject-marker sanity check above.
    """
    answers = {
        "a1": {"condition": None, "action": {"label": "pay reduced VAT", "modality": "must"}},
        "a2": {"condition": None, "action": {"label": "pay a reduced rate of VAT", "modality": "must"}},
    }
    result = _arc_bench._normalize_vocabulary(answers)
    sid1 = result["pay reduced vat"]
    sid2 = result["pay a reduced rate of vat"]
    assert sid1 == sid2


def test_temporal_qualifier_labels_are_never_batch_merged() -> None:
    """Generalized clustering guard: temporal qualifier in the token-level
    diff must block a merge. "claim backdated" vs "claim" share the token
    "claim"; without the general distinguisher they would merge on high
    Jaccard even though one asserts backdating and the other does not.
    """
    answers = {
        "a1": {"condition": {"label": "claim backdated"}, "action": None},
        "a2": {"condition": {"label": "claim"}, "action": None},
    }
    result = _arc_bench._normalize_vocabulary(answers)
    assert result["claim backdated"] != result["claim"]
    assert result["_metrics"]["batch_merges"] == 0


def test_before_after_temporal_labels_are_never_batch_merged() -> None:
    """"before registration" vs "after registration" differ only on the
    temporal axis; token Jaccard on the shared "registration" is high
    enough that a bare Jaccard merge would collapse them.
    """
    answers = {
        "a1": {"condition": {"label": "before registration"}, "action": None},
        "a2": {"condition": {"label": "after registration"}, "action": None},
    }
    result = _arc_bench._normalize_vocabulary(answers)
    assert result["before registration"] != result["after registration"]
    assert result["_metrics"]["batch_merges"] == 0


def test_numeric_threshold_labels_are_never_batch_merged() -> None:
    """Generalized clustering guard: a number in the token-level symmetric
    difference must block a merge. "at least 50 employees" and "at least
    5 employees" share every non-numeric token; without digit detection
    they would merge despite asserting different thresholds.
    """
    answers = {
        "a1": {"condition": {"label": "at least 50 employees"}, "action": None},
        "a2": {"condition": {"label": "at least 5 employees"}, "action": None},
    }
    result = _arc_bench._normalize_vocabulary(answers)
    assert result["at least 50 employees"] != result["at least 5 employees"]
    assert result["_metrics"]["batch_merges"] == 0


def test_same_numeric_threshold_paraphrases_still_merge() -> None:
    """Sanity: two labels that both state the *same* numeric threshold
    (and otherwise paraphrase with Jaccard ≥ 0.5) must still be free to
    merge — the numeric guard only fires when the *numbers differ*.
    """
    answers = {
        "a1": {"condition": {"label": "at least 50 employees"}, "action": None},
        "a2": {"condition": {"label": "at least 50 employees employed"}, "action": None},
    }
    result = _arc_bench._normalize_vocabulary(answers)
    assert result["at least 50 employees"] == result["at least 50 employees employed"]
    assert result["_metrics"]["batch_merges"] == 1


def test_distinct_action_modality_is_never_batch_merged() -> None:
    """Negation/modal-scope pass beyond the must/must_not collision fixed
    downstream for dev-125 (relation_rules.atom_to_expr): "pay VAT"
    (modality=must_not) and "pay the VAT" (modality=must) differ by only
    a stopword in the label text ("the"), so token-Jaccard is 1.0 and
    neither the subject phrase guard nor the general token-diff guard
    (which only sees label tokens, not fields) can catch this. Confirmed
    this collapses onto one symbol_id without the field-level guard,
    silently discarding whichever side's obligation lost the coin flip on
    which label was "shortest" -- the same soundness shape as dev-119
    (wrong symbol_id reaches Z3), just triggered by a structured field
    instead of a label word.
    """
    answers = {
        "a1": {"condition": None, "action": {"label": "pay VAT", "modality": "must_not"}},
        "a2": {"condition": None, "action": {"label": "pay the VAT", "modality": "must"}},
    }
    result = _arc_bench._normalize_vocabulary(answers)
    assert result["pay vat"] != result["pay the vat"]
    assert result["_metrics"]["batch_merges"] == 0


def test_same_action_modality_paraphrases_still_merge() -> None:
    """Sanity: two action paraphrases that both carry the SAME modality
    must still be free to merge on Jaccard score -- the modality guard
    only blocks merges where the modality actually differs.
    """
    answers = {
        "a1": {"condition": None, "action": {"label": "pay VAT", "modality": "must"}},
        "a2": {"condition": None, "action": {"label": "pay the VAT", "modality": "must"}},
    }
    result = _arc_bench._normalize_vocabulary(answers)
    assert result["pay vat"] == result["pay the vat"]
    assert result["_metrics"]["batch_merges"] == 1


def test_condition_polarity_is_deliberately_not_guarded() -> None:
    """Documents a deliberate asymmetry so a future pass doesn't "fix" it
    by analogy to the action-modality guard above: unlike modality,
    polarity never participates in a condition's symbol_id at all
    (_match_label_to_concept(role="condition") doesn't look at it), and
    the atom-extraction contract requires the SAME positive-form label
    for a fact and its negation ("has reached state pension age" with
    polarity=positive vs polarity=negative), with atom_to_expr() wrapping
    not_ref(sid) purely from the per-atom polarity field downstream.
    Sharing one symbol_id here is correct by design -- blocking the merge
    on differing polarity would fragment one predicate into two
    symbol_ids, manufacturing exactly the kind of recall-damaging
    duplicate the DUPLICATE_DECLARATION_NAME investigation is about
    (see bench/AGENT3_FINDINGS.md), not fixing a soundness bug.
    """
    answers = {
        "a1": {"condition": {"label": "has reached state pension age", "polarity": "positive"}, "action": None},
        "a2": {"condition": {"label": "has reached state pension age", "polarity": "negative"}, "action": None},
    }
    result = _arc_bench._normalize_vocabulary(answers)
    assert result["has reached state pension age"] is not None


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


def test_bare_unsupported_fragment_shape_detected() -> None:
    """Regression (dev-29): the scenario compiler sometimes returns a bare
    {"text": ..., "reason": ...} object instead of the full required
    envelope when it can't match anything in the text to the policy
    vocabulary -- the same shape Phase 1's unsupported_fragments entries
    use, just surfacing at the top level instead of nested. This used to
    be an opaque wall of 7 unrelated "field required" Pydantic errors.
    """
    raw = {
        "text": "I'm a 35 years old woman ... would have to stop working.",
        "reason": "The provided text contains ... the policy vocabulary.",
    }
    result = _arc_bench._bare_unsupported_fragment_shape(raw)
    assert result == {"text": raw["text"], "reason": raw["reason"]}


def test_bare_unsupported_fragment_shape_ignores_valid_envelopes() -> None:
    """A genuinely valid envelope (has "premise" alongside the required
    identity fields) must never be misdetected as the bare-fragment shape.
    """
    valid = {
        "schema_version": "0.2", "translator_id": "t", "policy_model_id": "m",
        "policy_semantic_hash": "h", "premise": {"op": "bool", "bool_value": True},
    }
    assert _arc_bench._bare_unsupported_fragment_shape(valid) is None


def test_bare_unsupported_fragment_shape_ignores_other_malformed_responses() -> None:
    """Regression guard: this detector is intentionally narrow. Other,
    unrelated malformed shapes (dev-34/dev-89's hallucinated form-field-
    style objects) must fall through to normal validation error reporting
    rather than being silently (and wrongly) swallowed by this check.
    """
    other_malformed = {"symbolId": "x", "name": "y", "type": "z"}
    assert _arc_bench._bare_unsupported_fragment_shape(other_malformed) is None


def test_bare_unsupported_fragment_detector_never_synthesizes_a_premise() -> None:
    """Critical safety property: _bare_unsupported_fragment_shape must be
    purely diagnostic and must NEVER be usable to build a placeholder
    envelope that continues to verification.
    _BenchPremiseEnvelope has no "matched"/abstain flag -- the premise it
    returns is taken as-is straight into the Z3 entailment check with no
    guard, so a placeholder bool_value=False premise would make
    "Rules ∧ FALSE ⊨ Conclusion" vacuously entailed for *any* conclusion,
    silently creating a new, systematic false-positive class. This test
    locks in that the function's return shape is just {"text", "reason"}
    -- never anything containing an "op" (Expr) key that could be reused
    as a premise/conclusion.
    """
    raw = {"text": "some unmatched scenario text", "reason": "no match"}
    result = _arc_bench._bare_unsupported_fragment_shape(raw)
    assert set(result.keys()) == {"text", "reason"}
    assert "op" not in result
    assert "premise" not in result
    assert "conclusion" not in result


def _rule(rule_id, name, assertion):
    from app.dsl.ast import Rule
    return Rule(rule_id=rule_id, name=name, assertion=assertion)


def test_necessity_components_detects_the_exact_shape() -> None:
    """_necessity_components must recognize necessity_implies()'s own
    output shape (implies(not(X), not(Y))) and recover (X, Y).

    necessity_implies() itself returns a plain dict (relation_rules.py's
    internal composition helpers work on raw dicts, coerced to Expr only
    once they land in a validated Rule/PolicyModule) -- go through a Rule
    the same way the real pipeline does, rather than feeding the raw dict
    straight to the detector.
    """
    from app.policy_builder.relation_rules import necessity_implies, ref

    ant, cons = ref("a"), ref("b")
    rule = _rule("r-001", "test", necessity_implies(ant, cons))
    result = _arc_bench._necessity_components(rule.assertion)
    assert result is not None
    x, y = result
    assert x.symbol_id == "a"
    assert y.symbol_id == "b"


def test_necessity_components_ignores_plain_sufficiency_rules() -> None:
    """A plain sufficiency rule (implies(X, Y), no negation at all) must
    not be misdetected as necessity-shaped.
    """
    from app.dsl.ast import Expr
    from app.policy_builder.relation_rules import ref

    assertion = Expr(op="implies", antecedent=ref("a"), consequent=ref("b"))
    assert _arc_bench._necessity_components(assertion) is None


def test_necessity_components_ignores_single_negation_shapes() -> None:
    """"prohibits" (implies(ant, NOT cons)) and "exception"
    (implies(NOT ant, cons)) each negate only ONE side -- neither must be
    misdetected as the necessity (double-negation) shape.
    """
    from app.dsl.ast import Expr
    from app.policy_builder.relation_rules import not_ref, ref

    prohibits = Expr(op="implies", antecedent=ref("a"), consequent=not_ref("b"))
    exception = Expr(op="implies", antecedent=not_ref("a"), consequent=ref("b"))
    assert _arc_bench._necessity_components(prohibits) is None
    assert _arc_bench._necessity_components(exception) is None


def test_heuristic_sufficiency_rules_permanently_disabled_for_sole_governing_necessity_rule() -> None:
    """Regression guard for the deliberate retirement (see
    build_heuristic_sufficiency_rules's docstring: 'never synthesize a
    rule from missing information'): even the exact shape this mechanism
    was originally built for (dev-40's sole-governing necessity rule --
    "The donor must: have paid Income Tax" -- where the premise can only
    ever fail to disprove the outcome, never prove it) must not produce a
    heuristic rule. A labeled PASS_HEURISTIC is still an unsupported
    affirmative answer.
    """
    from app.dsl.ast import PolicyModule
    from app.policy_builder.relation_rules import bool_symbol_decl, necessity_implies, ref

    r001 = _rule(
        "r-001", "The donor must: have paid at least as much in Income Tax",
        necessity_implies(ref("has_paid_income_tax"), ref("may_claim_back_donation_refund")),
    )
    decls = [
        bool_symbol_decl("has_paid_income_tax", name="paid Income Tax", description="x", span_id="s"),
        bool_symbol_decl("may_claim_back_donation_refund", name="claim back donation refund", description="x", span_id="s"),
    ]
    module = PolicyModule(module_id="m1", declarations=decls, rules=[r001])
    assert _arc_bench.build_heuristic_sufficiency_rules(module) == []


def test_heuristic_sufficiency_rule_withheld_when_another_rule_also_governs() -> None:
    """Sole-governor guard: if a SECOND rule already asserts the same
    outcome symbol, there's visible evidence of "more to the story" for
    that symbol -- the heuristic companion must not be built.
    """
    from app.dsl.ast import Expr, PolicyModule
    from app.policy_builder.relation_rules import bool_symbol_decl, necessity_implies, ref

    r001 = _rule(
        "r-001", "The donor must: have paid Income Tax",
        necessity_implies(ref("has_paid_income_tax"), ref("may_claim_back_donation_refund")),
    )
    r002 = _rule(
        "r-002", "Some other rule about the same outcome",
        Expr(op="implies", antecedent=ref("other_condition"), consequent=ref("may_claim_back_donation_refund")),
    )
    decls = [
        bool_symbol_decl("has_paid_income_tax", name="paid Income Tax", description="x", span_id="s"),
        bool_symbol_decl("other_condition", name="other condition", description="x", span_id="s"),
        bool_symbol_decl("may_claim_back_donation_refund", name="claim back donation refund", description="x", span_id="s"),
    ]
    module = PolicyModule(module_id="m2", declarations=decls, rules=[r001, r002])
    assert _arc_bench.build_heuristic_sufficiency_rules(module) == []


def test_heuristic_sufficiency_rules_permanently_disabled_for_multiple_necessity_rules() -> None:
    """Regression guard for the deliberate retirement: dev-40's real
    composed-module shape (two "must:" sentences becoming two separate
    necessity rules governing the same outcome symbol) must also not
    produce a heuristic rule, even though this is the ordinary,
    most-common shape the mechanism used to specifically target.
    """
    from app.dsl.ast import PolicyModule
    from app.policy_builder.relation_rules import bool_symbol_decl, necessity_implies, ref

    r001 = _rule(
        "r-001", "The donor must: have paid at least as much in Income Tax",
        necessity_implies(ref("has_paid_income_tax"), ref("may_claim_back_25p")),
    )
    r002 = _rule(
        "r-002", "The donor must: make a Gift Aid declaration",
        necessity_implies(ref("has_made_gift_aid_declaration"), ref("may_claim_back_25p")),
    )
    decls = [
        bool_symbol_decl("has_paid_income_tax", name="paid Income Tax", description="x", span_id="s"),
        bool_symbol_decl("has_made_gift_aid_declaration", name="made Gift Aid declaration", description="x", span_id="s"),
        bool_symbol_decl("may_claim_back_25p", name="claim back 25p", description="x", span_id="s"),
    ]
    module = PolicyModule(module_id="m3", declarations=decls, rules=[r001, r002])
    assert _arc_bench.build_heuristic_sufficiency_rules(module) == []


def test_heuristic_pass_never_promotes_an_inconclusive_primary_finding() -> None:
    """End-to-end safety property, run against the real verifier (not just
    the rule-building function): with the heuristic mechanism permanently
    disabled, a primary SATISFIABLE_BUT_NOT_ENTAILED finding must stay
    exactly that -- adding build_heuristic_sufficiency_rules's (always
    empty) output to the module's rules is a no-op, so there is no path
    left by which an inconclusive primary result gets promoted to VALID.
    An explicitly-false necessary condition must still resolve to
    INVALID, unaffected by any of this.
    """
    from app.dsl.ast import Claim, PolicyModule
    from app.policy_builder.relation_rules import bool_symbol_decl, necessity_implies, not_ref, ref
    from app.verifier.models import Finding
    from app.verifier.verification import verify_claim

    r001 = _rule(
        "r-001", "The donor must: have paid Income Tax",
        necessity_implies(ref("has_paid_income_tax"), ref("may_claim_back_donation_refund")),
    )
    decls = [
        bool_symbol_decl("has_paid_income_tax", name="paid Income Tax", description="x", span_id="s"),
        bool_symbol_decl("may_claim_back_donation_refund", name="claim back donation refund", description="x", span_id="s"),
    ]
    module = PolicyModule(module_id="m1", declarations=decls, rules=[r001])

    # Positive case: condition satisfied -> primary inconclusive, and stays
    # inconclusive -- no heuristic rule is ever added to promote it.
    claim_yes = Claim(
        claim_id="c-001", premise=ref("has_paid_income_tax"),
        conclusion=ref("may_claim_back_donation_refund"), source_text="paid tax",
    )
    primary_yes = verify_claim(claim=claim_yes, module=module, timeout_ms=5000)
    assert primary_yes.finding == Finding.SATISFIABLE_BUT_NOT_ENTAILED
    heuristics = _arc_bench.build_heuristic_sufficiency_rules(module)
    assert heuristics == []
    heuristic_module = module.model_copy(update={"rules": [*module.rules, *heuristics]})
    secondary_yes = verify_claim(claim=claim_yes, module=heuristic_module, timeout_ms=5000)
    assert secondary_yes.finding == Finding.SATISFIABLE_BUT_NOT_ENTAILED

    # Negative case: condition explicitly false -> primary already INVALID,
    # unaffected by any of this either way.
    claim_no = Claim(
        claim_id="c-002", premise=not_ref("has_paid_income_tax"),
        conclusion=ref("may_claim_back_donation_refund"), source_text="did not pay tax",
    )
    primary_no = verify_claim(claim=claim_no, module=module, timeout_ms=5000)
    assert primary_no.finding == Finding.INVALID


# ---------------------------------------------------------------------------
# _parse_atom_response -- role-gated relation null-out + enum coercion
# ---------------------------------------------------------------------------
#
# The atom-extraction prompt already states "relation -- ONLY fill when
# role=root", but the model doesn't reliably follow it (confirmed live: 6
# syllo-corpus atoms with role="scope" carrying relation="necessary"
# despite the prompt). Composition (gather_expr/atom_to_expr in
# relation_rules.py) never reads `relation` for a non-root leaf today, so
# this is currently harmless by accident, not by design -- exactly the
# fragility that becomes a live bug the moment anything downstream starts
# trusting the field more broadly. These tests lock in the deterministic
# fix at parse time instead of leaving it to prompt compliance.


def _atom_json(relation: str | None) -> str:
    rel = "null" if relation is None else f'"{relation}"'
    return (
        '{"kind":"condition","condition":{"label":"x","polarity":"positive"},'
        f'"action":null,"relation":{rel},"unsupported":null}}'
    )


def test_parse_atom_response_nulls_relation_on_non_root_role() -> None:
    parsed = _arc_bench._parse_atom_response(_atom_json("necessary"), role="scope")
    assert parsed["relation"] is None


def test_parse_atom_response_nulls_relation_for_every_non_root_role() -> None:
    for role in ("antecedent", "consequent", "exception", "scope", "list_item", "child"):
        parsed = _arc_bench._parse_atom_response(_atom_json("enables"), role=role)
        assert parsed["relation"] is None, f"role={role} should null relation"


def test_parse_atom_response_leaves_valid_relation_on_root_role() -> None:
    parsed = _arc_bench._parse_atom_response(_atom_json("necessary"), role="root")
    assert parsed["relation"] == "necessary"


def test_parse_atom_response_default_role_is_backward_compatible() -> None:
    """No `role` argument at all (existing callers, if any) must not null a
    relation that would otherwise be valid -- only an explicit non-root
    role triggers the guard.
    """
    parsed = _arc_bench._parse_atom_response(_atom_json("enables"))
    assert parsed["relation"] == "enables"


def test_parse_atom_response_drops_invalid_relation_value_regardless_of_role() -> None:
    for role in ("root", "antecedent", None):
        parsed = _arc_bench._parse_atom_response(_atom_json("because"), role=role)
        assert parsed["relation"] is None, f"role={role} should still drop an invalid enum value"


def test_parse_atom_response_warns_on_invalid_relation_value(capsys) -> None:
    _arc_bench._parse_atom_response(_atom_json("because"), role="root")
    captured = capsys.readouterr()
    assert "because" in captured.out
    assert "invalid relation" in captured.out.lower()


# ---------------------------------------------------------------------------
# build_atom_prompt -- WRONG/CORRECT examples for relation-type and
# relation-role mistakes (smoke tests only; the actual fix here is prompt
# content, which can only be really verified by a live/replayed run -- same
# caveat every other prompt-only fix in this codebase ships with).
# ---------------------------------------------------------------------------


def test_atom_prompt_contains_relation_type_example() -> None:
    """WRONG-TYPE example must demonstrate sufficiency, not necessity."""
    prompt = _arc_bench.build_atom_prompt()
    assert "All certified operators may enter" in prompt
    assert 'relation: "enables"' in prompt
    assert "All tagged parcels are tracked" in prompt


def test_atom_prompt_contains_relation_role_example() -> None:
    """WRONG-ROLE example: relation must stay null on a non-root atom even
    when the clause itself reads as conditional -- confirmed live (6
    syllo-corpus atoms, role="scope", relation="necessary" despite the
    prompt already saying not to).

    The illustrative clause is synthetic. It previously used verbatim
    electoral-registration text from the evaluated corpus ("you meet the
    conditions for registering", present in several items' own source
    documents) -- real document text sitting in a live prompt, i.e.
    in-sample leakage, not just a future risk.
    """
    prompt = _arc_bench.build_atom_prompt()
    assert "satisfy the entry requirements" in prompt
    assert "meet the conditions for registering" not in prompt
    assert "role=antecedent" in prompt
    assert "relation: null" in prompt


def test_atom_prompt_contains_purpose_clause_example() -> None:
    """WRONG-KIND example: a clause that only explains why a requirement
    exists / what it accomplishes must not be extracted as if it were
    itself a fresh, unconditional obligation. Confirmed live: a purely
    descriptive sentence was extracted as an unconditional "TRUE IMPLIES
    must <do thing>" rule, true for every reader regardless of an
    exemption stated elsewhere in the same source document. The
    document's actual mandate sentence was a different sentence entirely
    -- this fix is about not ALSO minting a second, spurious,
    unconditional copy of it from a sentence that was only ever
    explaining the first one.

    The illustrative clause is synthetic. It previously quoted the real
    GOV.UK CBT/moped source text verbatim, twice, in a prompt sent on
    every Phase 1 call -- that text appears in several evaluated items'
    own documents, so this was live in-sample leakage.
    """
    prompt = _arc_bench.build_atom_prompt()
    assert "induction session helps new keepers" in prompt
    assert "PURPOSE CLAUSE MISREAD" in prompt
    for leaked in ("ride safely", "practise for your full test", "moped", "CBT"):
        assert leaked not in prompt
    assert '"kind": "procedure"' in prompt
    assert "explains what the session accomplishes" in prompt

def test_atom_prompt_restricts_parallel_atoms_to_matching_connective_relation() -> None:
    """Regression: the Boolean-combinations guidance used to permit
    "multiple atoms sharing the same action label" for ANY OR/AND
    combination. Confirmed live: for an AND-conjunction under an
    enables/obligation relation, splitting into separate same-action atoms
    silently encodes (A OR B) -> C instead of (A AND B) -> C -- e.g.
    composing "is_at_least_21_years_old" and "has_at_least_3" as two
    independent "enables" atoms for "may_buy_the_beer" lets someone with
    only $3 (not 21) buy beer, verified VALID by the primary check even
    though the source policy requires both. The guidance must restrict the
    parallel-atoms alternative to the two combinations where it's sound
    (OR+enables/obligation, AND+necessary) and explicitly forbid it for the
    other two (AND+enables/obligation, OR+necessary).
    """
    prompt = _arc_bench.build_atom_prompt()
    assert "NEVER split AND+enables or OR+necessary" in prompt
    assert "silently swaps AND for OR" in prompt


def test_policy_unit_prompt_restricts_parallel_rules_to_matching_connective() -> None:
    """Same fix, applied to the older direct-Rule-authoring prompt
    (build_policy_unit_prompt), which offers "parallel rules that share the
    same action symbol_id" as an alternative to a compound condition and
    has the identical AND-vs-OR risk.
    """
    prompt = _arc_bench.build_policy_unit_prompt()
    assert "NEVER emit parallel rules for AND governing a permission/obligation" in prompt
    assert "splitting those silently\nswaps AND for OR" in prompt



# ---------------------------------------------------------------------------


def test_undeclared_group_reference_catches_invented_group_id() -> None:
    """Regression (syllo-8): question compiler encoded "Do all athletes in
    this study need water?" as a forall over "_all_athletes_study" against
    a module with zero declared groups -- the group_id was invented
    outright. Previously only caught downstream by Z3 as
    POLICY_MODEL_INVALID; this must catch it directly.
    """
    from app.dsl.ast import Expr, PolicyModule
    from app.policy_builder.relation_rules import bool_symbol_decl

    module = PolicyModule(
        module_id="m-syllo8",
        declarations=[bool_symbol_decl("must_need_water", name="need water", description="x", span_id="s")],
        rules=[],
    )
    conclusion = Expr.forall(group_id="_all_athletes_study", attribute="must_need_water")
    assert _arc_bench._undeclared_group_reference(conclusion, module) == "_all_athletes_study"


def test_undeclared_group_reference_passes_a_declared_group() -> None:
    from app.dsl.ast import Expr, PolicyModule
    from app.policy_builder.relation_rules import bool_symbol_decl, group_decl

    module = PolicyModule(
        module_id="m-ok",
        declarations=[
            bool_symbol_decl("must_need_water", name="need water", description="x", span_id="s"),
            group_decl("athletes", name="athletes", attributes=["must_need_water"], description="x", span_id="s"),
        ],
        rules=[],
    )
    conclusion = Expr.forall(group_id="athletes", attribute="must_need_water")
    assert _arc_bench._undeclared_group_reference(conclusion, module) is None


def test_undeclared_group_reference_ignores_non_quantified_conclusions() -> None:
    """A plain ref conclusion has no group_id at all -- must not false-fire."""
    from app.dsl.ast import Expr, PolicyModule

    module = PolicyModule(module_id="m-plain", declarations=[], rules=[])
    conclusion = Expr.ref("must_need_water")
    assert _arc_bench._undeclared_group_reference(conclusion, module) is None


def test_undeclared_group_reference_checks_exists_too() -> None:
    from app.dsl.ast import Expr, PolicyModule

    module = PolicyModule(module_id="m-exists", declarations=[], rules=[])
    conclusion = Expr.exists(group_id="nonexistent_group", attribute="has_agreed")
    assert _arc_bench._undeclared_group_reference(conclusion, module) == "nonexistent_group"


# ---------------------------------------------------------------------------
# Repair-pass payload construction -- ValidationError must be JSON-safe
# before being embedded in a payload arc_bench.py sends to _raw_call
# (which json.dumps()s it). Regression for dev-14: the question-repair and
# scenario-repair paths both built repair_payload["validation_error"] from
# first_exc.errors() directly. Pydantic embeds the raw exception object in
# ctx.error for any error raised from a custom validator's `raise
# ValueError(...)` -- exactly what Expr's "enum requires enum_id and
# enum_member" check is -- and that's not JSON-serializable. This crashed
# the repair pass itself ("Object of type ValueError is not JSON
# serializable") before the repair LLM call ever went out, masking
# whatever the repair might otherwise have fixed. The fix, applied at both
# call sites (arc_bench.py's _raw_translate_scenario and
# _raw_encode_question): json.loads(first_exc.json()) instead of
# first_exc.errors() -- Pydantic's own JSON-safe serialization of the same
# error detail.
# ---------------------------------------------------------------------------


def test_expr_enum_validator_raises_a_plain_valueerror_wrapped_by_pydantic() -> None:
    """Confirms the actual production trigger, not just a lookalike: Expr's
    real validator is what dev-14 hit, via a plain `raise ValueError(...)`
    inside a model_validator, which is exactly the shape Pydantic embeds
    unserialized in ctx.error.
    """
    from pydantic import ValidationError

    from app.dsl.ast import Expr

    try:
        Expr(op="enum", enum_id=None, enum_member="must_not_make_decision")
        raise AssertionError("expected a ValidationError")
    except ValidationError as exc:
        errors = exc.errors()
        assert isinstance(errors[0]["ctx"]["error"], ValueError)


def test_raw_errors_are_not_json_serializable_confirming_the_bug_mechanism() -> None:
    import json

    import pytest
    from pydantic import ValidationError

    from app.dsl.ast import Expr

    try:
        Expr(op="enum", enum_id=None, enum_member="x")
        raise AssertionError("expected a ValidationError")
    except ValidationError as exc:
        with pytest.raises(TypeError, match="not JSON serializable"):
            json.dumps({"validation_error": exc.errors()})


def test_safe_validation_error_details_are_json_serializable_and_strip_framework_metadata() -> None:
    import json

    from pydantic import ValidationError

    from app.dsl.ast import Expr

    try:
        Expr(op="enum", enum_id=None, enum_member="x")
        raise AssertionError("expected a ValidationError")
    except ValidationError as exc:
        safe = _arc_bench._safe_validation_error_details(exc)
        payload = json.dumps({"validation_error": safe})  # must not raise
        assert "enum requires enum_id and enum_member" in payload
        assert set(safe[0]) == {"loc", "msg", "type"}
        assert "url" not in payload.lower()
        assert "ctx" not in safe[0]
        assert "input" not in safe[0]


def test_safe_validation_error_details_prevent_dev224_url_key_leak() -> None:
    from pydantic import BaseModel, ValidationError

    class Ambiguity(BaseModel):
        text: str

    class Envelope(BaseModel):
        ambiguities: list[Ambiguity]

    try:
        Envelope.model_validate({"ambiguities": ["plain string instead of object"]})
        raise AssertionError("expected a ValidationError")
    except ValidationError as exc:
        # Pydantic's ordinary JSON form contains its documentation URL.  The
        # repair payload must not, because `url` is a withheld benchmark key.
        assert '"url"' in exc.json()
        safe = _arc_bench._safe_validation_error_details(exc)
        payload = {
            "original_text": "Can I complain?",
            "candidate_envelope": {"ambiguities": ["plain string instead of object"]},
            "validation_error": safe,
        }
        _arc_bench.assert_no_benchmark_leak(
            payload, trace_label="question_repair", leak_strings=[]
        )
        assert safe[0]["loc"] == ["ambiguities", 0]


def test_arc_bench_repair_payload_sites_use_leak_safe_validation_errors() -> None:
    """All repair-payload construction sites must use the minimal safe
    diagnostic projection rather than raw Pydantic error serialization.
    """
    src = arc_bench_source(Path(_arc_bench.__file__))
    assert '"validation_error": first_exc.errors()' not in src
    assert '"validation_error": json.loads(first_exc.json())' not in src
    assert src.count('"validation_error": _safe_validation_error_details(first_exc)') == 5


# ---------------------------------------------------------------------------
# _bare_outcome_sink_refs / _strip_symbols_from_expr -- both polarities
# ---------------------------------------------------------------------------
#
# Originally only detected bare POSITIVE refs to outcome/permission sinks
# in a premise (the dev-26/dev-15 shape). Confirmed live (dev-40) that the
# identical failure happens in the negative direction: a premise asserting
# `NOT may_claim_back_25p` with no scenario grounding forced Finding.INVALID
# trivially (the premise directly contains the negated conclusion),
# producing a confident, wrong "no" on a "yes" ground-truth item -- an
# active FALSE NEGATIVE, not merely a missed one. Extended detection,
# stripping, and the Phase 3 confirmatory-reverify gate to cover both
# directions symmetrically.


def test_bare_outcome_sink_refs_catches_positive_case() -> None:
    """The original dev-26 shape must still be caught after generalizing."""
    premise = {"op": "and", "args": [
        {"op": "ref", "symbol_id": "may_help_make_decisions"},
        {"op": "not", "arg": {"op": "ref", "symbol_id": "has_appointed_using_epa"}},
        {"op": "bool", "bool_value": True},
    ]}
    assert _arc_bench._bare_outcome_sink_refs(premise) == ["may_help_make_decisions"]


def test_bare_outcome_sink_refs_catches_negative_case() -> None:
    """dev-40's actual shape: a bare NOT-wrapped ref to an outcome sink."""
    premise = {"op": "and", "args": [
        {"op": "ref", "symbol_id": "has_paid_income_tax"},
        {"op": "not", "arg": {"op": "ref", "symbol_id": "may_claim_back_25p"}},
    ]}
    assert _arc_bench._bare_outcome_sink_refs(premise) == ["may_claim_back_25p"]


def test_bare_outcome_sink_refs_ignores_non_outcome_symbols() -> None:
    """A plain condition symbol (has_*, not may_*/must_*) is never a sink,
    positive or negative -- must not be flagged either way.
    """
    premise = {"op": "and", "args": [
        {"op": "ref", "symbol_id": "has_paid_income_tax"},
        {"op": "not", "arg": {"op": "ref", "symbol_id": "has_low_income"}},
    ]}
    assert _arc_bench._bare_outcome_sink_refs(premise) == []


def test_bare_outcome_sink_refs_double_negation_still_flags() -> None:
    """not(not(ref(X))) is still a bare hard-coded assertion of X (positive,
    once resolved) -- still worth flagging, not silently skipped.
    """
    premise = {"op": "not", "arg": {"op": "not", "arg": {"op": "ref", "symbol_id": "may_claim_x"}}}
    assert _arc_bench._bare_outcome_sink_refs(premise) == ["may_claim_x"]


def test_strip_symbols_from_expr_neutralizes_positive_ref() -> None:
    premise = {"op": "and", "args": [
        {"op": "ref", "symbol_id": "may_help_make_decisions"},
        {"op": "bool", "bool_value": True},
    ]}
    stripped = _arc_bench._strip_symbols_from_expr(premise, ["may_help_make_decisions"])
    assert stripped == {"op": "and", "args": [
        {"op": "bool", "bool_value": True},
        {"op": "bool", "bool_value": True},
    ]}


def test_strip_symbols_from_expr_neutralizes_negative_ref() -> None:
    """dev-40's actual shape -- the whole not(ref(X)) node must become a
    bare TRUE (unconstrained), not a dangling not(true) (= hard FALSE).
    """
    premise = {"op": "and", "args": [
        {"op": "ref", "symbol_id": "has_paid_income_tax"},
        {"op": "not", "arg": {"op": "ref", "symbol_id": "may_claim_back_25p"}},
    ]}
    stripped = _arc_bench._strip_symbols_from_expr(premise, ["may_claim_back_25p"])
    assert stripped == {"op": "and", "args": [
        {"op": "ref", "symbol_id": "has_paid_income_tax"},
        {"op": "bool", "bool_value": True},
    ]}


def test_strip_symbols_from_expr_leaves_unflagged_symbols_untouched() -> None:
    premise = {"op": "and", "args": [
        {"op": "ref", "symbol_id": "may_x"},
        {"op": "not", "arg": {"op": "ref", "symbol_id": "may_y"}},
    ]}
    stripped = _arc_bench._strip_symbols_from_expr(premise, ["may_x"])
    assert stripped == {"op": "and", "args": [
        {"op": "bool", "bool_value": True},
        {"op": "not", "arg": {"op": "ref", "symbol_id": "may_y"}},
    ]}


# ---------------------------------------------------------------------------
# _premise_sink_grounded_in_scenario -- pending-request language
# ---------------------------------------------------------------------------
#
# Plain token overlap distinguishes "topically unrelated" (dev-26: "I care
# for her" -- zero overlap with "help make decisions") from "topically
# related" (the mortality-syllogism corpus: "X is mortal" -- real overlap
# with must_be_mortal), but not "topically related yet still unsettled".
# Confirmed live (dev-40): "...asking permission to claim back my tax"
# genuinely shares tokens ("claim", "back") with may_claim_back_25p's
# label, so plain overlap alone called it grounded -- but "asking
# permission to" describes a pending request, not a settled fact, and the
# premise hard-coding that symbol's value from this alone is exactly as
# ungrounded as dev-26's zero-overlap case. Checked per-sentence (not a
# whole-scenario veto) so a scenario mixing one genuine fact with an
# unrelated pending request elsewhere still trusts the genuine one.


def test_premise_sink_grounded_zero_overlap_stays_ungrounded() -> None:
    """dev-26 shape must be unaffected by the pending-request addition."""
    vocab = {"symbols": [{"symbol_id": "may_help_make_decisions", "name": "help make decisions"}]}
    scenario = (
        "My 83 year old mother who I care for is unable to manage her own "
        "finances due to bad health but insists she is competent to do so."
    )
    assert _arc_bench._premise_sink_grounded_in_scenario(
        "may_help_make_decisions", scenario, vocab,
    ) is False


def test_premise_sink_grounded_genuine_fact_still_grounded() -> None:
    """The mortality-syllogism corpus's plain factual overlap must still
    be trusted -- must_* isn't always a deontic permission on this corpus.
    """
    vocab = {"symbols": [{"symbol_id": "must_be_mortal", "name": "be mortal"}]}
    scenario = "Socrates is a man, and X is mortal."
    assert _arc_bench._premise_sink_grounded_in_scenario(
        "must_be_mortal", scenario, vocab,
    ) is True


def test_premise_sink_grounded_pending_request_in_overlap_sentence_is_ungrounded() -> None:
    """dev-40's actual shape: real token overlap, but the overlapping
    sentence itself is a pending request, not a settled fact.
    """
    vocab = {"symbols": [{"symbol_id": "may_claim_back_25p", "name": "claim back 25p"}]}
    scenario = (
        "I am on full time role and I am on Pay as you earn(PAYE) to pay "
        "income tax. I was approached by a charity asking permission to "
        "claim back my tax"
    )
    assert _arc_bench._premise_sink_grounded_in_scenario(
        "may_claim_back_25p", scenario, vocab,
    ) is False


def test_premise_sink_grounded_check_is_sentence_local_not_a_whole_scenario_veto() -> None:
    """A genuine fact in one sentence must still ground the symbol even
    when a totally unrelated pending request appears elsewhere in the
    same scenario -- this must not become a blunt whole-scenario veto.
    """
    vocab = {"symbols": [{"symbol_id": "may_claim_back_25p", "name": "claim back 25p"}]}
    scenario = (
        "The charity has confirmed it may claim back 25p on each donation. "
        "Separately, I was also asking about volunteering opportunities."
    )
    assert _arc_bench._premise_sink_grounded_in_scenario(
        "may_claim_back_25p", scenario, vocab,
    ) is True


# ---------------------------------------------------------------------------
# _bare_ref_symbols -- premise/conclusion self-reference, past outcome
# sinks specifically
# ---------------------------------------------------------------------------
#
# soundness-fix-plan.md Issue 1's guard is scoped to may_*/must_* "outcome
# sink" symbols (looks_like_outcome_symbol) -- confirmed live (dev-104)
# that the identical failure happens on a PLAIN CONDITION symbol too: the
# premise directly asserted `is_a_passenger_ship = TRUE` (not a may_*/
# must_* symbol at all, so the outcome-sink guard never looked at it), and
# the conclusion being verified was that exact same symbol -- a self-
# referential, trivially "entailed" false PASS with nothing to do with the
# rules. Generalizes detection to any symbol, keyed on the actual danger
# (premise and conclusion sharing a bare-ref symbol), not the symbol's
# naming convention.


def test_bare_ref_symbols_collects_regardless_of_outcome_shape() -> None:
    """Unlike _bare_outcome_sink_refs, a plain condition symbol like
    is_a_passenger_ship (no may_/must_/etc. prefix) must still be
    collected -- this function has no outcome-symbol filter at all.
    """
    expr = {"op": "and", "args": [
        {"op": "ref", "symbol_id": "is_a_passenger_ship"},
        {"op": "not", "arg": {"op": "ref", "symbol_id": "has_low_income"}},
    ]}
    assert _arc_bench._bare_ref_symbols(expr) == {"is_a_passenger_ship", "has_low_income"}


def test_premise_conclusion_self_reference_dev_104_shape() -> None:
    """The exact dev-104 mechanism: premise and conclusion both directly
    reference the same plain condition symbol.
    """
    from app.dsl.ast import Expr

    premise = Expr.ref("is_a_passenger_ship")
    conclusion = Expr.ref("is_a_passenger_ship")
    overlap = _arc_bench._bare_ref_symbols(premise.model_dump()) & _arc_bench._bare_ref_symbols(
        conclusion.model_dump()
    )
    assert overlap == {"is_a_passenger_ship"}


def test_premise_conclusion_no_self_reference_when_symbols_differ() -> None:
    """Must not flag when the premise and conclusion reference different
    symbols, even if the premise contains several real facts -- the
    ordinary, legitimate shape of most claims.
    """
    from app.dsl.ast import Expr

    premise = Expr(op="and", args=[Expr.ref("has_paid_income_tax"), Expr.ref("has_low_income")])
    conclusion = Expr.ref("may_claim_benefit")
    overlap = _arc_bench._bare_ref_symbols(premise.model_dump()) & _arc_bench._bare_ref_symbols(
        conclusion.model_dump()
    )
    assert overlap == set()


def test_premise_conclusion_self_reference_detects_negative_polarity_too() -> None:
    """The premise/conclusion overlap must be caught regardless of
    polarity on either side, matching _bare_ref_symbols' polarity-
    agnostic collection.
    """
    from app.dsl.ast import Expr

    premise = Expr(op="not", arg=Expr.ref("is_a_passenger_ship"))
    conclusion = Expr.ref("is_a_passenger_ship")
    overlap = _arc_bench._bare_ref_symbols(premise.model_dump()) & _arc_bench._bare_ref_symbols(
        conclusion.model_dump()
    )
    assert overlap == {"is_a_passenger_ship"}


# ---------------------------------------------------------------------------
# _is_tautology_true -- P0 guard against a Phase 2b conclusion that verifies
# VALID for ANY rules and ANY premise (false PASS with zero discriminating
# power). Was previously defined but never called anywhere in main(), and
# even the dead version only checked for a bare {"op":"bool","bool_value":
# true} literal -- missing the implies(_, TRUE) wrapper shape entirely.
# ---------------------------------------------------------------------------


def test_tautology_guard_catches_bare_bool_true() -> None:
    """The original, narrower case this guard was meant to catch."""
    assert _arc_bench._is_tautology_true({"op": "bool", "bool_value": True}) is True


def test_tautology_guard_ignores_bare_bool_false() -> None:
    assert _arc_bench._is_tautology_true({"op": "bool", "bool_value": False}) is False


def test_tautology_guard_catches_implies_wrapped_true_dev_69_shape() -> None:
    """Regression (dev-69, false-positive PASS): the question 'Will I have
    to pay for a basic maths and english course?' only had a negative-form
    outcome candidate (must_not_pay_for_tuition), and the question encoder
    wrapped its answer as `must_not_pay_for_tuition IMPLIES TRUE` instead
    of returning the ref directly. `X IMPLIES TRUE` is a tautology -- true
    for every value of X -- so Phase 3 found it "VALID" regardless of the
    rules or premise, independent of whether the claimant was actually
    under 24 (the rule's real, unrelated-to-this-bug condition).
    """
    conclusion = {
        "op": "implies",
        "antecedent": {"op": "ref", "symbol_id": "must_not_pay_for_tuition"},
        "consequent": {"op": "bool", "bool_value": True},
    }
    assert _arc_bench._is_tautology_true(conclusion) is True


def test_tautology_guard_catches_implies_wrapped_true_dev_135_shape() -> None:
    """Regression (dev-135, false-positive PASS): same implies(_, TRUE)
    wrapper, this time around a negated ref
    (`NOT must_file_2_company_tax_returns IMPLIES TRUE`)."""
    conclusion = {
        "op": "implies",
        "antecedent": {
            "op": "not",
            "arg": {"op": "ref", "symbol_id": "must_file_2_company_tax_returns"},
        },
        "consequent": {"op": "bool", "bool_value": True},
    }
    assert _arc_bench._is_tautology_true(conclusion) is True


def test_tautology_guard_ignores_legitimate_implies_conclusion() -> None:
    """A real conditional conclusion (consequent is NOT a bare TRUE
    literal) must not be flagged -- this guard is specifically about the
    vacuous-truth wrapper, not implies() conclusions in general."""
    conclusion = {
        "op": "implies",
        "antecedent": {"op": "ref", "symbol_id": "is_under_24"},
        "consequent": {"op": "ref", "symbol_id": "must_not_pay_for_tuition"},
    }
    assert _arc_bench._is_tautology_true(conclusion) is False


def test_tautology_guard_ignores_legitimate_or_of_real_refs_dev_39_shape() -> None:
    """dev-39's actual (legitimate) conclusion shape -- an OR of two real
    outcome refs -- must not be flagged just because it's an `or` node.
    Only an `or` with a bare-TRUE disjunct is a tautology.
    """
    conclusion = {
        "op": "or",
        "args": [
            {"op": "ref", "symbol_id": "may_claim_back_25p"},
            {"op": "ref", "symbol_id": "must_claim_back_25p"},
        ],
    }
    assert _arc_bench._is_tautology_true(conclusion) is False


def test_tautology_guard_catches_or_with_true_disjunct() -> None:
    conclusion = {
        "op": "or",
        "args": [
            {"op": "ref", "symbol_id": "may_claim_back_25p"},
            {"op": "bool", "bool_value": True},
        ],
    }
    assert _arc_bench._is_tautology_true(conclusion) is True


def test_tautology_guard_catches_not_false() -> None:
    conclusion = {"op": "not", "arg": {"op": "bool", "bool_value": False}}
    assert _arc_bench._is_tautology_true(conclusion) is True


def test_tautology_guard_ignores_legitimate_bare_ref_dev_65_shape() -> None:
    """dev-65's conclusion (a plain bare ref) must not be flagged --
    confirms this guard only targets the vacuous-truth shapes above, not
    every simple conclusion."""
    assert _arc_bench._is_tautology_true({"op": "ref", "symbol_id": "must_receive_training"}) is False


def test_tautology_guard_accepts_pydantic_expr_objects_too() -> None:
    """The guard's real call site passes a pydantic Expr, not a dict --
    confirm the object-attribute path (not just the dict path exercised
    above) also catches the dev-69/dev-135 shape."""
    from app.dsl.ast import Expr

    conclusion = Expr(
        op="implies",
        antecedent=Expr.ref("must_not_pay_for_tuition"),
        consequent=Expr(op="bool", bool_value=True),
    )
    assert _arc_bench._is_tautology_true(conclusion) is True
