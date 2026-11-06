"""Authored numeric-uncertainty controls; no models or local-evidence dependencies."""

import copy
from types import SimpleNamespace

import pytest
import test_commitment_repair_v34_controls as fixture

from bench import commitment_repair_v38_semantics as historical
from bench import commitment_repair_v39_semantics as repair


def both(*args):
    return dict(op="and", args=list(args))


def number(value):
    return dict(op="int", int_value=value)


def compare(op, left, right):
    return dict(op=op, left=left, right=right)


def unknown(symbols, public, identity="unknown_count", domain=None):
    result = dict(
        kind="primitive_fact",
        uncertainty_id=identity,
        affected_symbol_ids=list(symbols),
        issue="The scenario does not establish these exact readings.",
        missingness="not_supplied",
        context=[fixture.quote("scenario", public["scenario"])],
    )
    if domain is not None:
        result["domain"] = dict(
            expression=domain,
            policy_evidence=[fixture.quote("policy_text", public["policy_text"])],
            justification="The synthetic source explicitly supplies this reading domain.",
        )
    return result


def numeric_case(sorts=("Int",), answer="no", separate=False):
    """A sufficient special-route proof plus retained inactive numeric rules."""
    public = dict(
        id="referenced-numeric-control",
        policy_text=(
            "Special loans "
            + ("may" if answer == "yes" else "cannot")
            + " be renewed. Each ordinary route permits renewal if no reader is waiting "
            "and its reading is below three. An auxiliary indicator, when present, is "
            "zero or one. The synthetic source may additionally constrain the readings."
        ),
        scenario="I have a special loan and no reader is waiting. The exact readings are unknown.",
        question="May I renew this loan?",
    )
    declarations = [fixture.declaration("special"), fixture.declaration("no_waiting")]
    symbols = [f"reading_{i}" for i in range(len(sorts))]
    declarations.extend(
        dict(symbol_id=symbol, role="fact", sort=sort, description="An unknown reading.")
        for symbol, sort in zip(symbols, sorts, strict=True)
    )
    declarations.append(fixture.declaration("may_renew", "decision"))
    conclusion = fixture.ref("may_renew")
    if answer == "no":
        conclusion = fixture.neg(conclusion)
    rules = [
        fixture.rule("special_route", fixture.implies(fixture.ref("special"), conclusion), public)
    ]
    for symbol in symbols:
        rules.append(
            fixture.rule(
                "ordinary_" + symbol,
                fixture.implies(
                    both(
                        fixture.neg(fixture.ref("special")),
                        fixture.ref("no_waiting"),
                        compare("lt", fixture.ref(symbol), number(3)),
                    ),
                    fixture.ref("may_renew"),
                ),
                public,
            )
        )
    uncertainties = (
        [unknown([symbol], public, "unknown_" + symbol) for symbol in symbols]
        if separate
        else [unknown(symbols, public)]
    )
    initial = fixture.initial(
        public,
        declarations,
        rules,
        [fixture.observation("special", public), fixture.observation("no_waiting", public)],
        [("answer", fixture.ref("may_renew"))],
        uncertainties=uncertainties,
    )
    return public, initial, fixture.target(public, mode="permission")


def assess(public, initial, target):
    return repair.assess_initial(public, initial, sealed_target=target)


def assert_withheld(result):
    assert result["answer"] == "abstain" and not result.get("certificate"), result
    assert not result["applied"]


@pytest.mark.parametrize("sorts", [("Int",), ("Real",), ("Int", "Real")])
@pytest.mark.parametrize("answer", ["yes", "no"])
def test_referenced_numeric_full_sort_keeps_every_rule_fact_and_query(sorts, answer):
    public, initial, target = numeric_case(sorts, answer)
    original = copy.deepcopy(initial)
    old = historical.assess_initial(public, initial, sealed_target=target)
    assert_withheld(old)
    assert "complete encoded domain" in old["uncertainty_receipts"][0]["reason"]
    result = assess(public, initial, target)
    assert result["answer"] == answer and result["applied"] and not result["errors"], result
    assert initial == original
    assert result["candidate"] == old["candidate"]
    assert result["observations"] == old["observations"]
    assert {r["rule_id"] for r in result["candidate"]["rules"]} == {
        r["rule_id"] for r in initial["rules"]
    }
    receipt = result["uncertainty_receipts"][0]
    assert receipt["domain_kind"] == "full_declared_sort"
    assert receipt["result"] == "irrelevant_within_encoding"
    assert "mathematical sort" in receipt["proof_domain_qualification"]
    joint = receipt["joint_primitive_robustness"]
    assert joint["affected_symbol_ids"] == sorted(receipt["affected_symbol_ids"])
    assert joint["result"] == "irrelevant_within_encoding"
    assert joint["robustness_checks"] == {
        "domain_nonempty": {"status": "sat"},
        "pointwise_extension": {"status": "proved"},
        "opposite_polarity": {"status": "unsat"},
    }
    assert joint["robustness_budget"]["used_solver_checks"] == 6
    replay = repair.verify_certificate(public, result["candidate"], target, result["certificate"])
    assert replay["answer"] == answer
    assert result["certificate"]["body"]["validation_policy"] == repair.validation_policy_identity()
    with pytest.raises(ValueError):
        historical.verify_certificate(public, result["candidate"], target, result["certificate"])


