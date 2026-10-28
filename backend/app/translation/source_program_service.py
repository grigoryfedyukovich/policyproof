"""Finite source program -> question binding -> observation -> proof workflow."""

from __future__ import annotations

import json
import sys

from app.translation import clause_plan_service, construct_service, obligation_service
from app.translation.clause_plan_models import PlanSituation
from app.translation.decision import fingerprint, refs
from app.translation.obligation_compiler import validate_catalog
from app.translation.source_program_compiler import (
    catalog_diagnostics,
    compile_binding,
    compile_program,
    effective_catalog,
    target_inventory,
)
from app.translation.source_program_models import QuestionBinding, SourceProgram

PROTOCOL = "source-programs-v1"
BUDGETS = {"source_repair": 1, "program_repair": 1, "binding_repair": 1}
DOCUMENT_PHASES = {"source_obligations", "source_repair", "source_program", "program_repair"}
ITEM_PHASE = "question_binding"
REPAIR_PHASE = "binding_repair"
TRACE_KEY = "source_programs"
PROPOSAL_HASH = "binding_sha256"
SUPPORT_STOP_REASON = "The admitted source program has no executable route or necessary constraint bound to the question."
source_request = obligation_service.source_request
validate_envelope = obligation_service.validate_envelope
empty_grounding = obligation_service.empty_grounding
Pending = obligation_service.Pending
SCENARIO_PROMPT = clause_plan_service.SCENARIO_PROMPT


def stop_owner(code):
    return ITEM_PHASE if code == "unresolved_source_relevance" else "source_program"


PROGRAM_PROMPT = (
    construct_service.route_service.COMMON
    + """
Interpret the COMPLETE document once, independently of every user question,
scenario, expected answer and evaluator. Return SourceProgram, not an answer.
Bind the exact source/catalog hashes. Account for EVERY catalog clause once.
The catalog_diagnostics identify procedure/fact subjects that cannot serve as
executable decisions at their recorded level. They do not certify that the
English clause itself is wrong. A procedure can instead be a factual condition
when its governance supplies that role. Use catalog_revisions ONLY for diagnosed
clauses when the complete source explicitly supports a corrected role, subject
or governance. Bind ALL original evidence unit IDs and explain the correction.
Original IDs, source units/statements and attempts stay immutable. All corrected
roles/edges pass the same checked compiler. Do not turn a procedure into
eligibility merely to answer a question. Use unsupported when no supported
correction is available. Unflagged clauses cannot be revised. These are shared
document-owned proposals, not per-question overrides.
The source targets are derived from catalog subjects; you do not choose targets,
force, polarity, route IDs, guards or source inventories. Do not exclude an
operative clause because it cannot answer one imagined question.

Use decision with a factual when expression for grants, explicit negatives,
descriptive facts and application procedures. Literal true means the source is
unconditional. Necessary constraints are conditions, not sufficient grants.
Keep ALL alternatives and negatives. Preserve the effective catalog's force and
decision level after explicit source-owned revisions. Discretion is not a definite grant. Procedure is not eligibility,
approval or award. No implicit must/may bridge or closed-world No.

Use condition for qualifiers, with full factual assertion and, for necessary
constraints only, applies_when. Compose nested exemptions in their parent's
assertion/applicability AST; they do not negate the whole grant. Temporal
conditions and their primitive observations need matching event/reference
anchors. An effect is not an eligibility prerequisite.

Use definition only for global acyclic Boolean factual equivalence. Primitive
predicates are observable factual inputs: declare their sort/unit, source unit
IDs, subject/property/question and any temporal anchor. Never observe source
decision heads or computed classifications. Code derives needed fact cards;
surplus declarations are reported separately from missing required inputs.

Use exhaustive only for source-declared exhaustive alternatives. context is
permitted only for catalog context/structural clauses. A difficult operative
clause requires a precise unsupported cause, not a context label.
For unsupported meanings, scope=catalog_targets is an explicit claim that ALL
possible decision effects are confined to targets established by that clause's
catalog subject/governance paths. Use unknown whenever this is incomplete,
ambiguous, missing a definition, or could affect other targets. Unknown relevance
blocks a definite answer. Never narrow scope just to make a query answerable.

Interpretations, catalog scopes and English meanings remain proposals. The
preflight reports established structural faults together before the single
program repair. Preserve the original attempt; no hidden retry generations.
"""
)

