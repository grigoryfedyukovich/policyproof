"""Finite source extraction -> complete assembly -> primitive grounding -> proof."""

from __future__ import annotations

from app.translation import construct_service as service
from app.translation.condition_sources import project_source_answers, units_from_contents
from app.translation.construct_compiler import lower_constructs, source_units
from app.translation.decision import fingerprint
from app.translation.obligation_compiler import assemble, validate_catalog
from app.translation.obligation_models import SourceAssembly, SourceCatalog
from app.translation.source_outline import outline_payload

PROTOCOL = "source-obligations-v1"
BUDGETS = {"source_repair": 1, "assembly_repair": 1}
SOURCE_PROMPT = (
    service.route_service.COMMON
    + """
Extract the WHOLE source into a question-independent catalog. No question,
candidate translation, scenario facts, previous answer or evaluator is supplied.
Account for every supplied source unit. Several distinct clauses may cite one
unit; group context/structural units only when their explanations actually match.

Extract operative grants, explicit negatives, discretionary provisions, necessary
conditions, exceptions, factual definitions, scope, time limits, procedures and
explicit exhaustive alternatives. Preserve the actor/action/object/decision facet
of operative clauses. Application, eligibility, approval, award, possibility,
permission, obligation and descriptive fact are different decisions. A procedure
does not certify eligibility; a tentative grant remains discretionary.
Split governing predicates and their grant into separate clauses, even when
they share a source unit. Definitions, scope and exceptions need their own IDs.

Use governs edges FROM each qualifier TO the clauses whose meaning it restricts
or defines, including links across sections. Preserve list introductions and
parent headings. A condition need not independently decide a question to govern
a rule. Do not mark a restriction background because it is not itself a grant.
Separate an explicit exception to a restriction and connect it to that restriction.
Standalone necessary constraints may name their own decision subject. If source
relationships cannot be recovered, preserve the fragment as unsupported; never
invent a link. Context/structural labels cannot stand in for governing meaning.

Use exact supplied unit IDs, not rewritten quotations or offsets. Keep all source
qualifications in statement. Do not infer real-world facts, add exhaustive closure,
or import information from external links. SourceClause is an interpretation,
not a semantic certificate. Return source_sha256 unchanged.
"""
)
ASSEMBLY_PROMPT = (
    service.route_service.COMMON
    + """
The source catalog was extracted BEFORE this question and without a candidate.
Build a fresh question contract and its complete source-backed constructs. There
is no old candidate to approve. The scenario is reference context for resolving
the question only; do not turn any scenario statement into a policy rule, literal
guard or observation. A separate grounder will receive primitive cards.

Declare exactly the query symbols in goal, with exact question evidence for
each target and the caller's answer_mode. Give every route/requirement/coverage
its exact bound actor/action/object/level. Extra decision heads need explicit
targets. Use factual guards only; inline prerequisites instead of chaining
permission, eligibility or award heads into other decisions.

Definite sufficient grants have force=sufficient. Discretionary provisions keep
force=discretionary. Necessary constraints are requirements, attached by the
compiler to every sufficient route for that signed target. Source-supported
applies_when scopes are explicit. Exhaustive closure requires explicit source
certification; merely listing alternatives does not justify it.

For every route/requirement/coverage, account for every governing parent heading
in heading_scope. Descriptive headings need a reason; governing headings bind
actual condition_ids. Every construct retains exact source citations.

Declare one fact card per factual INPUT, excluding output decision heads even
if they have kind=fact. Primitive cards have independently observable questions,
sorts and units. Compound conditions belong in expressions, not opaque cards.
Derived cards have acyclic GLOBAL Boolean equivalence definitions over primitive
facts, never over a decision head; they are computed, never observed. Keep all
definition citations and their heading scope. No empty placeholder constructs.

Preserve the actual requested actor, action, object and decision facet. Do not
strengthen 'can request/apply' or 'possible' into unilateral authority, a certain
award or guaranteed success. Do not weaken an actual-award question into an
application. Use the full question and source to explain alignment. A source
decision-facet mismatch needs an explicit gap, not a silently changed target.

For EVERY catalog clause, return one uses entry. Applicable meaning binds actual
construct owner IDs and guard condition IDs; the compiler derives binding kinds
and all unit inventory rows. You DO NOT generate policy.units. An applicable
unsupported fragment binds a named gap; applicability and representability are
independent. Exclusions need a concrete actor/action/object/facet/scope boundary.
'This clause does not independently answer the question' is not a boundary.

Selecting a clause requires the transitive closure of its governing clauses.
Each governor must bind an actual guard, a shared necessary constraint, a used
definition, explicit coverage or a query-relevant gap that affects the same
construct. It cannot be excluded or attached to an unrelated route. Preserve
the factual scope of exceptions and conditions even when scenario values are
unknown. Every executable construct must cite its originating catalog clause.
Keep the supplied source evidence and headings intact.

Use negative rules or violated necessary conditions for No; lack of an affirmative
grant is not No. Missing observations become residual factual conditions. A time
window can be an independently observable source-cited factual predicate; unknown
dates do not themselves make the source language unrepresentable. Do not create
an opaque 'all requirements met' fact. Definitions, numeric quantities and units
still follow the closed supported AST. Do not invent date/currency conversions.
Return catalog_sha256 unchanged.
"""
)
REPAIR_PROMPT = """
Repair the one structurally invalid proposal using the exact public inputs and
diagnostics. Return the complete object, preserving the actual source/question
meaning. This is the only repair for this owner. Diagnostics are foreign keys
and consistency failures, not new evidence. Do not exclude a governing clause,
change a target facet or invent a fact merely to pass validation.
"""


