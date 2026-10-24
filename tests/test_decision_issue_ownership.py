"""Source-scoped release and repair controls, independent of benchmark items."""

import json

import pytest
from app.dsl.ast import Expr
from app.refinement.controller import Budget, Reason
from app.translation.decision import (
    Citation,
    DecisionIssue,
    DecisionSymbol,
    Goal,
    InputCitation,
    Observation,
    PublicInput,
    ReferenceBinding,
    Situation,
    SourceGap,
    SourceRule,
    Theory,
    decide,
)
from app.translation.decision_refinement import (
    DecisionRefinement,
    Generation,
    Snapshot,
    generation_hash,
)
from app.translation.decision_service import request_for, validate_response


def cite(text, quote=None):
    quote = quote or text
    start = text.index(quote)
    return Citation(start=start, end=start + len(quote), quote=quote)


def symbol(name, kind="fact"):
    return DecisionSymbol(
        symbol_id=name, kind=kind, actor="visitor", object="archive", description=name
    )


def example():
    public = PublicInput(
        policy_text="Certified visitors may enter. A loading permit applies only to freight deliveries.",
        question="May I enter?",
        scenario="I am certified. I am not making a freight delivery.",
    )
    goal = Goal(
        symbols=(symbol("enter", "permission"),),
        query=Expr.ref("enter"),
        interpretation="Permission to enter.",
        question_evidence=(cite(public.question),),
    )
    policy = Theory(
        symbols=(symbol("certified"), symbol("freight")),
        rules=(
            SourceRule(
                rule_id="grant",
                relation="sufficient",
                condition=Expr.ref("certified"),
                head=Expr.ref("enter"),
                evidence=(cite(public.policy_text, "Certified visitors may enter."),),
                interpretation="Explicit grant.",
            ),
        ),
    )
    situation = Situation(
        observations=(
            Observation(
                assertion=Expr.ref("certified"),
                evidence=(cite(public.scenario, "I am certified."),),
                interpretation="Explicit certification.",
            ),
        )
    )
    return public, goal, policy, situation


def receipt(request, response):
    return {
        "request_sha256": request["request_sha256"],
        "model": "control",
        "provider": "fixture",
        "settings": None,
        "response": response.model_dump(mode="json"),
    }


def test_missing_fact_does_not_veto_an_independent_proof_or_create_a_fact():
    public, goal, policy, situation = example()
    diagnostic = DecisionIssue(
        issue_id="unknown_delivery",
        owner="scenario",
        kind="missing_fact",
        symbols=("freight",),
        reason="No delivery status mapped.",
    )
    situation = situation.model_copy(update={"diagnostics": (diagnostic,)})
    result = decide(public, goal, policy, situation)
    assert result["answer"] == "yes"
    assert result["issue_dispositions"][0]["disposition"] == "fact_left_to_logic"
    assert len(result["observations"]) == 1
    # The same missing-fact classification cannot supply a needed certificate.
    issue = diagnostic.model_copy(update={"symbols": ("certified",)})
    unknown = Situation(diagnostics=(issue,))
    assert decide(public, goal, policy, unknown)["answer"] == "abstain"


def test_missing_fact_cannot_name_a_normative_target_or_undeclared_symbol():
    public, goal, policy, situation = example()
    for sid in ("enter", "undeclared"):
        issue = DecisionIssue(
            issue_id="missing",
            owner="scenario",
            kind="missing_fact",
            symbols=(sid,),
            reason="Missing input.",
        )
        with pytest.raises(ValueError):
            decide(public, goal, policy, situation.model_copy(update={"diagnostics": (issue,)}))


