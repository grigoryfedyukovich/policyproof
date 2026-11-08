"""Fresh synthetic controls; closed source-model replies are never rewritten."""

import copy
from dataclasses import replace

import pytest
from app.dsl.ast import Expr
from app.translation import source_frontend_scoped as n
from app.translation import source_frontend_scoped_v34 as a
from app.translation import source_review_correction as c
from test_source_frontend_acquisition import acquisition_fixture, conjunction
from test_source_frontend_scoped import review_for
from test_source_frontend_scoped_v34 import authoring_dict


def fixture(*, existing_gap=False, calendar=False):
    target, _, original, _, _ = acquisition_fixture()
    policy = (
        "Active military visitors with zero to five guests qualify for the seasonal route. "
        "A separate off-month route has a boundary not specified in this excerpt. "
        "Qualifying visitors can obtain tickets by an onsite request when tickets are available. "
        "All offer tickets require availability. Entry uses a ticket later."
    )
    if calendar:
        policy += " The seasonal program begins on a May date and ends on a September date. Outside covered months, active military visitors and one guest qualify."
    source = n.make_source_request(
        target,
        policy_text=policy,
        citation_catalog=[dict(citation_id="policy", start=0, end=len(policy), quote=policy)],
    )
    raw = original.model_dump(mode="json")
    raw.update(
        source_request_sha256=source.request_sha256,
        citation_catalog_sha256=source.citation_catalog_sha256,
    )
    raw["predicates"] += [
        dict(
            predicate_id=pid,
            symbol_id=pid,
            sort="Bool",
            role=role,
            semantic_kind=kind,
            value_domain="boolean",
            description=pid,
            source_quote_ids=["policy"],
        )
        for pid, role, kind in [
            ("month_scope", "fact", "observation"),
            ("off_eligible", "derived", "derived"),
        ]
    ]
    if calendar:
        raw["predicates"].append(
            dict(
                predicate_id="season_period",
                symbol_id="season_period",
                sort="Bool",
                role="fact",
                semantic_kind="observation",
                value_domain="boolean",
                description="Visit in the known May-through-September seasonal interval.",
                source_quote_ids=["policy"],
            )
        )
        eligible = next(r for r in raw["requirements"] if r["requirement_id"] == "eligibility")
        eligible["assertion"]["right"]["args"].append(
            Expr.ref("season_period").model_dump(mode="json")
        )
        eligible["predicate_ids"] = sorted(n.v2.refs(Expr.model_validate(eligible["assertion"])))
    availability = next(r for r in raw["requirements"] if r["requirement_id"] == "availability")
    assertion = Expr(
        op="implies", antecedent=Expr.ref("ticket_issued"), consequent=Expr.ref("available")
    )
    availability.update(
        assertion=assertion.model_dump(mode="json"), predicate_ids=sorted(n.v2.refs(assertion))
    )
    off = Expr(
        op="implies", antecedent=Expr.ref("month_scope"), consequent=Expr.ref("off_eligible")
    )
    if calendar:
        off = Expr(
            op="implies",
            antecedent=conjunction(
                Expr.ref("month_scope"),
                Expr.ref("active"),
                Expr(op="le", left=Expr.ref("guests"), right=Expr.integer(1)),
            ),
            consequent=Expr.ref("off_eligible"),
        )
    raw["requirements"].append(
        dict(
            requirement_id="off_rule",
            kind="alternative",
            scope=dict(program_id="offer", stage="eligibility"),
            assertion=off.model_dump(mode="json"),
            predicate_ids=sorted(n.v2.refs(off)),
            source_quote_ids=["policy"],
            interpretation="Source route with an unresolved month boundary.",
        )
    )
    raw["fact_requests"].append(
        dict(
            request_id="period_request",
            owner="scenario_fact",
            scope=dict(program_id="offer", stage="eligibility"),
            predicate_ids=["month_scope", "active"],
            requirement_ids=["off_rule", "eligibility"],
            source_quote_ids=["policy"],
            reason="Visit-period inputs.",
        )
    )
    raw["acquisition_relations"][0]["condition"] = Expr.ref("available").model_dump(mode="json")
    route = copy.deepcopy(raw["acquisition_relations"][1])
    route.update(
        relation_id="off_route",
        eligibility_predicate_id="off_eligible",
        requirement_ids=["off_rule", "availability"],
        condition=conjunction(
            Expr.ref("off_eligible"), Expr.ref("available"), Expr.ref("request_onsite")
        ).model_dump(mode="json"),
    )
    raw["acquisition_relations"].append(route)
    if existing_gap:
        raw["gaps"] = [
            dict(
                gap_id="preexisting",
                owner="policy_semantics",
                scope=dict(program_id="offer", stage="eligibility"),
                kind="missing_rule",
                unresolved_rule="Other source detail.",
                source_quote_ids=["policy"],
                reason="Other source detail.",
            )
        ]
    inv = n.Inventory.model_validate(raw)
    request = a.make_authoring_request(source)
    raw_author = a.canonical_bytes(authoring_dict(inv))
    freeze = a.materialize_authoring_reply(source, request, raw_author)
    review_request = a.make_review_request(
        source, freeze, authoring_request=request, raw_response=raw_author
    )
    finding = dict(
        finding_id="month_meaning",
        kind="misclassified_policy_gap",
        predicate_ids=["month_scope"],
        requirement_ids=["off_rule"],
        fact_request_ids=["period_request"],
        source_quote_ids=["policy"],
        reason="The off-month boundary is unresolved policy meaning, not a visit observation.",
    )
    if calendar:
        finding["predicate_ids"] = ["month_scope", "season_period"]
    review = review_for(source, freeze.native_inventory, review_request, [finding])
    evidence = c.ParentEvidence(
        source, request, raw_author, freeze, review_request, n.canonical_bytes(review)
    )
    repairs = (
        c.GapRepair(
            finding_id="month_meaning",
            gap_id="month_gap",
            gap_kind="ambiguous_rule",
            unresolved_predicate_ids=("month_scope",),
        ),
    )
    if calendar:
        support = c.MonthSupport(
            month_predicate_id="visit_month",
            in_period_predicate_id="season_period",
            membership_predicate_id="month_scope",
            covered_months=(6, 7, 8),
            uncovered_months=(1, 2, 3, 4, 10, 11, 12),
            unresolved_months=(5, 9),
            source_quote_ids=("policy",),
            basis="Synthetic cited calendar hypothesis: seasonal interval begins in May and ends in September; fully covered and uncovered months are known; boundary-month membership is unresolved.",
        )
        repairs = (repairs[0].model_copy(update={"month_support": support}),)
    return evidence, repairs


