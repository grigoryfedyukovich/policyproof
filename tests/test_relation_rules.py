from __future__ import annotations

from app.policy_builder.discourse import process_text, trees_to_llm_jobs
from app.policy_builder.relation_rules import (
    compose_envelope_from_trees,
    default_action_id,
    default_condition_id,
    implies,
    necessity_implies,
    negate_expr,
    not_ref,
    ref,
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
