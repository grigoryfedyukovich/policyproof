"""Authored development controls; not re-admission of frozen model replies."""

import copy
import json

import pytest
from app.dsl.ast import Expr
from app.translation import source_frontend_scoped as s

from bench import source_frontend_scoped_pilot as pilot


def fixture(*, gaps=(), later=False, alternatives=False):
    policy = "The offer requires available tickets. Another program has separate rules. Entry requires presenting a ticket."
    target = s.TargetBinding(
        target_sha256="a" * 64,
        output_symbol_id="answer",
        output_description="May I obtain tickets under the offer?",
        query=Expr.ref("answer"),
        program_id="offer",
        stages=["eligibility", "acquisition"],
        question_kind="policy_condition",
    )
    source = s.make_source_request(
        target,
        policy_text=policy,
        citation_catalog=[dict(citation_id="policy", start=0, end=len(policy), quote=policy)],
    )
    scope = dict(program_id="offer", stage="acquisition")
    raw = dict(
        source_request_sha256=source.request_sha256,
        target_sha256=target.target_sha256,
        citation_catalog_sha256=source.citation_catalog_sha256,
        programs=[
            dict(program_id=p, description=p, source_quote_ids=["policy"])
            for p in ["offer", "other"]
        ],
        predicates=[
            dict(
                predicate_id=p,
                symbol_id=p,
                sort="Bool",
                role="fact",
                semantic_kind="observation",
                value_domain="boolean",
                description=p,
                source_quote_ids=["policy"],
            )
            for p in ["available", "has_ticket", "blue_dates", "offseason_months"]
        ],
        requirements=[
            dict(
                requirement_id="availability",
                kind="prerequisite",
                assertion=dict(op="ref", symbol_id="available"),
                predicate_ids=["available"],
                applies_when=dict(kind="unconditional"),
                source_quote_ids=["policy"],
                interpretation="Availability is required.",
                scope=scope,
            )
        ],
        fact_requests=[
            dict(
                request_id="ask_availability",
                owner="scenario_fact",
                scope=scope,
                predicate_ids=["available"],
                requirement_ids=["availability"],
                source_quote_ids=["policy"],
                reason="Ask about the visit, not about missing policy meaning.",
            )
        ],
        gaps=list(gaps),
        alternatives=[],
        source_interpretation="Authored source-scoping mechanism control.",
    )
    if later:
        raw["requirements"].append(
            dict(
                requirement_id="show_ticket",
                kind="constraint",
                assertion=dict(op="ref", symbol_id="has_ticket"),
                predicate_ids=["has_ticket"],
                source_quote_ids=["policy"],
                interpretation="Presentation is a later entry condition.",
                scope=dict(program_id="offer", stage="use"),
            )
        )
    if alternatives:
        for pid in ["blue_dates", "offseason_months"]:
            raw["requirements"].append(
                dict(
                    requirement_id=pid,
                    kind="alternative",
                    assertion=dict(op="ref", symbol_id=pid),
                    predicate_ids=[pid],
                    source_quote_ids=["policy"],
                    interpretation=pid,
                    scope=scope,
                )
            )
        raw["alternatives"] = [
            dict(
                group_id="seasonal",
                scope=scope,
                requirement_ids=["blue_dates", "offseason_months"],
                source_quote_ids=["policy"],
            )
        ]
    inventory = s.Inventory.model_validate(raw)
    request = s.make_review_request(source, inventory)
    review = review_for(source, inventory, request)
    return target, source, inventory, request, review


def review_for(source, inv, request, findings=()):
    return s.Review(
        source_request_sha256=source.request_sha256,
        review_request_sha256=request.request_sha256,
        target_sha256=source.target.target_sha256,
        inventory_sha256=s.digest(inv),
        reviewed_predicate_ids=[p.predicate_id for p in inv.predicates],
        reviewed_requirement_ids=[r.requirement_id for r in inv.requirements],
        reviewed_program_ids=[p.program_id for p in inv.programs],
        reviewed_fact_request_ids=[f.request_id for f in inv.fact_requests],
        reviewed_policy_gap_ids=[g.gap_id for g in inv.gaps],
        reviewed_alternative_ids=[a.group_id for a in inv.alternatives],
        reviewed_acquisition_relation_ids=[r.relation_id for r in inv.acquisition_relations],
        classification_complete=True,
        findings=findings,
        interpretation="Authored classification review; not source truth proof.",
    )


