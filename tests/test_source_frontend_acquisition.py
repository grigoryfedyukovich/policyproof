"""Executable synthetic contract controls, not live source/answer evaluation."""

import copy

import pytest
import z3
from app.compiler.z3_compiler import Z3Context, compile_expr
from app.dsl.ast import Expr
from app.translation import source_frontend_scoped as s
from test_source_frontend_scoped import review_for

from bench import source_frontend_scoped_pilot as pilot


def conjunction(*args):
    return Expr(op="and", args=args)


def acquisition_fixture(*, kind="feasible_acquisition", necessary_only=False, gap=False):
    policy = (
        "For this offer a visitor is eligible exactly when they are active military "
        "and request free admission for zero through five accompanying guests. "
        "Eligible visitors can obtain a ticket by requesting it onsite when walk-up "
        "tickets are available. Offer tickets require eligibility and availability. "
        "Holding and showing a ticket is required at entry."
    )
    target = s.TargetBinding(
        target_sha256="b" * 64,
        output_symbol_id="answer",
        output_description="Can I obtain an offer ticket?",
        query=Expr.ref("answer"),
        program_id="offer",
        stages=["eligibility", "acquisition"],
        question_kind=kind,
    )
    source = s.make_source_request(
        target,
        policy_text=policy,
        citation_catalog=[dict(citation_id="policy", start=0, end=len(policy), quote=policy)],
    )
    predicates = [
        dict(
            predicate_id=pid,
            symbol_id=pid,
            sort=sort,
            role="fact" if semantic == "observation" else "derived",
            semantic_kind=semantic,
            value_domain=domain,
            description=pid,
            source_quote_ids=["policy"],
        )
        for pid, sort, semantic, domain in [
            ("active", "Bool", "observation", "boolean"),
            ("guests", "Int", "observation", "nonnegative_integer"),
            ("available", "Bool", "observation", "boolean"),
            ("request_onsite", "Bool", "action", "boolean"),
            ("eligible", "Bool", "derived", "boolean"),
            ("can_obtain", "Bool", "derived", "boolean"),
            ("ticket_issued", "Bool", "result", "boolean"),
            ("has_ticket", "Bool", "observation", "boolean"),
        ]
    ]
    requirements = [
        dict(
            requirement_id=rid,
            kind="definition" if stage == "eligibility" else "prerequisite",
            scope=dict(program_id="offer", stage=stage),
            assertion=expr.model_dump(mode="json"),
            predicate_ids=sorted(s.v2.refs(expr)),
            source_quote_ids=["policy"],
            interpretation=rid,
        )
        for rid, stage, expr in [
            (
                "eligibility",
                "eligibility",
                Expr(
                    op="eq",
                    left=Expr.ref("eligible"),
                    right=conjunction(
                        Expr.ref("active"),
                        Expr(op="ge", left=Expr.ref("guests"), right=Expr.integer(0)),
                        Expr(op="le", left=Expr.ref("guests"), right=Expr.integer(5)),
                    ),
                ),
            ),
            ("availability", "acquisition", Expr.ref("available")),
            ("entry_ticket", "use", Expr.ref("has_ticket")),
        ]
    ]
    common = dict(
        scope=dict(program_id="offer", stage="acquisition"),
        eligibility_predicate_id="eligible",
        feasibility_predicate_id="can_obtain",
        result_predicate_id="ticket_issued",
        external_predicate_ids=["available"],
        requirement_ids=["eligibility", "availability"],
        source_quote_ids=["policy"],
        interpretation="Synthetic complete-plan control.",
    )
    relations = [
        dict(
            **common,
            relation_id="necessary",
            direction="necessary",
            condition=conjunction(Expr.ref("eligible"), Expr.ref("available")).model_dump(
                mode="json"
            ),
        )
    ]
    if not necessary_only:
        relations.append(
            dict(
                **common,
                relation_id="enable",
                direction="enables",
                action_predicate_ids=["request_onsite"],
                condition=conjunction(
                    Expr.ref("eligible"), Expr.ref("available"), Expr.ref("request_onsite")
                ).model_dump(mode="json"),
            )
        )
    gaps = (
        [
            dict(
                gap_id="unclear_sufficiency",
                owner="policy_semantics",
                scope=dict(program_id="offer", stage="acquisition"),
                kind="missing_rule",
                unresolved_rule="No sufficient route has been established.",
                acquisition_relation_ids=["necessary"],
                source_quote_ids=["policy"],
                reason="Synthetic unresolved source control.",
            )
        ]
        if gap
        else []
    )
    inv = s.Inventory.model_validate(
        dict(
            source_request_sha256=source.request_sha256,
            target_sha256=target.target_sha256,
            citation_catalog_sha256=source.citation_catalog_sha256,
            programs=[dict(program_id="offer", description="Offer", source_quote_ids=["policy"])],
            predicates=predicates,
            requirements=requirements,
            acquisition_relations=relations,
            gaps=gaps,
            fact_requests=[
                dict(
                    request_id="entry_state",
                    owner="scenario_fact",
                    scope=dict(program_id="offer", stage="use"),
                    predicate_ids=["has_ticket"],
                    requirement_ids=["entry_ticket"],
                    source_quote_ids=["policy"],
                    reason="Later use only.",
                )
            ],
            source_interpretation="Authored synthetic contract control.",
        )
    )
    request = s.make_review_request(source, inv)
    return target, source, inv, request, review_for(source, inv, request)


