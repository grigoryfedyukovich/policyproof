"""Source inventory pipeline; primitive grounding and existing kernel proofs."""

from __future__ import annotations

from copy import deepcopy

from app.translation import route_service
from app.translation.conditional_answers import decide_routes as _decide
from app.translation.conditional_answers import support_preflight as _preflight
from app.translation.construct_compiler import lower_constructs, semantic_hash, source_units
from app.translation.construct_models import ConstructTheory
from app.translation.decision import build_claim, fingerprint, refs
from app.translation.route_compiler import compile_routes
from app.translation.route_models import RouteGoal

PROTOCOL = "source-constructs-v2"
SCHEMAS = {"goal": RouteGoal, "policy": ConstructTheory, "scenario": route_service.RouteSituation}
POLICY_PROMPT = (
    route_service.PROMPTS["policy"]
    + """
Return the complete construct contract. Dispose EVERY supplied source unit exactly
once in unit_ids: structured with typed bindings, irrelevant with a reason, or unsupported
with a named gap. Group irrelevant unit_ids sharing the same reason in one
disposition rather than repeating a reason for every line. Bind every executable construct and every unit its evidence
touches. Binding kinds must match the executable relation and owner exactly.
Use typed owner_id paths: route:ID, requirement:ID, coverage:ID, definition:ID,
fact:SYMBOL_ID, gap:ID, diagnostic:ID. Route prerequisites/scope/exceptions bind
condition_id as well as owner_id. Necessary requirements bind kind=necessary;
applies_when guards
bind kind=scope. Positive sufficient routes bind sufficient, negative grants bind
negative, discretionary routes bind discretionary. Coverage binds exhaustive.
Fact cards bind fact + symbol_id; definitions bind definition + definition_id;
named gaps bind gap + gap_id. Do not fill arrays merely to meet a count.

Declare one fact card for each factual INPUT symbol. Exclude output heads defined
by source routes/requirements/coverage even when their proposition kind is fact.
Primitive facts are separately
observable properties with a clear observation_question, sort and explicit unit.
Put compound AND/OR/NOT tests in the expression tree, not inside descriptions
such as 'meets all applicable requirements'. Represent source-defined factual
classifications with derived cards and acyclic definitions over primitive facts.
Only explicit GLOBAL equivalences are supported as definitions; one-way or scoped
definitions require an explicit supported route formulation or unsupported gap.
Never derive a factual input from a decision/query head. The grounder observes
primitive facts only. Unknown values stay unknown. A proposed action is not an
executed action; do not smuggle hypothetical assumptions into observations.

Definition evidence is inherited by every guard that expands it. Account for
all its headings in each affected route/requirement's heading_scope. Global
definitions can have descriptive headings only. No source-coverage or citation
check certifies that your English interpretation is correct.
"""
)
SCENARIO_PROMPT = (
    route_service.PROMPTS["scenario"]
    + """
The supplied facts are primitive observation cards. Answer their factual
observation_question using only the scenario, retaining unknowns. Source-defined
classifications are computed by the compiler and are not observation targets.
Never infer that a planned act already occurred. Your observation and diagnostic
symbol IDs must be among these supplied primitive cards.
"""
)


def _align(public, value, source):
    raw = deepcopy(value.model_dump(mode="json"))

    def visit(node):
        if isinstance(node, list):
            for child in node:
                visit(child)
        elif isinstance(node, dict):
            if {"start", "end", "quote"} <= node.keys():
                text = getattr(public, node.get("source", source))
                if not (
                    0 <= node["start"] < node["end"] <= len(text)
                    and text[node["start"] : node["end"]] == node["quote"]
                ):
                    start = text.find(node["quote"])
                    if start < 0 or text.find(node["quote"], start + 1) >= 0:
                        raise ValueError("citation offsets invalid; quote absent or ambiguous")
                    node.update(start=start, end=start + len(node["quote"]))
            else:
                for child in node.values():
                    visit(child)

    visit(raw)
    return type(value).model_validate(raw)


