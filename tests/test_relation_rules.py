from __future__ import annotations

from app.dsl.ast import PolicyModule
from app.dsl.canonicalize import canonicalize_rule
from app.dsl.typecheck import validate_module
from app.llm.schemas import PolicyUnitEnvelope
from app.policy_builder.discourse import process_text, trees_to_llm_jobs
from app.policy_builder.relation_rules import (
    action_display_name,
    compose_envelope_from_atoms,
    compose_envelope_from_trees,
    default_action_id,
    default_condition_id,
    detect_ambiguous_same_outcome_sufficiency,
    find_unconditional_overrides,
    implies,
    known_labels_from_declarations,
    looks_like_outcome_symbol,
    necessity_implies,
    negate_expr,
    not_ref,
    ref,
    relation_expr,
    relation_from_discourse,
)


def test_relation_from_discourse_need_before_is_necessary() -> None:
    assert relation_from_discourse("before", "need_before", "implication") == "necessary"


def test_relation_from_discourse_only_if_is_necessary() -> None:
    assert relation_from_discourse("only if", "", "implication") == "necessary"


def test_relation_from_discourse_provided_that_is_enables_not_necessary() -> None:
    # "provided that" / "as long as" read as sufficiency, not a necessity claim —
    # must not be merged into the same bucket as "need...before".
    assert relation_from_discourse("provided that", "", "implication") == "enables"
    assert relation_from_discourse("as long as", "", "implication") == "enables"


def test_relation_from_discourse_plain_if_is_enables() -> None:
    assert relation_from_discourse("if", "if", "implication") == "enables"


def test_relation_from_discourse_unless_is_exception() -> None:
    assert relation_from_discourse("unless", "", "implication") == "exception"


def test_necessity_implies_asserts_only_the_necessity_direction() -> None:
    """The core regression this module exists to prevent: a necessary condition
    must not also be encoded as sufficient (ant -> cons), only as necessary
    (not-ant -> not-cons). Asserting both silently overclaims sufficiency the
    source text never stated.
    """
    ant = ref("has_consent_obtained")
    cons = ref("may_change_the_surname")
    rule = necessity_implies(ant, cons)

    assert rule == implies(negate_expr(ant), negate_expr(cons))
    # Explicitly confirm the sufficiency direction is NOT what got built.
    assert rule != implies(ant, cons)
    assert rule["antecedent"] == not_ref("has_consent_obtained")
    assert rule["consequent"] == not_ref("may_change_the_surname")


def test_default_condition_and_action_id_are_pure_slugs() -> None:
    assert default_condition_id("has parental responsibility") == "has_parental_responsibility"
    assert default_action_id("change the surname") == "may_change_the_surname"
    assert default_action_id("change the surname", modality="must") == "must_change_the_surname"
    assert default_action_id("change the surname", modality="must_not") == "must_not_change_the_surname"


def test_compose_envelope_need_before_plus_alternative_does_not_entail_sufficiency() -> None:
    """End-to-end reproduction of the dev-2 ConditionalQA case: a "need consent
    before changing the surname" clause plus a "if you can't get consent, ask
    the court" alternative must produce exactly two necessity-only rules —
    never a rule asserting that having consent alone is sufficient to change
    the surname, since the source text never states that.
    """
    text = (
        "You'll need to get the consent of everyone who has parental responsibility "
        "for the child before changing the child's surname. If you cannot get "
        "consent, you can ask the court to decide."
    )
    trees = process_text(text)
    jobs = trees_to_llm_jobs(trees)

    answers = {
        "s0_": {
            "kind": "mixed",
            "condition": {
                "label": "consent obtained", "polarity": "affirmative", "symbol_id": None,
                "group": {
                    "role_label": "everyone who has parental responsibility",
                    "attribute_label": "has consented", "group_id": None, "attribute_id": None,
                },
            },
            "action": {"label": "change the surname", "modality": "may", "symbol_id": None, "group": None},
            "relation": "necessary", "declarations": [], "expr": None, "unsupported": None,
        },
        "s1_0": {
            "kind": "mixed",
            "condition": {"label": "consent obtained", "polarity": "negative", "symbol_id": None, "group": None},
            "action": None, "relation": None, "declarations": [], "expr": None, "unsupported": None,
        },
        "s1_1": {
            "kind": "mixed", "condition": None,
            "action": {"label": "ask the court to decide", "modality": "may", "symbol_id": None, "group": None},
            "relation": None, "declarations": [], "expr": None, "unsupported": None,
        },
    }

    env = compose_envelope_from_trees(
        trees=trees, answers=answers, jobs=jobs,
        proposal_id="p1", document_id="d1", span_id="s1",
    )

    assert len(env["rules"]) == 2
    for rule in env["rules"]:
        assertion = rule["assertion"]
        assert assertion["op"] == "implies"
        # Every rule's antecedent must be the negative-consent leg — i.e. we
        # only ever assert "no consent -> ...", never "consent -> may change".
        assert assertion["antecedent"] == not_ref("has_consent_obtained")

    consequents = [rule["assertion"]["consequent"] for rule in env["rules"]]
    assert not_ref("may_change_the_surname") in consequents
    assert ref("may_ask_the_court_to_decide") in consequents

    # The specific bug this guards against: no rule should ever assert the
    # positive/sufficiency direction (consent -> may change the surname).
    sufficiency_rule = implies(ref("has_consent_obtained"), ref("may_change_the_surname"))
    assert all(rule["assertion"] != sufficiency_rule for rule in env["rules"])


def test_dangling_colon_list_head_does_not_compose_an_unconditional_rule() -> None:
    """Regression (dev-119, bench trace archive): a truncated evidence span
    ending "...You can get the reduced rate on:" with no captured list body
    used to reach the composer with role="root" (a self-contained clause),
    which turned an incidental action label into an unconditional
    "WHEN TRUE ASSERT TRUE IMPLIES may_get_reduced_rate" rule -- true no
    matter what the scenario says. That rule alone made an unrelated,
    genuinely-conditional item verify VALID against a gold "no" answer.

    Once discourse.analyse() tags this as a dangling list head, the atom
    must be suppressed like any other list_head/general atom: no symbol,
    no rule, from this clause.
    """
    text = (
        "You do not have to pay VAT if you're disabled. "
        "You can get the reduced rate on:"
    )
    trees = process_text(text)
    jobs = trees_to_llm_jobs(trees)

    answers = {
        "s0_0": {
            "kind": "condition",
            "condition": {"label": "disabled", "polarity": "affirmative", "symbol_id": None, "group": None},
            "action": None, "relation": None, "declarations": [], "expr": None, "unsupported": None,
        },
        "s0_1": {
            "kind": "action",
            "condition": None,
            "action": {"label": "pay VAT", "modality": "must_not", "symbol_id": None, "group": None},
            "relation": None, "declarations": [], "expr": None, "unsupported": None,
        },
        # This is the dangling colon-head atom -- even though the LLM (as it
        # did in the real trace) returns a plain action here, it must not
        # survive into a rule because its role is list_head, not root.
        "s1_": {
            "kind": "action",
            "condition": None,
            "action": {"label": "get reduced rate", "modality": "may", "symbol_id": None, "group": None},
            "relation": None, "declarations": [], "expr": None, "unsupported": None,
        },
    }

    env = compose_envelope_from_trees(
        trees=trees, answers=answers, jobs=jobs,
        proposal_id="p1", document_id="d1", span_id="s1",
    )

    decl_ids = {d["symbol_id"] for d in env["declarations"]}
    assert "may_get_reduced_rate" not in decl_ids

    # No rule may assert an unconditional (bool-True) guard/antecedent for
    # the reduced-rate action -- that's the exact shape of the soundness bug.
    for rule in env["rules"]:
        consequent = rule["assertion"].get("consequent") or {}
        assert consequent.get("symbol_id") != "may_get_reduced_rate"


def test_exception_leaf_reusing_the_antecedent_symbol_does_not_compose_a_tautology() -> None:
    """Live production bug, found via bench trace analysis (dev-3, dev-5,
    dev-6, dev-8 -- four independent documents, all producing the
    identical shape): a discourse "exception" leaf's atom sometimes reuses
    its own governing ANTECEDENT's condition label instead of extracting
    the exception clause's actual, distinct content (a discourse-
    segmentation/atomization failure this fix cannot prevent -- it can
    only stop the composer from emitting nonsense once it happens).

    Before this fix, `ant IMPLIES (NOT(exc) IMPLIES main)` was composed
    literally even when `exc == ant` (the same symbol), producing
    `X IMPLIES (NOT(X) IMPLIES main)` -- a mathematical TAUTOLOGY (proven
    by truth table: equivalent to `X IMPLIES (X OR main)`, true for every
    assignment of X and main) that can never be violated and asserts
    nothing about `main`, regardless of what `main` says. Confirmed live:
    this exact shape sat right next to a clean, directly relevant sibling
    rule in the same Phase 2b prompt and the model still failed to
    confidently answer a question whose gold answer was "yes".

    compose_envelope_from_trees must recognize `exc == ant` and drop the
    self-cancelling exception wrapper, keeping `ant IMPLIES main` --
    recovering the real content instead of emitting empty noise.
    """
    text = (
        "If you are eligible, you must have had the vaccine against: "
        "measles, mumps, rubella unless you had a medical exemption."
    )
    trees = process_text(text)
    jobs = trees_to_llm_jobs(trees)
    job_ids = {j["id"]: j for j in jobs}
    assert job_ids["s0_0"]["role"] == "antecedent"
    assert job_ids["s0_1.1"]["role"] == "exception"

    def condition_answer(label: str, **extra: object) -> dict:
        return {
            "kind": "condition",
            "condition": {"label": label, "polarity": "affirmative", "symbol_id": None, "group": None},
            "action": None, "relation": None, "declarations": [], "expr": None,
            "unsupported": None, **extra,
        }

    answers = {
        "s0_0": condition_answer("eligible"),
        "s0_1.0.0": {  # list_head, suppressed regardless of what's answered here
            "kind": "action", "condition": None,
            "action": {"label": "have had the vaccine", "modality": "must", "symbol_id": None, "group": None},
            "relation": None, "declarations": [], "expr": None, "unsupported": None,
        },
        "s0_1.0.1": condition_answer("measles"),
        "s0_1.0.2": condition_answer("mumps"),
        "s0_1.0.3": condition_answer("rubella"),
        # THE BUG TRIGGER: this exception leaf's atom reused the antecedent's
        # OWN label ("eligible") instead of "medical exemption".
        "s0_1.1": condition_answer(
            "eligible", unsupported={"text": "medical exemption details", "reason": "mis-atomized"},
        ),
    }

    env = compose_envelope_from_trees(
        trees=trees, answers=answers, jobs=jobs,
        proposal_id="p1", document_id="d1", span_id="s0",
    )

    assert len(env["rules"]) == 1
    assertion = env["rules"][0]["assertion"]
    # Must NOT be the tautology shape (ant IMPLIES (NOT(ant) IMPLIES main)).
    assert not (
        assertion["consequent"].get("op") == "implies"
        and assertion["consequent"].get("antecedent", {}).get("op") == "not"
    )
    # Must be the recovered, meaningful rule: eligible -> (measles AND mumps AND rubella).
    assert assertion == implies(
        ref("has_eligible"),
        {"op": "and", "args": [ref("has_measles"), ref("has_mumps"), ref("has_rubella")]},
    )


def test_exception_leaf_with_a_genuinely_distinct_condition_is_unaffected() -> None:
    """The fix above must not touch the normal, correct case: an exception
    leaf whose condition is DIFFERENT from the antecedent composes exactly
    as before (NOT(exc) IMPLIES main, nested inside ant IMPLIES ...)."""
    text = "If you are told to attend a hearing, you must go unless the court excuses you."
    trees = process_text(text)
    jobs = trees_to_llm_jobs(trees)
    job_ids = {j["id"]: j for j in jobs}
    assert job_ids["s0_0"]["role"] == "antecedent"
    assert job_ids["s0_1.1"]["role"] == "exception"

    answers = {
        "s0_0": {
            "kind": "condition",
            "condition": {"label": "told to attend", "polarity": "affirmative", "symbol_id": None, "group": None},
            "action": None, "relation": None, "declarations": [], "expr": None, "unsupported": None,
        },
        "s0_1.0": {
            "kind": "action", "condition": None,
            "action": {"label": "go to hearing", "modality": "must", "symbol_id": None, "group": None},
            "relation": None, "declarations": [], "expr": None, "unsupported": None,
        },
        "s0_1.1": {
            "kind": "condition",
            "condition": {"label": "court excuses you", "polarity": "affirmative", "symbol_id": None, "group": None},
            "action": None, "relation": None, "declarations": [], "expr": None, "unsupported": None,
        },
    }

    env = compose_envelope_from_trees(
        trees=trees, answers=answers, jobs=jobs,
        proposal_id="p1", document_id="d1", span_id="s0",
    )
    assert len(env["rules"]) == 1
    assertion = env["rules"][0]["assertion"]
    # The genuine exception wrapper must survive intact.
    assert assertion["op"] == "implies"
    assert assertion["antecedent"] == ref("has_told_to_attend")
    assert assertion["consequent"]["op"] == "implies"
    assert assertion["consequent"]["antecedent"] == {"op": "not", "arg": ref("has_court_excuses_you")}
    assert assertion["consequent"]["consequent"] == ref("must_go_to_hearing")