def initial_for(args, observations=None):
    t, source, inv, _, _ = args
    return s.make_initial_request(
        t,
        s.admit_source(*args),
        source,
        inventory=inv,
        question=t.output_description,
        scenario="Synthetic control",
        observations=observations,
    )


def candidate(initial, *, premise=None):
    return dict(
        declarations=[d.model_dump(mode="json") for d in initial.declarations],
        rules=[r.model_dump(mode="json") for r in initial.mandatory_rules],
        premise=(premise or Expr.boolean(True)).model_dump(mode="json"),
        query=initial.fixed_query.model_dump(mode="json"),
        outputs=["answer"],
        interpretation="Authored candidate control.",
    )


def solver_for(args):
    t, _, inv, _, _ = args
    constructors = {"Bool": z3.Bool, "Int": z3.Int, "Real": z3.Real}
    ctx = Z3Context(
        symbols={p.symbol_id: constructors[p.sort](p.symbol_id) for p in inv.predicates}, enums={}
    )
    ctx.symbols["answer"] = z3.Bool("answer")
    solver = z3.Solver()
    solver.add(*[compile_expr(r.assertion, ctx) for r in s.compile_mandatory_rules(t, inv)])
    # This synthetic source states an exact eligibility definition. It is not
    # an inferred converse/complement of the live SFMOMA alternatives.
    solver.add(compile_expr(inv.requirements[0].assertion, ctx))
    return solver, ctx


def classify(solver, query):
    assert solver.check() == z3.sat
    solver.push()
    solver.add(z3.Not(query))
    no = solver.check()
    solver.pop()
    solver.push()
    solver.add(query)
    yes = solver.check()
    solver.pop()
    return "yes" if no == z3.unsat else "no" if yes == z3.unsat else "unknown"


@pytest.mark.parametrize("count,expected", [(0, "yes"), (1, "yes"), (5, "yes"), (6, "no")])
def test_native_feasibility_count_boundaries(count, expected):
    args = acquisition_fixture()
    initial = initial_for(args, dict(guests=count, active=True, available=True))
    s.validate_initial_formula(initial, candidate(initial))
    solver, ctx = solver_for(args)
    solver.add(ctx.symbols["guests"] == count, ctx.symbols["active"], ctx.symbols["available"])
    assert classify(solver, ctx.symbols["answer"]) == expected


@pytest.mark.parametrize("availability,expected", [(False, "no"), (None, "unknown")])
def test_unavailable_and_unknown_are_distinct(availability, expected):
    solver, ctx = solver_for(acquisition_fixture())
    solver.add(ctx.symbols["active"], ctx.symbols["guests"] == 1)
    if availability is not None:
        solver.add(ctx.symbols["available"] == availability)
    assert classify(solver, ctx.symbols["answer"]) == expected


