"""Synthetic source controls for modality, relevance and declaration edits.

These exercise authored encodings against explicit sources. They cannot certify
that a model classified arbitrary English or an ``external_fact`` tag correctly.
"""

import copy

import pytest
import test_commitment_repair as booking
import test_commitment_repair_v33 as previous_fixture

from bench import commitment_repair_v34 as repair


def ref(symbol):
    return {"op": "ref", "symbol_id": symbol}


def neg(value):
    return {"op": "not", "arg": value}


def implies(left, right):
    return {"op": "implies", "antecedent": left, "consequent": right}


def quote(source, text):
    return {"source": source, "quote": text}


def declaration(symbol, role="fact", description=None):
    return dict(symbol_id=symbol, sort="Bool", role=role, description=description or symbol)


def rule(name, assertion, public, text=None):
    return dict(
        rule_id=name,
        assertion=assertion,
        evidence=[quote("policy_text", text or public["policy_text"])],
    )


def observation(symbol, public, assertion=None):
    return dict(
        origin="external_fact",
        assertion=assertion or ref(symbol),
        evidence=[quote("scenario", public["scenario"])],
        interpretation=f"The described circumstance establishes {symbol}.",
    )


def target(public, *, mode="fact", parts=None, composition="single", meaning=None):
    if parts is None:
        parts = [dict(part_id="answer", polarity="positive", mode=mode)]
    identity_parts = [
        dict(
            action=quote("question", public["question"]),
            quantifier="individual",
            scope=[quote("question", public["question"])],
            time=[],
            **part,
        )
        for part in parts
    ]
    return repair.evaluation.seal_target(
        public,
        dict(
            identity=dict(
                actor="questioner", actor_anchors=[], composition=composition, parts=identity_parts
            ),
            meaning=meaning or public["question"],
            actor_description="the questioner",
            scope_description=meaning or public["question"],
        ),
    )


def initial(public, declarations, rules, observations, queries, *, uncertainties=()):
    return dict(
        action="initial",
        declarations=declarations,
        rules=rules,
        observations=observations,
        queries=[dict(part_id=part, affirmative_query=query) for part, query in queries],
        outputs=sorted(
            {d["symbol_id"] for d in declarations if d["role"] in {"derived", "decision"}}
        ),
        interpretation=public["question"],
        uncertainties=list(uncertainties),
    )


def assessed(public, raw, capsule=None):
    return repair.assess_initial(public, raw, sealed_target=capsule or target(public))


def missing(symbols, public, issue="The scenario does not supply these circumstances."):
    return dict(
        kind="primitive_fact",
        uncertainty_id="unknown_conditions",
        affected_symbol_ids=symbols,
        issue=issue,
        missingness="not_supplied",
        policy_context=[quote("policy_text", public["policy_text"])],
    )


@pytest.mark.parametrize(
    ("contribution", "before_end", "expected"),
    [("class_two", True, "no"), ("class_four", True, "yes"), ("class_four", False, "no")],
)
def test_cessation_does_not_merge_immediate_and_tax_year_obligations(
    contribution, before_end, expected
):
    public = dict(
        id="cessation-control",
        policy_text=(
            "Class Two stops immediately when self-employment ceases. "
            "After cessation Class Four remains due before tax-year end and is not due afterwards."
        ),
        question=f"Must I pay {contribution} now?",
        scenario=(
            "I ceased self-employment. "
            + ("The tax year has not ended." if before_end else "The tax year has ended.")
        ),
    )
    declarations = [declaration("ceased"), declaration("due", "decision")]
    observations = [observation("ceased", public)]
    if contribution == "class_two":
        rules = [rule("immediate", implies(ref("ceased"), neg(ref("due"))), public)]
    else:
        declarations.append(declaration("before_end"))
        observations.append(
            observation(
                "before_end", public, ref("before_end") if before_end else neg(ref("before_end"))
            )
        )
        rules = [
            rule(
                "before_end_due",
                implies(booking.both(ref("ceased"), ref("before_end")), ref("due")),
                public,
            ),
            rule(
                "after_end_ceased",
                implies(booking.both(ref("ceased"), neg(ref("before_end"))), neg(ref("due"))),
                public,
            ),
        ]
    raw = initial(public, declarations, rules, observations, [("answer", ref("due"))])
    result = assessed(public, raw, target(public, mode="obligation"))
    assert result["answer"] == expected and result["applied"], result