def test_have_to_bare_declarative_third_person_subject_suppressed() -> None:
    """Regression (dev-125, bench trace archive): "have to"/"has to" is the
    same deontic obligation as "must", but the bare-declarative hedge check
    only recognised must|should|shall|need(s) to -- so a third-person-
    subject sentence phrased with "have to" slipped past it and was
    compiled as an unconditional "WHEN TRUE ASSERT TRUE IMPLIES
    must_pay_gambling_duties" rule, true no matter what the scenario says
    (a verified false positive: gold was "no" -- the scenario's subject was
    not a gambling operator).
    """
    text = (
        "Gambling operators (for example, betting shops and websites, "
        "casinos or slot machine owners) have to pay gambling duties on "
        "profits they make from gambling."
    )
    trees = process_text(text)
    jobs = trees_to_llm_jobs(trees)
    assert len(jobs) == 1 and jobs[0]["role"] == "root"

    answers = {
        jobs[0]["id"]: {
            "kind": "action", "condition": None,
            "action": {"label": "pay gambling duties", "modality": "must", "symbol_id": None, "group": None},
            "relation": None, "declarations": [], "expr": None, "unsupported": None,
        },
    }
    env = compose_envelope_from_trees(
        trees=trees, answers=answers, jobs=jobs,
        proposal_id="p1", document_id="d1", span_id="s1",
    )
    decl_ids = {d["symbol_id"] for d in env["declarations"]}
    assert "must_pay_gambling_duties" not in decl_ids
    assert env["rules"] == []


def test_negated_ref_from_vocab_merge_collision_gets_hedge_checked_not_dropped() -> None:
    """Regression (dev-125, re-run after the fix above, bench trace
    archive): once the false-positive-causing "Gambling operators have to
    pay gambling duties" atom is correctly suppressed, the item still
    crashed -- a *different*, pre-existing gap. arc_bench.py's vocabulary
    normalizer can canonicalize two atoms with the same label text but
    opposite modality (must vs must_not) onto the *same* symbol_id --
    here, "pay gambling duties" (must) and "pay gambling duties"
    (must_not) both got symbol_id="must_pay_gambling_duties". atom_to_expr
    already has a deliberate, correct compensation for exactly this (see
    the "must_not is already encoded in the symbol_id prefix" comment):
    it wraps the must_not side in not_ref(sid) instead of minting a
    separate id. But emit_rule_for's dispatch only recognised a bare
    "ref" op at the top level -- a bare "not" fell through every branch
    and was silently dropped, so "Customers do not pay duty" (the one
    piece of evidence that actually supports gold="no") never became a
    rule at all, and the module ended up completely empty (a hard
    "empty policy unit" schema-validation crash, since nothing else in
    the evidence survived either).
    """
    text_operators = (
        "Gambling operators (for example, betting shops and websites, "
        "casinos or slot machine owners) have to pay gambling duties on "
        "profits they make from gambling."
    )
    text_customers = (
        "Customers do not pay duty on their stake (what they bet or pay "
        "to play) or winnings."
    )
    trees1 = process_text(text_operators)
    jobs1 = trees_to_llm_jobs(trees1)
    trees2 = process_text(text_customers)
    jobs2 = trees_to_llm_jobs(trees2)
    assert len(jobs1) == 1 and len(jobs2) == 1

    # Simulate the vocab-merge collision directly: both atoms explicitly
    # carry the *same* symbol_id despite opposite modality, exactly as
    # arc_bench.py's _normalize_vocabulary can produce.
    answers1 = {
        jobs1[0]["id"]: {
            "kind": "action", "condition": None,
            "action": {"label": "pay gambling duties", "modality": "must", "symbol_id": "must_pay_gambling_duties", "group": None},
            "relation": None, "declarations": [], "expr": None, "unsupported": None,
        },
    }
    answers2 = {
        jobs2[0]["id"]: {
            "kind": "action", "condition": None,
            "action": {"label": "pay gambling duties", "modality": "must_not", "symbol_id": "must_pay_gambling_duties", "group": None},
            "relation": None, "declarations": [], "expr": None, "unsupported": None,
        },
    }

    # Compose the customers sentence alone: the operators atom is suppressed
    # by the hedge check either way, so isolating the customers sentence
    # directly tests whether its not_ref(...) survives emit_rule_for.
    env = compose_envelope_from_trees(
        trees=trees2, answers=answers2, jobs=jobs2,
        proposal_id="p1", document_id="d1", span_id="s1",
    )
    decl_ids = {d["symbol_id"] for d in env["declarations"]}
    assert "must_pay_gambling_duties" in decl_ids
    assert len(env["rules"]) == 1
    consequent = env["rules"][0]["assertion"]["consequent"]
    assert consequent == {"op": "not", "arg": {"op": "ref", "symbol_id": "must_pay_gambling_duties"}}


def test_fully_suppressed_module_reports_unsupported_instead_of_crashing() -> None:
    """Regression (dev-216, re-run after the fix above, bench trace
    archive): once the false-positive-causing action ref is correctly
    dropped from the root-level mixed conjunction (see the fix above) and
    nothing else in this short, single-sentence evidence span survives,
    the composed envelope had zero declarations, zero rules, zero
    unsupported_fragments and zero ambiguities -- which PolicyUnitEnvelope
    correctly rejects ("empty policy unit must explicitly report ambiguity
    or unsupported content"), turning a safe, working-as-intended
    suppression into a hard Phase-1 crash instead of a graceful abstain.
    The suppression itself needs to be reported as the reason the module
    is empty, but only when it actually is the *only* reason -- a
    suppression alongside other surviving rules should stay unreported
    (see test_root_level_condition_action_conjunction_not_flattened_
    unconditionally above, which asserts on rules directly and would
    catch unsupported_fragments changing shape unexpectedly there too).
    """
    text = (
        "Anything posted or couriered to you from another country goes "
        "through customs to check it is not banned or restricted and you "
        "pay the right tax and duty on it."
    )
    trees = process_text(text)
    jobs = trees_to_llm_jobs(trees)

    answers = {}
    for j in jobs:
        answers[j["id"]] = {
            "kind": "condition", "condition": {"label": "placeholder", "polarity": "positive", "symbol_id": None, "group": None},
            "action": None, "relation": None, "declarations": [], "expr": None, "unsupported": None,
        }
    tax_jid = next(j["id"] for j in jobs if j["clause"] == "you pay the right tax")
    answers[tax_jid] = {
        "kind": "action", "condition": None,
        "action": {"label": "pay tax", "modality": "must", "symbol_id": None, "group": None},
        "relation": None, "declarations": [], "expr": None, "unsupported": None,
    }

    env = compose_envelope_from_trees(
        trees=trees, answers=answers, jobs=jobs,
        proposal_id="p1", document_id="d1", span_id="s1",
    )
    assert env["declarations"] == []
    assert env["rules"] == []
    # The module is legitimately empty (nothing survived), but that must
    # be *explained*, not silently returned -- PolicyUnitEnvelope's own
    # validator requires this, and this is exactly the shape it checks.
    assert len(env["unsupported_fragments"]) == 1
    assert env["unsupported_fragments"][0]["text"] == text
    from app.llm.schemas import PolicyUnitEnvelope  # noqa: PLC0415
    PolicyUnitEnvelope.model_validate(env)


def test_root_level_condition_action_conjunction_not_flattened_unconditionally() -> None:
    """Regression (dev-216, bench trace archive): "X, and you Y" joined by
    a bare "and" (no if/when) compiles to a flat conjunction node. Treating
    that conjunction as "AND of independent facts" (the normal, correct
    reading for e.g. a checklist "must show A, and B") let an action ref
    that's really only *implicitly* conditional on its sibling escape as
    an unconditional "WHEN TRUE ASSERT TRUE IMPLIES must_pay_tax" rule --
    true regardless of any scenario fact (a verified false positive; gold
    was "no").

    We can't safely guess the sibling condition is really this action's
    guard (it's often only weakly/incidentally related), so the action ref
    is dropped from the flat AND instead -- the symbol stays a declaration
    only, and Phase 3 abstains rather than proving an unconditional grant
    the evidence never actually established.
    """
    text = (
        "Anything posted or couriered to you from another country goes "
        "through customs to check it is not banned or restricted and you "
        "pay the right tax and duty on it."
    )
    trees = process_text(text)
    jobs = trees_to_llm_jobs(trees)
    roles = {j["id"]: j["role"] for j in jobs}
    assert set(roles.values()) == {"conjunct"}

    answers = {}
    for jid in roles:
        answers[jid] = {
            "kind": "condition", "condition": {"label": "placeholder", "polarity": "positive", "symbol_id": None, "group": None},
            "action": None, "relation": None, "declarations": [], "expr": None, "unsupported": None,
        }
    # Overwrite the "you pay the right tax" conjunct with its real action answer.
    tax_jid = next(jid for jid, j in ((j["id"], j) for j in jobs) if j["clause"] == "you pay the right tax")
    answers[tax_jid] = {
        "kind": "action", "condition": None,
        "action": {"label": "pay tax", "modality": "must", "symbol_id": None, "group": None},
        "relation": None, "declarations": [], "expr": None, "unsupported": None,
    }

    env = compose_envelope_from_trees(
        trees=trees, answers=answers, jobs=jobs,
        proposal_id="p1", document_id="d1", span_id="s1",
    )
    decl_ids = {d["symbol_id"] for d in env["declarations"]}
    assert "must_pay_tax" not in decl_ids
    for rule in env["rules"]:
        assert rule["assertion"].get("consequent", {}).get("symbol_id") != "must_pay_tax"


def test_action_inside_already_guarded_consequent_conjunction_is_kept() -> None:
    """Negative case for the dev-216 fix above (regression check against
    dev-111 in the bench trace archive, which hits the same underlying
    shape -- a genuine implication whose consequent conjunction mixes a
    condition-shaped ref and an action-shaped ref): this is completely
    normal and correct when the conjunction is already the consequent of a
    real antecedent -- "if you don't consult employees, [it's unfair] AND
    [you may be taken to tribunal]" is properly guarded by the "if"
    already. The dev-216 fix must only apply to a *root-level*, ungoverned
    conjunction (role_hint == "root"); applying it inside an already-
    guarded consequent silently dropped a legitimate, correctly-
    conditioned action ref -- an initial version of the fix did exactly
    this (caught by replaying dev-111's real evidence+LLM-answers from the
    bench trace archive) and was fixed by adding the role_hint == "root"
    restriction, which this test locks in.
    """
    text = (
        "If you do not consult employees, the redundancies are unfair and "
        "you may be taken to a tribunal."
    )
    trees = process_text(text)
    jobs = trees_to_llm_jobs(trees)
    role_by_clause = {j["clause"]: j["role"] for j in jobs}
    assert role_by_clause.get("you do not consult employees") == "antecedent"

    def ans(kind, **kw):
        base = {
            "kind": kind, "condition": None, "action": None, "relation": None,
            "declarations": [], "expr": None, "unsupported": None,
        }
        base.update(kw)
        return base

    answers = {}
    for j in jobs:
        c = j["clause"]
        if "not consult employees" in c:
            answers[j["id"]] = ans("condition", condition={"label": "consult employees", "polarity": "negative", "symbol_id": None, "group": None})
        elif "unfair" in c:
            answers[j["id"]] = ans("condition", condition={"label": "redundancies made are unfair", "polarity": "positive", "symbol_id": None, "group": None})
        elif "tribunal" in c:
            answers[j["id"]] = ans("action", action={"label": "be taken to an employment tribunal", "modality": "may", "symbol_id": None, "group": None})
        else:
            answers[j["id"]] = ans("condition", condition={"label": "placeholder", "polarity": "positive", "symbol_id": None, "group": None})

    env = compose_envelope_from_trees(
        trees=trees, answers=answers, jobs=jobs,
        proposal_id="p1", document_id="d1", span_id="s1",
    )
    decl_ids = {d["symbol_id"] for d in env["declarations"]}
    # The action ref must survive -- it's already properly guarded by the
    # real "if you do not consult" antecedent, unlike the dev-216 case.
    assert "may_be_taken_to_an_employment_tribunal" in decl_ids
    found = False
    for rule in env["rules"]:
        assertion = rule["assertion"]
        if assertion.get("op") != "implies":
            continue
        cons = assertion.get("consequent") or {}
        if cons.get("op") == "and":
            sids = {a.get("symbol_id") for a in cons.get("args", [])}
            if "may_be_taken_to_an_employment_tribunal" in sids:
                found = True
    assert found, "the tribunal action must remain inside the guarded consequent, not be stripped out"