def test_numeric_reference_in_the_query_is_proved_instead_of_discarded():
    public, initial, target = numeric_case()
    initial["queries"][0]["affirmative_query"] = compare(
        "eq", fixture.ref("reading_0"), fixture.ref("reading_0")
    )
    result = assess(public, initial, target)
    assert result["answer"] == "yes" and result["applied"], result
    repair.verify_certificate(public, result["candidate"], target, result["certificate"])


def test_material_numeric_threshold_stays_open():
    public, initial, target = numeric_case()
    initial["observations"][0]["assertion"] = fixture.neg(fixture.ref("special"))
    result = assess(public, initial, target)
    assert_withheld(result)
    assert result["after"]["finding"] == "OPEN"
    assert result["uncertainty_receipts"][0]["reason"] == "candidate itself is not decisive"


def test_uncertain_count_cannot_be_smuggled_into_observations():
    public, initial, target = numeric_case()
    initial["observations"].append(
        fixture.observation("reading_0", public, compare("eq", fixture.ref("reading_0"), number(2)))
    )
    result = assess(public, initial, target)
    assert_withheld(result)
    assert "remains asserted" in result["uncertainty_receipts"][0]["reason"]


@pytest.mark.parametrize("kind", ["source_rule", "source_scope", "target_meaning"])
def test_semantic_uncertainty_still_blocks_a_decisive_numeric_encoding(kind):
    public, initial, target = numeric_case()
    extra = dict(
        kind=kind,
        uncertainty_id="semantic_issue",
        issue="The relevant source or target meaning remains unresolved.",
        evidence=[
            fixture.quote(
                "question" if kind == "target_meaning" else "policy_text",
                public["question"] if kind == "target_meaning" else public["policy_text"],
            )
        ],
    )
    if kind == "source_rule":
        extra["affected_rule_ids"] = ["special_route"]
    initial["uncertainties"].append(extra)
    result = assess(public, initial, target)
    assert_withheld(result)
    assert result["after"]["answer"] == "no"
    assert result["uncertainty_receipts"][1]["result"] == "unassessed"


@pytest.mark.parametrize("symbol", ["missing", "may_renew"])
def test_unknown_or_nonfact_uncertainty_symbol_is_not_admitted(symbol):
    public, initial, target = numeric_case()
    initial["uncertainties"][0]["affected_symbol_ids"] = [symbol]
    result = assess(public, initial, target)
    assert_withheld(result)
    assert result["uncertainty_receipts"][0]["result"] == "check_failed"


def test_mixed_boolean_numeric_group_does_not_gain_an_implicit_domain():
    public, initial, target = numeric_case(("Int", "Int"))
    initial["declarations"][3]["sort"] = "Bool"
    initial["rules"] = [r for r in initial["rules"] if r["rule_id"] != "ordinary_reading_1"]
    result = assess(public, initial, target)
    assert_withheld(result)
    assert "complete encoded domain" in result["uncertainty_receipts"][0]["reason"]


def runtime_receipts(public, initial, target, *, budget=64, child_change=None):
    prior = historical.assess_initial(public, initial, sealed_target=target)
    child = copy.deepcopy(prior["candidate"])
    if child_change:
        child_change(child)
    raw = repair.PrimitiveUncertainty.model_validate(initial["uncertainties"][0])
    runtime = repair.RuntimeUncertainty(
        raw.uncertainty_id,
        raw.kind,
        raw.issue,
        raw.affected_symbol_ids,
        (),
        raw.domain.expression if raw.domain else None,
        (*raw.context, *raw.policy_context, *(raw.domain.policy_evidence if raw.domain else ())),
    )
    return repair._uncertainty_receipts(
        public,
        child,
        SimpleNamespace(uncertainties=[runtime], factual_readings=[]),
        prior["after"],
        [],
        2000,
        budget,
        2000,
    )


