"""Independent partial-observation controls for source obligation assembly."""

from __future__ import annotations

from app.translation.decision import fingerprint
from app.translation.obligation_models import SourceAssembly, SourceCatalog

from bench.construct_controls import fixture as construct_fixture


def fixture(observed=None, action="enter"):
    public, goal, policy, scenario = construct_fixture(observed, action)
    subject = {k: v for k, v in policy.routes[0].target.model_dump().items() if k != "symbol_id"}

    def clause(cid, kind, unit, statement, governs=(), subject=None):
        return {
            "clause_id": cid,
            "kind": kind,
            "unit_ids": [unit],
            "statement": statement,
            "subject": subject,
            "governs": list(governs),
        }

    clauses = [
        clause(
            "title", "structural", "u0001", "The document title identifies the participant policy."
        ),
        clause(
            "qualified_definition",
            "definition",
            "u0002",
            "Qualified means registered and at least eighteen years old.",
            ("qualification",),
        ),
        clause(
            "qualification",
            "condition",
            "u0003",
            "The sufficient route requires the participant to be qualified.",
            ("entry",),
        ),
        clause(
            "local_scope",
            "scope",
            "u0003",
            "The sufficient route is scoped to local participants.",
            ("entry",),
        ),
        clause(
            "suspension",
            "exception",
            "u0003",
            "Suspension prevents using this sufficient route.",
            ("entry",),
        ),
        clause(
            "entry",
            "grant",
            "u0003",
            "Qualified local nonsuspended participants may " + action + ".",
            subject=subject,
        ),
        clause(
            "active_pass",
            "necessary",
            "u0004",
            "An active pass is necessary for this permission.",
            ("entry",),
            subject,
        ),
        clause(
            "complete_routes",
            "exhaustive",
            "u0005",
            "The stated route is the only route to this permission.",
            ("entry",),
            subject,
        ),
    ]
    catalog = SourceCatalog(source_sha256=fingerprint(public.policy_text), clauses=clauses)

    def use(cid, owner, condition=None):
        return {
            "clause_id": cid,
            "relevance": "applies",
            "bindings": [{"owner_id": owner, "condition_id": condition}],
            "rationale": "This cited clause is represented by this actual executable relationship.",
        }

    uses = [
        {
            "clause_id": "title",
            "relevance": "excluded",
            "exclusion_basis": "structural",
            "rationale": "The document title contributes no separate factual restriction.",
        },
        use("qualified_definition", "definition:qualified_definition"),
        use("qualification", "route:qualified_route", "guard_qualified"),
        use("local_scope", "route:qualified_route", "guard_local"),
        use("suspension", "route:qualified_route", "guard_suspended"),
        use("entry", "route:qualified_route"),
        use("active_pass", "requirement:active_required"),
        use("complete_routes", "coverage:only_route"),
    ]
    body = policy.model_dump(mode="json", exclude={"units"})
    assembly = SourceAssembly(
        catalog_sha256=fingerprint(catalog),
        goal=goal,
        policy=body,
        uses=uses,
        alignment="The question asks this participant's permission for the stated action, not an award or obligation.",
    )
    return public, catalog, assembly, scenario


def envelope(frame, value):
    return {
        "request_sha256": frame["request_sha256"],
        "provider": "fixture",
        "model": "obligation-controls",
        "response": value.model_dump(mode="json") if hasattr(value, "model_dump") else value,
    }


def fact_fixture(question="Is there an assistance hotline?"):
    from app.dsl.ast import Expr
    from app.translation.decision import Citation, DecisionSymbol, PublicInput
    from app.translation.route_models import DecisionContract, QuestionTarget, RouteGoal

    public = PublicInput(
        policy_text="An assistance hotline exists.",
        question=question,
        scenario="I want information.",
    )
    question_citation = Citation(start=0, end=len(question), quote=question)
    source_citation = Citation(start=0, end=len(public.policy_text), quote=public.policy_text)
    subject = {
        "actor": "service",
        "action": "provide a hotline",
        "object": "assistance hotline",
        "level": "fact",
    }
    target = QuestionTarget(symbol_id="hotline", **subject, evidence=(question_citation,))
    goal = RouteGoal(
        symbols=(
            DecisionSymbol(
                symbol_id="hotline",
                kind="fact",
                actor="service",
                object="assistance hotline",
                description="A hotline exists.",
            ),
        ),
        query=Expr.ref("hotline"),
        question_evidence=(question_citation,),
        interpretation="The question asks whether a hotline exists.",
        contract=DecisionContract(
            answer_mode="conditional",
            targets=(target,),
            interpretation="Source-stated contact existence, without a payment entitlement.",
        ),
    )
    catalog = SourceCatalog(
        source_sha256=fingerprint(public.policy_text),
        clauses=[
            {
                "clause_id": "contact",
                "kind": "fact",
                "unit_ids": ["u0001"],
                "statement": public.policy_text,
                "subject": subject,
            }
        ],
    )
    assembly = SourceAssembly(
        catalog_sha256=fingerprint(catalog),
        goal=goal,
        policy={
            "routes": [
                {
                    "route_id": "contact_exists",
                    "target": {"symbol_id": "hotline", **subject},
                    "polarity": "positive",
                    "force": "sufficient",
                    "evidence": [source_citation.model_dump()],
                    "interpretation": "The source explicitly states the hotline exists.",
                }
            ]
        },
        uses=[
            {
                "clause_id": "contact",
                "relevance": "applies",
                "bindings": [{"owner_id": "route:contact_exists"}],
                "rationale": "The source states the precise descriptive fact asked by this question.",
            }
        ],
        alignment="The target is hotline existence; it asks neither eligibility nor a benefit award.",
    )
    return public, catalog, assembly