def test_modal_only_if_produces_necessity_not_a_false_positive() -> None:
    """End-to-end reproduction of a real dev-19 false positive: "You can only
    make a new claim for Housing Benefit if [housing-status conditions]"
    was previously misclassified as plain sufficiency (build_only_if's
    antecedent/consequent were also swapped), producing a rule that let a
    scenario satisfying the housing-status fact force
    may_make_new_claim=True outright. With both bugs fixed, the same
    scenario must leave the outcome genuinely underdetermined (satisfiable
    either way) instead of forcing a wrong "yes".
    """
    text = (
        "You can only make a new claim for Housing Benefit if either of the "
        "following apply: you're in supported, sheltered or temporary housing "
        "You can make a new claim if: you're living in temporary accommodation, "
        "such as a B&B arranged by your council you're living in a refuge for "
        "survivors of domestic abuse you're living in sheltered or supported "
        "housing (such as a hostel) which provides you with 'care, support or "
        "supervision'"
    )
    trees = process_text(text)
    jobs = trees_to_llm_jobs(trees)
    assert len(jobs) == 2
    by_role = {job["role"]: job["id"] for job in jobs}

    answers = {
        by_role["antecedent"]: {
            "kind": "condition",
            "condition": {
                "label": "living in temporary accommodation", "polarity": "positive",
                "symbol_id": None, "group": None,
            },
            "action": None, "relation": None, "declarations": [], "expr": None, "unsupported": None,
        },
        by_role["consequent"]: {
            "kind": "action",
            "condition": None,
            "action": {
                "label": "make new claim for Housing Benefit", "modality": "may",
                "symbol_id": None, "group": None,
            },
            "relation": None, "declarations": [], "expr": None, "unsupported": None,
        },
    }

    env = compose_envelope_from_trees(
        trees=trees, answers=answers, jobs=jobs,
        proposal_id="p1", document_id="d1", span_id="s1",
    )

    assert len(env["rules"]) == 1
    assertion = env["rules"][0]["assertion"]
    cond = ref("has_living_in_temporary_accommodation")
    action = ref("may_make_new_claim_for_housing_benefit")
    # Must be necessity (¬cond -> ¬action), never the false-positive-causing
    # sufficiency direction (cond -> action).
    assert assertion == implies(negate_expr(cond), negate_expr(action))
    assert assertion != implies(cond, action)

    # A scenario asserting the housing-status condition true must NOT force
    # the outcome to True -- it must stay satisfiable either way (abstain),
    # not a confident (and wrong) "yes".
    def holds(expr: dict, values: dict) -> bool:
        op = expr["op"]
        if op == "ref":
            return values[expr["symbol_id"]]
        if op == "not":
            return not holds(expr["arg"], values)
        if op == "implies":
            return (not holds(expr["antecedent"], values)) or holds(expr["consequent"], values)
        raise AssertionError(f"unexpected op in test fixture: {op}")

    premise = {"has_living_in_temporary_accommodation": True}
    assert holds(assertion, {**premise, "may_make_new_claim_for_housing_benefit": True})
    assert holds(assertion, {**premise, "may_make_new_claim_for_housing_benefit": False})


def test_find_unconditional_overrides_flags_the_dev_135_shape() -> None:
    """A necessity rule (negative consequent, gated by a real condition) and
    an unconditional rule for the same symbol (positive, no real condition)
    is the confirmed real-world mechanism behind a false positive: PHASE 3
    only needs one satisfying rule, so the unconditional one silently
    forces the symbol true regardless of what the conditional one says.
    """
    rules = [
        {
            "rule_id": "r-001",
            "assertion": necessity_implies(
                ref("company_started_trading_on_setup_day"), ref("file_company_tax_returns"),
            ),
        },
        {
            "rule_id": "r-002",
            "assertion": implies(
                {"op": "bool", "bool_value": True}, ref("file_company_tax_returns"),
            ),
        },
    ]
    found = find_unconditional_overrides(rules)
    assert len(found) == 1
    assert found[0]["symbol_id"] == "file_company_tax_returns"
    assert found[0]["shape"] == "contradiction-avoiding"
    assert found[0]["unconditional_rule_ids"] == ["r-002"]
    assert found[0]["conditional_rule_ids"] == ["r-001"]


def test_find_unconditional_overrides_labels_same_polarity_as_redundant() -> None:
    rules = [
        {"rule_id": "r-001", "assertion": implies({"op": "bool", "bool_value": True}, ref("s"))},
        {"rule_id": "r-002", "assertion": implies(ref("cond"), ref("s"))},
    ]
    found = find_unconditional_overrides(rules)
    assert len(found) == 1
    assert found[0]["shape"] == "redundant"


def test_find_unconditional_overrides_silent_on_single_unconditional_rule() -> None:
    rules = [{"rule_id": "r-001", "assertion": implies({"op": "bool", "bool_value": True}, ref("may_opt_out"))}]
    assert find_unconditional_overrides(rules) == []


def test_find_unconditional_overrides_silent_on_different_symbols() -> None:
    rules = [
        {"rule_id": "r-001", "assertion": necessity_implies(ref("a"), ref("x"))},
        {"rule_id": "r-002", "assertion": implies({"op": "bool", "bool_value": True}, ref("y"))},
    ]
    assert find_unconditional_overrides(rules) == []


def test_find_unconditional_overrides_silent_on_two_conditional_rules() -> None:
    """Two genuinely different conditional paths to the same outcome (e.g.
    disability OR over-60 both leading to a VAT exemption) is normal
    disjunctive structure, not a collision — neither rule is unconditional.
    """
    rules = [
        {"rule_id": "r-001", "assertion": implies(ref("disabled"), ref("vat_exempt"))},
        {"rule_id": "r-002", "assertion": implies(ref("over_60"), ref("vat_exempt"))},
    ]
    assert find_unconditional_overrides(rules) == []


def test_relation_expr_prohibits_negates_the_action_not_the_condition() -> None:
    """Regression test for a bug introduced (and caught) during the
    relation_expr extraction: "prohibits" must negate the ACTION (cons),
    not the CONDITION (cid) a second time. ant -> not(cid) would be a
    completely different, nonsensical claim ("if the condition holds, the
    condition doesn't hold") instead of "if the condition holds, the
    action is forbidden".
    """
    ant = ref("has_prior_conviction")
    cons = ref("may_hold_licence")
    got = relation_expr(ant, cons, "has_prior_conviction", "prohibits", "positive")
    assert got == implies(ant, negate_expr(cons))
    assert got == implies(ant, not_ref("may_hold_licence"))
    assert got != implies(ant, not_ref("has_prior_conviction"))


def test_relation_expr_prohibits_does_not_double_negate_a_must_not_action() -> None:
    """Regression test for a real unsound result (SylloQA bench, syllo-64,
    2026-08-19): "no philosopher will live forever" extracts as
    condition="is a philosopher", action="will live forever" with
    modality="must_not" (the action itself already IS the prohibition),
    relation="prohibits". The old code always did
    implies(ant, negate_expr(cons)) regardless of the action's own
    modality, so this compiled to "is_a_philosopher IMPLIES NOT
    must_not_will_live_forever" -- "philosophers are NOT prohibited from
    living forever", the exact opposite of the source sentence. Z3 then
    soundly proved that wrong rule's negated conclusion, producing a
    confident PASS/yes verdict against a gold answer of "no".

    When action_modality="must_not" is passed through, "prohibits" must
    leave cons untouched -- the prohibition is already there.
    """
    ant = ref("is_a_philosopher")
    cons = ref("must_not_will_live_forever")
    got = relation_expr(
        ant, cons, "is_a_philosopher", "prohibits", "positive",
        action_modality="must_not",
    )
    assert got == implies(ant, cons)
    assert got != implies(ant, negate_expr(cons))
    assert got != implies(ant, not_ref("must_not_will_live_forever"))

    # A "may"/"must" action has no baked-in negation, so prohibits must
    # still negate it -- confirms the fix is scoped to must_not only, not
    # a blanket "never negate" regression.
    may_cons = ref("may_hold_licence")
    still_negates = relation_expr(
        ant, may_cons, "is_a_philosopher", "prohibits", "positive",
        action_modality="may",
    )
    assert still_negates == implies(ant, negate_expr(may_cons))


def test_compose_envelope_from_trees_prohibits_must_not_action_stays_a_prohibition() -> None:
    """End-to-end reproduction of the syllo-64 bug via the real discourse-tree
    path (compose_envelope_from_trees), not just the relation_expr unit.
    "No philosopher will live forever." must compile to a rule that still
    prohibits philosophers from living forever, not one that permits it.
    """
    text = "No philosopher will live forever."
    trees = process_text(text)
    jobs = trees_to_llm_jobs(trees)

    answers = {
        "s0_0": {
            "kind": "mixed",
            "condition": {"label": "is a philosopher", "polarity": "positive", "symbol_id": None, "group": None},
            "action": {"label": "will live forever", "modality": "must_not", "symbol_id": None, "group": None},
            "relation": "prohibits", "declarations": [], "expr": None, "unsupported": None,
        },
    }

    env = compose_envelope_from_trees(
        trees=trees, answers=answers, jobs=jobs,
        proposal_id="p1", document_id="d1", span_id="s1",
    )

    assert len(env["rules"]) == 1
    assertion = env["rules"][0]["assertion"]
    assert assertion == implies(ref("is_a_philosopher"), ref("must_not_will_live_forever"))
    # The bug's exact wrong shape -- must not reappear.
    assert assertion != implies(ref("is_a_philosopher"), not_ref("must_not_will_live_forever"))


def test_compose_envelope_from_trees_some_atom_does_not_become_a_universal_rule() -> None:
    """"Some X are Y" must not compile the same way as "All X are Y" --
    that's the overclaim this fix addresses (see the quantifier branch's
    comment in compose_envelope_from_trees). No rule should be emitted for
    a bare "some" atom at all; its content only shows up as a witness fact.
    """
    text = "Some licensed engineers are inventive problem-solvers."
    trees = process_text(text)
    jobs = trees_to_llm_jobs(trees)
    assert trees[0].type == "quantified"
    assert trees[0].meta["quantifier"] == "some"

    answers: dict[str, dict] = {
        "s0_0": {
            "kind": "mixed",
            "condition": {"label": "is a licensed engineer", "polarity": "positive", "symbol_id": None, "group": None},
            "action": {"label": "is an inventive problem-solver", "modality": "must", "symbol_id": None, "group": None},
            "relation": None, "declarations": [], "expr": None, "unsupported": None,
        },
    }
    witness_facts: list[dict] = []
    env = compose_envelope_from_trees(
        trees=trees, answers=answers, jobs=jobs,
        proposal_id="p1", document_id="d1", span_id="s1",
        witness_premise_facts_out=witness_facts,
    )

    assert env["rules"] == []
    assert witness_facts == [
        {"op": "and", "args": [ref("is_a_licensed_engineer"), ref("must_is_an_inventive_problem_solver")]},
    ]
    # Both symbols the witness fact depends on must still be declared --
    # nothing else references must_is_an_inventive_problem_solver (no rule
    # anywhere asserts it), so it would otherwise look "unreferenced" and
    # get silently pruned (see the used_ids fix next to the quantifier
    # branch) despite being the only source of truth for that fact.
    declared = {d["symbol_id"] for d in env["declarations"]}
    assert declared == {"is_a_licensed_engineer", "must_is_an_inventive_problem_solver"}
    # witness_premise_facts_out is explicitly NOT part of the envelope --
    # PolicyUnitEnvelope is extra="forbid", and many existing/other
    # callers pass this dict straight into it.
    assert "witness_premise_facts" not in env
    PolicyUnitEnvelope(**env)


def test_compose_envelope_from_trees_witness_premise_facts_out_defaults_to_discarded() -> None:
    """Callers that don't pass witness_premise_facts_out (i.e. every
    existing caller before this fix) must see no behavior change: the
    witness fact is silently produced and discarded, not an error, and the
    returned envelope is unaffected either way.
    """
    text = "Some licensed engineers are inventive problem-solvers."
    trees = process_text(text)
    jobs = trees_to_llm_jobs(trees)
    answers: dict[str, dict] = {
        "s0_0": {
            "kind": "mixed",
            "condition": {"label": "is a licensed engineer", "polarity": "positive", "symbol_id": None, "group": None},
            "action": {"label": "is an inventive problem-solver", "modality": "must", "symbol_id": None, "group": None},
            "relation": None, "declarations": [], "expr": None, "unsupported": None,
        },
    }
    env = compose_envelope_from_trees(
        trees=trees, answers=answers, jobs=jobs,
        proposal_id="p1", document_id="d1", span_id="s1",
    )
    assert env["rules"] == []
    assert "witness_premise_facts" not in env
    PolicyUnitEnvelope(**env)


