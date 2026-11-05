"""Numeric-uncertainty policy controls for the versioned v3.6 validator.

These are deterministic contract tests.  They exercise already-authored formulas;
no model or evaluator call is made.
"""

import copy
from types import SimpleNamespace

import pytest
import test_commitment_repair as booking
import test_commitment_repair_v32 as v32fixture
import test_commitment_repair_v33 as prior
import test_commitment_repair_v34_controls as controls
import test_repair_evaluation as evaluation_fixture

from bench import commitment_repair_v36_semantics as repair


def base_initial():
    patch = prior.proposal()
    raw = {k: patch[k] for k in ("rules", "observations", "queries", "outputs", "interpretation")}
    raw.update(action="initial", declarations=copy.deepcopy(booking.parent()["declarations"]))
    return raw


def add_unused_numeric(raw, sorts):
    symbols = []
    for index, sort in enumerate(sorts):
        symbol = f"unused_numeric_{index}"
        raw["declarations"].append(
            dict(
                symbol_id=symbol,
                sort=sort,
                role="fact",
                description=f"An unreported {sort} fact that is irrelevant to the query.",
            )
        )
        symbols.append(symbol)
    raw["uncertainties"] = [
        dict(
            kind="primitive_fact",
            uncertainty_id="unused_numeric",
            affected_symbol_ids=symbols,
            issue="The source does not supply this primitive numeric fact.",
            missingness="not_supplied",
        )
    ]
    return raw


@pytest.mark.parametrize("sorts", [("Int",), ("Real",), ("Int", "Real")])
def test_unused_numeric_full_sort_releases_yes_and_replays(sorts):
    raw = add_unused_numeric(base_initial(), sorts)
    result = repair.assess_initial(booking.PUBLIC, raw, sealed_target=prior.sealed())
    assert result["answer"] == "yes" and result["applied"], result
    receipt = result["uncertainty_receipts"][0]
    assert receipt["result"] == "irrelevant_within_encoding"
    assert receipt["domain_kind"] == "full_declared_sort"
    assert "mathematical sort" in receipt["proof_domain_qualification"]
    assert receipt["validation_policy"] == repair.validation_policy_identity()
    assert result["certificate"]["body"]["validation_policy"] == repair.validation_policy_identity()
    repair.verify_certificate(
        booking.PUBLIC, result["candidate"], prior.sealed(), result["certificate"]
    )


@pytest.mark.parametrize("sorts", [("Int",), ("Real",), ("Int", "Real")])
def test_unused_numeric_full_sort_releases_no(sorts):
    public, parent, oldraw = v32fixture.failed_prerequisite_fixture()
    for index, sort in enumerate(sorts):
        parent["declarations"].append(
            dict(
                symbol_id=f"unused_numeric_{index}",
                sort=sort,
                role="fact",
                description=f"Unreported {sort} context.",
            )
        )
    symbols = [f"unused_numeric_{index}" for index in range(len(sorts))]
    target = evaluation_fixture.target()
    target["identity"]["parts"][0].update(
        action=dict(source="question", quote="book"),
        scope=[dict(source="question", quote=public["question"])],
    )
    raw = dict(
        action="patch",
        intent="retain",
        defect_kind="none",
        reason="Failed required membership establishes the negative result.",
        rules=oldraw["formula"]["rules"],
        observations=[dict(origin="external_fact", **f) for f in oldraw["observations"]],
        queries=[dict(part_id="booking", affirmative_query=booking.ref("can_book"))],
        outputs=["can_book"],
        interpretation="Literal permission.",
        uncertainties=[
            dict(
                kind="primitive_fact",
                uncertainty_id="unused_numeric",
                affected_symbol_ids=symbols,
                issue="Unreported numeric context is disconnected from the policy program.",
                missingness="not_supplied",
            )
        ],
    )
    result = repair.assess(public, parent, raw, sealed_target=prior.sealed(public, target))
    assert result["answer"] == "no" and result["applied"], result
    assert result["uncertainty_receipts"][0]["domain_kind"] == "full_declared_sort"
    assert result["uncertainty_receipts"][0]["result"] == "irrelevant_within_encoding"


def test_numeric_fact_referenced_by_any_rule_never_enters_full_sort_admission():
    raw = add_unused_numeric(base_initial(), ("Int",))
    raw["rules"].append(
        dict(
            rule_id="numeric_context_is_reflexive",
            assertion=dict(
                op="eq",
                left=booking.ref("unused_numeric_0"),
                right=booking.ref("unused_numeric_0"),
            ),
            evidence=[dict(source="policy_text", quote=booking.PUBLIC["policy_text"])],
        )
    )
    result = repair.assess_initial(booking.PUBLIC, raw, sealed_target=prior.sealed())
    assert result["answer"] == "abstain", result
    receipt = result["uncertainty_receipts"][0]
    assert receipt["result"] == "unassessed"
    assert "complete encoded domain" in receipt["reason"]
    assert receipt.get("domain_kind") != "full_declared_sort"
    assert receipt["dependent_rule_ids"] == ["numeric_context_is_reflexive"]


