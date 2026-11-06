"""Generic threshold registration and bound source-only branch judgments."""

import copy
from decimal import Decimal

import pytest
import test_commitment_repair_v34_controls as controls
from pydantic import ValidationError

from bench import source_branch_judgment as v1
from bench import source_branch_judgment_v2 as review
from bench import source_fidelity_review_v3 as v3


def request(*admitted, threshold="16", unit="years", quantity="visitor age"):
    admitted = admitted or ("under_limit", "at_or_over_limit")
    value = Decimal(threshold)
    scenario = "The quantity is estimated without an exact count or numerical error bound."
    if admitted == ("under_limit",):
        scenario = f"The exact {quantity} is {value - 1} {unit}."
    elif admitted == ("at_or_over_limit",):
        scenario = f"The exact {quantity} is {value} {unit}."
    public = dict(
        id="generic-branch-control",
        policy_text=(
            f"A measured {quantity} below {threshold} {unit} does not bar entry.\n"
            "A listed exception can also permit entry at or above that threshold."
        ),
        question="Does this quantity alone bar entry?",
        scenario=scenario,
    )
    target = controls.target(public, mode="fact")
    base = v3.source_request(public, target)
    evidence = next(
        c["citation_id"] for c in base["citation_catalog"] if c["source"] == "policy_text"
    )
    partition = dict(
        quantity_description=quantity,
        unit=unit,
        threshold=threshold,
        threshold_evidence_ids=[evidence],
        branches=[
            dict(
                branch_id="under_limit",
                relation="lt",
                meaning=f"{quantity} is below {threshold} {unit}.",
            ),
            dict(
                branch_id="at_or_over_limit",
                relation="ge",
                meaning=f"{quantity} is at least {threshold} {unit}.",
            ),
        ],
    )
    return review.source_request(public, target, partition, admitted)


def row(req, branch, answer="no", *, unresolved=False):
    return dict(
        branch=branch,
        supported_route="Authored route for " + branch,
        factor_only_answer=answer,
        policy_scope="unresolved" if unresolved else "licensed",
        reason="Authored offline branch rationale, not semantic truth verification.",
        unresolved_source_qualification="The source scope is unresolved." if unresolved else None,
        evidence_ids=[req["branch_partition"]["threshold_evidence_ids"][0]],
    )


def reply(req, rows):
    return dict(
        source_request_sha256=req["request_sha256"],
        citation_catalog_sha256=req["citation_catalog_sha256"],
        branches=rows,
    )


def reseal(req):
    return review._seal({key: value for key, value in req.items() if key != "request_sha256"})


@pytest.mark.parametrize(
    "threshold,unit,quantity",
    [
        ("3", "renewals", "previous renewals"),
        ("5", "years", "child age"),
        ("16", "years", "visitor age"),
    ],
)
def test_distinct_quantities_and_thresholds_are_registered_without_care_labels(
    threshold, unit, quantity
):
    req = request(threshold=threshold, unit=unit, quantity=quantity)
    result = review.assess_judgment(
        req, reply(req, [row(req, name) for name in req["admitted_branches"]])
    )
    assert req["branch_partition"]["threshold"] == threshold
    assert req["branch_partition"]["quantity_description"] == quantity
    assert req["branch_partition"]["unit"] == unit
    assert result["status"] == "determined" and result["factor_only_answer"] == "no"
    assert result["publication_authority"] == "none" and result["semantic_truth_verified"] is False


def test_same_answers_with_different_routes_remain_determined_and_response_order_is_normalized():
    req = request()
    lower, upper = [row(req, name) for name in req["admitted_branches"]]
    lower["supported_route"], upper["supported_route"] = "age exemption", "valid pass"
    result = review.assess_judgment(req, reply(req, [upper, lower]))
    assert result["status"] == "determined" and result["factor_only_answer"] == "no"
    assert [r["supported_route"] for r in result["branches"]] == ["age exemption", "valid pass"]