def test_compose_envelope_from_trees_node_expr_trace_out_records_internal_nodes() -> None:
    """node_expr_trace_out (see bench/arc_bench.py's --validate-composition)
    must record one entry per INTERNAL discourse-tree node -- every point
    where two or more per-leaf answers were combined into a bigger Expr --
    keyed the same way as job ids elsewhere so a caller can line a node up
    with the leaves under it."""
    text = "If you are aged 18 or over and you have lived in the UK for 12 months, you must register to vote."
    trees = process_text(text)
    jobs = trees_to_llm_jobs(trees)
    answers: dict[str, dict] = {}
    for j in jobs:
        if "aged 18" in j["clause"]:
            answers[j["id"]] = {
                "kind": "condition",
                "condition": {"label": "aged 18 or over", "polarity": "positive", "symbol_id": None, "group": None},
                "action": None, "relation": None, "declarations": [], "expr": None, "unsupported": None,
            }
        elif "lived in the UK" in j["clause"]:
            answers[j["id"]] = {
                "kind": "condition",
                "condition": {"label": "lived in the UK for 12 months", "polarity": "positive", "symbol_id": None, "group": None},
                "action": None, "relation": None, "declarations": [], "expr": None, "unsupported": None,
            }
        else:
            answers[j["id"]] = {
                "kind": "action",
                "condition": None,
                "action": {"label": "register to vote", "modality": "must", "symbol_id": None, "group": None},
                "relation": None, "declarations": [], "expr": None, "unsupported": None,
            }

    trace: dict[str, dict] = {}
    env = compose_envelope_from_trees(
        trees=trees, answers=answers, jobs=jobs,
        proposal_id="p1", document_id="d1", span_id="s1",
        node_expr_trace_out=trace,
    )

    # One entry for the inner conjunction, one for the outer implication --
    # exactly the two internal (non-leaf) nodes this tree has.
    assert set(trace) == {"s0_0", "s0_"}
    assert trace["s0_0"]["type"] == "conjunction"
    assert trace["s0_0"]["expr"] == {
        "op": "and",
        "args": [ref("has_aged_18_or_over"), ref("has_lived_in_the_uk_for_12_months")],
    }
    assert trace["s0_"]["type"] == "implication"
    assert trace["s0_"]["expr"] == implies(
        {"op": "and", "args": [ref("has_aged_18_or_over"), ref("has_lived_in_the_uk_for_12_months")]},
        ref("must_register_to_vote"),
    )
    # Every recorded node's "surface" is exactly the span of text it covers --
    # this is what a caller re-sends to the LLM for independent re-formalization.
    assert trace["s0_0"]["surface"] == "you are aged 18 or over and you have lived in the UK for 12 months"
    assert trace["s0_"]["surface"] == text
    # leaf_count: the conjunction combines its 2 direct leaves; the outer
    # implication combines those same 2 plus the consequent's own leaf.
    assert trace["s0_0"]["leaf_count"] == 2
    assert trace["s0_"]["leaf_count"] == 3
    # The recorded expr must be the SAME object the envelope actually used --
    # not a re-derived, possibly-drifted copy.
    assert env["rules"][0]["assertion"] == trace["s0_"]["expr"]


def test_compose_envelope_from_trees_node_expr_trace_out_skips_leaves() -> None:
    """A leaf is one atom's own LLM answer, not a combination of anything --
    there's nothing for a composition validator to check it against, so it
    must never appear in the trace, only internal (multi-child) nodes."""
    text = "You must pay the fee."
    trees = process_text(text)
    jobs = trees_to_llm_jobs(trees)
    assert trees[0].is_leaf()
    answers = {
        jobs[0]["id"]: {
            "kind": "action",
            "condition": None,
            "action": {"label": "pay the fee", "modality": "must", "symbol_id": None, "group": None},
            "relation": None, "declarations": [], "expr": None, "unsupported": None,
        },
    }
    trace: dict[str, dict] = {}
    compose_envelope_from_trees(
        trees=trees, answers=answers, jobs=jobs,
        proposal_id="p1", document_id="d1", span_id="s1",
        node_expr_trace_out=trace,
    )
    assert trace == {}


def test_compose_envelope_from_trees_node_expr_trace_out_defaults_to_discarded() -> None:
    """Same backward-compat guarantee as witness_premise_facts_out: every
    existing caller that doesn't pass node_expr_trace_out sees no behavior
    change -- no extra work, no extra key on the envelope, and (unlike
    witness_premise_facts_out, which still runs its Skolemization logic
    either way) no per-node bookkeeping happens at all when it's None."""
    text = "If you are 18 or over, you may vote."
    trees = process_text(text)
    jobs = trees_to_llm_jobs(trees)
    answers = {
        jobs[0]["id"]: {
            "kind": "condition",
            "condition": {"label": "18 or over", "polarity": "positive", "symbol_id": None, "group": None},
            "action": None, "relation": None, "declarations": [], "expr": None, "unsupported": None,
        },
        jobs[1]["id"]: {
            "kind": "action",
            "condition": None,
            "action": {"label": "vote", "modality": "may", "symbol_id": None, "group": None},
            "relation": None, "declarations": [], "expr": None, "unsupported": None,
        },
    }
    env = compose_envelope_from_trees(
        trees=trees, answers=answers, jobs=jobs,
        proposal_id="p1", document_id="d1", span_id="s1",
    )
    assert len(env["rules"]) == 1
    assert "node_expr_trace" not in env
    PolicyUnitEnvelope(**env)


def test_compose_envelope_from_trees_some_plus_all_proves_darii_syllogism_end_to_end() -> None:
    """Full confirmed-working shape (2026-08-19): "Some licensed engineers
    are inventive problem-solvers. All licensed engineers are
    professionals." must let a claim asserting the Skolem witness fact as
    its premise entail "some professionals are inventive problem-solvers"
    via ordinary modus ponens on the witness -- no group/quantifier
    machinery, just the flat rule from the "All" atom firing on the
    witness's is_a_licensed_engineer fact.

    This is the pattern where the shared middle term ("licensed engineer")
    stays in the CONDITION role in both atoms -- the one confirmed-sound
    case; see the quantifier branch's "Confirmed scope" comment for the
    cases this does NOT yet cover.
    """
    text = "Some licensed engineers are inventive problem-solvers. All licensed engineers are professionals."
    trees = process_text(text)
    jobs = trees_to_llm_jobs(trees)
    answers: dict[str, dict] = {
        "s0_0": {
            "kind": "mixed",
            "condition": {"label": "is a licensed engineer", "polarity": "positive", "symbol_id": None, "group": None},
            "action": {"label": "is an inventive problem-solver", "modality": "must", "symbol_id": None, "group": None},
            "relation": None, "declarations": [], "expr": None, "unsupported": None,
        },
        "s1_0": {
            "kind": "mixed",
            "condition": {"label": "is a licensed engineer", "polarity": "positive", "symbol_id": None, "group": None},
            "action": {"label": "is a professional", "modality": "must", "symbol_id": None, "group": None},
            "relation": None, "declarations": [], "expr": None, "unsupported": None,
        },
    }
    witness_facts: list[dict] = []
    env = compose_envelope_from_trees(
        trees=trees, answers=answers, jobs=jobs,
        proposal_id="p1", document_id="d1", span_id="s1",
        witness_premise_facts_out=witness_facts,
    )
    assert len(env["rules"]) == 1
    assert env["rules"][0]["assertion"] == implies(
        ref("is_a_licensed_engineer"), ref("must_is_a_professional"),
    )
    assert witness_facts == [
        {"op": "and", "args": [ref("is_a_licensed_engineer"), ref("must_is_an_inventive_problem_solver")]},
    ]

    import json as _json  # noqa: PLC0415

    from app.documents.normalization import normalize_document  # noqa: PLC0415
    from app.dsl.ast import Claim, Expr, ExprOp  # noqa: PLC0415
    from app.policy_builder.intake import diagnose_policy_unit  # noqa: PLC0415
    from app.verifier.verification import verify_claim  # noqa: PLC0415

    norm_doc = normalize_document(text, source_name="test")
    envelope_out, diagnostics, module = diagnose_policy_unit(_json.dumps(env), norm_doc)
    assert module is not None

    witness_expr = Expr.model_validate(witness_facts[0])
    premise_expr = Expr(op=ExprOp.AND, args=(Expr.boolean(True), witness_expr))
    conclusion_expr = Expr(
        op=ExprOp.AND,
        args=(Expr.ref("must_is_a_professional"), Expr.ref("must_is_an_inventive_problem_solver")),
    )
    claim = Claim(claim_id="c-001", premise=premise_expr, conclusion=conclusion_expr, source_text=text)
    result = verify_claim(module, claim, timeout_ms=2000)
    assert result.finding.value == "VALID"


def _car_atom(condition=None, action=None, relation=None, unsupported=None) -> dict:
    return {"condition": condition, "action": action, "relation": relation, "unsupported": unsupported}


def test_compose_envelope_from_atoms_matches_tree_path_for_need_before_plus_alternative() -> None:
    """Same dev-2 scenario as test_compose_envelope_need_before_plus_alternative_
    does_not_entail_sufficiency, but through the flat, no-discourse-tree
    monolithic-CAR path — must produce the identical necessity-only rules.
    """
    atoms = [
        _car_atom(
            condition={
                "label": "consent obtained", "polarity": "positive", "symbol_id": None,
                "group": {
                    "role_label": "everyone who has parental responsibility",
                    "attribute_label": "has consented", "group_id": None, "attribute_id": None,
                },
            },
            action={"label": "change the surname", "modality": "may", "symbol_id": None, "group": None},
            relation="necessary",
        ),
        _car_atom(
            condition={"label": "consent obtained", "polarity": "negative", "symbol_id": None, "group": None},
            action={"label": "ask the court to decide", "modality": "may", "symbol_id": None, "group": None},
            relation="alternative",
        ),
    ]
    env = compose_envelope_from_atoms(atoms, proposal_id="p", document_id="d", span_id="s")

    assert len(env["rules"]) == 2
    for rule in env["rules"]:
        assertion = rule["assertion"]
        assert assertion["op"] == "implies"
        assert assertion["antecedent"] == not_ref("has_consent_obtained")
    consequents = [rule["assertion"]["consequent"] for rule in env["rules"]]
    assert not_ref("may_change_the_surname") in consequents
    assert ref("may_ask_the_court_to_decide") in consequents
    sufficiency_rule = implies(ref("has_consent_obtained"), ref("may_change_the_surname"))
    assert all(rule["assertion"] != sufficiency_rule for rule in env["rules"])


def test_compose_envelope_from_atoms_bare_outcome_action_is_unsupported_not_unconditional() -> None:
    """An action-only atom with no governing condition must NOT compile to an
    unconditional TRUE -> outcome rule. That pattern was the dominant
    false-positive engine on CAR monolithic runs: a hedged/conditional
    permission that lost its condition during extraction would otherwise
    silently become an unconditional grant, always entailed regardless of
    scenario. It must instead be reported as an unsupported_fragment (and
    its now-unused symbol declaration dropped), keeping the envelope honest
    about what it could not ground.
    """
    atoms = [_car_atom(action={"label": "opt out of the open register", "modality": "may", "symbol_id": None, "group": None})]
    env = compose_envelope_from_atoms(atoms, proposal_id="p", document_id="d", span_id="s")
    assert env["rules"] == []
    assert env["declarations"] == []
    assert len(env["unsupported_fragments"]) == 1
    fragment = env["unsupported_fragments"][0]
    assert fragment["text"] == "opt out of the open register"
    assert "not compiled as unconditional" in fragment["reason"]
    PolicyUnitEnvelope(**env)


def test_compose_envelope_from_atoms_condition_only_produces_no_rule() -> None:
    atoms = [_car_atom(condition={"label": "is a UK resident", "polarity": "positive", "symbol_id": None, "group": None})]
    env = compose_envelope_from_atoms(atoms, proposal_id="p", document_id="d", span_id="s")
    assert env["rules"] == []


