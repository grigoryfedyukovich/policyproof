"""Explicit typed plans for independent partial-observation controls."""

from __future__ import annotations

from app.dsl.ast import Expr
from app.translation.clause_plan_models import ClausePlan
from app.translation.construct_compiler import source_units
from app.translation.decision import Citation, Observation, fingerprint
from app.translation.obligation_models import SourceCatalog

from bench.obligation_controls import fact_fixture as source_fact_fixture
from bench.obligation_controls import fixture as source_fixture


def fixture(observed=None, action="enter"):
    public, catalog, assembly, scenario = source_fixture(observed, action)
    symbols = {s.symbol_id: s for s in assembly.policy.symbols}
    primitive = []
    units = source_units(public.policy_text)
    for card in assembly.policy.facts:
        if card.role != "primitive":
            continue
        symbol = symbols[card.symbol_id]
        primitive.append(
            {
                "symbol": symbol.model_dump(mode="json"),
                "unit_ids": [
                    u["unit_id"]
                    for u in units
                    if any(
                        e.start < u["citation"]["end"] and e.end > u["citation"]["start"]
                        for e in card.evidence
                    )
                ],
                "observation_question": card.observation_question,
                "subject": symbol.actor,
                "property": symbol.object,
            }
        )
    sid = assembly.goal.contract.targets[0].symbol_id
    clauses = [
        {
            "clause_id": "title",
            "kind": "excluded",
            "basis": "structural",
            "interpretation": "The title describes this document and supplies no factual restriction.",
        },
        {
            "clause_id": "qualified_definition",
            "kind": "definition",
            "symbol": symbols["qualified"].model_dump(mode="json"),
            "expression": assembly.policy.definitions[0].expression.model_dump(mode="json"),
            "interpretation": "Qualified is globally equivalent to registered and age at least eighteen.",
        },
        {
            "clause_id": "qualification",
            "kind": "condition",
            "assertion": Expr.ref("qualified"),
            "interpretation": "The sufficient route requires the source-defined qualified classification.",
        },
        {
            "clause_id": "local_scope",
            "kind": "condition",
            "assertion": Expr.ref("local"),
            "interpretation": "The sufficient route is scoped to local participants.",
        },
        {
            "clause_id": "suspension",
            "kind": "condition",
            "assertion": Expr.ref("suspended"),
            "interpretation": "Suspension is an exception to this sufficient source route.",
        },
        {
            "clause_id": "entry",
            "kind": "decision",
            "target_symbol_id": sid,
            "when": Expr.boolean(True),
            "interpretation": "This source grant has separately represented governing conditions.",
        },
        {
            "clause_id": "active_pass",
            "kind": "condition",
            "assertion": Expr.ref("active"),
            "interpretation": "An active pass is a necessary constraint on the requested permission.",
        },
        {
            "clause_id": "complete_routes",
            "kind": "exhaustive",
            "target_symbol_id": sid,
            "interpretation": "The source explicitly states that this is the only sufficient route.",
        },
    ]
    plan = ClausePlan(
        catalog_sha256=assembly.catalog_sha256,
        goal=assembly.goal.model_dump(mode="json"),
        predicates=primitive,
        clauses=clauses,
        alignment=assembly.alignment,
    )
    return public, catalog, plan, scenario


def fact_fixture():
    public, catalog, assembly = source_fact_fixture()
    plan = ClausePlan(
        catalog_sha256=assembly.catalog_sha256,
        goal=assembly.goal.model_dump(mode="json"),
        clauses=[
            {
                "clause_id": "contact",
                "kind": "decision",
                "target_symbol_id": "hotline",
                "when": Expr.boolean(True),
                "interpretation": "The source explicitly states the descriptive hotline existence queried.",
            }
        ],
        alignment=assembly.alignment,
    )
    return public, catalog, plan


