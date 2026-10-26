"""Bounded live/offline route pipeline. Support preflight precedes scenario work."""
from __future__ import annotations

from copy import deepcopy

from app.llm.provider import ProviderCallError
from app.translation.conditional_answers import decide_routes as decide_routes
from app.translation.conditional_answers import support_preflight
from app.translation.decision import PublicInput, Situation, build_claim, fingerprint
from app.translation.decision_service import COMMON
from app.translation.route_compiler import (
    compile_routes,
    normalize_route_theory,
    validate_route_goal,
)
from app.translation.route_compiler import route_semantic_hash as route_semantic_hash
from app.translation.route_models import RouteGoal, RouteTheory
from app.translation.source_outline import outline_payload

PROTOCOL = "source-routes-v1"


class RouteSituation(Situation):
    issues: tuple[()] = ()


PROMPTS = {
    "goal": COMMON + """
Compile the exact question decision contract. Bind every query symbol to its
actor, action, object and decision level. Application permission, a possible route, eligibility,
approval, award, obligation and descriptive fact are different levels; no
implicit bridge is allowed. Quote the question separately for each target.
Use the caller-supplied answer_mode exactly. Conditional mode permits source-backed
answers to depend on unknown facts; determinate mode requests only a current
Boolean result. This output contract is not a model choice. Never guess facts.
Declare exactly the query symbols. Resolve references using policy/scenario
context with explicit bindings, but do not copy scenario prerequisites into the
goal or answer the question. Preserve Boolean composite questions. No labels or
benchmark annotations are available or permitted.
""",
    "policy": COMMON + """
Build source-backed decision routes for the fixed question contract from the
ENTIRE policy. You receive no scenario and no evaluator annotations. Every route
must repeat the exact bound actor/action/object/decision level of its target.
Give additional decision heads explicit targets. Use factual input guards only;
never assume a decision conclusion in any guard. Inline factual prerequisites
instead of chaining permission/eligibility/award heads into each other.

Represent definite sufficient grants as force=sufficient; a genuinely
discretionary outcome as discretionary (it creates no executable grant).
Represent 'only if', mandatory prerequisites and other necessary constraints as
requirements. Shared requirements are automatically attached to EVERY sufficient
route for the same signed target. Use applies_when only for a source-supported
conditional scope. Represent route-specific prerequisites, factual scope and
exceptions separately; unknown exceptions are not assumed false.

List every source-backed alternative route. Add exhaustive only when an EXACT
source quotation certifies that its listed sufficient routes exhaust the signed
decision. Without that evidence, failure of all known sufficient routes is not
No. An explicit negative grant is a negative-polarity sufficient route. Definitions
need the sufficient routes plus cited exhaustive coverage; do not infer their
reverse direction merely from a list.

The supplied source_outline preserves HTML/Markdown heading offsets and section
parents. For each route/requirement/coverage, account for EVERY heading touched
by its citations, including parents, in heading_scope. A governing heading must
name condition_ids representing its scope; a descriptive heading needs a reason.
Do not silently drop restrictions from other sections. Preserve exact raw source
bytes in citations. Citation validity does not itself prove source fidelity.
Unrepresentable governing material needs a cited gap or typed diagnostic, rather
than an invented grant. Unrelated text needs neither a rule nor a blocker.
""",
    "scenario": COMMON + """
Ground ONLY stated scenario evidence in the supplied typed vocabulary. Policy
rules, routes, query, desired answers and evaluator annotations are unavailable.
Boolean observations are signed factual symbols. Numeric observations may be
equality or a supported <, <=, >, >= bound, with the numeric fact on the left and
a literal in the same declared unit on the right. Do not guess an exact value
from a range. Cite every assertion. Never assert a permission, eligibility or
obligation head. Unknown guards stay unknown and will become residual conditions
or a missing-information stop; another scenario rewrite cannot invent them.
""",
}
SCHEMAS = {"goal": RouteGoal, "policy": RouteTheory, "scenario": RouteSituation}


def request_for(phase, public: PublicInput, goal=None, theory=None, *, repair_focus=None,
                answer_mode="conditional"):
    if answer_mode not in ("conditional", "determinate"):
        raise ValueError("unknown caller answer mode")
    if phase == "goal":
        payload = {**public.model_dump(mode="json"), "answer_mode": answer_mode}
    elif phase == "policy":
        if goal is None:
            raise ValueError("route policy request requires a bound question contract")
        validate_route_goal(public, goal)
        # Scenario evidence used in reference resolution must not cross into
        # the source extractor. Keep only the resolved typed question contract.
        projected = goal.model_dump(mode="json", exclude={"bindings", "diagnostics", "issues"})
        payload = {"policy_text": public.policy_text, "source_outline": outline_payload(public.policy_text),
                   "goal": projected}
        if repair_focus is not None:
            if theory is None:
                raise ValueError("support repair requires the previous route proposal")
            payload.update(previous_response=theory.model_dump(mode="json"), repair_focus=repair_focus,
                           repair_instruction="Resolve the diagnosed source/contract defect; an unchanged response is valid. Do not seek a particular answer or change factual observations.")
    elif phase == "scenario":
        if goal is None or theory is None:
            raise ValueError("route scenario request requires a goal and route theory")
        theory = normalize_route_theory(goal, theory)
        compile_routes(public, goal, theory)
        preflight = support_preflight(public, goal, theory)
        if not preflight["ready_for_scenario"]:
            raise ValueError("source support preflight requires review before scenario grounding")
        payload = {"scenario": public.scenario,
                   "symbols": [s.model_dump(mode="json") for s in (*goal.symbols, *theory.symbols)]}
    else:
        raise ValueError("unknown route phase")
    request = {"protocol": PROTOCOL, "phase": phase, "prompt": PROMPTS[phase],
               "payload": payload, "schema": SCHEMAS[phase].model_json_schema()}
    return {**request, "request_sha256": fingerprint(request)}