def test_correction_preserves_every_rule_and_keeps_the_original_finding():
    evidence, repairs = fixture()
    parent_bytes = n.canonical_bytes(evidence.inventory_freeze)
    child = c.apply_corrections(evidence, repairs)
    old, new = evidence.inventory_freeze.native_inventory, child.child_inventory
    for field in ["requirements", "acquisition_relations", "alternatives", "programs"]:
        assert n.canonical_bytes(getattr(old, field)) == n.canonical_bytes(getattr(new, field))
    assert n.canonical_bytes(evidence.inventory_freeze) == parent_bytes
    assert child.parent_findings[0].finding_id == "month_meaning"
    assert (
        next(p for p in new.predicates if p.predicate_id == "month_scope").semantic_kind
        == "derived"
    )
    assert next(f for f in new.fact_requests if f.request_id == "period_request").predicate_ids == (
        "active",
    )
    assert new.gaps[0].reason == child.parent_findings[0].reason
    assert new.gaps[0].acquisition_relation_ids == ("off_route",)
    assert not child.candidate_dispatch_authorized and not child.release_authority
    c.verify_correction(evidence, child)


def test_a_fresh_review_is_bound_to_the_corrected_inventory_and_retains_pending_gap():
    evidence, repairs = fixture()
    child = c.apply_corrections(evidence, repairs)
    request = c.make_review_request(evidence, child)
    approved = review_for(evidence.source, child.child_inventory, request)
    ready = c.prepare_vocabulary(evidence, child, request, n.canonical_bytes(approved))
    assert ready.open_policy_gap_ids == ("month_gap",)
    assert not ready.candidate_dispatch_authorized
    with pytest.raises(n.Error, match="review_binding"):
        c.prepare_vocabulary(evidence, child, request, evidence.raw_review_response)