def gap(gid="shoulder_dates"):
    return dict(
        gap_id=gid,
        owner="policy_semantics",
        scope=dict(program_id="offer", stage="acquisition"),
        kind="ambiguous_rule",
        unresolved_rule="The off-season rule's actual date scope is unclear.",
        predicate_ids=["offseason_months"],
        requirement_ids=[],
        source_quote_ids=["policy"],
        reason="This concerns rule meaning, not an unobserved visit date.",
    )


def test_missing_case_fact_does_not_make_source_rule_incomplete():
    t, source, inv, request, review = fixture()
    admitted = s.admit_source(t, source, inv, request, review)
    initial = s.make_initial_request(
        t,
        admitted,
        source,
        inventory=inv,
        question=t.output_description,
        scenario="Availability is not supplied.",
    )
    assert initial.fixed_query == Expr.ref("answer")
    assert "available" in {d.symbol_id for d in initial.declarations}
    assert not admitted.release_authority
    assert initial.public.scenario == "Availability is not supplied."
    blob = s.canonical_bytes(initial).decode()
    assert "ask_availability" in blob and "classification_complete" not in blob


@pytest.mark.parametrize("mutation", ["owner", "value", "derived", "unbound", "unused", "stage"])
def test_fact_requests_cannot_assert_observations_or_hide_policy_issues(mutation):
    raw = fixture()[2].model_dump(mode="json")
    f = raw["fact_requests"][0]
    if mutation == "owner":
        f["owner"] = "policy_semantics"
    if mutation == "value":
        f["value"] = True
    if mutation == "derived":
        raw["predicates"][0]["role"] = "derived"
    if mutation == "unbound":
        f["predicate_ids"] = ["invented"]
    if mutation == "unused":
        f["predicate_ids"] = ["has_ticket"]
    if mutation == "stage":
        f["scope"]["stage"] = "use"
    with pytest.raises(ValueError):
        s.Inventory.model_validate(raw)


def test_policy_gap_is_retained_even_when_fact_request_is_present():
    args = fixture(gaps=[gap()])
    ready = s.prepare_vocabulary(*args)
    assert ready.open_policy_gap_ids == ("shoulder_dates",)
    assert not ready.candidate_dispatch_authorized and not ready.release_authority
    with pytest.raises(s.Error, match="source_gap"):
        s.admit_source(*args)
    with pytest.raises(s.Error, match="admission_required"):
        s.make_initial_request(
            args[0], ready, args[1], inventory=args[2], question="Question", scenario="Unknown"
        )
    with pytest.raises(ValueError):
        s.FactRequest.model_validate(gap())


def test_later_stage_requirements_stay_visible_without_becoming_prerequisites():
    args = fixture(later=True)
    ready = s.prepare_vocabulary(*args)
    assert ready.operative_requirement_ids == ("availability",)
    assert ready.nonoperative_requirement_ids == ("show_ticket",)
    assert "has_ticket" in {p.symbol_id for p in ready.vocabulary.symbols}


@pytest.mark.parametrize(
    "mutation", ["cross_program", "cross_stage", "missing_link", "self", "citation"]
)
def test_exception_needs_same_program_stage_and_cited_base_link(mutation):
    args = fixture()
    raw = args[2].model_dump(mode="json")
    exc = copy.deepcopy(raw["requirements"][0])
    exc.update(
        requirement_id="exception",
        kind="exception",
        exception_links=[
            dict(
                requirement_id="availability",
                source_quote_ids=["policy"],
                basis="Cited exception to this exact requirement.",
            )
        ],
    )
    if mutation == "cross_program":
        exc["scope"]["program_id"] = "other"
    if mutation == "cross_stage":
        exc["scope"]["stage"] = "use"
    if mutation == "missing_link":
        exc["exception_links"] = []
    if mutation == "self":
        exc["exception_links"][0]["requirement_id"] = "exception"
    if mutation == "citation":
        exc["exception_links"][0]["source_quote_ids"] = ["foreign"]
    raw["requirements"].append(exc)
    if mutation == "citation":
        inv = s.Inventory.model_validate(raw)
        with pytest.raises(s.Error, match="source_citation"):
            s.make_review_request(args[1], inv)
    else:
        with pytest.raises(ValueError):
            s.Inventory.model_validate(raw)