def test_mixed_answers_are_fact_undetermined():
    req = request()
    result = review.assess_judgment(
        req, reply(req, [row(req, "under_limit", "no"), row(req, "at_or_over_limit", "yes")])
    )
    assert result["status"] == "fact_undetermined" and result["factor_only_answer"] is None


def test_unresolved_policy_is_not_overridden_by_common_answer():
    req = request()
    result = review.assess_judgment(
        req, reply(req, [row(req, "under_limit", unresolved=True), row(req, "at_or_over_limit")])
    )
    assert result["status"] == "source_unresolved" and result["factor_only_answer"] is None


@pytest.mark.parametrize("admitted", ["under_limit", "at_or_over_limit"])
def test_single_admitted_branch_has_exact_coverage(admitted):
    req = request(admitted)
    result = review.assess_judgment(req, reply(req, [row(req, admitted)]))
    assert result["status"] == "determined" and result["admitted_branches"] == [admitted]


@pytest.mark.parametrize("kind", ["missing", "duplicate", "foreign"])
def test_response_missing_duplicate_and_foreign_branches_fail(kind):
    req = request()
    rows = [row(req, "under_limit"), row(req, "at_or_over_limit")]
    if kind == "missing":
        rows.pop()
    elif kind == "duplicate":
        rows[1] = copy.deepcopy(rows[0])
    else:
        rows[1]["branch"] = "unregistered"
    with pytest.raises(ValueError, match="branch"):
        review.assess_judgment(req, reply(req, rows))


def test_configuration_normalizes_order_and_decimal_without_mutating_inputs():
    req = request(threshold="16.000")
    assert req["branch_partition"]["threshold"] == "16"
    partition = copy.deepcopy(req["branch_partition"])
    partition["branches"].reverse()
    before = copy.deepcopy(partition)
    newer = review.source_request(
        req["public"], req["sealed_target"], partition, ["at_or_over_limit", "under_limit"]
    )
    assert newer == req and partition == before


@pytest.mark.parametrize("value", [3, 3.0, "NaN", "Infinity", "1e3", "03", "-01"])
def test_threshold_requires_exact_finite_decimal_string(value):
    req = request()
    partition = copy.deepcopy(req["branch_partition"])
    partition["threshold"] = value
    with pytest.raises(ValidationError):
        review.source_request(
            req["public"], req["sealed_target"], partition, req["admitted_branches"]
        )


@pytest.mark.parametrize(
    "kind",
    [
        "duplicate_id",
        "duplicate_relation",
        "one_side",
        "third_side",
        "blank_quantity",
        "blank_unit",
        "blank_meaning",
    ],
)
def test_invalid_registered_partition_is_rejected(kind):
    req = request()
    partition = copy.deepcopy(req["branch_partition"])
    if kind == "duplicate_id":
        partition["branches"][1]["branch_id"] = partition["branches"][0]["branch_id"]
    elif kind == "duplicate_relation":
        partition["branches"][1]["relation"] = "lt"
    elif kind == "one_side":
        partition["branches"].pop()
    elif kind == "third_side":
        partition["branches"].append(copy.deepcopy(partition["branches"][0]))
    elif kind == "blank_quantity":
        partition["quantity_description"] = " "
    elif kind == "blank_unit":
        partition["unit"] = " "
    else:
        partition["branches"][0]["meaning"] = " "
    with pytest.raises(ValueError):
        review.source_request(
            req["public"], req["sealed_target"], partition, req["admitted_branches"]
        )


@pytest.mark.parametrize("admitted", [[], ["under_limit", "under_limit"], ["unknown"]])
def test_invalid_admitted_subset_is_rejected(admitted):
    req = request()
    with pytest.raises(ValueError):
        review.source_request(
            req["public"], req["sealed_target"], req["branch_partition"], admitted
        )