def test_unknown_availability_can_remain_unknown_while_answer_is_definite():
    solver, ctx = solver_for(acquisition_fixture())
    solver.add(ctx.symbols["active"], ctx.symbols["guests"] == 6)
    assert classify(solver, ctx.symbols["available"]) == "unknown"
    assert classify(solver, ctx.symbols["answer"]) == "no"


def test_feasibility_does_not_require_prior_possession_or_entail_issuance():
    args = acquisition_fixture()
    solver, ctx = solver_for(args)
    solver.add(
        ctx.symbols["active"],
        ctx.symbols["guests"] == 1,
        ctx.symbols["available"],
        z3.Not(ctx.symbols["has_ticket"]),
    )
    assert classify(solver, ctx.symbols["answer"]) == "yes"
    assert classify(solver, ctx.symbols["ticket_issued"]) == "unknown"
    rules = s.compile_mandatory_rules(args[0], args[2])
    assert "request_onsite" not in set().union(*(s.v2.refs(r.assertion) for r in rules))


def test_realized_target_is_not_answered_by_a_feasible_plan():
    solver, ctx = solver_for(acquisition_fixture(kind="realized_acquisition"))
    solver.add(ctx.symbols["active"], ctx.symbols["guests"] == 1, ctx.symbols["available"])
    assert classify(solver, ctx.symbols["can_obtain"]) == "yes"
    assert classify(solver, ctx.symbols["answer"]) == "unknown"


@pytest.mark.parametrize(
    "observations,code",
    [
        ({"guests": -1}, "observation_domain"),
        ({"guests": True}, "observation_type"),
        ({"available": 1}, "observation_type"),
        ({"guests": "1"}, "observation_type"),
        ({"request_onsite": True}, "observation_role"),
        ({"ticket_issued": True}, "observation_role"),
        ({"eligible": True}, "observation_role"),
        ({"missing": True}, "observation_role"),
    ],
)
def test_invalid_observations_cannot_reach_dispatch(observations, code):
    with pytest.raises(s.Error, match=code):
        initial_for(acquisition_fixture(), observations)


def test_negative_premise_is_rejected_before_policy_solving():
    initial = initial_for(acquisition_fixture())
    with pytest.raises(s.Error, match="observation_domain"):
        s.validate_initial_formula(
            initial,
            candidate(
                initial, premise=Expr(op="eq", left=Expr.ref("guests"), right=Expr.integer(-1))
            ),
        )


def test_source_rule_and_supplied_observations_cannot_be_dropped_or_changed():
    initial = initial_for(acquisition_fixture(), {"guests": 1})
    raw = candidate(initial)
    raw["rules"] = [r for r in raw["rules"] if r["rule_id"] != "sf_domain_guests"]
    with pytest.raises(s.Error, match="mandatory_rule"):
        s.validate_initial_formula(initial, raw)
    with pytest.raises(s.Error, match="observation_domain"):
        s.validate_initial_formula(
            initial,
            candidate(
                initial, premise=Expr(op="eq", left=Expr.ref("guests"), right=Expr.integer(2))
            ),
        )
    with pytest.raises(s.Error, match="observation_role"):
        s.validate_initial_formula(initial, candidate(initial, premise=Expr.ref("ticket_issued")))


def test_review_scope_is_derived_and_context_is_not_an_acquisition_input():
    args = acquisition_fixture()
    projection = args[3].scope_projection
    assert projection.contextual_requirement_ids == ("entry_ticket",)
    assert projection.contextual_fact_request_ids == ("entry_state",)
    assert projection.operative_fact_request_ids == ()
    assert s.prepare_vocabulary(*args).scope_projection == projection
    raw = args[3].model_dump(mode="json")
    raw["scope_projection"]["operative_fact_request_ids"] = ["entry_state"]
    raw["request_sha256"] = s.digest({k: v for k, v in raw.items() if k != "request_sha256"})
    with pytest.raises(ValueError, match="scope projection"):
        s.ReviewRequest.model_validate(raw)