def test_seasonal_facts_remain_independent_and_coverage_is_not_inferred():
    args = fixture(alternatives=True)
    assert args[2].alternatives[0].coverage == "open"
    admitted = s.admit_source(*args)
    initial = s.make_initial_request(
        args[0], admitted, args[1], inventory=args[2], question="Question", scenario="Dates unknown"
    )
    assert {"blue_dates", "offseason_months"} <= {d.symbol_id for d in initial.declarations}
    raw = args[2].model_dump(mode="json")
    raw["alternatives"][0]["coverage"] = "source_exhaustive"
    with pytest.raises(ValueError, match="exhaustiveness requires"):
        s.Inventory.model_validate(raw)


def test_review_must_explicitly_cover_fact_gap_scope_and_alternative_classification():
    args = fixture(alternatives=True)
    for field in ["reviewed_program_ids", "reviewed_fact_request_ids", "reviewed_alternative_ids"]:
        raw = args[-1].model_dump(mode="json")
        raw[field] = []
        if field == "reviewed_program_ids":
            with pytest.raises(ValueError):
                s.Review.model_validate(raw)
        else:
            with pytest.raises(s.Error, match="review_coverage"):
                s.prepare_vocabulary(*args[:-1], s.Review.model_validate(raw))


# Exact IDs from the exposed pilot, reconstructed as mechanism controls.
POLICY_GAPS = [
    "student_full_use_scope",
    "minor_address_scope",
    "accepted_address_evidence",
    "educator_primary_limit",
    "ecard_expiration_effect",
    "shoulder_month_scope",
]
FINDINGS = [
    "student_full_use_scope",
    "minor_address_scope",
    "address_evidence_scope",
    "educator_account_exception",
    "ecard_expiration_scope",
    "ecard_upgrade_documents",
    "my_denver_activation_scope",
    "shoulder_date_scope",
    "walk_up_availability_unresolved",
]


def test_all_preserved_policy_issues_remain_pending_even_outside_target_stages():
    records = [gap(gid) for gid in POLICY_GAPS]
    records[-2]["scope"]["stage"] = "use"
    records[0]["scope"]["program_id"] = "other"
    args = fixture(gaps=records)
    assert s.prepare_vocabulary(*args).open_policy_gap_ids == tuple(sorted(POLICY_GAPS))
    assert {g.gap_id for g in args[2]._validation_view().gaps} == set(POLICY_GAPS)
    with pytest.raises(s.Error, match="source_gap"):
        s.admit_source(*args)


def test_all_review_findings_survive_classification_and_block_readiness():
    t, source, inv, request, _ = fixture()
    review = review_for(
        source,
        inv,
        request,
        [
            dict(
                finding_id=fid,
                kind="misclassified_policy_gap",
                source_quote_ids=["policy"],
                reason="Classification or source meaning is unsupported.",
            )
            for fid in FINDINGS
        ],
    )
    original = s.canonical_bytes(review)
    assert len(review.findings) == 9
    with pytest.raises(s.Error, match="review_findings"):
        s.prepare_vocabulary(t, source, inv, request, review)
    assert s.canonical_bytes(review) == original


def test_ticket_availability_pilot_gap_has_a_separate_observation_request_control():
    # A reconstruction with an explicitly clear rule, not a rewritten model reply.
    args = fixture()
    assert not args[2].gaps and args[2].fact_requests
    assert s.admit_source(*args).readiness.fact_request_ids == ("ask_availability",)


def bundle():
    args = fixture(later=True)
    admission = s.admit_source(*args)
    initial = s.make_initial_request(
        args[0],
        admission,
        args[1],
        inventory=args[2],
        question="Question",
        scenario="Unknown availability",
    )
    registration = s.make_registration(initial, s.canonical_bytes(initial))
    payloads = {
        k: s.canonical_bytes(v)
        for k, v in zip(
            [
                "source_request",
                "inventory",
                "review_request",
                "review",
                "initial_request",
                "registration",
            ],
            [*args[1:], initial, registration],
            strict=True,
        )
    }
    return args[0], payloads, {k: s.v2.bytes_digest(v) for k, v in payloads.items()}


def test_complete_scoped_preflight_replays_every_parent_and_exact_bytes():
    target, payloads, hashes = bundle()
    assert (
        s.preflight_dispatch(target=target, payloads=payloads, expected_hashes=hashes)["status"]
        == "ready"
    )
    payloads["initial_request"] += b"\n"
    with pytest.raises(s.Error, match="byte_binding"):
        s.preflight_dispatch(target=target, payloads=payloads, expected_hashes=hashes)