BINDING_PROMPT = (
    construct_service.route_service.COMMON
    + """
Bind the exact question to the admitted immutable source program. Do not rewrite
source meanings, predicates, clause roles, alternatives, conditions or gaps.
reference_context resolves question referents only; it supplies no policy rule
or factual observation. Declare a typed goal with exact actor/action/object and
decision level and bind the exact source program hash.

Give EVERY source target exactly one link: mapped to a question symbol, excluded
with an actor/action/object/decision_facet boundary, or unresolved. Include exact
question evidence and explain the relation. Source evidence is derived from the
target's complete catalog clause/unit IDs. Do not exclude a qualifier or a failed
route; link whole targets, preserving all their alternatives and negatives.
Same-source identities cannot be selected route by route. Do not map facts to
normative grants, procedures to eligibility/approval/award, or bridge modalities.
An uncertain boundary is unresolved and blocks a definite answer. Do not relabel
unknown as excluded to improve coverage. New question symbols must not collide
with source targets, primitives or computed symbols.
The present factual vocabulary supports one contextual instantiation of each
source actor/object in an item. If the same source role needs multiple distinct
people or objects, use unresolved relevance with a goal unsupported_semantics
diagnostic. Do not share one person's facts across different people.

Code closes source dependencies and computes observations. It retains every
supported executable rule, including unrelated consistency constraints. No
source match means an explicit support stop, never No. Diagnostics belong to
goal. One bounded binding repair is permitted after structural failure.
"""
)


def schema_for(phase):
    if phase in {"source_obligations", "source_repair"}:
        return obligation_service.schema_for(phase)
    if phase in {"source_program", "program_repair"}:
        return SourceProgram
    if phase in {ITEM_PHASE, REPAIR_PHASE}:
        return QuestionBinding
    if phase == "scenario":
        return PlanSituation
    raise ValueError("unknown source-program phase: " + phase)


def request(phase, payload, prompt):
    frame = {
        "protocol": PROTOCOL,
        "phase": phase,
        "payload": payload,
        "prompt": prompt,
        "schema": schema_for(phase).model_json_schema(),
    }
    return {**frame, "request_sha256": fingerprint(frame)}


def program_request(policy_text, catalog):
    catalog = validate_catalog(policy_text, catalog)
    return request(
        "source_program",
        {
            **source_request(policy_text)["payload"],
            "source_catalog": catalog.model_dump(mode="json"),
            "catalog_sha256": fingerprint(catalog),
            "source_targets": target_inventory(catalog),
            "catalog_diagnostics": catalog_diagnostics(catalog),
        },
        PROGRAM_PROMPT,
    )


def repair_request(frame, previous, error):
    if frame["phase"] == "source_obligations":
        return obligation_service._repair(frame, previous, error)
    phase = {"source_program": "program_repair", ITEM_PHASE: REPAIR_PHASE}.get(frame["phase"])
    if phase is None:
        raise ValueError("one structural repair per owner is permitted")
    try:
        ledger = json.loads(str(error))
    except (ValueError, TypeError):
        ledger = {
            "owner": frame["phase"],
            "valid": False,
            "issues": [{"code": "structural_failure", "reason": str(error)}],
        }
    return request(
        phase,
        {
            **frame["payload"],
            "previous_proposal": previous,
            # The whole deterministic ledger is serialized in reason. This remains
            # reproducible from the public frame without an operator directory.
            "structural_diagnostics": {
                "owner": frame["phase"],
                "valid": False,
                "reason": str(error),
                "report": ledger,
            },
        },
        frame["prompt"] + obligation_service.REPAIR_PROMPT,
    )