def test_unresolved_semantics_stays_blocking_and_legacy_strings_are_preserved():
    public, goal, policy, situation = example()
    issue = DecisionIssue(
        issue_id="meaning",
        owner="goal",
        kind="unresolved_reference",
        reason="Unresolved action.",
        evidence=(InputCitation(source="question", **cite(public.question).model_dump()),),
    )
    assert (
        decide(public, goal.model_copy(update={"diagnostics": (issue,)}), policy, situation)[
            "answer"
        ]
        == "abstain"
    )
    assert (
        decide(
            public,
            goal,
            policy,
            situation.model_copy(update={"issues": ("Historical unresolved issue.",)}),
        )["answer"]
        == "abstain"
    )
    with pytest.raises(ValueError):
        validate_response(
            "scenario",
            public,
            situation.model_copy(update={"issues": ("New string issue",)}).model_dump(mode="json"),
            goal,
            policy,
        )


def test_issues_cannot_cross_phase_sources_or_claim_another_owner():
    public, goal, policy, situation = example()
    issue = DecisionIssue(
        issue_id="bad",
        owner="scenario",
        kind="ambiguous_observation",
        reason="Ambiguous observation.",
        evidence=(InputCitation(source="policy_text", **cite(public.policy_text).model_dump()),),
    )
    with pytest.raises(ValueError, match="boundaries"):
        decide(public, goal, policy, situation.model_copy(update={"diagnostics": (issue,)}))
    with pytest.raises(ValueError, match="different phase"):
        decide(public, goal.model_copy(update={"diagnostics": (issue,)}), policy, situation)


def scoped_gap(public):
    return SourceGap(
        evidence=cite(public.policy_text, "A loading permit applies only to freight deliveries."),
        reason="The loading permit procedure is unsupported.",
        affects_query=True,
        applies_when=Expr.ref("freight"),
        scope_evidence=(cite(public.policy_text, "only to freight deliveries"),),
    )


def test_gap_scope_is_excluded_only_by_an_explicit_observed_refutation():
    public, goal, policy, situation = example()
    policy = policy.model_copy(update={"gaps": (scoped_gap(public),)})
    assert decide(public, goal, policy, situation)["answer"] == "abstain"
    observed = Observation(
        assertion=Expr(op="not", arg=Expr.ref("freight")),
        evidence=(cite(public.scenario, "I am not making a freight delivery."),),
        interpretation="Explicit exclusion.",
    )
    result = decide(
        public,
        goal,
        policy,
        situation.model_copy(update={"observations": (*situation.observations, observed)}),
    )
    assert result["answer"] == "yes"
    assert result["gap_dispositions"][0]["scope_verification"]["finding"] == "VALID"


def test_policy_rules_cannot_exclude_their_own_unsupported_scope():
    public, goal, policy, situation = example()
    invented = policy.rules[0].model_copy(
        update={
            "rule_id": "invented_scope",
            "condition": Expr.boolean(True),
            "head": Expr(op="not", arg=Expr.ref("freight")),
        }
    )
    policy = policy.model_copy(
        update={"gaps": (scoped_gap(public),), "rules": (*policy.rules, invented)}
    )
    assert decide(public, goal, policy, situation)["answer"] == "abstain"
    for condition in (Expr.boolean(False), Expr.ref("enter")):
        bad = policy.model_copy(
            update={"gaps": (scoped_gap(public).model_copy(update={"applies_when": condition}),)}
        )
        with pytest.raises(ValueError, match="factual symbols"):
            decide(public, goal, bad, situation)


def test_unknown_or_inconsistent_scope_does_not_release_a_negative_proof():
    public, goal, policy, situation = example()
    negative = policy.rules[0].model_copy(update={"head": Expr(op="not", arg=Expr.ref("enter"))})
    policy = policy.model_copy(update={"rules": (negative,), "gaps": (scoped_gap(public),)})
    assert decide(public, goal, policy, situation)["answer"] == "abstain"
    observations = tuple(
        Observation(assertion=x, evidence=(cite(public.scenario),), interpretation="Control.")
        for x in (Expr.ref("freight"), Expr(op="not", arg=Expr.ref("freight")))
    )
    assert (
        decide(
            public, goal, policy, Situation(observations=(*situation.observations, *observations))
        )["answer"]
        == "abstain"
    )