def validate_response(phase, public, response, goal=None, theory=None, *, answer_mode=None):
    value = SCHEMAS[phase].model_validate(response)
    raw = deepcopy(value.model_dump(mode="json"))

    def align(node):
        if isinstance(node, list):
            for child in node:
                align(child)
        elif isinstance(node, dict):
            if {"start", "end", "quote"} <= node.keys():
                source = node.get("source", {"goal": "question", "policy": "policy_text", "scenario": "scenario"}[phase])
                text = getattr(public, source)
                if not (0 <= node["start"] < node["end"] <= len(text)
                        and text[node["start"]:node["end"]] == node["quote"]):
                    start = text.find(node["quote"])
                    if start < 0 or text.find(node["quote"], start + 1) >= 0:
                        raise ValueError("citation offsets invalid; quote absent or ambiguous")
                    node.update(start=start, end=start + len(node["quote"]))
            else:
                for child in node.values():
                    align(child)

    align(raw)
    value = SCHEMAS[phase].model_validate(raw)
    if phase == "goal":
        validate_route_goal(public, value)
        if answer_mode is not None and value.contract.answer_mode != answer_mode:
            raise ValueError("question proposal changed the caller's answer mode")
    elif phase == "policy":
        value = normalize_route_theory(goal, value)
        compile_routes(public, goal, value)
    else:
        compiled = compile_routes(public, goal, theory)
        build_claim(public, goal, compiled.theory, value, allow_numeric_bounds=True)
    return value


def review_result(preflight, receipts, *, no_progress=False):
    return {"answer": "abstain", "status": "policy_support_review", "proof_support": preflight,
            "repair_plan": {"owner": preflight["next_owner"],
                            "action": "stop_no_progress" if no_progress else "review_query_and_source_routes"},
            "receipts": receipts, "protocol": PROTOCOL}


def _run_live_with_service(public, provider, *, service, max_output_tokens=12000, validation_retries=0,
             max_support_reviews=1, answer_mode="conditional"):
    if validation_retries not in (0, 1) or max_support_reviews not in (0, 1):
        raise ValueError("at most one validation retry and one support review")
    accepted = {}
    receipts = []

    def obtain(phase, request):
        payload = request["payload"]
        for attempt in range(validation_retries + 1):
            receipt = {"phase": phase, "attempt": attempt, "request_sha256": request["request_sha256"],
                       "actual_payload_sha256": fingerprint(payload)}
            receipts.append(receipt)
            try:
                response = provider.generate(schema=service.SCHEMAS[phase], system_prompt=request["prompt"],
                                             payload=payload, max_output_tokens=max_output_tokens)
                raw = response.parsed.model_dump(mode="json")
                receipt.update(response=raw, provider=response.provider, model=response.model_name,
                               response_id=response.response_id, usage=response.usage, metadata=response.metadata)
                value = service.validate_response(phase, public, raw, accepted.get("goal"), accepted.get("policy"),
                                          answer_mode=answer_mode)
                receipt.update(accepted=True, accepted_response=value.model_dump(mode="json"))
                return value
            except ProviderCallError as error:
                receipt.update(accepted=False, error=str(error), reason=error.reason)
                return None
            except ValueError as error:
                receipt.update(accepted=False, validation_error=str(error))
                if attempt == validation_retries:
                    return None
                payload = {**request["payload"], "previous_response": receipt.get("response"),
                           "validation_error": str(error)}
        return None

    for phase in ("goal", "policy", "scenario"):
        request = service.request_for(phase, public, accepted.get("goal"), accepted.get("policy"),
                              answer_mode=answer_mode)
        value = obtain(phase, request)
        if value is None:
            return {"answer": "abstain", "status": "translation_invalid", "receipts": receipts,
                    "protocol": service.PROTOCOL}
        accepted[phase] = value
        if phase == "policy":
            preflight = service.support_preflight(public, accepted["goal"], value)
            if not preflight["ready_for_scenario"]:
                if not max_support_reviews or preflight["next_owner"] != "policy":
                    return service.review_result(preflight, receipts)
                request = service.request_for("policy", public, accepted["goal"], value, repair_focus=preflight)
                repaired = obtain("policy", request)
                if repaired is None:
                    return {"answer": "abstain", "status": "translation_invalid", "receipts": receipts,
                            "protocol": service.PROTOCOL}
                accepted["policy"] = repaired
                next_preflight = service.support_preflight(public, accepted["goal"], repaired)
                if not next_preflight["ready_for_scenario"]:
                    return service.review_result(next_preflight, receipts,
                                         no_progress=service.route_semantic_hash(public, accepted["goal"], repaired)
                                         == service.route_semantic_hash(public, accepted["goal"], value))
    return {**service.decide_routes(public, accepted["goal"], accepted["policy"], accepted["scenario"]),
            "status": "completed", "receipts": receipts}


def run_live(public, provider, **options):
    import sys
    return _run_live_with_service(public, provider, service=sys.modules[__name__], **options)