def test_a_material_validated_factual_reading_still_prevents_numeric_admission():
    public, initial, target = numeric_case()
    prior = historical.assess_initial(public, initial, sealed_target=target)
    raw = repair.PrimitiveUncertainty.model_validate(initial["uncertainties"][0])
    runtime = repair.RuntimeUncertainty(
        raw.uncertainty_id,
        raw.kind,
        raw.issue,
        raw.affected_symbol_ids,
        (),
        None,
        raw.context,
        factual_reading_ids=("alternative",),
    )
    reading = SimpleNamespace(
        reading_id="alternative", model_dump=lambda **_: {"id": "alternative"}
    )
    receipts, _, blocking = repair._uncertainty_receipts(
        public,
        prior["candidate"],
        SimpleNamespace(uncertainties=[runtime], factual_readings=[reading]),
        prior["after"],
        [{"diagnostic": {"answer": "yes"}, "change_receipts": []}],
        2000,
        64,
        2000,
    )
    assert blocking and receipts[0]["result"] == "material"
    assert receipts[0]["material_factual_reading_ids"] == ["alternative"]
    assert receipts[0]["robustness_budget"]["used_solver_checks"] == 0


def test_full_sort_does_not_silently_inherit_declaration_bounds():
    public, initial, target = numeric_case()

    def constrain(child):
        next(d for d in child["declarations"] if d["symbol_id"] == "reading_0")["bounds"] = {
            "minimum": 0,
            "maximum": 10,
        }

    receipts, _, blocking = runtime_receipts(public, initial, target, child_change=constrain)
    assert blocking
    receipt = receipts[0]
    assert receipt["domain_kind"] == "full_declared_sort"
    assert receipt["result"] == "check_failed"
    assert receipt["robustness_checks"]["pointwise_extension"]["status"] == "counterexample"


@pytest.mark.parametrize("encoded_domain", [False, True])
def test_global_rule_holes_are_not_hidden_by_a_binary_answer(encoded_domain):
    public, initial, target = numeric_case()
    initial["rules"].append(
        fixture.rule("hole", compare("ne", fixture.ref("reading_0"), number(5)), public)
    )
    if encoded_domain:
        initial["uncertainties"][0] = unknown(
            ["reading_0"],
            public,
            domain=both(
                compare("ge", fixture.ref("reading_0"), number(0)),
                compare("le", fixture.ref("reading_0"), number(10)),
            ),
        )
    result = assess(public, initial, target)
    assert_withheld(result)
    receipt = result["uncertainty_receipts"][0]
    assert receipt["robustness_checks"]["pointwise_extension"]["status"] == "counterexample"


def test_empty_source_cited_domain_is_not_vacuous_success():
    public, initial, target = numeric_case()
    initial["uncertainties"][0] = unknown(
        ["reading_0"],
        public,
        domain=both(
            compare("lt", fixture.ref("reading_0"), number(0)),
            compare("ge", fixture.ref("reading_0"), number(0)),
        ),
    )
    result = assess(public, initial, target)
    assert_withheld(result)
    assert (
        result["uncertainty_receipts"][0]["robustness_checks"]["domain_nonempty"]["status"]
        == "unsat"
    )


@pytest.mark.parametrize("second", ["Int", "Bool", "encoded_Int"])
def test_independent_unknown_groups_pass_the_joint_proof_and_replay(second):
    public, initial, target = numeric_case(("Int", "Int"), separate=True)
    if second == "Bool":
        initial["declarations"][3]["sort"] = "Bool"
        initial["rules"] = [r for r in initial["rules"] if r["rule_id"] != "ordinary_reading_1"]
    elif second == "encoded_Int":
        initial["uncertainties"][1] = unknown(
            ["reading_1"],
            public,
            "unknown_reading_1",
            both(
                compare("ge", fixture.ref("reading_1"), number(0)),
                compare("le", fixture.ref("reading_1"), number(1)),
            ),
        )
    result = assess(public, initial, target)
    assert result["answer"] == "no" and result["applied"], result
    receipts = result["uncertainty_receipts"]
    assert len(receipts) == 2
    for receipt in receipts:
        assert receipt["result"] == "irrelevant_within_encoding"
        joint = receipt["joint_primitive_robustness"]
        assert joint["affected_symbol_ids"] == ["reading_0", "reading_1"]
        assert joint["uncertainty_ids"] == ["unknown_reading_0", "unknown_reading_1"]
        assert joint["result"] == "irrelevant_within_encoding"
        assert joint["robustness_budget"]["used_solver_checks"] == 9
    repair.verify_certificate(public, result["candidate"], target, result["certificate"])