def test_full_sort_robustness_detects_implicit_declaration_bound_hole():
    # v3.4's public FormulaSymbol schema does not expose bounds, but Logic does.
    # This direct checker control protects the policy if a future schema admits
    # bounded numeric declarations: full-sort admission must then fail pointwise.
    child = dict(
        declarations=[
            dict(
                symbol_id="score",
                sort="Int",
                role="fact",
                description="A bounded score.",
                bounds=dict(minimum=0, maximum=10),
            ),
            dict(
                symbol_id="approved",
                sort="Bool",
                role="decision",
                description="Approval.",
            ),
        ],
        rules=[dict(rule_id="approval", assertion=booking.ref("approved"), evidence=[])],
        premise=dict(op="bool", bool_value=True),
        query=booking.ref("approved"),
        outputs=["approved"],
        interpretation="Approval.",
    )
    budget = repair.old._RobustnessBudget(64, 2000)
    outcome, reason, checks = repair.old._robustness_check(
        child,
        SimpleNamespace(affected_symbol_ids=("score",)),
        {"answer": "yes"},
        {"op": "bool", "bool_value": True},
        budget,
        2000,
    )
    assert outcome == "check_failed"
    assert "no consistent policy extension" in reason
    assert checks["pointwise_extension"]["status"] == "counterexample"


def test_source_supplied_numeric_domain_still_detects_interior_hole():
    public, parent, oldraw = v32fixture.numeric_hole_fixture()
    target = evaluation_fixture.target()
    target["identity"]["parts"][0].update(
        action=dict(source="question", quote="approval"),
        scope=[dict(source="question", quote=public["question"])],
        mode="fact",
    )
    uncertainty = oldraw["uncertainties"][0]
    raw = dict(
        action="patch",
        intent="retain",
        defect_kind="none",
        reason="Retain the source-grounded approval encoding.",
        rules=oldraw["formula"]["rules"],
        observations=[],
        queries=[dict(part_id="booking", affirmative_query=booking.ref("approved"))],
        outputs=["approved"],
        interpretation="Recorded approval.",
        uncertainties=[
            dict(
                kind="primitive_fact",
                uncertainty_id="score_range",
                affected_symbol_ids=["score"],
                issue=uncertainty["issue"],
                missingness="not_supplied",
                domain=dict(
                    expression=uncertainty["domain"],
                    policy_evidence=[dict(source="policy_text", quote=public["policy_text"])],
                    justification="The source supplies the complete score interval.",
                ),
            )
        ],
    )
    result = repair.assess(public, parent, raw, sealed_target=prior.sealed(public, target))
    assert result["answer"] == "abstain", result
    receipt = result["uncertainty_receipts"][0]
    assert receipt["domain_kind"] == "source_cited_encoded_domain"
    assert receipt["result"] == "check_failed"
    assert receipt["robustness_checks"]["pointwise_extension"]["status"] == "counterexample"


def test_policy_identity_tamper_stale_source_and_revocation_are_rejected():
    raw = add_unused_numeric(base_initial(), ("Int",))
    result = repair.assess_initial(booking.PUBLIC, raw, sealed_target=prior.sealed())
    certificate = result["certificate"]

    tampered = copy.deepcopy(certificate)
    tampered["body"]["validation_policy"] = {"policy_id": "weaker-policy"}
    tampered["sha256"] = repair.digest(tampered["body"])
    with pytest.raises(ValueError, match="validation policy"):
        repair.verify_certificate(booking.PUBLIC, result["candidate"], prior.sealed(), tampered)

    stale = copy.deepcopy(certificate)
    stale["body"]["source_identity"] = {}
    stale["sha256"] = repair.digest(stale["body"])
    with pytest.raises(ValueError, match="context/source"):
        repair.verify_certificate(booking.PUBLIC, result["candidate"], prior.sealed(), stale)

    with pytest.raises(ValueError, match="suspended"):
        repair.verify_certificate(
            booking.PUBLIC,
            result["candidate"],
            prior.sealed(),
            certificate,
            revoked=[certificate["sha256"]],
        )


def test_reported_belief_remains_non_executable_under_numeric_policy():
    public, raw = controls.comparison_fixture(individual=True)
    results = []
    for belief in ["I believe approval is guaranteed.", "I believe approval is impossible."]:
        packet = dict(public, scenario=public["scenario"] + " " + belief)
        authored = copy.deepcopy(raw)
        authored["reported_claims"] = [
            dict(
                origin="reported_belief",
                interpretation=belief,
                evidence=[dict(source="scenario", quote=belief)],
            )
        ]
        results.append(
            repair.assess_initial(
                packet, authored, sealed_target=controls.target(packet, mode="permission")
            )
        )
    assert all(result["answer"] == "abstain" for result in results), results
    assert results[0]["candidate"]["premise"] == results[1]["candidate"]["premise"]