def test_context_binding_is_cited_and_does_not_assert_a_scenario_conclusion():
    public, goal, policy, situation = example()
    public = public.model_copy(
        update={"question": "May she enter?", "scenario": "Ada is the visitor. She is certified."}
    )
    binding = ReferenceBinding(
        mention=cite(public.question, "she"),
        referent="Ada",
        evidence=(
            InputCitation(
                source="scenario", **cite(public.scenario, "Ada is the visitor.").model_dump()
            ),
        ),
    )
    goal = goal.model_copy(
        update={"question_evidence": (cite(public.question),), "bindings": (binding,)}
    )
    validate_response("goal", public, goal.model_dump(mode="json"))
    request = request_for("goal", public)
    assert request["payload"]["scenario"] == public.scenario
    policy_payload = request_for("policy", public, goal)["payload"]
    assert "scenario" not in policy_payload and "bindings" not in policy_payload["goal"]
    assert "Ada is the visitor." not in json.dumps(policy_payload)
    assert set(request_for("scenario", public, goal, policy)["payload"]) == {"scenario", "symbols"}
    stale = binding.model_copy(update={"mention": cite(public.question, "enter")})
    # Exact citations are checked; they do not certify the English referent.
    broken = stale.model_copy(update={"mention": Citation(start=0, end=1, quote="absent")})
    with pytest.raises(ValueError, match="citation"):
        decide(public, goal.model_copy(update={"bindings": (broken,)}), policy, Situation())


def test_unconnected_target_is_diagnostic_not_an_automatic_bridge():
    public, goal, policy, situation = example()
    other = symbol("different_act", "permission")
    policy = policy.model_copy(
        update={
            "symbols": (*policy.symbols, other),
            "rules": (policy.rules[0].model_copy(update={"head": Expr.ref("different_act")}),),
        }
    )
    result = decide(public, goal, policy, situation)
    assert result["query_coverage"]["entire_nonfactual_query_unconnected"]
    assert result["answer"] == "abstain"


def session():
    public, goal, policy, situation = example()
    situation = situation.model_copy(update={"issues": ("Historical missing delivery detail.",)})
    return DecisionRefinement.start(
        public, Generation(goal=goal, policy=policy, scenario=situation)
    )


def test_scenario_owned_repair_can_resolve_a_warning_without_inventing_a_fact():
    run = session()
    req = run.next_request()
    assert req["phase"] == "scenario"
    assert "question" not in req["payload"] and "policy_text" not in req["payload"]
    old = run.snapshot.generation
    typed = old.scenario.model_copy(
        update={
            "issues": (),
            "diagnostics": (
                DecisionIssue(
                    issue_id="delivery",
                    owner="scenario",
                    kind="missing_fact",
                    symbols=("freight",),
                    reason="Unknown delivery detail.",
                ),
            ),
        }
    )
    assert run.submit(receipt(req, typed)) == "accepted"
    assert run.result()["answer"] == "yes"
    assert run.next_request() is None
    assert run.snapshot.controller.stop_reason == Reason.VERIFIED
    assert len(run.snapshot.history) == 2
    assert run.snapshot.history[0] == old


def test_policy_repair_has_no_scenario_or_answer_and_commits_after_dependency_rebuild():
    run = session()
    old = run.snapshot.generation
    disconnected = old.policy.model_copy(update={"rules": ()})
    run = DecisionRefinement.start(
        run.snapshot.public, old.model_copy(update={"policy": disconnected})
    )
    req = run.next_request()
    assert req["phase"] == "policy"
    assert not {"scenario", "answer", "finding", "gold"} & req["payload"].keys()
    before = generation_hash(run.snapshot.generation)
    assert run.submit(receipt(req, old.policy)) == "rebuilding_dependencies"
    assert generation_hash(run.snapshot.generation) == before
    # Restart in the middle of the dependency rebuild.
    run = DecisionRefinement(Snapshot.model_validate_json(run.snapshot.model_dump_json()))
    dependency = run.next_request()
    assert dependency["phase"] == "scenario"
    assert "previous_response" not in dependency["payload"]
    assert (
        run.submit(receipt(dependency, old.scenario.model_copy(update={"issues": ()})))
        == "accepted"
    )
    assert len(run.snapshot.controller.requests) == 1
    with pytest.raises(ValueError, match="current source repair"):
        run.submit(receipt(req, old.policy))