@pytest.mark.parametrize("kind", ["foreign", "scenario", "duplicate"])
def test_threshold_citations_must_be_distinct_real_policy_spans(kind):
    req = request()
    partition = copy.deepcopy(req["branch_partition"])
    evidence = partition["threshold_evidence_ids"]
    partition["threshold_evidence_ids"] = (
        ["c999"]
        if kind == "foreign"
        else [next(c["citation_id"] for c in req["citation_catalog"] if c["source"] == "scenario")]
        if kind == "scenario"
        else evidence + evidence
    )
    with pytest.raises(ValueError):
        review.source_request(
            req["public"], req["sealed_target"], partition, req["admitted_branches"]
        )


def test_partition_meaning_is_hash_bound_but_not_claimed_as_semantically_verified():
    req = request()
    raw = reply(req, [row(req, name) for name in req["admitted_branches"]])
    partition = copy.deepcopy(req["branch_partition"])
    partition["threshold"] = "17"
    newer = review.source_request(
        req["public"], req["sealed_target"], partition, req["admitted_branches"]
    )
    assert newer["request_sha256"] != req["request_sha256"]
    with pytest.raises(ValueError, match="different source request"):
        review.assess_judgment(newer, raw)
    # The relation/quantity/source interpretation still needs source audit. The
    # request's structurally valid operator hypothesis is not a semantic proof.
    unresolved = reply(
        newer, [row(newer, name, unresolved=True) for name in newer["admitted_branches"]]
    )
    assert review.assess_judgment(newer, unresolved)["status"] == "source_unresolved"


@pytest.mark.parametrize(
    "kind",
    [
        "target",
        "quote",
        "span",
        "span_hash",
        "public",
        "outer",
        "definition_order",
        "admitted_order",
    ],
)
def test_resealed_tampering_cannot_bypass_canonical_request(kind):
    changed = copy.deepcopy(request())
    if kind == "target":
        changed["sealed_target"] = {"invalid": "not a target"}
    elif kind == "quote":
        changed["citation_catalog"][0]["quote"] = "Absent source sentence."
    elif kind == "span":
        changed["citation_catalog"][0]["start"] += 1
    elif kind == "span_hash":
        changed["citation_catalog"][0]["span_sha256"] = "0" * 64
    elif kind == "public":
        changed["public"]["expected_answer"] = "no"
    elif kind == "outer":
        changed["expected_answer"] = "no"
    elif kind == "definition_order":
        changed["branch_partition"]["branches"].reverse()
    else:
        changed["admitted_branches"].reverse()
    changed["citation_catalog_sha256"] = review.catalog_identity(
        changed["public"], changed["citation_catalog"]
    )
    changed = reseal(changed)
    with pytest.raises(ValueError):
        review.assess_judgment(
            changed, reply(changed, [row(changed, name) for name in changed["admitted_branches"]])
        )


def test_response_hash_citation_and_scope_constraints_remain_strict():
    req = request("under_limit")
    raw = reply(req, [row(req, "under_limit")])
    for field in ("source_request_sha256", "citation_catalog_sha256"):
        changed = copy.deepcopy(raw)
        changed[field] = changed[field][:-2]
        with pytest.raises(ValueError):
            review.assess_judgment(req, changed)
    for evidence in (["c999"], raw["branches"][0]["evidence_ids"] * 2):
        changed = copy.deepcopy(raw)
        changed["branches"][0]["evidence_ids"] = evidence
        with pytest.raises(ValueError):
            review.assess_judgment(req, changed)
    changed = copy.deepcopy(raw)
    changed["branches"][0]["policy_scope"] = "unresolved"
    with pytest.raises(ValueError):
        review.assess_judgment(req, changed)


def test_care_v1_and_v3_requests_remain_identical_after_generic_construction():
    public = dict(
        id="additive-check",
        policy_text="At least 35 hours meets the condition.",
        question="Does the condition hold?",
        scenario="I provide exactly 40 hours.",
    )
    target = controls.target(public, mode="fact")
    before_v1 = v1.source_request(public, target, ["atleast35"])
    before_v3 = v3.source_request(public, target)
    request(threshold="3", unit="renewals", quantity="previous renewals")
    assert v1.source_request(public, target, ["atleast35"]) == before_v1
    assert v3.source_request(public, target) == before_v3
