"""Finite typed planning, deterministic binding compilation and primitive grounding."""

from __future__ import annotations

import sys

from app.translation import construct_service, obligation_service
from app.translation.clause_plan_compiler import compile_plan as compile_plan
from app.translation.clause_plan_models import ClausePlan, PlanSituation
from app.translation.condition_sources import project_source_answers, units_from_contents
from app.translation.construct_compiler import lower_constructs
from app.translation.decision import fingerprint, refs
from app.translation.obligation_compiler import validate_catalog

PROTOCOL = "clause-plans-v1"
BUDGETS = {"source_repair": 1, "plan_repair": 1}
ITEM_PHASE = "clause_plan"
REPAIR_PHASE = "plan_repair"
TRACE_KEY = "clause_plans"
PROPOSAL_HASH = "plan_sha256"
source_request = obligation_service.source_request
run_document = obligation_service.run_document
validate_envelope = obligation_service.validate_envelope
empty_grounding = obligation_service.empty_grounding
Pending = obligation_service.Pending

PLAN_PROMPT = (
    construct_service.route_service.COMMON
    + """
Interpret source clauses for the exact question. Return a typed clause plan,
not routes, executable owner/guard IDs, force, polarity, inventories or an answer.
Code derives these from the immutable source catalog. reference_context resolves
question referents only; it is not policy meaning, a guard or an observation.
Bind goal to the exact actor/action/object/decision facet and answer_mode.
Diagnostics inside goal always use owner=goal, never clause_plan. Policy problems
use typed unsupported clause meanings, not a different phase's diagnostics.

Account for every source clause exactly once. Select operative clauses as
decision with target_symbol_id and a factual when expression (literal true only
for source-unconditional clauses). Qualifiers are not independent grants.
Procedure cannot certify eligibility/approval/award; discretion is not a definite
grant. No known affirmative grant does not imply No. Preserve every alternative.

Use condition for necessary/condition/scope/exception meanings. Code attaches
the full transitive governance closure. A qualifier need not independently answer
the question to govern it. Only a standalone necessary clause without governance
edges names target_symbol_id; other governors inherit their targets.
applies_when scopes a necessary constraint. Put a route qualifier's complete
factual scope in its assertion, using explicit Boolean AND/OR/NOT expressions.
For a qualifier of another qualifier, write its Boolean composition explicitly
in the parent's assertion or necessary applies_when. For example, an exception
to a necessary constraint belongs in that constraint's applicability expression;
it is not an exception to the whole grant. Every nested governing predicate must
occur in that parent expression. Code binds these subexpressions and never
flattens nested scopes/exemptions into independent route conditions.

Temporal antecedents need event/reference anchors matching their primitive cards.
A result/effect is not an eligibility prerequisite; use unsupported_effect when
the effect cannot be represented. Only global acyclic factual equivalences use
definition. One-way/scoped definitions need a specific unsupported meaning.
Only a source-exhaustive clause uses exhaustive; code derives its covered routes
and signed target from source governance. Do not add exhaustive closure.

Declare primitive predicates once: factual symbols, observation subject/property
and question, sort/unit, exact source unit IDs and any temporal anchor. Computed
classifications use definitions, not compound observation cards. Decision/query
heads are outputs, never observations. Do not invent event dates or conversions.

Excluded operative clauses need actor/action/object/decision_facet/scope boundaries,
not generic background labels. Unsupported meanings identify a specific operator,
scope, effect, target, force, definition or catalog defect. One excerpt's inability
to independently decide is not such a defect. source_absence, if asserted, reviews
ALL catalog clause IDs and applicability dispositions. Interpretation and source
relevance remain model proposals, not semantic certificates. Never use labels.
"""
)
SCENARIO_PROMPT = (
    construct_service.SCENARIO_PROMPT
    + """
This phase-specific schema permits only scenario-owned missing_fact,
ambiguous_observation and unsupported_semantics diagnostics. unresolved_reference
belongs to goal and is not accepted here. Use only the supplied primitive cards
and observation_context. Unknown event/time anchors stay unknown; do not invent
calendar conversions, missing reports or factual truth values.
"""
)


def schema_for(phase):
    if phase in {"source_obligations", "source_repair"}:
        return obligation_service.schema_for(phase)
    if phase in {ITEM_PHASE, REPAIR_PHASE}:
        return ClausePlan
    if phase == "scenario":
        return PlanSituation
    raise ValueError("unknown clause-plan phase: " + phase)