def run_document(policy_text, take):
    document = obligation_service.run_document(policy_text, take)
    if document["status"] != "completed":
        return document
    events = list(document["events"])
    try:
        frame = program_request(policy_text, document["catalog"])
        raw = obligation_service._obtain(take, frame, events)
        try:
            program, _, policy, preflight = compile_program(policy_text, document["catalog"], raw)
        except ValueError as error:
            repaired = obligation_service._obtain(take, repair_request(frame, raw, error), events)
            if fingerprint(raw) == fingerprint(repaired):
                raise ValueError(
                    "no progress: source program repair repeated the invalid proposal"
                ) from error
            program, _, policy, preflight = compile_program(
                policy_text, document["catalog"], repaired
            )
        return {
            **document,
            "program": program.model_dump(mode="json"),
            "program_sha256": fingerprint(program),
            "compiled_policy_sha256": fingerprint(policy),
            "preflight": preflight,
            "events": events,
        }
    except Pending as pending:
        return {
            **document,
            "status": "pending",
            "phase": pending.frame["phase"],
            "request_sha256": pending.frame["request_sha256"],
            "events": events,
        }
    except (ValueError, KeyError) as error:
        return {
            **document,
            "status": "error",
            "answer": "abstain",
            "reason": str(error),
            "preflight": getattr(error, "report", None),
            "repair_plan": {"owner": "source_program", "action": "stop_invalid_attempt"},
            "events": events,
        }


def validate_item_source(public, document):
    catalog = validate_catalog(public.policy_text, document["catalog"])
    if document["catalog_sha256"] != fingerprint(catalog):
        raise ValueError("document catalog hash changed")
    program, _, policy, _ = compile_program(public.policy_text, catalog, document["program"])
    if document["program_sha256"] != fingerprint(program) or document[
        "compiled_policy_sha256"
    ] != fingerprint(policy):
        raise ValueError("admitted source program changed")
    return document


def item_source(document):
    # Operational events/status are not part of the translation request.
    return {
        k: document[k]
        for k in (
            "catalog",
            "catalog_sha256",
            "program",
            "program_sha256",
            "compiled_policy_sha256",
        )
    }


def verify_document(policy_text, folder, result):
    """Read-only replay verifies every original/repaired program and dependency."""

    def take(phase, frame):
        request_path = folder / (phase + ".request.json")
        if not request_path.exists() or json.loads(request_path.read_text()) != frame:
            raise ValueError("shared source program request changed")
        # Import admits a reply before advance consumes it. Replaying a pending
        # result must stop at that recorded transition, even if its reply is now
        # present; the next advance will validate and consume it.
        if result["status"] == "pending" and phase == result["phase"]:
            return None
        failure = folder / (phase + ".error.json")
        if failure.exists():
            saved = json.loads(failure.read_text())
            if saved["request_sha256"] != frame["request_sha256"] or saved[
                "reason"
            ] not in result.get("reason", ""):
                raise ValueError("provider error binding changed")
            raise ValueError(result["reason"])
        path = folder / (phase + ".response.json")
        return json.loads(path.read_text()) if path.exists() else None

    if run_document(policy_text, take) != result:
        raise ValueError("source program journal/result differs from read-only replay")


def item_request(public, document, *, answer_mode="conditional"):
    document = validate_item_source(public, document)
    catalog = validate_catalog(public.policy_text, document["catalog"])
    catalog, _ = effective_catalog(
        public.policy_text, catalog, SourceProgram.model_validate(document["program"])
    )
    return request(
        ITEM_PHASE,
        {
            "policy_text": public.policy_text,
            "question": public.question,
            "reference_context": public.scenario,
            "answer_mode": answer_mode,
            "source_document": item_source(document),
            "source_targets": target_inventory(catalog),
        },
        BINDING_PROMPT,
    )


def compile_plan(public, document, response, *, answer_mode="conditional"):
    binding, goal, policy, _ = compile_binding(public, document, response, answer_mode=answer_mode)
    return binding, goal, policy


def compilation_trace(public, document, binding, *, answer_mode="conditional"):
    _, _, _, ledger = compile_binding(public, document, binding, answer_mode=answer_mode)
    return {"program_sha256": document["program_sha256"], "dependency_slice": ledger}