def request(phase, payload, schema, prompt):
    frame = {
        "protocol": PROTOCOL,
        "phase": phase,
        "payload": payload,
        "schema": schema.model_json_schema(),
        "prompt": prompt,
    }
    return {**frame, "request_sha256": fingerprint(frame)}


def source_request(policy_text):
    return request(
        "source_obligations",
        {
            "policy_text": policy_text,
            "source_sha256": fingerprint(policy_text),
            "source_units": source_units(policy_text),
            "source_outline": outline_payload(policy_text),
        },
        SourceCatalog,
        SOURCE_PROMPT,
    )


def assembly_request(public, catalog, *, answer_mode="conditional"):
    if answer_mode not in {"conditional", "determinate"}:
        raise ValueError("unknown caller answer mode")
    catalog = validate_catalog(public.policy_text, catalog)
    return request(
        "assembly",
        {
            "policy_text": public.policy_text,
            "question": public.question,
            "reference_context": public.scenario,
            "answer_mode": answer_mode,
            "source_units": source_units(public.policy_text),
            "source_outline": outline_payload(public.policy_text),
            "source_catalog": catalog.model_dump(mode="json"),
            "catalog_sha256": fingerprint(catalog),
        },
        SourceAssembly,
        ASSEMBLY_PROMPT,
    )


def schema_for(phase):
    return (
        SourceCatalog
        if phase in {"source_obligations", "source_repair"}
        else SourceAssembly
        if phase in {"assembly", "assembly_repair"}
        else service.SCHEMAS[phase]
    )


def validate_envelope(frame, receipt):
    if not isinstance(receipt, dict) or receipt.get("request_sha256") != frame["request_sha256"]:
        raise ValueError("response does not bind the complete request")
    if not all(
        isinstance(receipt.get(k), str) and receipt[k].strip() for k in ("provider", "model")
    ):
        raise ValueError("record the actual provider and model (or deterministic origin)")
    if receipt.get("response") is None:
        raise ValueError("submitted response is empty")


class Pending(Exception):
    def __init__(self, frame):
        self.frame = frame


def _obtain(take, frame, events, origin="bound_reply"):
    receipt = take(frame["phase"], frame)
    if receipt is None:
        raise Pending(frame)
    validate_envelope(frame, receipt)
    events.append(
        {
            "phase": frame["phase"],
            "origin": origin,
            "request_sha256": frame["request_sha256"],
            "receipt_sha256": fingerprint(receipt),
            "provider": receipt["provider"],
            "model": receipt["model"],
        }
    )
    return receipt["response"]


def _repair(frame, previous, error):
    phase = "source_repair" if frame["phase"] == "source_obligations" else "assembly_repair"
    return request(
        phase,
        {
            **frame["payload"],
            "previous_proposal": previous,
            "structural_diagnostics": {
                "owner": frame["phase"],
                "valid": False,
                "reason": str(error),
            },
        },
        schema_for(phase),
        frame["prompt"] + REPAIR_PROMPT,
    )


def run_document(policy_text, take):
    events = []
    try:
        frame = source_request(policy_text)
        raw = _obtain(take, frame, events)
        try:
            catalog = validate_catalog(policy_text, raw)
        except ValueError as failure:
            repair = _repair(frame, raw, failure)
            repaired = _obtain(take, repair, events)
            if fingerprint(repaired) == fingerprint(raw):
                raise ValueError(
                    "no progress: source repair repeated the invalid extraction"
                ) from failure
            catalog = validate_catalog(policy_text, repaired)
        return {
            "status": "completed",
            "catalog": catalog.model_dump(mode="json"),
            "catalog_sha256": fingerprint(catalog),
            "events": events,
        }
    except Pending as pending:
        return {
            "status": "pending",
            "phase": pending.frame["phase"],
            "request_sha256": pending.frame["request_sha256"],
            "events": events,
        }
    except (ValueError, KeyError) as error:
        return {
            "status": "error",
            "answer": "abstain",
            "reason": str(error),
            "events": events,
            "repair_plan": {"owner": "source", "action": "stop_invalid_attempt"},
        }


def empty_grounding(frame):
    if (
        frame.get("phase") != "scenario"
        or set(frame.get("payload", {})) != {"scenario", "facts"}
        or frame["payload"]["facts"] != []
    ):
        raise ValueError("deterministic grounding requires an empty primitive vocabulary")
    return {
        "request_sha256": frame["request_sha256"],
        "provider": "deterministic-local",
        "model": "empty-observation-vocabulary-v1",
        "response": {"observations": [], "issues": [], "diagnostics": []},
    }