def test_goal_repair_precedes_policy_and_rebuilds_both_dependents():
    run = session()
    g = run.snapshot.generation
    broken = g.goal.model_copy(update={"issues": ("Historical unclear pronoun.",)})
    run = DecisionRefinement.start(run.snapshot.public, g.model_copy(update={"goal": broken}))
    req = run.next_request()
    assert req["phase"] == "goal"
    assert run.submit(receipt(req, g.goal)) == "rebuilding_dependencies"
    req = run.next_request()
    assert req["phase"] == "policy"
    assert run.submit(receipt(req, g.policy)) == "rebuilding_dependencies"
    req = run.next_request()
    assert req["phase"] == "scenario"
    assert run.submit(receipt(req, g.scenario.model_copy(update={"issues": ()}))) == "accepted"
    assert len(run.snapshot.controller.requests) == 1


def test_normalized_noop_stops_before_rebuilding_and_budget_is_finite():
    run = session()
    g = run.snapshot.generation
    policy = g.policy.model_copy(
        update={
            "rules": (),
            "gaps": (
                SourceGap(
                    evidence=cite(run.snapshot.public.policy_text),
                    reason="Unsupported source clause.",
                    affects_query=True,
                ),
            ),
        }
    )
    run = DecisionRefinement.start(run.snapshot.public, g.model_copy(update={"policy": policy}))
    req = run.next_request()
    unchanged = policy.model_copy(
        update={
            "gaps": (
                policy.gaps[0].model_copy(update={"reason": "Same issue, different explanation."}),
            )
        }
    )
    assert run.submit(receipt(req, unchanged)) == "no_progress"
    assert run.next_request() is None
    assert run.snapshot.controller.stop_reason == Reason.NO_PROGRESS
    limited = DecisionRefinement.start(run.snapshot.public, g, Budget(total=0))
    assert limited.next_request() is None
    assert limited.snapshot.controller.stop_reason == Reason.EXHAUSTED


def test_bad_candidate_is_rejected_without_changing_base_or_history():
    run = session()
    before = run.snapshot.generation
    req = run.next_request()
    normative = Situation(
        observations=(
            Observation(
                assertion=Expr.ref("enter"),
                evidence=(cite(run.snapshot.public.scenario),),
                interpretation="Invented conclusion.",
            ),
        )
    )
    with pytest.raises(ValueError, match="not policy conclusions"):
        run.submit(receipt(req, normative))
    assert run.snapshot.generation == before
    assert run.snapshot.history == (before,)
    assert run.snapshot.controller.stop_reason == Reason.REJECTED


def test_genuine_missing_information_stops_without_a_policy_retry():
    public, goal, policy, _ = example()
    missing = Situation(
        diagnostics=(
            DecisionIssue(
                issue_id="certificate",
                owner="scenario",
                kind="missing_fact",
                symbols=("certified",),
                reason="Certificate status not supplied.",
            ),
        )
    )
    run = DecisionRefinement.start(public, Generation(goal=goal, policy=policy, scenario=missing))
    assert run.next_request() is None
    assert run.snapshot.controller.stop_reason == Reason.UNKNOWN_INFORMATION
    assert not run.snapshot.controller.requests


def test_inconsistent_candidate_is_rejected_before_atomic_promotion():
    run = session()
    original = run.snapshot.generation
    request = run.next_request()
    observation = original.scenario.observations[0]
    contradictory = Situation(
        observations=(
            observation,
            observation.model_copy(update={"assertion": Expr(op="not", arg=Expr.ref("certified"))}),
        )
    )
    with pytest.raises(ValueError, match="consistency"):
        run.submit(receipt(request, contradictory))
    assert run.snapshot.generation == original
    assert len(run.snapshot.history) == 1
    assert run.snapshot.controller.stop_reason == Reason.REJECTED