def request_for(
    phase,
    public,
    goal=None,
    theory=None,
    *,
    repair_focus=None,
    answer_mode="conditional",
    output_symbols=(),
):
    # The unchanged v1 goal frame intentionally remains reusable by exact hash.
    if phase == "goal":
        return route_service.request_for(phase, public, answer_mode=answer_mode)
    if phase == "policy":
        request = route_service.request_for(
            phase, public, goal, theory, repair_focus=repair_focus, answer_mode=answer_mode
        )
        payload = {**request["payload"], "source_units": source_units(public.policy_text)}
        prompt = POLICY_PROMPT
    elif phase == "scenario":
        if answer_mode not in {"conditional", "determinate"}:
            raise ValueError("unknown caller answer mode")
        if goal is None or theory is None:
            raise ValueError("construct grounding requires the source contract")
        lowered = lower_constructs(public, goal, theory, output_symbols=output_symbols)
        preflight = _preflight(public, goal, lowered.theory)
        if not preflight["ready_for_scenario"]:
            raise ValueError("source support preflight requires review before scenario grounding")
        payload, prompt = (
            {"scenario": public.scenario, "facts": list(lowered.primitive_facts)},
            SCENARIO_PROMPT,
        )
    else:
        raise ValueError("unknown construct phase")
    request = {
        "protocol": PROTOCOL,
        "phase": phase,
        "prompt": prompt,
        "payload": payload,
        "schema": SCHEMAS[phase].model_json_schema(),
    }
    return {**request, "request_sha256": fingerprint(request)}


def validate_response(
    phase, public, response, goal=None, theory=None, *, answer_mode=None, output_symbols=()
):
    if phase == "goal":
        return route_service.validate_response(phase, public, response, answer_mode=answer_mode)
    if goal is None:
        raise ValueError("construct validation requires a bound goal")
    if answer_mode is not None and goal.contract.answer_mode != answer_mode:
        raise ValueError("question proposal changed the caller's answer mode")
    value = _align(
        public,
        SCHEMAS[phase].model_validate(response),
        "policy_text" if phase == "policy" else "scenario",
    )
    if phase == "policy":
        lower_constructs(public, goal, value, output_symbols=output_symbols)
    else:
        lowered = lower_constructs(public, goal, theory, output_symbols=output_symbols)
        allowed = {s["symbol_id"] for s in lowered.primitive_facts}
        used = {sid for o in value.observations for sid in refs(o.assertion)}
        used |= {sid for issue in value.diagnostics for sid in issue.symbols}
        if not used <= allowed:
            raise ValueError("scenario may reference supplied primitive facts only")
        compiled = compile_routes(public, goal, lowered.theory)
        build_claim(public, goal, compiled.theory, value, allow_numeric_bounds=True)
    return value


def support_preflight(public, goal, theory, *, output_symbols=()):
    lowered = lower_constructs(public, goal, theory, output_symbols=output_symbols)
    return {**_preflight(public, goal, lowered.theory), "source_coverage": lowered.coverage}


def decide_routes(public, goal, theory, scenario, *, output_symbols=()):
    lowered = lower_constructs(public, goal, theory, output_symbols=output_symbols)
    return {
        **_decide(public, goal, lowered.theory, scenario),
        "protocol": PROTOCOL,
        "source_coverage": lowered.coverage,
        "construct_theory_sha256": fingerprint(theory),
    }


route_semantic_hash = semantic_hash


def review_result(preflight, receipts, *, no_progress=False):
    return {
        **route_service.review_result(preflight, receipts, no_progress=no_progress),
        "protocol": PROTOCOL,
    }


def run_live(public, provider, **options):
    import sys

    return route_service._run_live_with_service(
        public, provider, service=sys.modules[__name__], **options
    )