def test_existing_gaps_are_preserved_and_cannot_be_overwritten():
    evidence, repairs = fixture(existing_gap=True)
    child = c.apply_corrections(evidence, repairs)
    assert [g.gap_id for g in child.child_inventory.gaps] == ["preexisting", "month_gap"]
    bad = (repairs[0].model_copy(update={"gap_id": "preexisting"}),)
    with pytest.raises(n.Error, match="cannot be overwritten"):
        c.apply_corrections(evidence, bad)


@pytest.mark.parametrize(
    "mutation", ["unowned_predicate", "wrong_finding", "duplicate", "empty_plan"]
)
def test_correction_rejects_edits_outside_the_cited_finding(mutation):
    evidence, repairs = fixture()
    if mutation == "unowned_predicate":
        repairs = (repairs[0].model_copy(update={"unresolved_predicate_ids": ("active",)}),)
    if mutation == "wrong_finding":
        repairs = (repairs[0].model_copy(update={"finding_id": "absent"}),)
    if mutation == "duplicate":
        repairs = repairs + repairs
    if mutation == "empty_plan":
        repairs = ()
    with pytest.raises(ValueError):
        c.apply_corrections(evidence, repairs)


@pytest.mark.parametrize("owner", ["author", "review"])
def test_exact_parent_response_bytes_are_part_of_correction_lineage(owner):
    evidence, repairs = fixture()
    child = c.apply_corrections(evidence, repairs)
    changed = (
        replace(evidence, raw_author_response=evidence.raw_author_response + b"\n")
        if owner == "author"
        else replace(evidence, raw_review_response=evidence.raw_review_response + b"\n")
    )
    with pytest.raises(n.Error):
        c.verify_correction(changed, child)


def test_rehashed_changed_child_rule_cannot_pass_correction_replay():
    evidence, repairs = fixture()
    child = c.apply_corrections(evidence, repairs)
    raw = child.model_dump(mode="json")
    rule = raw["child_inventory"]["requirements"][0]
    rule["assertion"] = dict(op="not", arg=rule["assertion"])
    native = n.Inventory.model_validate(raw["child_inventory"])
    raw["child_inventory"] = native.model_dump(mode="json")
    raw["child_inventory_sha256"] = n.digest(native)
    raw["correction_sha256"] = n.digest({k: v for k, v in raw.items() if k != "correction_sha256"})
    forged = c.Correction.model_validate(raw)
    with pytest.raises(n.Error, match="correction_replay"):
        c.make_review_request(evidence, forged)


def test_correction_cannot_masquerade_as_original_author_materialization():
    evidence, repairs = fixture()
    child = c.apply_corrections(evidence, repairs)
    raw = evidence.inventory_freeze.model_dump(mode="json")
    raw["native_inventory"] = child.child_inventory.model_dump(mode="json")
    raw["native_inventory_sha256"] = child.child_inventory_sha256
    raw["freeze_sha256"] = n.digest({k: v for k, v in raw.items() if k != "freeze_sha256"})
    forged = a.InventoryFreeze.model_validate(raw)
    with pytest.raises(n.Error, match="authoring_replay"):
        a.make_review_request(
            evidence.source,
            forged,
            authoring_request=evidence.authoring_request,
            raw_response=evidence.raw_author_response,
        )


def test_calendar_support_appends_known_regions_without_rewriting_existing_commitments():
    evidence, repairs = fixture(calendar=True)
    child = c.apply_corrections(evidence, repairs)
    parent = evidence.inventory_freeze.native_inventory
    assert n.canonical_bytes(
        child.child_inventory.requirements[: len(parent.requirements)]
    ) == n.canonical_bytes(parent.requirements)
    assert child.appended_predicate_ids == ("visit_month",)
    assert len(child.appended_requirement_ids) == 3 and len(child.appended_fact_request_ids) == 1
    assert child.child_inventory.gaps[0].gap_id == "month_gap"
    assert child.repairs[0].month_support.unresolved_months == (5, 9)


def test_calendar_partition_cannot_drop_or_duplicate_physical_months():
    _, repairs = fixture(calendar=True)
    raw = repairs[0].month_support.model_dump(mode="json")
    raw["unresolved_months"] = [5, 8]
    with pytest.raises(ValueError, match="partition"):
        c.MonthSupport.model_validate(raw)