@pytest.mark.parametrize("permission_supplied", [False, True])
def test_need_not_apply_does_not_become_may_not_apply(permission_supplied):
    public = dict(
        id="optional-application-control",
        policy_text="Registered delegates do not need to apply."
        + (" Registered delegates may nevertheless apply." if permission_supplied else ""),
        scenario="I am a registered delegate.",
        question="Is application optional and permitted for me?",
    )
    rules = [rule("optional", implies(ref("registered"), neg(ref("must_apply"))), public)]
    if permission_supplied:
        rules.append(rule("permitted", implies(ref("registered"), ref("may_apply")), public))
    raw = initial(
        public,
        [
            declaration("registered"),
            declaration("must_apply", "decision"),
            declaration("may_apply", "decision"),
        ],
        rules,
        [observation("registered", public)],
        [("optional", ref("must_apply")), ("permitted", ref("may_apply"))],
    )
    capsule = target(
        public,
        composition="all",
        parts=[
            dict(part_id="optional", polarity="negative", mode="obligation"),
            dict(part_id="permitted", polarity="positive", mode="permission"),
        ],
    )
    result = assessed(public, raw, capsule)
    assert result["answer"] == ("yes" if permission_supplied else "abstain"), result
    assert result["applied"], result
    # Missing permission is OPEN; optionality alone must not prove prohibition.
    if not permission_supplied:
        assert result["after"]["yes"]["status"] == result["after"]["no"]["status"] == "sat"


@pytest.mark.parametrize(
    "mode,query,expected",
    [("available_route", "can_request", "yes"), ("approved_outcome", "delay_approved", "abstain")],
)
def test_available_application_route_does_not_establish_approval(mode, query, expected):
    public = dict(
        id="discretionary-delay-control",
        policy_text=(
            "A person unable to pay may request a delay. "
            "A delay is approved if and only if the panel approves the request."
        ),
        scenario="I am unable to pay.",
        question="Can I request a delay?"
        if mode == "available_route"
        else "Has my delay been approved?",
    )
    raw = initial(
        public,
        [
            declaration("cannot_pay"),
            declaration("panel_approves"),
            declaration("can_request", "decision"),
            declaration("delay_approved", "decision"),
        ],
        [
            rule("request_route", implies(ref("cannot_pay"), ref("can_request")), public),
            rule(
                "approval",
                dict(op="eq", left=ref("delay_approved"), right=ref("panel_approves")),
                public,
            ),
        ],
        [observation("cannot_pay", public)] if mode == "available_route" else [],
        [("answer", ref(query))],
        uncertainties=[] if mode == "available_route" else [missing(["panel_approves"], public)],
    )
    result = assessed(public, raw, target(public, mode=mode))
    assert result["answer"] == expected, result
    if mode == "approved_outcome":
        assert result["disposition"] == "NEEDS_SEMANTIC_REVIEW"
        assert result["uncertainty_receipts"][0]["result"] != "irrelevant_within_encoding"


@pytest.mark.parametrize("query", ["protected", "payer_disclosure"])
def test_equal_protection_does_not_erase_additional_payer_disclosure(query):
    public = dict(
        id="protection-disclosure-control",
        policy_text=(
            "A deposit paid by another person is protected in the same way as the tenant's money. "
            "When another person pays, the landlord must additionally disclose that payer's identity."
        ),
        scenario="Another person paid my deposit.",
        question="Is my deposit protected?"
        if query == "protected"
        else "Must the payer's identity be disclosed?",
    )
    raw = initial(
        public,
        [
            declaration("other_payer"),
            declaration("protected", "decision"),
            declaration("payer_disclosure", "decision"),
        ],
        [
            rule("same_protection", implies(ref("other_payer"), ref("protected")), public),
            rule("extra_disclosure", implies(ref("other_payer"), ref("payer_disclosure")), public),
        ],
        [observation("other_payer", public)],
        [("answer", ref(query))],
    )
    result = assessed(
        public, raw, target(public, mode="obligation" if query == "payer_disclosure" else "fact")
    )
    assert result["applied"] and result["answer"] == "yes", result