def test_rehashed_initial_cannot_change_program_query_or_scope_binding():
    target, payloads, hashes = bundle()
    raw = json.loads(payloads["initial_request"])
    raw["fixed_query"] = Expr(op="not", arg=Expr.ref("answer")).model_dump(mode="json")
    raw["request_sha256"] = s.digest({k: v for k, v in raw.items() if k != "request_sha256"})
    payloads["initial_request"] = s.canonical_bytes(raw)
    hashes["initial_request"] = s.v2.bytes_digest(payloads["initial_request"])
    with pytest.raises(s.Error, match="initial_binding"):
        s.preflight_dispatch(target=target, payloads=payloads, expected_hashes=hashes)


def test_source_pending_pilot_has_no_initial_callback_and_keeps_call_accounting():
    t, source, inv, _, _ = fixture(gaps=[gap()])
    seen = []
    result = pilot.run_case(
        target=t,
        policy_text=source.policy_text,
        question="Question",
        scenario="Unknown",
        citation_catalog=[q.model_dump(mode="json") for q in source.citation_catalog],
        source_author=lambda request: inv.model_dump(mode="json"),
        source_reviewer=lambda request: review_for(
            request.source_request, request.source_inventory, request
        ).model_dump(mode="json"),
        initial_dispatcher=seen.append,
    )
    assert result["status"] == "VOCABULARY_READY_SOURCE_PENDING" and not seen
    assert result["calls"]["total"] == 2 and result["calls"]["initial"] == 0


def test_historical_pilot_replies_are_not_a_v3_input_adapter():
    from test_source_frontend_preflight import inventory, source_request

    # Genuine V2-shaped data remains rejected by the prospective grammar.
    raw = inventory(source_request()).model_dump(mode="json")
    with pytest.raises(ValueError):
        s.Inventory.model_validate(raw)


def test_review_rejects_a_false_exhaustiveness_claim_even_with_a_textual_basis():
    t, source, inv, _, _ = fixture(alternatives=True)
    raw = inv.model_dump(mode="json")
    raw["alternatives"][0].update(
        coverage="source_exhaustive", exhaustiveness_basis="Unverified source claim."
    )
    inv = s.Inventory.model_validate(raw)
    request = s.make_review_request(source, inv)
    review = review_for(
        source,
        inv,
        request,
        [
            dict(
                finding_id="not_exhaustive",
                kind="unsupported_exhaustiveness",
                alternative_ids=["seasonal"],
                source_quote_ids=["policy"],
                reason="Source does not establish complementary periods.",
            )
        ],
    )
    with pytest.raises(s.Error, match="review_findings"):
        s.admit_source(t, source, inv, request, review)


def test_exception_with_cited_same_program_stage_link_is_representable():
    t, source, inv, _, _ = fixture()
    raw = inv.model_dump(mode="json")
    exc = copy.deepcopy(raw["requirements"][0])
    exc.update(
        requirement_id="cited_exception",
        kind="exception",
        exception_links=[
            dict(
                requirement_id="availability",
                source_quote_ids=["policy"],
                basis="Synthetic cited exception.",
            )
        ],
    )
    raw["requirements"].append(exc)
    inv = s.Inventory.model_validate(raw)
    request = s.make_review_request(source, inv)
    review = review_for(source, inv, request)
    assert s.admit_source(t, source, inv, request, review).readiness.operative_requirement_ids == (
        "availability",
        "cited_exception",
    )


def test_associated_program_requirement_cannot_become_an_ordinary_offer_condition():
    t, source, inv, _, _ = fixture()
    raw = inv.model_dump(mode="json")
    other = copy.deepcopy(raw["requirements"][0])
    other.update(
        requirement_id="associated_card_rule", scope=dict(program_id="other", stage="acquisition")
    )
    raw["requirements"].append(other)
    inv = s.Inventory.model_validate(raw)
    request = s.make_review_request(source, inv)
    review = review_for(source, inv, request)
    ready = s.prepare_vocabulary(t, source, inv, request, review)
    assert ready.operative_requirement_ids == ("availability",)
    assert ready.nonoperative_requirement_ids == ("associated_card_rule",)