def alternative_fixture(observed, action="enter"):
    public, catalog, plan, scenario = fixture(
        {k: v for k, v in observed.items() if k != "emergency"}, action
    )
    lines = public.policy_text.split("\n")
    lines[4] = "These are the only two routes for participants to " + action + "."
    lines.append("Participants with an emergency pass may " + action + ".")
    public = public.model_copy(update={"policy_text": "\n".join(lines)})
    raw = catalog.model_dump(mode="json")
    subject = next(c["subject"] for c in raw["clauses"] if c["clause_id"] == "entry")
    for cid in ["active_pass", "complete_routes"]:
        next(c for c in raw["clauses"] if c["clause_id"] == cid)["governs"].append(
            "emergency_entry"
        )
    next(c for c in raw["clauses"] if c["clause_id"] == "complete_routes")["statement"] = lines[4]
    raw["clauses"].extend(
        [
            {
                "clause_id": "emergency_entry",
                "kind": "grant",
                "unit_ids": ["u0006"],
                "statement": lines[5],
                "subject": subject,
            },
            {
                "clause_id": "emergency_pass",
                "kind": "condition",
                "unit_ids": ["u0006"],
                "statement": "An emergency pass is required for the emergency alternative.",
                "governs": ["emergency_entry"],
            },
        ]
    )
    raw["source_sha256"] = fingerprint(public.policy_text)
    catalog = SourceCatalog.model_validate(raw)
    p = plan.model_dump(mode="json")
    p["catalog_sha256"] = fingerprint(catalog)
    p["predicates"].append(
        {
            "symbol": {
                "symbol_id": "emergency",
                "kind": "fact",
                "actor": subject["actor"],
                "object": "emergency pass",
                "description": "The participant has an emergency pass.",
                "sort": "Bool",
                "unit": None,
            },
            "unit_ids": ["u0006"],
            "observation_question": "Does this participant have an emergency pass?",
            "subject": subject["actor"],
            "property": "possession of an emergency pass",
        }
    )
    sid = p["goal"]["contract"]["targets"][0]["symbol_id"]
    p["clauses"].extend(
        [
            {
                "clause_id": "emergency_entry",
                "kind": "decision",
                "target_symbol_id": sid,
                "when": Expr.boolean(True),
                "interpretation": "The emergency alternative is an independent sufficient route subject to its governors.",
            },
            {
                "clause_id": "emergency_pass",
                "kind": "condition",
                "assertion": Expr.ref("emergency"),
                "interpretation": "This alternative requires the separately observable emergency pass.",
            },
        ]
    )
    plan = ClausePlan.model_validate(p)
    if "emergency" in observed:
        quote = "Emergency pass: " + str(observed["emergency"]) + "."
        start = len(public.scenario) + 1
        public = public.model_copy(update={"scenario": public.scenario + " " + quote})
        observation = Observation(
            assertion=Expr.ref("emergency")
            if observed["emergency"]
            else Expr(op="not", arg=Expr.ref("emergency")),
            evidence=(Citation(start=start, end=start + len(quote), quote=quote),),
            interpretation="The scenario explicitly states emergency-pass possession.",
        )
        scenario = scenario.model_copy(
            update={"observations": (*scenario.observations, observation)}
        )
    return public, catalog, plan, scenario


def nested_fixture(observed, action="enter", parent="active_pass"):
    public, catalog, plan, scenario = fixture(
        {k: v for k, v in observed.items() if k != "exempt"}, action
    )
    text = (
        "Participants with an exemption do not need an active pass."
        if parent == "active_pass"
        else "Participants with an exemption do not need to be local."
    )
    public = public.model_copy(update={"policy_text": public.policy_text + "\n" + text})
    raw = catalog.model_dump(mode="json")
    raw["clauses"].append(
        {
            "clause_id": "exemption",
            "kind": "exception",
            "unit_ids": ["u0006"],
            "statement": text,
            "governs": [parent],
        }
    )
    raw["source_sha256"] = fingerprint(public.policy_text)
    catalog = SourceCatalog.model_validate(raw)
    p = plan.model_dump(mode="json")
    p["catalog_sha256"] = fingerprint(catalog)
    actor = p["predicates"][0]["subject"]
    p["predicates"].append(
        {
            "symbol": {
                "symbol_id": "exempt",
                "kind": "fact",
                "actor": actor,
                "object": "documented exemption",
                "description": "The participant has the stated exemption.",
                "sort": "Bool",
                "unit": None,
            },
            "unit_ids": ["u0006"],
            "subject": actor,
            "property": "possession of the documented exemption",
            "observation_question": "Does the participant have the documented exemption?",
        }
    )
    p["clauses"].append(
        {
            "clause_id": "exemption",
            "kind": "condition",
            "assertion": Expr.ref("exempt"),
            "interpretation": "This is an exemption from the identified constraint, not an exception to the grant.",
        }
    )
    m = next(m for m in p["clauses"] if m["clause_id"] == parent)
    if parent == "active_pass":
        m["applies_when"] = Expr(op="not", arg=Expr.ref("exempt"))
    else:
        m["assertion"] = Expr(op="or", args=(Expr.ref("local"), Expr.ref("exempt")))
    plan = ClausePlan.model_validate(p)
    if "exempt" in observed:
        quote = "Exemption status: " + str(observed["exempt"]) + "."
        start = len(public.scenario) + 1
        public = public.model_copy(update={"scenario": public.scenario + " " + quote})
        o = Observation(
            assertion=Expr.ref("exempt")
            if observed["exempt"]
            else Expr(op="not", arg=Expr.ref("exempt")),
            evidence=(Citation(start=start, end=start + len(quote), quote=quote),),
            interpretation="The scenario expressly records whether this participant has the exemption.",
        )
        scenario = scenario.model_copy(update={"observations": (*scenario.observations, o)})
    return public, catalog, plan, scenario