def comparison_fixture(*, individual=False, ambiguous=False):
    public = dict(
        id="test-rule-comparison-control",
        policy_text=(
            "The standard and access routes have different rules: only candidates with an approved "
            "access request may use an oral test; all other candidates must use a written test."
        ),
        scenario="I am applying to take the test.",
        question="May I take the oral test?"
        if individual
        else "Are the rules identical for the standard and access routes?",
    )
    if ambiguous:
        public["policy_text"] = (
            "At the pilot centre: "
            + public["policy_text"]
            + " The handbook does not state whether permanent centres use these rules."
        )
        public["question"] = (
            "Are the rules identical for the standard and access routes at the permanent centre?"
        )
    raw = initial(
        public,
        [
            declaration("access_approved"),
            declaration("oral_allowed", "decision"),
            declaration("rules_identical", "decision"),
        ],
        [
            rule("explicit_difference", neg(ref("rules_identical")), public),
            rule(
                "oral_condition",
                dict(op="eq", left=ref("oral_allowed"), right=ref("access_approved")),
                public,
            ),
        ],
        [],
        [("answer", ref("oral_allowed" if individual else "rules_identical"))],
        uncertainties=[missing(["access_approved"], public)],
    )
    if ambiguous:
        raw["uncertainties"].append(
            dict(
                kind="source_scope",
                uncertainty_id="ambiguous_scope",
                issue="The pilot-centre rules do not establish the permanent centre's route rules.",
                evidence=[quote("policy_text", public["policy_text"])],
            )
        )
    return public, raw


def test_explicit_rule_difference_survives_irrelevant_individual_uncertainty():
    public, raw = comparison_fixture()
    result = assessed(public, raw)
    assert result["applied"] and result["answer"] == "no", result
    assert result["uncertainty_receipts"][0]["result"] == "irrelevant_within_encoding"
    public, raw = comparison_fixture(individual=True)
    result = assessed(public, raw, target(public, mode="permission"))
    assert result["answer"] == "abstain", result
    assert result["uncertainty_receipts"][0]["result"] != "irrelevant_within_encoding"


def test_source_scope_objection_blocks_even_an_encoding_decisive_comparison():
    public, raw = comparison_fixture(ambiguous=True)
    result = assessed(public, raw)
    assert result["after"]["answer"] == "no"
    assert result["answer"] == "abstain" and result["disposition"] == "NEEDS_SEMANTIC_REVIEW", (
        result
    )


def test_decision_symbol_cannot_be_reclassified_as_primitive_uncertainty():
    public, raw = comparison_fixture(individual=True)
    raw["uncertainties"][0]["affected_symbol_ids"] = ["oral_allowed"]
    result = assessed(public, raw, target(public, mode="permission"))
    assert result["answer"] == "abstain" and not result["applied"]
    receipt = result["uncertainty_receipts"][0]
    assert receipt["result"] == "check_failed"
    assert "non-fact symbol" in receipt["reason"]


def test_changes_to_reported_policy_belief_do_not_change_entitlement():
    public, raw = comparison_fixture(individual=True)
    results = []
    for belief in ["I believe approval is guaranteed.", "I believe approval is impossible."]:
        packet = dict(public, scenario=public["scenario"] + " " + belief)
        authored = copy.deepcopy(raw)
        authored["reported_claims"] = [
            dict(
                origin="reported_belief",
                interpretation=belief,
                evidence=[quote("scenario", belief)],
            )
        ]
        results.append(assessed(packet, authored, target(packet, mode="permission")))
    assert all(r["answer"] == "abstain" for r in results), results
    assert results[0]["candidate"]["premise"] == results[1]["candidate"]["premise"]
    # This checks the reported_claims path. Quote validity and origin tags alone
    # cannot detect a false semantic classification as external_fact.