def scenario_request(public, goal, policy, binding, *, answer_mode="conditional", document):
    _, _, _, ledger = compile_binding(public, document, binding, answer_mode=answer_mode)
    original = construct_service.request_for(
        "scenario", public, goal, policy, answer_mode=answer_mode, output_symbols=refs(goal.query)
    )
    predicates = {p["symbol"]["symbol_id"]: p for p in document["program"]["predicates"]}
    needed = set(ledger["observation_symbols"])
    cards = []
    for card in original["payload"]["facts"]:
        if card["symbol_id"] in needed:
            p = predicates[card["symbol_id"]]
            contexts = [
                entry
                for entry in ledger["target_bindings"]
                if " ".join(entry["source"]["actor"].split()).casefold()
                == " ".join(p["subject"].split()).casefold()
            ]
            subject = contexts[0]["question"]["actor"] if contexts else p["subject"]
            cards.append(
                {
                    **card,
                    "observation_context": {
                        "subject": subject,
                        "source_subject": p["subject"],
                        "bound_targets": contexts or ledger["target_bindings"],
                        "property": p["property"],
                        "temporal_anchor": p.get("temporal_anchor"),
                    },
                }
            )
    return request("scenario", {"scenario": public.scenario, "facts": cards}, SCENARIO_PROMPT)


def run_item(public, document, take, **kwargs):
    return clause_plan_service.run_item(
        public, document, take, engine=sys.modules[__name__], **kwargs
    )


def run_live(public, provider, **kwargs):
    return obligation_service.run_live(public, provider, engine=sys.modules[__name__], **kwargs)


def canonical_frame(frame):
    from app.translation.clause_pack_validation import public_from_frame

    phase, payload = frame["phase"], frame["payload"]
    if phase in {"source_obligations", "source_repair"}:
        base = source_request(payload["policy_text"])
    elif phase in {"source_program", "program_repair"}:
        base = program_request(payload["policy_text"], payload["source_catalog"])
    elif phase in {ITEM_PHASE, REPAIR_PHASE}:
        base = item_request(
            public_from_frame(frame), payload["source_document"], answer_mode=payload["answer_mode"]
        )
    elif phase == "scenario":
        if set(payload) != {"scenario", "facts"}:
            raise ValueError("scenario input contains fields outside primitive observations")
        return request("scenario", payload, SCENARIO_PROMPT)
    else:
        raise ValueError("unknown source-program public phase")
    if phase in {"source_repair", "program_repair", REPAIR_PHASE}:
        return repair_request(
            base, payload["previous_proposal"], payload["structural_diagnostics"]["reason"]
        )
    return base


def validate_public_response(frame, receipt):
    from app.translation.clause_pack_validation import (
        public_from_frame,
        validate_response,
        validate_scenario,
    )

    phase, payload = frame["phase"], frame["payload"]
    validate_envelope(frame, receipt)
    schema_for(phase).model_validate(receipt["response"])
    if phase in {"source_obligations", "source_repair"}:
        return validate_response(frame, receipt, engine=clause_plan_service)
    if phase in {"source_program", "program_repair"}:

        def check(value):
            return compile_program(payload["policy_text"], payload["source_catalog"], value)
    elif phase in {ITEM_PHASE, REPAIR_PHASE}:

        def check(value):
            return compile_binding(
                public_from_frame(frame),
                payload["source_document"],
                value,
                answer_mode=payload["answer_mode"],
            )
    else:
        return validate_scenario(frame, receipt["response"])
    if phase in {"program_repair", REPAIR_PHASE}:
        try:
            check(payload["previous_proposal"])
        except ValueError:
            if fingerprint(payload["previous_proposal"]) == fingerprint(receipt["response"]):
                raise ValueError("no progress: repeated invalid proposal") from None
        else:
            raise ValueError("repair has no invalid first proposal")
    check(receipt["response"])


def validate_scenario(frame, raw):
    from app.translation.clause_pack_validation import validate_scenario as validate

    return validate(frame, raw)