def test_compose_envelope_from_atoms_lone_orphan_condition_reports_unsupported_not_empty() -> None:
    """Regression test for a real crash (bench archive dev-232/253/256/257/
    258/260/268/273/281): when an evidence span's ONLY atom is a bare
    condition with nothing else in the span to govern it, the "drop unused
    symbols" cleanup used to leave declarations/rules/ambiguities/
    unsupported_fragments ALL empty. PolicyUnitEnvelope.no_silent_empty_output
    (app.llm.schemas) rejects that outright, and bench/arc_bench.py's Phase 1
    exception handler treated the resulting ValidationError as a fatal
    sys.exit(1) -- 9 of the 25 crashed items in that archive were exactly
    this shape (all a lone standalone condition, distinct from the
    suppressed-hedge-action shape the `suppressed` list above covers). The
    dropped fact must now be reported as an unsupported_fragment instead of
    silently vanishing, so the envelope is non-empty and PolicyUnitEnvelope
    validates.
    """
    atoms = [_car_atom(condition={"label": "is a UK resident", "polarity": "positive", "symbol_id": None, "group": None})]
    env = compose_envelope_from_atoms(atoms, proposal_id="p", document_id="d", span_id="s")
    assert env["declarations"] == []
    assert env["rules"] == []
    assert len(env["unsupported_fragments"]) == 1
    assert env["unsupported_fragments"][0]["text"] == "is a UK resident"
    # The real-world failure surface: this must pass the actual schema the
    # bench harness validates envelopes against, not just look reasonable.
    PolicyUnitEnvelope(**env)


def test_compose_envelope_from_atoms_orphan_condition_still_dropped_when_span_has_other_content() -> None:
    """Guard against over-fixing: an unrelated, unused standalone condition
    atom must still be silently dropped as noise (the original, intentional
    "drops junk like must_make_important_decisions from elaboration heads"
    behavior) rather than padded into a spurious unsupported_fragment --
    even now that the separate bare action atom in the same span produces
    its own unsupported_fragment instead of an unconditional rule (see
    test_compose_envelope_from_atoms_bare_outcome_action_is_unsupported_not_unconditional).
    The two atoms are never combined into one conditional rule here because
    they are NOT the same atom -- compose_envelope_from_atoms only pairs a
    condition with an action when both appear on a single atom.
    """
    atoms = [
        _car_atom(condition={"label": "is a UK resident", "polarity": "positive", "symbol_id": None, "group": None}),
        _car_atom(action={"label": "opt out of the open register", "modality": "may", "symbol_id": None, "group": None}),
    ]
    env = compose_envelope_from_atoms(atoms, proposal_id="p", document_id="d", span_id="s")
    assert env["rules"] == []
    assert env["declarations"] == []  # both the orphan condition and the now-unused action symbol are dropped
    assert len(env["unsupported_fragments"]) == 1
    assert env["unsupported_fragments"][0]["text"] == "opt out of the open register"
    PolicyUnitEnvelope(**env)


def test_compose_envelope_from_atoms_orphan_procedure_reports_unsupported_not_empty() -> None:
    """Regression test for the other half of the same bench-archive bug
    class (dev-228/246/255/259/264/266/269/271/274): an evidence span whose
    only atom is a non-normative/procedural clause with no condition or
    action at all. This already produced an unsupported_fragment (the atom
    itself was tagged unsupported upstream), so PolicyUnitEnvelope validated
    -- but the resulting PolicyModule then had 0 declarations and 0 rules,
    which crashed bench/arc_bench.py's infer_outcome_symbols() check
    instead (see the corresponding arc_bench.py fix). This test just locks
    in that the envelope itself stays valid for this shape.
    """
    atoms = [_car_atom(unsupported={
        "text": "Use the OISC Adviser Finder to find a registered adviser near you.",
        "reason": "procedural step, not a condition or action",
    })]
    env = compose_envelope_from_atoms(atoms, proposal_id="p", document_id="d", span_id="s")
    assert env["declarations"] == []
    assert env["rules"] == []
    assert len(env["unsupported_fragments"]) == 1
    PolicyUnitEnvelope(**env)


def test_compose_envelope_from_atoms_prohibits_negates_the_action() -> None:
    atoms = [
        _car_atom(
            condition={"label": "has a prior conviction", "polarity": "positive", "symbol_id": None, "group": None},
            action={"label": "hold a licence", "modality": "may", "symbol_id": None, "group": None},
            relation="prohibits",
        ),
    ]
    env = compose_envelope_from_atoms(atoms, proposal_id="p", document_id="d", span_id="s")
    assert len(env["rules"]) == 1
    assert env["rules"][0]["assertion"] == implies(
        ref("has_a_prior_conviction"), not_ref("may_hold_a_licence"),
    )


def test_compose_envelope_from_atoms_unsupported_fragment_is_kept() -> None:
    atoms = [_car_atom(unsupported={"text": "some procedural clause", "reason": "not a rule"})]
    env = compose_envelope_from_atoms(atoms, proposal_id="p", document_id="d", span_id="s")
    assert env["rules"] == []
    assert env["unsupported_fragments"] == [{"text": "some procedural clause", "reason": "not a rule"}]


def test_colon_list_antecedent_requires_all_items_not_just_the_last() -> None:
    """Regression test for a real bug: a colon-introduced checklist
    ("provide the following: A, and B") used to be treated the same as
    "elaboration" (for example / e.g. / including) — take only one child
    (the general claim, child 0 -- see test_elaboration_keeps_general_claim_
    not_example below). That's right for elaboration (an example doesn't
    add a requirement) but wrong for a list of jointly-required items:
    "provide the following: your passport, and proof of address" must not
    silently drop the passport requirement. A list must conjoin (AND) all
    its items instead.
    """
    text = "You are eligible if you provide the following: your passport, and proof of address."
    trees = process_text(text)
    jobs = trees_to_llm_jobs(trees)
    assert trees[0].type == "implication"
    assert trees[0].children[0].type == "list"

    answers = {
        "s0_0.0": {
            "kind": "mixed", "condition": None, "action": None, "relation": None,
            "declarations": [], "expr": None, "unsupported": None,
        },
        "s0_0.1": {
            "kind": "condition",
            "condition": {"label": "passport provided", "polarity": "positive", "symbol_id": None, "group": None},
            "action": None, "relation": None, "declarations": [], "expr": None, "unsupported": None,
        },
        "s0_0.2": {
            "kind": "condition",
            "condition": {
                "label": "proof of address provided", "polarity": "positive", "symbol_id": None, "group": None,
            },
            "action": None, "relation": None, "declarations": [], "expr": None, "unsupported": None,
        },
        "s0_1": {
            "kind": "action", "condition": None,
            "action": {"label": "be eligible", "modality": "may", "symbol_id": None, "group": None},
            "relation": None, "declarations": [], "expr": None, "unsupported": None,
        },
    }

    env = compose_envelope_from_trees(
        trees=trees, answers=answers, jobs=jobs,
        proposal_id="p1", document_id="d1", span_id="s1",
    )

    assert len(env["rules"]) == 1
    antecedent = env["rules"][0]["assertion"]["antecedent"]
    assert antecedent["op"] == "and"
    refs = {arg["symbol_id"] for arg in antecedent["args"]}
    assert refs == {"has_passport_provided", "has_proof_of_address_provided"}


def test_relation_from_discourse_must_list_is_necessary() -> None:
    assert relation_from_discourse("must", "must_list", "implication") == "necessary"


def test_must_list_compose_does_not_emit_true_implies_outcome() -> None:
    """Regression: a must: eligibility list must not collapse to TRUE → outcome."""
    text = (
        "To claim Gift Aid, the donor must: "
        "give money or be a qualifying security; "
        "not receive any benefit in return."
    )
    trees = process_text(text)
    jobs = trees_to_llm_jobs(trees)

    answers = {}
    for job in jobs:
        jid = job["id"]
        role = job.get("role") or ""
        clause = job.get("clause") or "clause"
        if role in ("antecedent", "conjunct"):
            answers[jid] = {
                "kind": "condition",
                "condition": {"label": clause, "polarity": "positive", "group": None},
                "action": None, "relation": None, "unsupported": None,
            }
        elif role == "consequent":
            answers[jid] = {
                "kind": "action",
                "condition": None,
                "action": {"label": "claim Gift Aid", "modality": "may", "group": None},
                "relation": None, "unsupported": None,
            }
        else:
            answers[jid] = {
                "kind": "condition",
                "condition": {"label": clause, "polarity": "positive", "group": None},
                "action": None, "relation": None, "unsupported": None,
            }

    env = compose_envelope_from_trees(
        trees=trees, answers=answers, jobs=jobs,
        proposal_id="p-must", document_id="d-must", span_id="s-must",
    )
    for r in env.get("rules") or []:
        assertion = r.get("assertion") or {}
        if assertion.get("op") == "implies":
            ant = assertion.get("antecedent") or {}
            assert not (
                ant.get("op") == "bool" and ant.get("bool_value") is True
            ), f"unexpected TRUE→outcome rule: {r}"


def test_ref_fallback_ignores_condition_symbols_that_look_outcome_shaped() -> None:
    """Regression (dev-41): a root leaf extracted as kind=condition, whose
    label happens to contain outcome-flavored words ("eligible"), must not
    be promoted to an unconditional TRUE → outcome rule just because its
    symbol_id lexically matches looks_like_outcome_symbol(). Only atoms the
    LLM actually tagged kind=action may become unconditional rules.
    """
    text = "There are rules on which donations you can claim Gift Aid on."
    trees = process_text(text)
    jobs = trees_to_llm_jobs(trees)
    assert len(jobs) == 1

    answers = {
        jobs[0]["id"]: {
            "kind": "condition",
            "condition": {"label": "donation eligible for Gift Aid", "polarity": "positive", "group": None},
            "action": None, "relation": None, "unsupported": None,
        },
    }
    env = compose_envelope_from_trees(
        trees=trees, answers=answers, jobs=jobs,
        proposal_id="p-cond-outcome", document_id="d-cond-outcome", span_id="s-cond-outcome",
    )
    assert env["rules"] == []
    assert env["declarations"] == []


def test_mixed_root_leaf_keeps_condition_when_relation_is_null() -> None:
    """Regression (dev-26): a self-contained root leaf with BOTH a
    condition and an action, but no explicit `relation` tag (the model
    only tags `relation` for clearly self-contained if/then clauses and
    routinely leaves it null even when condition+action are both present),
    must still compile to a guarded rule -- not an unconditional action
    ref with the condition silently discarded.
    """
    text = "The person who appointed you is called the 'donor' - you are their 'attorney'."
    trees = process_text(text)
    jobs = trees_to_llm_jobs(trees)
    assert len(jobs) == 1

    answers = {
        jobs[0]["id"]: {
            "kind": "mixed",
            "condition": {"label": "person appointed you", "polarity": "positive", "group": None},
            "action": {"label": "you are their attorney", "modality": "must", "group": None},
            "relation": None, "unsupported": None,
        },
    }
    env = compose_envelope_from_trees(
        trees=trees, answers=answers, jobs=jobs,
        proposal_id="p-mixed-null-rel", document_id="d-mixed-null-rel", span_id="s-mixed-null-rel",
    )
    assert len(env["rules"]) == 1
    assertion = env["rules"][0]["assertion"]
    assert assertion == implies(
        ref("has_person_appointed_you"), ref("must_you_are_their_attorney"),
    )


def test_bare_third_person_obligation_with_no_condition_extracted_stays_unasserted() -> None:
    """Regression (dev-104): "Passenger vessels operating on inland
    waters ... must follow safety standards and requirements." has no
    if/when/colon-list at all -- the restrictive subject noun phrase IS
    the implicit condition ("IF a vessel is a passenger vessel operating
    on inland waters THEN it must follow standards"), but nothing
    upstream extracts it as one: there's no discourse connective to
    split on, and the model reported kind=action with no condition.

    GOV.UK's genuine direct-address obligations are addressed to the
    reader ("You must ...", "We will ..."). A sentence whose own
    grammatical subject is a third-person category description instead
    (not you/we/i/there) must not be auto-promoted to an unconditional
    TRUE -> outcome rule just because the model didn't also report a
    condition -- that's exactly the shape that produced dev-104's false
    positive (Finding=VALID for every scenario regardless of whether the
    boat was actually a qualifying passenger vessel).
    """
    text = (
        "Passenger vessels operating on inland waters - like estuaries, "
        "lakes and rivers and canals - must follow safety standards and "
        "requirements."
    )
    trees = process_text(text)
    jobs = trees_to_llm_jobs(trees)
    assert len(jobs) == 1

    answers = {
        jobs[0]["id"]: {
            "kind": "action", "condition": None,
            "action": {"label": "follow safety standards and requirements", "modality": "must", "group": None},
            "relation": None, "unsupported": None,
        },
    }
    env = compose_envelope_from_trees(
        trees=trees, answers=answers, jobs=jobs,
        proposal_id="p-third-person-obligation", document_id="d-third-person-obligation", span_id="s-third-person-obligation",
    )
    assert env["rules"] == []
    assert env["declarations"] == []