def patch_assess(raw, parent=None):
    return repair.assess(
        booking.PUBLIC,
        parent or booking.parent(),
        raw,
        sealed_target=previous_fixture.sealed(),
    )


def correcting_patch():
    raw = previous_fixture.proposal()
    raw.update(
        intent="correct",
        defect_kind="source_semantics",
        evidence=[quote("policy_text", booking.PUBLIC["policy_text"])],
    )
    return raw


def test_add_declaration_and_grounded_query_alias_materializes_with_explicit_query_reason():
    raw = correcting_patch()
    raw["declaration_operations"] = [
        dict(
            operation="add",
            declaration=declaration(
                "booking_allowed", "decision", "The cited room booking permission."
            ),
            reason="Name the same literal permission in the target binding.",
            evidence=[quote("question", booking.PUBLIC["question"])],
        )
    ]
    raw["rules"].append(
        rule(
            "permission_alias",
            dict(op="eq", left=ref("booking_allowed"), right=ref("can_book")),
            booking.PUBLIC,
        )
    )
    raw["queries"] = [dict(part_id="booking", affirmative_query=ref("booking_allowed"))]
    raw["outputs"] = ["booking_allowed", "can_book"]
    raw["reasons"] = [
        dict(
            component="query",
            component_id="query",
            reason="Bind the same permission through its explicit alias.",
            evidence=[quote("question", booking.PUBLIC["question"])],
        ),
        dict(
            component="rule",
            component_id="permission_alias",
            reason="The new rule identifies the same source-backed permission.",
            evidence=[quote("policy_text", booking.PUBLIC["policy_text"])],
        ),
    ]
    result = patch_assess(raw)
    assert result["applied"] and result["answer"] == "yes", result
    assert result["materialization_receipt"]["operations"][0]["operation"] == "add"
    assert result["candidate"]["declarations"][-1]["symbol_id"] == "booking_allowed"
    raw["declaration_operations"][0]["declaration"]["symbol_id"] = "can_book"
    assert "existing declaration" in patch_assess(raw)["errors"][0]


def test_replace_declaration_requires_affected_rule_and_query_reasons():
    raw = correcting_patch()
    changed = copy.deepcopy(booking.parent()["declarations"][-1])
    changed["description"] = "The applicant's literal permission to book this room."
    raw["declaration_operations"] = [
        dict(
            operation="replace",
            declaration=changed,
            reason="Clarify the source-supported output meaning.",
            evidence=[quote("policy_text", booking.PUBLIC["policy_text"])],
        )
    ]
    assert not patch_assess(raw)["applied"]
    raw["reasons"] = [
        dict(
            component="rule",
            component_id="booking",
            reason="The permission rule uses the clarified symbol.",
            evidence=[quote("policy_text", booking.PUBLIC["policy_text"])],
        ),
        dict(
            component="query",
            component_id="query",
            reason="The literal permission remains the target.",
            evidence=[quote("question", booking.PUBLIC["question"])],
        ),
    ]
    result = patch_assess(raw)
    assert result["applied"] and result["answer"] == "yes", result
    assert result["candidate"]["declarations"][-1] == changed
    assert result["materialization_receipt"]["operations"][0]["operation"] == "replace"


def test_remove_unused_declaration_does_not_remove_live_dependencies():
    parent = booking.parent()
    parent["declarations"].append(
        declaration("obsolete", "derived", "Unused obsolete interpretation.")
    )
    raw = correcting_patch()
    raw["declaration_operations"] = [
        dict(
            operation="remove",
            symbol_id="obsolete",
            reason="Retire an unused interpretation without changing any fact or rule.",
            evidence=[quote("question", booking.PUBLIC["question"])],
        )
    ]
    result = patch_assess(raw, parent)
    assert result["applied"] and result["answer"] == "yes", result
    assert "obsolete" not in {d["symbol_id"] for d in result["candidate"]["declarations"]}
    assert result["materialization_receipt"]["operations"][0]["operation"] == "remove"
    raw["declaration_operations"][0]["symbol_id"] = "can_book"
    broken = patch_assess(raw, parent)
    assert not broken["applied"] and broken["answer"] == "abstain"