def run_item(
    public, catalog, take, *, scenario_seed=None, answer_mode="conditional", projection_units=None
):
    events, automatic = [], None
    owner = "source"
    trace = {"protocol": PROTOCOL, "budgets": BUDGETS, "events": events}

    def finish(result):
        return {**result, "source_obligations": {**trace, "automatic_grounding": automatic}}

    def stop(code, reason):
        return finish(
            {
                "status": "completed",
                "answer": "abstain",
                "stop_code": code,
                "reason": reason,
                "repair_plan": {"owner": "source", "action": "resolve_source_obligation"},
                "source_projection": {
                    "answers": [],
                    "complete": True,
                    "groups": [],
                    "unmapped": [],
                },
            }
        )

    try:
        catalog = validate_catalog(public.policy_text, catalog)
        owner = "assembly"
        trace["catalog_sha256"] = fingerprint(catalog)
        frame = assembly_request(public, catalog, answer_mode=answer_mode)
        raw = _obtain(take, frame, events)
        try:
            proposal, goal, policy = assemble(public, catalog, raw, answer_mode=answer_mode)
        except ValueError as failure:
            repair = _repair(frame, raw, failure)
            repaired = _obtain(take, repair, events)
            if fingerprint(repaired) == fingerprint(raw):
                raise ValueError(
                    "no progress: assembly repair repeated the invalid proposal"
                ) from failure
            proposal, goal, policy = assemble(public, catalog, repaired, answer_mode=answer_mode)
        trace["assembly_sha256"] = fingerprint(proposal)
        trace["source_clauses"] = len(catalog.clauses)
        trace["derived_inventory_units"] = sum(len(u.unit_ids) for u in policy.units)
        if any(g.affects_query and g.applies_when is None for g in policy.gaps):
            return stop(
                "unconditional_source_gap",
                "A query-relevant source obligation has no supported interpretation or factual scope.",
            )
        preflight = service.support_preflight(public, goal, policy)
        if not preflight["ready_for_scenario"]:
            return finish(
                {
                    **service.review_result(preflight, []),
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
        frame = service.request_for("scenario", public, goal, policy, answer_mode=answer_mode)
        if not frame["payload"]["facts"]:
            receipt = empty_grounding(frame)
            automatic = {"request": frame, "receipt": receipt}
            origin = "deterministic_empty_vocabulary"
        elif scenario_seed and scenario_seed["request"] == frame:
            receipt, origin = scenario_seed["receipt"], "identical_parent_request"
        else:
            receipt = None
        if receipt is not None:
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
        else:
            raw = _obtain(take, frame, events)
        scenario = service.validate_response(
            "scenario", public, raw, goal, policy, answer_mode=answer_mode
        )
        result = service.decide_routes(public, goal, policy, scenario)
        lowered = lower_constructs(public, goal, policy)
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
            {**result, "status": "completed", "protocol": PROTOCOL, "source_projection": projection}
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
        return finish(
            {
                "status": "error",
                "answer": "abstain",
                "reason": str(error),
                "repair_plan": {"owner": owner, "action": "stop_invalid_attempt"},
            }
        )


def run_live(
    public,
    provider,
    *,
    answer_mode="conditional",
    source_cache=None,
    max_output_tokens=24000,
    engine=None,
):
    """One request-identity cache can be shared across unrelated questions."""
    from app.llm.provider import ProviderCallError

    if engine is None:
        import sys

        engine = sys.modules[__name__]

    receipts = []

    def take(name, frame):
        value = provider.generate(
            schema=engine.schema_for(name),
            system_prompt=frame["prompt"],
            payload=frame["payload"],
            max_output_tokens=max_output_tokens,
        )
        receipt = {
            "request_sha256": frame["request_sha256"],
            "provider": value.provider,
            "model": value.model_name,
            "response": value.parsed.model_dump(mode="json"),
        }
        receipts.append({"phase": name, **receipt})
        return receipt

    try:
        frame = engine.source_request(public.policy_text)
        cache_key = frame["request_sha256"]
        cached = (source_cache or {}).get(cache_key)
        if cached is not None and cached["request"] != frame:
            raise ValueError("source cache request changed")
        document = cached["result"] if cached else engine.run_document(public.policy_text, take)
        if document["status"] != "completed":
            return {**document, "receipts": receipts}
        canonical = validate_catalog(public.policy_text, document["catalog"])
        if document.get("catalog_sha256") != fingerprint(canonical):
            raise ValueError("source cache catalog changed after extraction")
        if source_cache is not None and cached is None:
            source_cache[cache_key] = {"request": frame, "result": document}
        item_source = (
            engine.item_source(document) if hasattr(engine, "item_source") else document["catalog"]
        )
        result = engine.run_item(public, item_source, take, answer_mode=answer_mode)
        return {**result, "source_document": document, "receipts": receipts}
    except ProviderCallError as error:
        return {"status": "error", "answer": "abstain", "reason": str(error), "receipts": receipts}