def test_compose_envelope_from_trees_lone_orphan_condition_reports_unsupported_not_empty() -> None:
    """Tree-path counterpart of the atoms-path regression above (bench
    archive dev-232): a single-leaf tree whose only atom is a bare
    condition must not produce a fully-empty, schema-rejected envelope.
    """
    text = "You are a UK resident."
    trees = process_text(text)
    jobs = trees_to_llm_jobs(trees)
    assert len(jobs) == 1
    answers = {
        jobs[0]["id"]: {
            "kind": "condition",
            "condition": {"label": "is a UK resident", "polarity": "positive", "symbol_id": None, "group": None},
            "action": None, "relation": None, "unsupported": None,
        },
    }
    env = compose_envelope_from_trees(
        trees=trees, answers=answers, jobs=jobs,
        proposal_id="p-orphan-condition", document_id="d-orphan-condition", span_id="s-orphan-condition",
    )
    assert env["declarations"] == []
    assert env["rules"] == []
    assert len(env["unsupported_fragments"]) == 1
    PolicyUnitEnvelope(**env)


def test_compose_envelope_from_trees_suppressed_action_takes_priority_over_orphan_condition() -> None:
    """When a span has BOTH a suppressed action (hedge cue) and an
    unrelated orphan condition, and nothing else survives, only the
    suppressed-action explanation should be reported -- not a second,
    redundant unsupported_fragment for the orphan condition too. One
    accurate explanation is enough to satisfy PolicyUnitEnvelope; padding
    it with every incidentally-dropped fact would just be noise.
    """
    text_condition = "You are a UK resident."
    text_suppressed = (
        "Passenger vessels operating on inland waters must follow safety "
        "standards and requirements."
    )
    trees = process_text(text_condition) + process_text(text_suppressed)
    jobs = trees_to_llm_jobs(trees)
    assert len(jobs) == 2
    answers = {
        jobs[0]["id"]: {
            "kind": "condition",
            "condition": {"label": "is a UK resident", "polarity": "positive", "symbol_id": None, "group": None},
            "action": None, "relation": None, "unsupported": None,
        },
        jobs[1]["id"]: {
            "kind": "action", "condition": None,
            "action": {"label": "follow safety standards and requirements", "modality": "must", "group": None},
            "relation": None, "unsupported": None,
        },
    }
    env = compose_envelope_from_trees(
        trees=trees, answers=answers, jobs=jobs,
        proposal_id="p-both", document_id="d-both", span_id="s-both",
    )
    assert env["declarations"] == []
    assert env["rules"] == []
    assert len(env["unsupported_fragments"]) == 1
    assert env["unsupported_fragments"][0]["text"] == text_suppressed
    PolicyUnitEnvelope(**env)


def test_direct_address_obligation_with_no_condition_still_emits() -> None:
    """Sanity check: the dev-104 guard must not swallow genuine
    unconditional direct-address grants/obligations ("You must ...",
    "We will ...") -- only third-person category-subject sentences.
    """
    # Bare obligation (no "if") — must still emit a rule.
    text2 = "You must keep records for six years."
    trees2 = process_text(text2)
    jobs2 = trees_to_llm_jobs(trees2)
    assert len(jobs2) == 1
    answers2 = {
        jobs2[0]["id"]: {
            "kind": "action", "condition": None,
            "action": {"label": "keep records for six years", "modality": "must", "group": None},
            "relation": None, "unsupported": None,
        },
    }
    env2 = compose_envelope_from_trees(
        trees=trees2, answers=answers2, jobs=jobs2,
        proposal_id="p-direct-address", document_id="d-direct-address", span_id="s-direct-address",
    )
    assert len(env2["rules"]) == 1


# ---------------------------------------------------------------------------
# Task 1 -- elaboration wrong-child fix (dev-164, blast radius of 22 items)
# ---------------------------------------------------------------------------


def test_elaboration_keeps_general_claim_not_example() -> None:
    """Regression for the wrong-child elaboration bug (dev-164, bench trace
    archive). discourse.build_for_example's own docstring: "Child 0 is the
    general claim; child 1+ are illustrative instances. Recipe keeps the
    general claim as the primary FOL." gather_expr's elaboration handling
    did the opposite (child_exprs[-1]), silently discarding the real rule
    and composing only the trailing example -- dev-164's module composed
    to an empty policy unit instead of the real conditional.

    This case has a genuinely compound head (an "if" clause split into its
    own implication node by discourse.py, not a single leaf) -- see
    test_elaboration_bare_leaf_head_is_not_recovered_by_this_fix below for
    the important limitation this shape does NOT hit.
    """
    text = (
        "You must register to vote if you're asked to do so and you meet the "
        "conditions for registering, for example you're 16 or over and you're "
        "British or a national of an EU or Commonwealth country."
    )
    trees = process_text(text)
    jobs = trees_to_llm_jobs(trees)
    assert trees[0].type == "elaboration"
    assert trees[0].children[0].type == "implication"

    answers = {
        "s0_0.0": {
            "kind": "condition",
            "condition": {
                "label": "meet the conditions for registering", "polarity": "positive",
                "symbol_id": None, "group": None,
            },
            "action": None, "relation": None, "declarations": [], "expr": None, "unsupported": None,
        },
        "s0_0.1": {
            "kind": "action", "condition": None,
            "action": {"label": "register to vote", "modality": "must", "symbol_id": None, "group": None},
            "relation": None, "declarations": [], "expr": None, "unsupported": None,
        },
        "s0_1": {
            "kind": "condition",
            "condition": {
                "label": "16 or over and British or EU/Commonwealth national", "polarity": "positive",
                "symbol_id": None, "group": None,
            },
            "action": None, "relation": None, "declarations": [], "expr": None, "unsupported": None,
        },
    }
    env = compose_envelope_from_trees(
        trees=trees, answers=answers, jobs=jobs,
        proposal_id="p-elab", document_id="d-elab", span_id="s-elab",
    )
    assert len(env["rules"]) == 1
    assert env["rules"][0]["assertion"] == implies(
        ref("has_meet_the_conditions_for_registering"),
        ref("must_register_to_vote"),
    )
    decl_ids = {d["symbol_id"] for d in env["declarations"]}
    assert decl_ids == {"has_meet_the_conditions_for_registering", "must_register_to_vote"}
    assert not any("16_or_over" in sid for sid in decl_ids)  # example dropped as noise, not asserted
    PolicyUnitEnvelope(**env)


def test_elaboration_bare_leaf_head_is_not_recovered_by_this_fix() -> None:
    """Characterizes a real limitation of the child_exprs[0] fix, found while
    stress-testing beyond dev-164's single verified shape (per the "go
    beyond A's single-item verification" instruction).

    When an elaboration's head is a BARE LEAF (no further if/when/because/
    etc. split -- e.g. "you work with hazardous chemicals, for example you
    must wear a respirator") rather than dev-164's compound "implication"
    head, atom_to_expr's role="general" branch unconditionally returns None
    for it (see the "must NOT become a must_*/may_* symbol... must_make_
    important_decisions" comment a few lines above gather_expr, and the
    matching arc_bench.py atom-extraction instruction: "general -> emit
    NOTHING ... the concrete example leaf carries the real action"). That
    suppression is deliberate and fires regardless of the [0] vs [-1]
    choice -- it exists to stop vague topic-sentence heads like "you must
    make important decisions" from becoming false-positive rules. But it
    means the [0] fix does NOT recover a bare-leaf head even when that
    head genuinely was the real, specific rule (not vague framing): with
    the head filtered to None, child_exprs[0] resolves to the FIRST
    example, not the head -- an improvement over the old code's LAST
    example, but the head's content is still lost either way.

    This is a real, separate gap from the one Task 1 fixes -- flagged here
    as a known limitation (not fixed by this change) rather than papered
    over. Closing it would require either loosening atom_to_expr's
    role="general" handling or the matching arc_bench.py prompt guidance,
    which risks reintroducing the "important decisions" false positive
    that guidance was written to prevent -- a real design tradeoff, not a
    one-line fix, and out of scope here.
    """
    text = (
        "You must complete extra safety training because you work with hazardous "
        "chemicals, for example you must wear a respirator at all times."
    )
    trees = process_text(text)
    jobs = trees_to_llm_jobs(trees)
    # root is "because" (implication); the elaboration is nested inside its
    # antecedent slot -- confirms the [0] vs [-1] bug is reachable at any
    # tree depth, not just at the root as in dev-164.
    assert trees[0].type == "implication"
    assert trees[0].children[0].type == "elaboration"
    assert trees[0].children[0].children[0].is_leaf()  # bare-leaf head, unlike dev-164

    answers = {
        "s0_0.0": {
            "kind": "condition",
            "condition": {"label": "work with hazardous chemicals", "polarity": "positive", "symbol_id": None, "group": None},
            "action": None, "relation": None, "declarations": [], "expr": None, "unsupported": None,
        },
        "s0_0.1": {
            "kind": "action", "condition": None,
            "action": {"label": "wear a respirator at all times", "modality": "must", "symbol_id": None, "group": None},
            "relation": None, "declarations": [], "expr": None, "unsupported": None,
        },
        "s0_1": {
            "kind": "action", "condition": None,
            "action": {"label": "complete extra safety training", "modality": "must", "symbol_id": None, "group": None},
            "relation": None, "declarations": [], "expr": None, "unsupported": None,
        },
    }
    env = compose_envelope_from_trees(
        trees=trees, answers=answers, jobs=jobs,
        proposal_id="p-elab-leaf", document_id="d-elab-leaf", span_id="s-elab-leaf",
    )
    # Documents CURRENT (still limited) behavior: the real condition
    # ("has_work_with_hazardous_chemicals") never appears anywhere -- the
    # general-role head was suppressed regardless of the [0] fix, and the
    # example became the antecedent instead.
    assert len(env["rules"]) == 1
    decl_ids = {d["symbol_id"] for d in env["declarations"]}
    assert "has_work_with_hazardous_chemicals" not in decl_ids
    assert env["rules"][0]["assertion"]["antecedent"] == ref("must_wear_a_respirator_at_all_times")
    PolicyUnitEnvelope(**env)


# ---------------------------------------------------------------------------
# Task 2 -- bare universal categoricals (arc_bench.py prompt-level fix)
# ---------------------------------------------------------------------------
#
# The actual fix for Task 2 lives entirely in arc_bench.py's atom-extraction
# instruction text (an LLM prompt), which cannot be meaningfully unit
# tested without an LLM in the loop. The two tests below only lock in that
# compose_envelope_from_atoms handles the resulting atom shape (condition +
# action + relation="enables") correctly -- they do NOT and cannot verify
# that the model actually follows the new prompt guidance. That requires a
# live or replayed run (see Acceptance criteria / syllo re-verification,
# not done here -- no replay archive was included in this bundle).


def test_bare_universal_categorical_composes_to_implication() -> None:
    """"All men are mortal" extracted with the new prompt guidance (condition
    + action + relation="enables", instead of a floating relation=null
    condition the composer has nothing to attach) must compose to a real
    rule, not silently vanish.
    """
    atoms = [
        _car_atom(
            condition={"label": "is a man", "polarity": "positive", "symbol_id": None, "group": None},
            action={"label": "be mortal", "modality": "must", "symbol_id": None, "group": None},
            relation="enables",
        ),
    ]
    env = compose_envelope_from_atoms(atoms, proposal_id="p-cat", document_id="d-cat", span_id="s-cat")
    assert len(env["rules"]) == 1
    assert env["rules"][0]["assertion"] == implies(ref("is_a_man"), ref("must_be_mortal"))
    PolicyUnitEnvelope(**env)


def test_bare_categorical_with_co_occurring_explicit_rule() -> None:
    """When a redundant explicit if/then sentence already covers the same
    content as the bare categorical (the syllo items' actual shape -- "All
    men are mortal" alongside "If an individual is a man, then that
    individual is mortal"), both may compose; the module must not end up
    empty either way.
    """
    atoms = [
        _car_atom(
            condition={"label": "is a man", "polarity": "positive", "symbol_id": None, "group": None},
            action={"label": "be mortal", "modality": "must", "symbol_id": None, "group": None},
            relation="enables",
        ),
        _car_atom(
            condition={"label": "individual is a man", "polarity": "positive", "symbol_id": None, "group": None},
            action={"label": "individual is mortal", "modality": "must", "symbol_id": None, "group": None},
            relation="enables",
        ),
    ]
    env = compose_envelope_from_atoms(atoms, proposal_id="p-cat2", document_id="d-cat2", span_id="s-cat2")
    assert len(env["rules"]) >= 1
    PolicyUnitEnvelope(**env)