def test_cycle_cannot_restore_a_previously_seen_release_generation():
    public, goal, policy, situation = example()
    evidence = InputCitation(source="scenario", **cite(public.scenario).model_dump())
    initial = DecisionIssue(
        issue_id="unclear",
        owner="scenario",
        kind="unsupported_semantics",
        symbols=("certified",),
        evidence=(evidence,),
        reason="Unresolved interpretation.",
    )
    situation = situation.model_copy(update={"diagnostics": (initial,)})
    run = DecisionRefinement.start(public, Generation(goal=goal, policy=policy, scenario=situation))
    request = run.next_request()
    different = situation.model_copy(
        update={"diagnostics": (initial.model_copy(update={"symbols": ("freight",)}),)}
    )
    run.submit(receipt(request, different))
    request = run.next_request()
    from app.refinement.controller import RefinementStopped

    with pytest.raises(RefinementStopped):
        run.submit(receipt(request, situation))
    assert run.snapshot.controller.stop_reason == Reason.CYCLE
    assert run.snapshot.generation.scenario == different
    assert len(run.snapshot.history) == 2


def test_explicit_negative_duty_survives_an_unrelated_missing_fact():
    public, goal, policy, situation = example()
    goal = goal.model_copy(update={"symbols": (symbol("enter", "obligation"),)})
    policy = policy.model_copy(
        update={
            "rules": (
                policy.rules[0].model_copy(update={"head": Expr(op="not", arg=Expr.ref("enter"))}),
            )
        }
    )
    missing = DecisionIssue(
        issue_id="freight_status",
        owner="scenario",
        kind="missing_fact",
        symbols=("freight",),
        reason="Freight status not mapped.",
    )
    result = decide(public, goal, policy, situation.model_copy(update={"diagnostics": (missing,)}))
    assert result["answer"] == "no"
    assert result["verification"]["finding"] == "INVALID"


def test_pending_focus_cannot_be_rewritten_under_an_existing_owner_request():
    run = session()
    run.next_request()
    raw = run.snapshot.model_dump(mode="json")
    raw["candidate"]["focus"]["legacy_issues"] = ["A different unissued defect"]
    with pytest.raises(ValueError, match="current owner request"):
        Snapshot.model_validate(raw)
    run.snapshot.candidate.focus["legacy_issues"] = ["Changed in memory"]
    with pytest.raises(ValueError, match="current owner request"):
        run.next_request()


def test_partial_composite_target_routes_only_when_the_missing_component_matters():
    public, goal, policy, situation = example()
    public = public.model_copy(update={"question": "May I enter and borrow?"})
    goal = goal.model_copy(
        update={
            "symbols": (*goal.symbols, symbol("borrow", "permission")),
            "query": Expr(op="and", args=(Expr.ref("enter"), Expr.ref("borrow"))),
            "question_evidence": (cite(public.question),),
            "interpretation": "Permission for both acts.",
        }
    )
    run = DecisionRefinement.start(public, Generation(goal=goal, policy=policy, scenario=situation))
    assert run.result()["query_coverage"]["unconnected_nonfactual_symbols"] == ["borrow"]
    assert run.next_request()["phase"] == "policy"
    # A proved negative conjunct settles AND without the other component.
    policy = policy.model_copy(
        update={
            "rules": (
                policy.rules[0].model_copy(update={"head": Expr(op="not", arg=Expr.ref("enter"))}),
            )
        }
    )
    run = DecisionRefinement.start(public, Generation(goal=goal, policy=policy, scenario=situation))
    assert run.result()["answer"] == "no"
    assert run.next_request() is None
    assert run.snapshot.controller.stop_reason == Reason.VERIFIED