def request(phase, payload, prompt):
    frame = {
        "protocol": PROTOCOL,
        "phase": phase,
        "prompt": prompt,
        "payload": payload,
        "schema": schema_for(phase).model_json_schema(),
    }
    return {**frame, "request_sha256": fingerprint(frame)}


def item_request(public, catalog, *, answer_mode="conditional"):
    original = obligation_service.assembly_request(public, catalog, answer_mode=answer_mode)
    return request(ITEM_PHASE, original["payload"], PLAN_PROMPT)


def repair_request(frame, previous, error):
    if frame["phase"] == "source_obligations":
        return obligation_service._repair(frame, previous, error)
    if frame["phase"] != ITEM_PHASE:
        raise ValueError("only one structural plan repair is permitted")
    return request(
        REPAIR_PHASE,
        {
            **frame["payload"],
            "previous_proposal": previous,
            "structural_diagnostics": {"owner": ITEM_PHASE, "valid": False, "reason": str(error)},
        },
        frame["prompt"] + obligation_service.REPAIR_PROMPT,
    )


def scenario_request(public, goal, policy, plan, *, answer_mode="conditional"):
    original = construct_service.request_for(
        "scenario", public, goal, policy, answer_mode=answer_mode, output_symbols=refs(goal.query)
    )
    predicates = {p.symbol.symbol_id: p for p in plan.predicates}
    facts = []
    for card in original["payload"]["facts"]:
        p = predicates[card["symbol_id"]]
        facts.append(
            {
                **card,
                "observation_context": {
                    "subject": p.subject,
                    "property": p.property,
                    "temporal_anchor": p.temporal_anchor.model_dump(mode="json")
                    if p.temporal_anchor
                    else None,
                },
            }
        )
    return request("scenario", {"scenario": public.scenario, "facts": facts}, SCENARIO_PROMPT)


