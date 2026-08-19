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


def test_heuristic_sufficiency_rule_built_for_sole_governing_necessity_rule() -> None:
    """Regression (dev-40): "The donor must: have paid Income Tax" ->
    necessity only -- the premise "has_paid_income_tax=True" alone can
    never prove may_claim_back_donation_refund, only ever fail to
    disprove it. When this is the ONLY rule governing that outcome
    symbol, a heuristic sufficiency companion must be built.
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

    heuristics = _arc_bench.build_heuristic_sufficiency_rules(module)
    assert len(heuristics) == 1
    h = heuristics[0]
    assert h.rule_id == "r-001-heuristic"
    assert h.assertion.op.value == "implies"
    assert h.assertion.antecedent.symbol_id == "has_paid_income_tax"
    assert h.assertion.consequent.symbol_id == "may_claim_back_donation_refund"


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


def test_heuristic_sufficiency_combines_multiple_necessity_rules_for_same_symbol() -> None:
    """Regression (dev-40, real run): GOV.UK eligibility criteria routinely
    get split across several "must:" sentences that Phase 1 composes as
    SEPARATE necessity rules for the same outcome symbol -- dev-40's
    actual composed module has exactly two ("The donor must: have paid at
    least as much..." and "The donor must: have paid the same amount or
    more..."), both governing may_claim_back_25p. The original "exactly
    one governing rule" guard treated this ordinary split as a red flag
    and never fired -- the single most common shape this feature exists
    for. All governing rules being necessity-shaped (not "exactly one
    rule total") is the right signal: this must now combine both
    antecedents via AND into one heuristic sufficiency rule.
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

    heuristics = _arc_bench.build_heuristic_sufficiency_rules(module)
    assert len(heuristics) == 1
    h = heuristics[0]
    assert h.rule_id == "r-001+r-002-heuristic"
    assert h.assertion.op.value == "implies"
    assert h.assertion.antecedent.op.value == "and"
    antecedent_symbol_ids = {a.symbol_id for a in h.assertion.antecedent.args}
    assert antecedent_symbol_ids == {"has_paid_income_tax", "has_made_gift_aid_declaration"}
    assert h.assertion.consequent.symbol_id == "may_claim_back_25p"


def test_heuristic_pass_flips_inconclusive_to_valid_but_never_creates_a_false_no() -> None:
    """End-to-end safety property, run against the real verifier (not just
    the rule-building functions): the heuristic pass must recover a VALID
    finding for a scenario that genuinely satisfies the necessary
    condition (dev-40's exact shape), but must never even be attempted --
    let alone flip anything -- when the primary pass is already
    conclusive (here: the necessary condition is explicitly false, so the
    primary pass correctly returns INVALID and stays INVALID).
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

    # Positive case: condition satisfied -> primary inconclusive, heuristic recovers VALID.
    claim_yes = Claim(
        claim_id="c-001", premise=ref("has_paid_income_tax"),
        conclusion=ref("may_claim_back_donation_refund"), source_text="paid tax",
    )
    primary_yes = verify_claim(claim=claim_yes, module=module, timeout_ms=5000)
    assert primary_yes.finding == Finding.SATISFIABLE_BUT_NOT_ENTAILED
    heuristics = _arc_bench.build_heuristic_sufficiency_rules(module)
    heuristic_module = module.model_copy(update={"rules": [*module.rules, *heuristics]})
    secondary_yes = verify_claim(claim=claim_yes, module=heuristic_module, timeout_ms=5000)
    assert secondary_yes.finding == Finding.VALID

    # Negative case: condition explicitly false -> primary already INVALID,
    # heuristic pass would not even be consulted by main()'s guard
    # (result.finding == SATISFIABLE_BUT_NOT_ENTAILED), and even if it
    # were, must not turn this into anything other than INVALID/abstain.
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
    """WRONG-TYPE example: "All men are mortal" must compose as sufficiency
    (enables), not necessity -- confirmed live as sampling variance on an
    otherwise-correct root atom.
    """
    prompt = _arc_bench.build_atom_prompt()
    assert "All men are mortal" in prompt
    assert 'relation: "enables"' in prompt
    assert "only men are mortal" in prompt  # names the fallacy explicitly


def test_atom_prompt_contains_relation_role_example() -> None:
    """WRONG-ROLE example: relation must stay null on a non-root atom even
    when the clause itself reads as conditional -- confirmed live (6
    syllo-corpus atoms, role="scope", relation="necessary" despite the
    prompt already saying not to).
    """
    prompt = _arc_bench.build_atom_prompt()
    assert "meet the conditions for registering" in prompt
    assert "role=antecedent" in prompt
    assert "relation: null" in prompt


# ---------------------------------------------------------------------------
# _undeclared_group_reference -- forall/exists over a group_id never
# declared in the module (Phase 2b question-encoding guard)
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
    from app.dsl.ast import Expr
    from pydantic import ValidationError

    try:
        Expr(op="enum", enum_id=None, enum_member="must_not_make_decision")
        raise AssertionError("expected a ValidationError")
    except ValidationError as exc:
        errors = exc.errors()
        assert isinstance(errors[0]["ctx"]["error"], ValueError)


def test_raw_errors_are_not_json_serializable_confirming_the_bug_mechanism() -> None:
    import json

    import pytest
    from app.dsl.ast import Expr
    from pydantic import ValidationError

    try:
        Expr(op="enum", enum_id=None, enum_member="x")
        raise AssertionError("expected a ValidationError")
    except ValidationError as exc:
        with pytest.raises(TypeError, match="not JSON serializable"):
            json.dumps({"validation_error": exc.errors()})


def test_json_loads_exc_json_is_the_fix_and_stays_json_serializable() -> None:
    import json

    from app.dsl.ast import Expr
    from pydantic import ValidationError

    try:
        Expr(op="enum", enum_id=None, enum_member="x")
        raise AssertionError("expected a ValidationError")
    except ValidationError as exc:
        safe = json.loads(exc.json())
        payload = json.dumps({"validation_error": safe})  # must not raise
        assert "enum requires enum_id and enum_member" in payload
        # The raw exception must not survive into the serialized form --
        # it's stringified, not dropped, so the diagnostic detail is kept.
        assert isinstance(safe[0]["ctx"]["error"], str)


def test_arc_bench_repair_payload_sites_use_json_safe_validation_errors() -> None:
    """Guards against a regression back to the raw .errors() call at either
    of the two repair-payload construction sites in arc_bench.py.
    """
    src = (Path(_arc_bench.__file__)).read_text(encoding="utf-8")
    assert '"validation_error": first_exc.errors()' not in src
    assert src.count('"validation_error": json.loads(first_exc.json())') == 2