def test_forged_gap_free_admission_cannot_pass_full_parent_preflight():
    args = fixture(gaps=[gap()])
    ready = s.prepare_vocabulary(*args)
    raw = ready.model_dump(mode="json")
    raw["open_policy_gap_ids"] = []
    raw["policy_gap_affected_scopes"] = {}
    raw["readiness_sha256"] = s.digest({k: v for k, v in raw.items() if k != "readiness_sha256"})
    forged = s.sealed(
        s.Admission,
        dict(
            protocol=s.PROTOCOL,
            status="admitted",
            readiness=raw,
            candidate_dispatch_authorized=True,
            release_authority=False,
        ),
        "admission_sha256",
    )
    initial = s.make_initial_request(
        args[0], forged, args[1], inventory=args[2], question="Question", scenario="Known facts"
    )
    registration = s.make_registration(initial, s.canonical_bytes(initial))
    payloads = {
        k: s.canonical_bytes(v)
        for k, v in zip(
            [
                "source_request",
                "inventory",
                "review_request",
                "review",
                "initial_request",
                "registration",
            ],
            [*args[1:], initial, registration],
            strict=True,
        )
    }
    with pytest.raises(s.Error, match="source_gap"):
        s.preflight_dispatch(
            target=args[0],
            payloads=payloads,
            expected_hashes={k: s.v2.bytes_digest(v) for k, v in payloads.items()},
        )


@pytest.mark.parametrize(
    "phase,total", [("author", 1), ("review", 2), ("initial", 3), ("valid", 3)]
)
def test_scoped_controller_dispatches_only_admitted_parents_and_counts_attempts(phase, total):
    t, source, inv, _, _ = fixture()
    seen = []

    def fail():
        raise RuntimeError("Synthetic provider error")

    def author(request):
        if phase == "author":
            fail()
        return inv.model_dump(mode="json")

    def reviewer(request):
        if phase == "review":
            fail()
        return review_for(request.source_request, request.source_inventory, request).model_dump(
            mode="json"
        )

    def initial(request):
        seen.append(request)
        if phase == "initial":
            fail()
        return dict(
            declarations=[d.model_dump(mode="json") for d in request.declarations],
            rules=[r.model_dump(mode="json") for r in request.mandatory_rules],
            premise=Expr.boolean(True).model_dump(mode="json"),
            query=request.fixed_query.model_dump(mode="json"),
            outputs=["answer"],
            interpretation="Authored valid candidate.",
        )

    result = pilot.run_case(
        target=t,
        policy_text=source.policy_text,
        question="Question",
        scenario="Unknown",
        citation_catalog=[q.model_dump(mode="json") for q in source.citation_catalog],
        source_author=author,
        source_reviewer=reviewer,
        initial_dispatcher=initial,
    )
    assert result["calls"]["total"] == total and not result["release_authority"]
    if phase == "valid":
        assert result["status"] == "INITIAL_DISPATCHED" and len(seen) == 1
    else:
        assert result["status"] in {"SOURCE_ADMISSION_FAILED", "INITIAL_DISPATCH_FAILED"}


def test_policy_ambiguity_can_affect_multiple_stages_without_becoming_a_waiver():
    t, source, inv, _, _ = fixture(later=True)
    raw = inv.model_dump(mode="json")
    issue = gap("activation_vs_entry")
    issue["requirement_ids"] = ["availability", "show_ticket"]
    raw["gaps"] = [issue]
    inv = s.Inventory.model_validate(raw)
    request = s.make_review_request(source, inv)
    review = review_for(source, inv, request)
    ready = s.prepare_vocabulary(t, source, inv, request, review)
    assert {
        (x.program_id, x.stage) for x in ready.policy_gap_affected_scopes["activation_vs_entry"]
    } == {("offer", "acquisition"), ("offer", "use")}
    assert not ready.candidate_dispatch_authorized
    with pytest.raises(s.Error, match="source_gap"):
        s.admit_source(t, source, inv, request, review)
    raw = inv.model_dump(mode="json")
    raw["gaps"][0]["requirement_ids"].append("invented")
    with pytest.raises(ValueError, match="unknown affected requirement"):
        s.Inventory.model_validate(raw)


def test_old_v3_requests_cannot_be_reinterpreted_as_v31():
    raw = fixture()[1].model_dump(mode="json")
    raw["protocol"] = "source-formula-frontend-v3"
    raw["request_sha256"] = s.digest({k: v for k, v in raw.items() if k != "request_sha256"})
    with pytest.raises(ValueError):
        s.Discovery.model_validate(raw)