@pytest.mark.parametrize("second", ["Int", "Bool", "encoded_Int"])
def test_joint_unknowns_cannot_hide_correlations_by_filling_each_other(second):
    public, initial, target = numeric_case(("Int", "Int"), separate=True)
    if second == "Bool":
        initial["declarations"][3]["sort"] = "Bool"
        initial["rules"] = [r for r in initial["rules"] if r["rule_id"] != "ordinary_reading_1"]
        coupling = compare(
            "eq", fixture.ref("reading_1"), compare("ge", fixture.ref("reading_0"), number(0))
        )
    elif second == "encoded_Int":
        initial["uncertainties"][1] = unknown(
            ["reading_1"],
            public,
            "unknown_reading_1",
            both(
                compare("ge", fixture.ref("reading_1"), number(0)),
                compare("le", fixture.ref("reading_1"), number(1)),
            ),
        )
        coupling = both(
            fixture.implies(
                compare("ge", fixture.ref("reading_0"), number(0)),
                compare("eq", fixture.ref("reading_1"), number(1)),
            ),
            fixture.implies(
                compare("lt", fixture.ref("reading_0"), number(0)),
                compare("eq", fixture.ref("reading_1"), number(0)),
            ),
        )
    else:
        coupling = compare("eq", fixture.ref("reading_0"), fixture.ref("reading_1"))
    initial["rules"].append(fixture.rule("coupling", coupling, public))
    result = assess(public, initial, target)
    assert_withheld(result)
    receipts = result["uncertainty_receipts"]
    assert all(
        r["robustness_checks"]["pointwise_extension"]["status"] == "proved" for r in receipts
    )
    joint = receipts[0]["joint_primitive_robustness"]
    assert joint["affected_symbol_ids"] == ["reading_0", "reading_1"]
    assert joint["result"] == "check_failed"
    assert joint["robustness_checks"]["pointwise_extension"]["status"] == "counterexample"
    assert receipts[0]["individual_robustness_result"] == "irrelevant_within_encoding"


def test_correlated_facts_in_one_group_also_require_the_full_product_domain():
    public, initial, target = numeric_case(("Int", "Int"))
    initial["rules"].append(
        fixture.rule(
            "coupling", compare("eq", fixture.ref("reading_0"), fixture.ref("reading_1")), public
        )
    )
    result = assess(public, initial, target)
    assert_withheld(result)
    receipt = result["uncertainty_receipts"][0]
    assert receipt["robustness_checks"]["pointwise_extension"]["status"] == "counterexample"


@pytest.mark.parametrize("budget", [1, 2, 3, 4, 5])
def test_individual_and_joint_checks_share_one_bounded_budget(budget):
    public, initial, target = numeric_case()
    receipts, _, blocking = runtime_receipts(public, initial, target, budget=budget)
    assert blocking and receipts[0]["result"] == "check_failed"
    receipt = receipts[0]
    assert receipt["robustness_budget"]["used_solver_checks"] == budget
    proof = receipt.get("joint_primitive_robustness", receipt)
    assert "budget_exhausted" in str(proof["robustness_checks"])


@pytest.mark.parametrize("stage", range(6))
@pytest.mark.parametrize("status", ["unknown", "deadline_exhausted"])
def test_incomplete_solver_results_fail_closed_at_every_proof_stage(monkeypatch, stage, status):
    public, initial, target = numeric_case()
    original = repair.old._RobustnessBudget.check

    def interrupted(self, *terms):
        if self.used == stage:
            return {"status": status}
        return original(self, *terms)

    monkeypatch.setattr(repair.old._RobustnessBudget, "check", interrupted)
    result = assess(public, initial, target)
    assert_withheld(result)
    receipt = result["uncertainty_receipts"][0]
    proof = receipt.get("joint_primitive_robustness", receipt)
    assert status in str(proof["robustness_checks"])


def test_new_policy_cannot_be_substituted_into_a_resealed_certificate():
    public, initial, target = numeric_case()
    result = assess(public, initial, target)
    certificate = copy.deepcopy(result["certificate"])
    certificate["body"]["validation_policy"]["require_joint_primitive_robustness"] = False
    certificate["sha256"] = repair.digest(certificate["body"])
    with pytest.raises(ValueError, match="validation policy"):
        repair.verify_certificate(public, result["candidate"], target, certificate)
    with pytest.raises(ValueError, match="suspended"):
        repair.verify_certificate(
            public,
            result["candidate"],
            target,
            result["certificate"],
            revoked=[result["certificate"]["sha256"]],
        )