def run_item(
    public,
    catalog,
    take,
    *,
    scenario_seed=None,
    answer_mode="conditional",
    projection_units=None,
    engine=None,
):
    adapter = engine or sys.modules[__name__]
    events = []
    automatic = None
    owner = "source"
    trace = {"protocol": adapter.PROTOCOL, "budgets": adapter.BUDGETS, "events": events}

    def finish(result):
        return {**result, adapter.TRACE_KEY: {**trace, "automatic_grounding": automatic}}

    def stop(code, reason):
        return finish(
            {
                "status": "completed",
                "answer": "abstain",
                "stop_code": code,
                "reason": reason,
                "repair_plan": {
                    "owner": adapter.stop_owner(code)
                    if hasattr(adapter, "stop_owner")
                    else "source",
                    "action": "stop_missing_support"
                    if code == "source_support_stop"
                    else "resolve_source_obligation",
                },
                "source_projection": {
                    "answers": [],
                    "complete": True,
                    "groups": [],
                    "unmapped": [],
                },
            }
        )

    try:
        catalog = (
            adapter.validate_item_source(public, catalog)
            if hasattr(adapter, "validate_item_source")
            else validate_catalog(public.policy_text, catalog)
        )
        owner = adapter.ITEM_PHASE
        frame = adapter.item_request(public, catalog, answer_mode=answer_mode)
        raw = obligation_service._obtain(take, frame, events)
        try:
            plan, goal, policy = adapter.compile_plan(public, catalog, raw, answer_mode=answer_mode)
        except ValueError as error:
            repaired = obligation_service._obtain(
                take, adapter.repair_request(frame, raw, error), events
            )
            if fingerprint(raw) == fingerprint(repaired):
                raise ValueError(
                    "no progress: plan repair repeated the invalid proposal"
                ) from error
            plan, goal, policy = adapter.compile_plan(
                public, catalog, repaired, answer_mode=answer_mode
            )
        outputs = refs(goal.query)
        trace.update(
            catalog_sha256=fingerprint(catalog["catalog"] if engine else catalog),
            compiled_policy_sha256=fingerprint(policy),
            source_clauses=len(catalog["catalog"]["clauses"] if engine else catalog.clauses),
            derived_inventory_units=sum(len(u.unit_ids) for u in policy.units),
        )
        trace[adapter.PROPOSAL_HASH] = fingerprint(plan)
        if hasattr(adapter, "compilation_trace"):
            trace.update(adapter.compilation_trace(public, catalog, plan, answer_mode=answer_mode))
            if trace["dependency_slice"]["unresolved_source_targets"]:
                return stop(
                    "unresolved_source_relevance",
                    "Uncertain source-target relevance blocks a definite answer.",
                )
        if any(g.affects_query and g.applies_when is None for g in policy.gaps):
            return stop(
                "unconditional_source_gap",
                "A selected source meaning has a specific unsupported interpretation.",
            )
        if (
            not policy.routes
            and not policy.requirements
            or "dependency_slice" in trace
            and not trace["dependency_slice"]["query_has_source_support"]
        ):
            return stop(
                "source_support_stop",
                getattr(
                    adapter,
                    "SUPPORT_STOP_REASON",
                    "The complete plan selected no executable source route or necessary constraint for this question.",
                ),
            )
        preflight = construct_service.support_preflight(
            public, goal, policy, output_symbols=outputs
        )
        if not preflight["ready_for_scenario"]:
            return finish(
                {
                    **construct_service.review_result(preflight, []),
                    "status": "completed",
                    "stop_code": "source_support_stop",
                    "source_projection": {
                        "answers": [],
                        "complete": True,
                        "groups": [],
                        "unmapped": [],
                    },
                }
            )
        owner = "scenario"
        frame = (
            adapter.scenario_request(
                public, goal, policy, plan, answer_mode=answer_mode, document=catalog
            )
            if engine
            else adapter.scenario_request(public, goal, policy, plan, answer_mode=answer_mode)
        )
        receipt = None
        if not frame["payload"]["facts"]:
            receipt = empty_grounding(frame)
            automatic = {"request": frame, "receipt": receipt}
            origin = "deterministic_empty_vocabulary"
        elif scenario_seed and scenario_seed["request"] == frame:
            receipt, origin = scenario_seed["receipt"], "identical_parent_request"
        if receipt is None:
            raw = obligation_service._obtain(take, frame, events)
        else:
            validate_envelope(frame, receipt)
            events.append(
                {
                    "phase": "scenario",
                    "origin": origin,
                    "request_sha256": frame["request_sha256"],
                    "receipt_sha256": fingerprint(receipt),
                    "provider": receipt["provider"],
                    "model": receipt["model"],
                }
            )
            raw = receipt["response"]
        scenario = PlanSituation.model_validate(raw)
        if hasattr(adapter, "validate_scenario"):
            adapter.validate_scenario(frame, raw)
        scenario = construct_service.validate_response(
            "scenario",
            public,
            scenario.model_dump(mode="json"),
            goal,
            policy,
            answer_mode=answer_mode,
            output_symbols=outputs,
        )
        result = construct_service.decide_routes(
            public, goal, policy, scenario, output_symbols=outputs
        )
        lowered = lower_constructs(public, goal, policy, output_symbols=outputs)
        projection = (
            project_source_answers(
                public,
                goal,
                lowered.theory,
                scenario,
                result,
                projection_units
                if projection_units is not None
                else units_from_contents(public.policy_text.split("\n")),
            )
            if result.get("answer") in {"yes", "no", "conditional"}
            else {"answers": [], "complete": True, "groups": [], "unmapped": []}
        )
        return finish(
            {
                **result,
                "status": "completed",
                "protocol": adapter.PROTOCOL,
                "source_projection": projection,
            }
        )
    except Pending as pending:
        return finish(
            {
                "status": "pending",
                "phase": pending.frame["phase"],
                "request_sha256": pending.frame["request_sha256"],
            }
        )
    except (ValueError, KeyError) as error:
        if hasattr(error, "report"):
            trace["preflight"] = error.report
        return finish(
            {
                "status": "error",
                "answer": "abstain",
                "reason": str(error),
                "repair_plan": {"owner": owner, "action": "stop_invalid_attempt"},
            }
        )


def run_live(
    public, provider, *, answer_mode="conditional", source_cache=None, max_output_tokens=24000
):
    return obligation_service.run_live(
        public,
        provider,
        answer_mode=answer_mode,
        source_cache=source_cache,
        max_output_tokens=max_output_tokens,
        engine=sys.modules[__name__],
    )