# ---------------------------------------------------------------------------
# Task 3 -- necessity-relation double-negation hardening
# ---------------------------------------------------------------------------


def test_necessity_implies_collapses_redundant_self_nested_wrapping() -> None:
    """dev-166 shape, reproduced at the necessity_implies level (not just a
    cosmetic negate_expr tweak).

    Root cause: when gather_expr recurses into an "implication" node whose
    OWN antecedent slot is itself another necessity-relation implication
    for the SAME consequent (e.g. "need X before (Y only if Z)" nesting,
    or equivalent duplicate phrasing across two connected clauses), `ant`
    arrives at the outer necessity_implies() call already a compound
    implies(...) dict instead of a plain ref/not. Naively negating and
    re-wrapping it (negate_expr just wraps a non-"not" expr in one more
    "not") produces the exact triple-negated shape dev-166 reported:
    "NOT (NOT be_16_to_19_funded IMPLIES NOT get_help_with_cost...) IMPLIES
    NOT get_help_with_cost...". A candidate fix that only changes
    negate_expr's handling of chained not(not(ref)) does NOT touch this --
    verified: it produces byte-identical output to the original for this
    exact input, because there's no "not"-of-"not" chain here at all, just
    a "not" wrapping a whole "implies" sub-expression.

    The real fix (necessity_implies itself): when `ant` is already
    implies(P, ¬cons) for the SAME cons being asserted now, the outer
    necessity claim is a provable tautological restatement of `ant` --
    verified by truth table for every P/cons assignment -- so collapse
    back to `ant` unchanged instead of re-wrapping. This keeps the target
    symbol out of any nested antecedent/guard position, so it stays a
    legitimate pure sink for infer_outcome_symbols downstream.
    """
    X = ref("be_16_to_19_funded")
    Y = ref("may_get_help_with_cost_of_term_time_accommodation")
    inner = necessity_implies(X, Y)
    assert inner == implies(not_ref("be_16_to_19_funded"), not_ref("may_get_help_with_cost_of_term_time_accommodation"))

    outer = necessity_implies(inner, Y)
    # Must collapse back to the clean inner rule, not nest further.
    assert outer == inner
    # Explicitly rule out the reported triple-negation shape: Y (or ¬Y)
    # must not appear buried inside the antecedent.
    assert outer["antecedent"] == not_ref("be_16_to_19_funded")
    assert outer["antecedent"].get("op") != "implies"


def test_necessity_implies_unrelated_nested_antecedent_is_unaffected() -> None:
    """Guard against over-fixing: the collapse above must only fire when
    `ant`'s own consequent matches THIS call's cons. A genuinely different
    nested necessity condition for the same eventual outcome (two distinct
    requirements, not a redundant restatement) must not be silently
    dropped -- confirmed this shape is reachable via real text ("need X
    before (Y only if Z)" with X != Z) and is deliberately left as today's
    (still nested, not further "fixed") behavior rather than risk an
    unproven simplification -- see the "symmetric case is NOT a general
    tautology" note on necessity_implies.
    """
    unrelated_inner = necessity_implies(ref("has_z"), ref("may_y"))
    outer = necessity_implies(ref("has_x"), unrelated_inner)
    # cons is compound here (not ant) -- the untouched, still-open path.
    assert outer != unrelated_inner
    assert outer["antecedent"] == not_ref("has_x")


def test_necessity_relation_does_not_overclaim_on_no_exceptions_sentence() -> None:
    """syllo-2 shape: "There are no known exceptions to the rule that all men
    are mortal" states no relation at all, but was hallucinated as
    relation="necessary" (fabricating "only men are mortal" -- nowhere
    stated). The arc_bench.py prompt now explicitly forbids relation=
    "necessary" for this phrasing. Compose-level check: a standalone
    condition atom with relation=None (the correct extraction) must not
    silently vanish -- it becomes an explicit diagnostic (unsupported/
    declaration-only), matching the existing orphan-condition contract,
    not a fabricated necessity rule.
    """
    atoms = [
        _car_atom(condition={"label": "is a man", "polarity": "positive", "symbol_id": None, "group": None}),
    ]
    env = compose_envelope_from_atoms(atoms, proposal_id="p-syllo", document_id="d-syllo", span_id="s-syllo")
    assert env["rules"] == []
    assert not any(
        r for r in env.get("rules", [])
        if r.get("assertion", {}).get("antecedent") == not_ref("is_a_man")
    )
    PolicyUnitEnvelope(**env)


# ---------------------------------------------------------------------------
# DUPLICATE_DECLARATION_NAME -- same action label, different modality
# ---------------------------------------------------------------------------
#
# Found live on dev-166 (bench trace archive): one evidence span says "You
# may be able to get help with the cost of accommodation", another (a
# stricter "must:" list) implies a "must" requirement for the same
# underlying action. default_action_id() correctly puts these on different
# symbol_ids (may_get_help_with_accommodation_cost vs
# must_get_help_with_accommodation_cost -- genuinely different facts) but
# both rendered with the identical bare declaration name "get help with
# accommodation cost", which typecheck.py's TypeEnvironment.from_module
# treats as a hard validation error (declaration *names* must be globally
# unique, not just symbol_ids) -- making the whole compiled PolicyModule
# POLICY_MODEL_INVALID from a naming collision alone, even though both
# rules were themselves correct.


def test_action_display_name_disambiguates_by_modality() -> None:
    may_name = action_display_name("get help with accommodation cost", "may")
    must_name = action_display_name("get help with accommodation cost", "must")
    must_not_name = action_display_name("get help with accommodation cost", "must_not")
    assert len({may_name, must_name, must_not_name}) == 3
    # Base label content still fully recoverable, not obscured -- these are
    # display names for humans to read, not opaque hashes.
    assert "get help with accommodation cost" in may_name
    assert "get help with accommodation cost" in must_name
    assert "get help with accommodation cost" in must_not_name


def test_known_labels_from_declarations_strips_modality_prefix() -> None:
    """The LLM must only ever see the bare label as a wording hint -- never
    the modality folded into label text, since the extraction schema keeps
    label and modality as separate fields (normalize_action_label_modality)
    and instructs the model to write labels with no modality/negation
    baked in. action_display_name's prefix is compose-internal only.
    """
    decls = [
        {
            "kind": "symbol", "symbol_id": "may_get_help_with_accommodation_cost",
            "name": action_display_name("get help with accommodation cost", "may"),
        },
        {
            "kind": "symbol", "symbol_id": "must_get_help_with_accommodation_cost",
            "name": action_display_name("get help with accommodation cost", "must"),
        },
        {"kind": "symbol", "symbol_id": "has_16_to_19_funded", "name": "16 to 19 funded"},
    ]
    hints = known_labels_from_declarations(decls)
    # Deduplicated to the one bare label, no "may"/"must" prefix leaked in,
    # and no duplicate entries even though two different symbol_ids fed in.
    assert hints["actions"] == ["get help with accommodation cost"]
    assert hints["conditions"] == ["16 to 19 funded"]


def test_compose_envelope_from_atoms_same_action_different_modality_does_not_collide() -> None:
    """Reproduces dev-166's actual shape via compose_envelope_from_atoms:
    two atoms, same action label, different modality, from what would be
    two different evidence spans in the same document. Must validate
    cleanly -- no DUPLICATE_DECLARATION_NAME.
    """
    atoms = [
        _car_atom(
            condition={
                "label": "studying further education course far from home", "polarity": "positive",
                "symbol_id": None, "group": None,
            },
            action={
                "label": "get help with accommodation cost", "modality": "may",
                "symbol_id": None, "group": None,
            },
            relation="enables",
        ),
        _car_atom(
            condition={"label": "16 to 19 funded", "polarity": "negative", "symbol_id": None, "group": None},
            action={
                "label": "get help with accommodation cost", "modality": "must",
                "symbol_id": None, "group": None,
            },
            relation="necessary",
        ),
    ]
    env = compose_envelope_from_atoms(atoms, proposal_id="p-dup", document_id="d-dup", span_id="s-dup")
    envelope = PolicyUnitEnvelope(**env)
    names_by_sid = {d.symbol_id: d.name for d in envelope.declarations}
    assert names_by_sid["may_get_help_with_accommodation_cost"] != names_by_sid["must_get_help_with_accommodation_cost"]
    assert len({d.name.casefold().strip() for d in envelope.declarations}) == len(envelope.declarations)

    module = PolicyModule(
        module_id="m-dup",
        source_document_ids=("d-dup",),
        declarations=tuple(envelope.declarations),
        rules=tuple(canonicalize_rule(r) for r in envelope.rules),
    )
    validate_module(module)  # must not raise DSLValidationError


def test_compose_envelope_from_trees_same_action_different_modality_does_not_collide() -> None:
    """Same shape, through the tree-based compose path (a separate
    ensure_action closure) -- both entry points must be fixed, not just one.
    """
    text_a = "You may get help with the cost of accommodation if you are studying far from home."
    text_b = "You must get help with the cost of accommodation if you are 16 to 19 funded."
    trees_a = process_text(text_a)
    jobs_a = trees_to_llm_jobs(trees_a)
    trees_b = process_text(text_b)
    jobs_b = trees_to_llm_jobs(trees_b)

    def answers_for(jobs: list[dict], modality: str) -> dict:
        out = {}
        for j in jobs:
            if j["role"] == "antecedent":
                out[j["id"]] = {
                    "kind": "condition",
                    "condition": {"label": "studying far from home", "polarity": "positive", "symbol_id": None, "group": None},
                    "action": None, "relation": None, "declarations": [], "expr": None, "unsupported": None,
                }
            else:
                out[j["id"]] = {
                    "kind": "action", "condition": None,
                    "action": {"label": "get help with the cost of accommodation", "modality": modality, "symbol_id": None, "group": None},
                    "relation": None, "declarations": [], "expr": None, "unsupported": None,
                }
        return out

    env_a = compose_envelope_from_trees(
        trees=trees_a, answers=answers_for(jobs_a, "may"), jobs=jobs_a,
        proposal_id="p-dup-a", document_id="d-dup", span_id="s-dup-a",
    )
    env_b = compose_envelope_from_trees(
        trees=trees_b, answers=answers_for(jobs_b, "must"), jobs=jobs_b,
        proposal_id="p-dup-b", document_id="d-dup", span_id="s-dup-b",
    )
    all_decls = [
        *PolicyUnitEnvelope(**env_a).declarations,
        *PolicyUnitEnvelope(**env_b).declarations,
    ]
    action_decls = [d for d in all_decls if looks_like_outcome_symbol(d.symbol_id)]
    assert len(action_decls) == 2
    assert len({d.name.casefold().strip() for d in action_decls}) == 2  # no collision

    # Each compose_envelope_from_trees call restarts its own rule numbering
    # (r-001, ...) since it composes one span in isolation -- renumbering
    # across spans is intake.py's job at merge time, not something this
    # test needs to exercise. Give rules unique ids so validate_module's
    # unrelated "duplicate rule id" check doesn't mask the thing actually
    # under test here (declaration name uniqueness).
    all_rules = [
        canonicalize_rule(r.model_copy(update={"rule_id": f"{prefix}-{r.rule_id}"}))
        for prefix, env in (("a", env_a), ("b", env_b))
        for r in PolicyUnitEnvelope(**env).rules
    ]

    module = PolicyModule(
        module_id="m-dup-2",
        source_document_ids=("d-dup",),
        declarations=tuple({d.symbol_id: d for d in all_decls}.values()),
        rules=tuple(all_rules),
    )
    validate_module(module)  # must not raise DSLValidationError


# ---------------------------------------------------------------------------
# emit_rule_for's hedge-suppression cue list -- "every time" narrowed
# ---------------------------------------------------------------------------
#
# Found analyzing dev-40 (bench trace archive): "You can claim back 25p
# every time an individual donates £1 to your charity... This is called
# Gift Aid." was silently dropped -- "every time" alone was treated as a
# hedge cue (same bucket as "you may be able to", "in some cases"), even
# though here it's ordinary per-occurrence phrasing, not a signal of an
# unstated exception. The dropped rule was the one most directly relevant
# to a real question in that item; losing it cascaded into a Phase 2b
# match failure and an avoidable abstain. Narrowed to the same pattern
# already used for " must " a few lines above: only a hedge when paired
# with an actual condition word.
#
# UPDATE (dev-39 false-positive PASS fix): discourse.py now recognizes
# "every time" / "each time" / "whenever" as their own conditional
# connective (see test_discourse_preprocessor.py) and splits this exact
# sentence into a real antecedent + consequent pair *before* it ever
# reaches trees_to_llm_jobs as a single root leaf. That's a strictly
# better outcome than the fallback this test originally pinned (an
# unconditional "TRUE IMPLIES may_claim_back_donation_credit" rule was
# only ever a "not silently dropped" consolation prize, not a correct
# reading of the sentence -- it was TRUE regardless of whether anyone
# actually donated, which is exactly what let a real bench item (dev-39)
# verify VALID against a scenario that never established a cash
# donation). Updated below to assert the real antecedent-gated rule the
# split now produces. The hedge-suppression narrowing this section is
# actually about is still fully covered by the paired-hedge-word test
# right after this one, which deliberately uses a clause discourse.py
# still leaves atomic.


