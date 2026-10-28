"""Generic, hand-authored controls; never import evaluator annotations here."""

from __future__ import annotations

from app.dsl.ast import Expr
from app.translation.clause_plan_models import PlanGoal
from app.translation.decision import Citation, Observation, PublicInput, Situation, fingerprint
from app.translation.obligation_models import SourceCatalog
from app.translation.source_program_compiler import compile_program, source_targets
from app.translation.source_program_models import QuestionBinding, SourceProgram

from bench import clause_plan_controls as old


def from_plan(public, catalog, plan):
    raw = plan.model_dump(mode="json")
    meanings = []
    for meaning in raw["clauses"]:
        meaning.pop("target_symbol_id", None)
        if meaning["kind"] == "excluded":
            meaning.pop("basis")
            meaning["kind"] = "context"
        meanings.append(meaning)
    program = SourceProgram(
        source_sha256=catalog.source_sha256,
        catalog_sha256=fingerprint(catalog),
        predicates=plan.predicates,
        clauses=meanings,
        interpretation=plan.alignment,
    )
    binding = bind(program, catalog, plan.goal)
    return public, catalog, program, binding


def bind(program, catalog, goal, *, exclusions=None):
    exclusions = exclusions or {}
    question = goal.contract.targets[0]
    return QuestionBinding(
        program_sha256=fingerprint(program),
        goal=goal,
        links=[
            {
                "source_target_id": sid,
                "disposition": "excluded" if sid in exclusions else "mapped",
                "question_symbol_id": None if sid in exclusions else question.symbol_id,
                "exclusion_basis": exclusions.get(sid),
                "question_evidence": question.evidence,
                "interpretation": "This independently authored control binds the whole source target to the exact question identity."
                if sid not in exclusions
                else "This target concerns a different action explicitly absent from this question.",
            }
            for sid in source_targets(catalog)
        ],
        interpretation="The control uses the complete source target inventory and preserves every alternative.",
    )


def fixture(observed=None, action="enter", *, alternative=False, nested=False):
    public, catalog, plan, scenario = (
        old.alternative_fixture if alternative else old.nested_fixture if nested else old.fixture
    )(observed or {}, action)
    return (*from_plan(public, catalog, plan), scenario)


def fact_fixture():
    return from_plan(*old.fact_fixture())


def document(public, catalog, program):
    program, _, policy, preflight = compile_program(public.policy_text, catalog, program)
    return {
        "catalog": catalog.model_dump(mode="json"),
        "catalog_sha256": fingerprint(catalog),
        "program": program.model_dump(mode="json"),
        "program_sha256": fingerprint(program),
        "compiled_policy_sha256": fingerprint(policy),
        "preflight": preflight,
    }


def unrelated_fixture(observed=None, *, unsupported=False, unknown=False, conflict=False):
    public, catalog, program, binding, scenario = fixture(observed)
    text = "Participants may park when they have a parking pass."
    public = public.model_copy(update={"policy_text": public.policy_text + "\n" + text})
    cat = catalog.model_dump(mode="json")
    subject = {"actor": "participant", "action": "park", "object": "vehicle", "level": "permission"}
    cat["clauses"].append(
        {
            "clause_id": "parking",
            "kind": "unsupported" if unsupported else "grant",
            "unit_ids": ["u0006"],
            "statement": text,
            "subject": subject,
        }
    )
    raw = program.model_dump(mode="json")
    if unsupported:
        raw["clauses"].append(
            {
                "clause_id": "parking",
                "kind": "unsupported",
                "cause": "unsupported_operator",
                "scope": "unknown" if unknown else "catalog_targets",
                "interpretation": "The parking provision has an unsupported operator whose only decision subject is parking.",
            }
        )
    else:
        raw["predicates"].append(
            {
                "symbol": {
                    "symbol_id": "parking_pass",
                    "actor": "participant",
                    "object": "parking pass",
                    "description": "The participant has a parking pass.",
                },
                "unit_ids": ["u0006"],
                "subject": "participant",
                "property": "possession of a parking pass",
                "observation_question": "Does the participant have a parking pass?",
            }
        )
        raw["clauses"].append(
            {
                "clause_id": "parking",
                "kind": "decision",
                "when": Expr.ref("parking_pass").model_dump(mode="json"),
                "interpretation": "A parking pass is a sufficient condition for the unrelated permission to park.",
            }
        )
        if conflict:
            text = "Participants must not park."
            public = public.model_copy(update={"policy_text": public.policy_text + "\n" + text})
            cat["clauses"].append(
                {
                    "clause_id": "parking_negative",
                    "kind": "negative",
                    "unit_ids": ["u0007"],
                    "statement": text,
                    "subject": subject,
                }
            )
            raw["clauses"].append(
                {
                    "clause_id": "parking_negative",
                    "kind": "decision",
                    "when": Expr.boolean(True).model_dump(mode="json"),
                    "interpretation": "The second provision explicitly prohibits the same parking decision unconditionally.",
                }
            )
    cat["source_sha256"] = fingerprint(public.policy_text)
    catalog = SourceCatalog.model_validate(cat)
    raw.update(source_sha256=catalog.source_sha256, catalog_sha256=fingerprint(catalog))
    program = SourceProgram.model_validate(raw)
    exclusions = {
        sid: "action"
        for sid, row in source_targets(catalog).items()
        if row["target"].action == "park"
    }
    binding = bind(program, catalog, binding.goal, exclusions=exclusions)
    return public, catalog, program, binding, scenario