def test_contextual_finding_is_still_blocking_without_suppression():
    t, source, inv, request, _ = acquisition_fixture()
    review = review_for(
        source,
        inv,
        request,
        [
            dict(
                finding_id="context_scope_dispute",
                kind="wrong_stage",
                requirement_ids=["entry_ticket"],
                source_quote_ids=["policy"],
                reason="Disputed contextual scope; retained verbatim.",
            )
        ],
    )
    with pytest.raises(s.Error, match="review_findings"):
        s.prepare_vocabulary(t, source, inv, request, review)


def test_necessary_only_does_not_become_a_sufficient_route_or_clear_a_gap():
    with pytest.raises(s.Error, match="unresolved sufficiency gap"):
        acquisition_fixture(necessary_only=True)
    args = acquisition_fixture(necessary_only=True, gap=True)
    ready = s.prepare_vocabulary(*args)
    assert ready.open_policy_gap_ids == ("unclear_sufficiency",)
    seen = []
    result = pilot.run_case(
        target=args[0],
        policy_text=args[1].policy_text,
        question="Can I obtain it?",
        scenario="Unknown",
        citation_catalog=[q.model_dump(mode="json") for q in args[1].citation_catalog],
        source_author=lambda req: args[2].model_dump(mode="json"),
        source_reviewer=lambda req: review_for(
            req.source_request, req.source_inventory, req
        ).model_dump(mode="json"),
        initial_dispatcher=seen.append,
    )
    assert result["status"] == "VOCABULARY_READY_SOURCE_PENDING" and not seen
    assert result["calls"]["total"] == 2


@pytest.mark.parametrize(
    "mutation",
    [
        "result_as_input",
        "action_as_observation",
        "necessary_action",
        "foreign_requirement",
        "use_requirement",
        "wrong_sort",
        "uncited",
        "unlinked",
    ],
)
def test_malformed_acquisition_contracts_fail_closed(mutation):
    t, source, inv, _, _ = acquisition_fixture()
    raw = inv.model_dump(mode="json")
    relation = raw["acquisition_relations"][1]
    if mutation == "result_as_input":
        relation["external_predicate_ids"] = ["ticket_issued"]
    if mutation == "action_as_observation":
        raw["predicates"][3]["role"] = "fact"
    if mutation == "necessary_action":
        relation["direction"] = "necessary"
    if mutation == "foreign_requirement":
        relation["requirement_ids"] = ["absent"]
    if mutation == "use_requirement":
        relation["requirement_ids"] = ["entry_ticket"]
    if mutation == "wrong_sort":
        relation["condition"] = Expr.integer(1).model_dump(mode="json")
    if mutation == "uncited":
        relation["source_quote_ids"] = ["absent"]
    if mutation == "unlinked":
        raw["acquisition_relations"] = []
    with pytest.raises(ValueError):
        s.make_review_request(source, s.Inventory.model_validate(raw))


def test_exhaustiveness_is_never_inferred_from_a_positive_route():
    args = acquisition_fixture()
    raw = args[2].model_dump(mode="json")
    raw["acquisition_relations"] = [
        r for r in raw["acquisition_relations"] if r["direction"] == "enables"
    ]
    inv = s.Inventory.model_validate(raw)
    altered = (*args[:2], inv, *args[3:])
    solver, ctx = solver_for(altered)
    solver.add(z3.Not(ctx.symbols["active"]), ctx.symbols["guests"] == 1, ctx.symbols["available"])
    assert classify(solver, ctx.symbols["answer"]) == "unknown"


def test_projection_eliminates_shared_actions_jointly_and_has_a_budget():
    condition = conjunction(Expr.ref("request"), Expr(op="not", arg=Expr.ref("request")))
    projected = s.existential_actions(condition, ("request",))
    solver = z3.Solver()
    solver.add(compile_expr(projected, Z3Context(symbols={}, enums={})))
    assert solver.check() == z3.unsat
    with pytest.raises(s.Error, match="action_budget"):
        s.existential_actions(Expr.boolean(True), tuple("abcdefg"))