def test_every_time_alone_produces_an_antecedent_gated_rule_not_unconditional() -> None:
    text = (
        "You can claim back 25p every time an individual donates £1 to your "
        "charity or community amateur sports club (CASC)."
    )
    trees = process_text(text)
    assert trees[0].type == "implication"
    jobs = trees_to_llm_jobs(trees)
    assert len(jobs) == 2
    by_role = {j["role"]: j["id"] for j in jobs}

    answers = {
        by_role["antecedent"]: {
            "kind": "condition",
            "condition": {
                "label": "individual donates £1 to charity", "polarity": "positive",
                "symbol_id": None, "group": None,
            },
            "action": None, "relation": None, "declarations": [], "expr": None, "unsupported": None,
        },
        by_role["consequent"]: {
            "kind": "action", "condition": None,
            "action": {"label": "claim back donation credit", "modality": "may", "symbol_id": None, "group": None},
            "relation": None, "declarations": [], "expr": None, "unsupported": None,
        },
    }
    env = compose_envelope_from_trees(
        trees=trees, answers=answers, jobs=jobs,
        proposal_id="p-everytime", document_id="d-everytime", span_id="s-everytime",
    )
    assert len(env["rules"]) == 1
    # The point of this fix: the rule must be gated on the donation actually
    # happening, NOT "TRUE IMPLIES may_claim_back_donation_credit" (the old,
    # vacuously-true reading that let dev-39 false-PASS regardless of the
    # scenario).
    assertion = env["rules"][0]["assertion"]
    assert assertion["op"] == "implies"
    assert assertion["antecedent"] != {"op": "bool", "bool_value": True}
    assert assertion == implies(
        ref("has_individual_donates_1_to_charity"), ref("may_claim_back_donation_credit"),
    )
    decl_ids = {d["symbol_id"] for d in env["declarations"]}
    assert {"has_individual_donates_1_to_charity", "may_claim_back_donation_credit"} <= decl_ids
    PolicyUnitEnvelope(**env)


def test_every_time_paired_with_a_real_hedge_word_still_suppresses() -> None:
    """The narrowing must not throw out genuine hedges -- "every time" next
    to an actual condition word ("if"/"when"/"unless"/"only"/"before")
    should still suppress, same as the existing " must " pairing check.
    Uses a clause discourse.py keeps as a single root leaf (unlike an
    actual "if"/"when" clause, which correctly becomes its own antecedent
    via a different mechanism entirely) so this specifically exercises the
    hedge-check path under test, not implication-splitting.
    """
    text = "You may claim the allowance every time before the deadline."
    trees = process_text(text)
    jobs = trees_to_llm_jobs(trees)
    assert trees[0].type == "atomic"
    answers = {
        jobs[0]["id"]: {
            "kind": "action", "condition": None,
            "action": {"label": "claim the allowance", "modality": "may", "symbol_id": None, "group": None},
            "relation": None, "declarations": [], "expr": None, "unsupported": None,
        },
    }
    env = compose_envelope_from_trees(
        trees=trees, answers=answers, jobs=jobs,
        proposal_id="p-everytime-hedge", document_id="d-everytime-hedge", span_id="s-everytime-hedge",
    )
    assert env["rules"] == []


# ---------------------------------------------------------------------------
# Quantified categorical clauses that extract only half their content
# (condition-only or action-only) -- defensive fallback alongside the
# arc_bench.py prompt fix for bare universal categoricals.
# ---------------------------------------------------------------------------
#
# The prompt now tells the model to extract BOTH condition and action for
# a bare categorical ("All men are mortal.", no explicit if/then), but
# that's a prompt asking an LLM to do the right thing, not a guarantee --
# confirmed pre-fix that roughly half of quantified-categorical clauses on
# the syllo corpus composed to zero declarations and zero rules with no
# trace of why. Whichever single half survived fell through to gather_expr's
# generic "quantified" handling, which returns child_exprs[0] -- a bare,
# unlinked ref. For the action-only shape specifically, that bare ref then
# hit the unconditional TRUE->outcome fallback -- a genuinely dangerous
# result (a fabricated, unconditionally-true rule), not just a silent
# no-op like the condition-only shape produces.


def test_quantified_categorical_action_only_does_not_become_unconditional_rule() -> None:
    """The dangerous shape: action-only extraction on a bare quantified
    categorical must NOT fall through to an unconditional TRUE->action
    rule -- it must be recorded as suppressed content instead.
    """
    text = "All men are mortal."
    trees = process_text(text)
    jobs = trees_to_llm_jobs(trees)
    assert trees[0].type == "quantified"

    answers = {
        jobs[0]["id"]: {
            "kind": "action", "condition": None,
            "action": {"label": "be mortal", "modality": "must", "symbol_id": None, "group": None},
            "relation": None, "declarations": [], "expr": None, "unsupported": None,
        },
    }
    env = compose_envelope_from_trees(
        trees=trees, answers=answers, jobs=jobs,
        proposal_id="p-quant-action", document_id="d-quant-action", span_id="s-quant-action",
    )
    assert env["rules"] == []
    assert env["declarations"] == []
    assert len(env["unsupported_fragments"]) == 1
    reason = env["unsupported_fragments"][0]["reason"]
    assert "extracted only an action" in reason
    assert "no condition" in reason
    PolicyUnitEnvelope(**env)


def test_quantified_categorical_condition_only_is_recorded_not_silently_dropped() -> None:
    """The less dangerous but still-lossy shape: condition-only extraction
    must also be visibly recorded, not silently vanish with no trace.
    """
    text = "All men are mortal."
    trees = process_text(text)
    jobs = trees_to_llm_jobs(trees)

    answers = {
        jobs[0]["id"]: {
            "kind": "condition", "action": None,
            "condition": {"label": "is a man", "polarity": "positive", "symbol_id": None, "group": None},
            "relation": None, "declarations": [], "expr": None, "unsupported": None,
        },
    }
    env = compose_envelope_from_trees(
        trees=trees, answers=answers, jobs=jobs,
        proposal_id="p-quant-cond", document_id="d-quant-cond", span_id="s-quant-cond",
    )
    assert env["rules"] == []
    assert len(env["unsupported_fragments"]) == 1
    reason = env["unsupported_fragments"][0]["reason"]
    assert "extracted only a condition" in reason
    assert "no action" in reason
    PolicyUnitEnvelope(**env)


# ---------------------------------------------------------------------------
# detect_ambiguous_same_outcome_sufficiency -- structural safety net for the
# AND-fragmented-into-OR risk (see services.py's Boolean-combinations fix
# and docs/rule_encoding_semantics.md). Composer-agnostic: exercised here
# directly against rule dicts, and via both composers below.
# ---------------------------------------------------------------------------


def _sufficiency_rule(rule_id: str, cond_sid: str, outcome_sid: str, negate_cond: bool = False) -> dict:
    antecedent = not_ref(cond_sid) if negate_cond else ref(cond_sid)
    return {
        "rule_id": rule_id,
        "name": rule_id,
        "guard": {"op": "bool", "bool_value": True},
        "assertion": implies(antecedent, ref(outcome_sid)),
    }


def _necessity_rule(rule_id: str, guard_sid: str, outcome_sid: str) -> dict:
    return {
        "rule_id": rule_id,
        "name": rule_id,
        "guard": {"op": "bool", "bool_value": True},
        "assertion": necessity_implies(ref(guard_sid), ref(outcome_sid)),
    }


def test_detect_ambiguous_sufficiency_flags_two_distinct_conditions_same_outcome() -> None:
    rules = [
        _sufficiency_rule("r1", "is_a_veteran", "may_receive_grant"),
        _sufficiency_rule("r2", "is_over_65", "may_receive_grant"),
    ]
    flagged = detect_ambiguous_same_outcome_sufficiency(rules)
    assert len(flagged) == 1
    entry = flagged[0]
    assert entry["blocking"] is False
    assert "is_a_veteran" in entry["message"]
    assert "is_over_65" in entry["message"]
    assert "may_receive_grant" in entry["ambiguity_id"]


def test_detect_ambiguous_sufficiency_silent_for_single_rule() -> None:
    rules = [_sufficiency_rule("r1", "is_a_veteran", "may_receive_grant")]
    assert detect_ambiguous_same_outcome_sufficiency(rules) == []


def test_detect_ambiguous_sufficiency_silent_for_compound_condition() -> None:
    """A single atom's compound condition compiles to ONE rule referencing
    ONE (opaque, compound) condition symbol -- no fragmentation risk, and
    this function must not flag it.
    """
    rules = [_sufficiency_rule("r1", "is_a_veteran_and_is_over_65", "may_receive_grant")]
    assert detect_ambiguous_same_outcome_sufficiency(rules) == []


def test_detect_ambiguous_sufficiency_ignores_necessity_shaped_rules() -> None:
    """Necessity rules (implies(not(X), not(Y))) are a different, unrelated
    check (collect_necessary_guards_for_conclusion) and must never be
    flagged here even though several can share an outcome by design (the
    correct, conjunction-preserving way to split an AND requirement).
    """
    rules = [
        _necessity_rule("r1", "is_21_or_over", "may_buy_the_beer"),
        _necessity_rule("r2", "has_3_dollars", "may_buy_the_beer"),
    ]
    assert detect_ambiguous_same_outcome_sufficiency(rules) == []


def test_detect_ambiguous_sufficiency_ignores_unrelated_outcomes() -> None:
    rules = [
        _sufficiency_rule("r1", "is_a_veteran", "may_receive_grant_a"),
        _sufficiency_rule("r2", "is_over_65", "may_receive_grant_b"),
    ]
    assert detect_ambiguous_same_outcome_sufficiency(rules) == []


def test_compose_envelope_from_atoms_surfaces_ambiguous_sufficiency() -> None:
    """End-to-end through the real composer: the exact realistic bug shape
    (an AND-conjunction misencoded via two independent 'enables' atoms) is
    surfaced as a non-blocking ambiguity in the composed envelope.
    """
    atoms = [
        _car_atom(
            condition={"label": "is at least 21 years old", "polarity": "positive", "symbol_id": None, "group": None},
            action={"label": "buy the beer", "modality": "may", "symbol_id": None, "group": None},
            relation="necessary",
        ),
        _car_atom(
            condition={"label": "has at least $3", "polarity": "positive", "symbol_id": None, "group": None},
            action={"label": "buy the beer", "modality": "may", "symbol_id": None, "group": None},
            relation="necessary",
        ),
        _car_atom(
            condition={"label": "is at least 21 years old", "polarity": "positive", "symbol_id": None, "group": None},
            action={"label": "buy the beer", "modality": "may", "symbol_id": None, "group": None},
            relation="enables",
        ),
        _car_atom(
            condition={"label": "has at least $3", "polarity": "positive", "symbol_id": None, "group": None},
            action={"label": "buy the beer", "modality": "may", "symbol_id": None, "group": None},
            relation="enables",
        ),
    ]
    env = compose_envelope_from_atoms(atoms, proposal_id="p", document_id="d", span_id="s")
    assert len(env["ambiguities"]) == 1
    assert env["ambiguities"][0]["blocking"] is False
    PolicyUnitEnvelope(**env)


def test_compose_envelope_from_atoms_no_ambiguity_for_compound_label_option() -> None:
    atoms = [
        _car_atom(
            condition={"label": "is at least 21 years old", "polarity": "positive", "symbol_id": None, "group": None},
            action={"label": "buy the beer", "modality": "may", "symbol_id": None, "group": None},
            relation="necessary",
        ),
        _car_atom(
            condition={"label": "has at least $3", "polarity": "positive", "symbol_id": None, "group": None},
            action={"label": "buy the beer", "modality": "may", "symbol_id": None, "group": None},
            relation="necessary",
        ),
        _car_atom(
            condition={
                "label": "is at least 21 years old and has at least $3",
                "polarity": "positive", "symbol_id": None, "group": None,
            },
            action={"label": "buy the beer", "modality": "may", "symbol_id": None, "group": None},
            relation="enables",
        ),
    ]
    env = compose_envelope_from_atoms(atoms, proposal_id="p", document_id="d", span_id="s")
    assert env["ambiguities"] == []
    PolicyUnitEnvelope(**env)