def simple_fixture(role="grant", observed=True):
    """Independent one-rule controls with open-world, explicit signed semantics."""
    texts = {
        "grant": "An operator with a permit may operate the pump.",
        "negative": "An operator with a permit must not operate the pump.",
        "necessary": "An operator may operate the pump only with a permit.",
        "discretion": "An operator with a permit may be allowed to operate the pump at the manager's discretion.",
        "procedure": "An operator with a permit may apply to operate the pump.",
    }
    question = (
        "May the operator apply to operate the pump?"
        if role == "procedure"
        else "May the operator operate the pump?"
    )
    citation = Citation(start=0, end=len(question), quote=question)
    subject = {
        "actor": "operator",
        "action": "apply" if role == "procedure" else "operate",
        "object": "pump",
        "level": "application" if role == "procedure" else "permission",
    }
    public = PublicInput(
        policy_text=texts[role],
        question=question,
        scenario="Permit status is unstated."
        if observed is None
        else "The operator " + ("has" if observed else "does not have") + " a permit.",
    )
    catalog = SourceCatalog(
        source_sha256=fingerprint(public.policy_text),
        clauses=[
            {
                "clause_id": "pump",
                "kind": role,
                "unit_ids": ["u0001"],
                "statement": public.policy_text,
                "subject": subject,
            }
        ],
    )
    goal = PlanGoal(
        symbols=[
            {
                "symbol_id": "question_pump",
                "kind": "permission",
                "actor": "operator",
                "object": "pump",
                "description": question,
            }
        ],
        query=Expr.ref("question_pump"),
        question_evidence=[citation],
        interpretation="The question asks exactly the source's stated pump decision.",
        contract={
            "answer_mode": "conditional",
            "targets": [{"symbol_id": "question_pump", **subject, "evidence": [citation]}],
            "interpretation": "Application is distinct from operation; this question retains the exact source action.",
        },
    )
    program = SourceProgram(
        source_sha256=catalog.source_sha256,
        catalog_sha256=fingerprint(catalog),
        predicates=[
            {
                "symbol": {
                    "symbol_id": "permit",
                    "actor": "operator",
                    "object": "permit",
                    "description": "The operator has the stated permit.",
                },
                "unit_ids": ["u0001"],
                "observation_question": "Does the operator have the stated permit?",
                "subject": "operator",
                "property": "possession of the stated permit",
            }
        ],
        clauses=[
            {
                "clause_id": "pump",
                "kind": "condition" if role == "necessary" else "decision",
                "assertion" if role == "necessary" else "when": Expr.ref("permit"),
                "interpretation": "Permit possession is necessary, not sufficient, for operation."
                if role == "necessary"
                else "This source decision retains its explicit catalog force and polarity.",
            }
        ],
        interpretation="This independent control preserves the single source clause's force without adding negative closure.",
    )
    scenario = Situation(
        observations=[]
        if observed is None
        else [
            Observation(
                assertion=Expr.ref("permit")
                if observed
                else Expr(op="not", arg=Expr.ref("permit")),
                evidence=[Citation(start=0, end=len(public.scenario), quote=public.scenario)],
                interpretation="The scenario explicitly states whether the operator has a permit.",
            )
        ]
    )
    return public, catalog, program, bind(program, catalog, goal), scenario


def procedure_catalog_conflict_fixture():
    """Known bad catalog input: an application has been labeled eligibility."""
    public, catalog, program, binding, scenario = simple_fixture("procedure")
    original_subject = catalog.clauses[0].subject
    cat = catalog.model_dump(mode="json")
    cat["clauses"][0]["subject"]["level"] = "eligibility"
    catalog = SourceCatalog.model_validate(cat)
    raw = program.model_dump(mode="json")
    raw["catalog_sha256"] = fingerprint(catalog)
    raw["catalog_revisions"] = [
        {
            "clause_id": "pump",
            "kind": "procedure",
            "subject": original_subject.model_dump(mode="json"),
            "governs": [],
            "evidence_unit_ids": ["u0001"],
            "interpretation": "The quoted source permits an application and does not establish eligibility, approval or an award.",
        }
    ]
    program = SourceProgram.model_validate(raw)
    binding = binding.model_copy(update={"program_sha256": fingerprint(program)})
    return public, catalog, program, binding, scenario