def test_negative_count_stops_controller_before_initial_callback():
    t, source, inv, _, _ = acquisition_fixture()
    seen = []
    result = pilot.run_case(
        target=t,
        policy_text=source.policy_text,
        question=t.output_description,
        scenario="Explicit count",
        citation_catalog=[q.model_dump(mode="json") for q in source.citation_catalog],
        source_author=lambda req: inv.model_dump(mode="json"),
        source_reviewer=lambda req: review_for(
            req.source_request, req.source_inventory, req
        ).model_dump(mode="json"),
        observations={"guests": -1},
        initial_dispatcher=seen.append,
    )
    assert (
        result["status"] == "SOURCE_ADMISSION_FAILED"
        and result["error_code"] == "observation_domain"
    )
    assert result["calls"]["initial"] == 0 and not seen


def test_registered_preflight_binds_domains_relations_and_observations():
    args = acquisition_fixture()
    initial = initial_for(args, {"guests": 1})
    registration = s.make_registration(initial, s.canonical_bytes(initial))
    parents = dict(
        zip(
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
    )
    payloads = {k: s.canonical_bytes(v) for k, v in parents.items()}
    hashes = {k: s.v2.bytes_digest(v) for k, v in payloads.items()}
    assert (
        s.preflight_dispatch(target=args[0], payloads=payloads, expected_hashes=hashes)["status"]
        == "ready"
    )
    changed = initial.model_dump(mode="json")
    changed["mandatory_rules"] = []
    changed["request_sha256"] = s.digest(
        {k: v for k, v in changed.items() if k != "request_sha256"}
    )
    payloads["initial_request"] = s.canonical_bytes(changed)
    hashes["initial_request"] = s.v2.bytes_digest(payloads["initial_request"])
    with pytest.raises(s.Error, match="initial_binding"):
        s.preflight_dispatch(target=args[0], payloads=payloads, expected_hashes=hashes)


def test_v31_requests_are_rejected_instead_of_adapted():
    raw = acquisition_fixture()[1].model_dump(mode="json")
    raw["protocol"] = "source-formula-frontend-v3.1"
    raw["request_sha256"] = s.digest({k: v for k, v in raw.items() if k != "request_sha256"})
    with pytest.raises(ValueError):
        s.Discovery.model_validate(raw)


@pytest.mark.parametrize("bad_reply", ["not_an_object", "missing_mandatory", "negative_premise"])
def test_controller_collects_first_native_candidate_without_retry(bad_reply):
    t, source, inv, _, _ = acquisition_fixture()
    seen = []

    def initial(request):
        seen.append(request)
        if bad_reply == "not_an_object":
            return "invalid"
        raw = candidate(request)
        if bad_reply == "missing_mandatory":
            raw["rules"] = []
        else:
            raw["premise"] = Expr(
                op="lt", left=Expr.ref("guests"), right=Expr.integer(0)
            ).model_dump(mode="json")
        return raw

    result = pilot.run_case(
        target=t,
        policy_text=source.policy_text,
        question=t.output_description,
        scenario="Explicit count",
        citation_catalog=[q.model_dump(mode="json") for q in source.citation_catalog],
        source_author=lambda req: inv.model_dump(mode="json"),
        source_reviewer=lambda req: review_for(
            req.source_request, req.source_inventory, req
        ).model_dump(mode="json"),
        initial_dispatcher=initial,
    )
    assert result["status"] == "INITIAL_DISPATCH_FAILED" and result["phase"] == "initial_validation"
    assert result["calls"]["total"] == 3 and len(seen) == 1 and not result["release_authority"]


def test_later_use_observation_cannot_become_an_acquisition_input_by_relabeling():
    raw = acquisition_fixture()[2].model_dump(mode="json")
    relation = raw["acquisition_relations"][1]
    relation["external_predicate_ids"] = ["has_ticket"]
    relation["condition"] = conjunction(
        Expr.ref("eligible"), Expr.ref("has_ticket"), Expr.ref("request_onsite")
    ).model_dump(mode="json")
    with pytest.raises(ValueError, match="external acquisition observations"):
        s.Inventory.model_validate(raw)


def test_eligibility_cannot_be_an_unlinked_derived_input():
    raw = acquisition_fixture()[2].model_dump(mode="json")
    raw["acquisition_relations"][1]["requirement_ids"] = ["availability"]
    with pytest.raises(ValueError, match="linked eligibility assertion"):
        s.Inventory.model_validate(raw)


def test_unknown_observation_consistency_cannot_be_accepted(monkeypatch):
    initial = initial_for(acquisition_fixture())
    real_solver = z3.Solver

    def unknown_solver():
        solver = real_solver()
        monkeypatch.setattr(solver, "check", lambda: z3.unknown)
        return solver

    monkeypatch.setattr(z3, "Solver", unknown_solver)
    with pytest.raises(s.Error, match="observation_unknown"):
        s.validate_initial_formula(initial, candidate(initial))


def alternative_route_fixture():
    target, _, inv, _, _ = acquisition_fixture()
    policy = (
        "Route A eligibility is exactly active military with zero through five guests. "
        "Route B eligibility is exactly holding an alternative ID with zero through five guests. "
        "Either eligible route can obtain offer tickets by requesting them onsite when tickets are available. "
        "Offer tickets require availability. Holding a ticket is required later for entry."
    )
    source = s.make_source_request(
        target,
        policy_text=policy,
        citation_catalog=[dict(citation_id="policy", start=0, end=len(policy), quote=policy)],
    )
    raw = inv.model_dump(mode="json")
    raw["source_request_sha256"] = source.request_sha256
    raw["citation_catalog_sha256"] = source.citation_catalog_sha256
    raw["predicates"] += [
        dict(
            predicate_id=pid,
            symbol_id=pid,
            role=role,
            semantic_kind=semantic,
            sort="Bool",
            value_domain="boolean",
            description=pid,
            source_quote_ids=["policy"],
        )
        for pid, role, semantic in [
            ("alternative_id", "fact", "observation"),
            ("alternate_eligible", "derived", "derived"),
        ]
    ]
    raw["predicates"][4]["description"] = "Eligibility for source route A."
    definition = Expr(
        op="eq",
        left=Expr.ref("alternate_eligible"),
        right=conjunction(
            Expr.ref("alternative_id"),
            Expr(op="ge", left=Expr.ref("guests"), right=Expr.integer(0)),
            Expr(op="le", left=Expr.ref("guests"), right=Expr.integer(5)),
        ),
    )
    raw["requirements"].append(
        dict(
            requirement_id="alternate_eligibility",
            scope=dict(program_id="offer", stage="eligibility"),
            kind="definition",
            assertion=definition.model_dump(mode="json"),
            predicate_ids=sorted(s.v2.refs(definition)),
            source_quote_ids=["policy"],
            interpretation="Explicit synthetic route B definition.",
        )
    )
    raw["acquisition_relations"][0]["condition"] = Expr.ref("available").model_dump(mode="json")
    for existing, name in [
        (raw["acquisition_relations"][0], "alternate_necessary"),
        (raw["acquisition_relations"][1], "alternate_enable"),
    ]:
        relation = copy.deepcopy(existing)
        relation.update(
            relation_id=name,
            eligibility_predicate_id="alternate_eligible",
            requirement_ids=["alternate_eligibility", "availability"],
        )
        if relation["direction"] == "enables":
            relation["condition"] = conjunction(
                Expr.ref("alternate_eligible"), Expr.ref("available"), Expr.ref("request_onsite")
            ).model_dump(mode="json")
        raw["acquisition_relations"].append(relation)
    inv = s.Inventory.model_validate(raw)
    request = s.make_review_request(source, inv)
    return target, source, inv, request, review_for(source, inv, request)


@pytest.mark.parametrize(
    "active,alternate,available,expected",
    [
        (True, False, True, "yes"),
        (False, True, True, "yes"),
        (True, True, True, "yes"),
        (False, True, False, "no"),
        (False, True, None, "unknown"),
        (False, False, True, "unknown"),
    ],
)
def test_branch_local_eligibility_does_not_become_global_conjunction(
    active, alternate, available, expected
):
    args = alternative_route_fixture()
    s.admit_source(*args)
    initial = initial_for(args)
    s.validate_initial_formula(initial, candidate(initial))
    solver, ctx = solver_for(args)
    definition = next(
        r for r in args[2].requirements if r.requirement_id == "alternate_eligibility"
    )
    solver.add(
        compile_expr(definition.assertion, ctx),
        ctx.symbols["active"] == active,
        ctx.symbols["alternative_id"] == alternate,
        ctx.symbols["guests"] == 1,
    )
    if available is not None:
        solver.add(ctx.symbols["available"] == available)
    assert classify(solver, ctx.symbols["answer"]) == expected
    assert classify(solver, ctx.symbols["ticket_issued"]) == "unknown"


def test_route_local_eligibility_still_requires_common_acquisition_outcomes():
    raw = alternative_route_fixture()[2].model_dump(mode="json")
    extra = copy.deepcopy(next(p for p in raw["predicates"] if p["predicate_id"] == "can_obtain"))
    extra.update(predicate_id="different_outcome", symbol_id="different_outcome")
    raw["predicates"].append(extra)
    raw["acquisition_relations"][-1]["feasibility_predicate_id"] = "different_outcome"
    with pytest.raises(ValueError, match="same feasibility/result identities"):
        s.Inventory.model_validate(raw)


def test_necessary_condition_may_omit_eligibility_but_enabling_condition_may_not():
    args = alternative_route_fixture()
    assert args[2].acquisition_relations[0].condition == Expr.ref("available")
    raw = args[2].model_dump(mode="json")
    raw["acquisition_relations"][1]["condition"] = conjunction(
        Expr.ref("available"), Expr.ref("request_onsite")
    ).model_dump(mode="json")
    with pytest.raises(ValueError, match="enabling conditions also require eligibility"):
        s.Inventory.model_validate(raw)


def test_reserved_target_output_is_in_author_schema_and_rejected_before_review():
    target, source, inv, _, _ = acquisition_fixture()
    assert source.inventory_schema["$defs"]["Predicate"]["properties"]["symbol_id"]["not"] == {
        "const": target.output_symbol_id
    }
    raw = inv.model_dump(mode="json")
    next(p for p in raw["predicates"] if p["predicate_id"] == "can_obtain")["symbol_id"] = (
        target.output_symbol_id
    )
    inv = s.Inventory.model_validate(raw)
    seen = []
    result = pilot.run_case(
        target=target,
        policy_text=source.policy_text,
        question=target.output_description,
        scenario="Unknown",
        citation_catalog=[q.model_dump(mode="json") for q in source.citation_catalog],
        source_author=lambda request: inv.model_dump(mode="json"),
        source_reviewer=seen.append,
    )
    assert result["status"] == "SOURCE_ADMISSION_FAILED" and result["error_code"] == "role_binding"
    assert result["calls"]["total"] == 1 and result["calls"]["source_reference"] == 0 and not seen


def test_rehashed_discovery_cannot_remove_output_reservation():
    raw = acquisition_fixture()[1].model_dump(mode="json")
    del raw["inventory_schema"]["$defs"]["Predicate"]["properties"]["symbol_id"]["not"]
    raw["request_sha256"] = s.digest({k: v for k, v in raw.items() if k != "request_sha256"})
    with pytest.raises(ValueError, match="inventory schema changed"):
        s.Discovery.model_validate(raw)


def test_old_v32_requests_are_not_reinterpreted_as_v33():
    raw = acquisition_fixture()[1].model_dump(mode="json")
    raw["protocol"] = "source-formula-frontend-v3.2"
    raw["request_sha256"] = s.digest({k: v for k, v in raw.items() if k != "request_sha256"})
    with pytest.raises(ValueError):
        s.Discovery.model_validate(raw)
