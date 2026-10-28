import itertools
import json

import pytest
from app.dsl.ast import Expr
from app.translation import source_program_service as service
from app.translation.decision import Citation, Observation, fingerprint
from app.translation.obligation_models import SourceCatalog
from app.translation.source_program_compiler import (
    PreflightFailure,
    compile_binding,
    compile_program,
    source_targets,
)
from app.translation.source_program_models import QuestionBinding, SourceProgram

from bench.obligation_controls import envelope
from bench.source_program_controls import (
    bind,
    document,
    fact_fixture,
    fixture,
    procedure_catalog_conflict_fixture,
    simple_fixture,
    unrelated_fixture,
)

COMPLETE = {"registered": True, "age": 20, "local": True, "active": True, "suspended": False}


def decide(values):
    public, catalog, program, binding, *scenario = values
    source = document(public, catalog, program)
    calls = []

    def take(phase, frame):
        calls.append(frame)
        return envelope(frame, binding if phase == service.ITEM_PHASE else scenario[0])

    return service.run_item(public, source, take), calls


@pytest.mark.parametrize("action", ["enter", "receive_support", "operate"])
@pytest.mark.parametrize("alternative", [False, True])
def test_shared_program_matches_independent_partial_worlds(action, alternative):
    keys = ["local", "active", "emergency" if alternative else "suspended"]
    for values in itertools.product([None, False, True], repeat=3):
        observed = {
            "registered": True,
            "age": 20,
            **({"suspended": False} if alternative else {}),
            **{k: v for k, v in zip(keys, values, strict=True) if v is not None},
        }
        result, calls = decide(fixture(observed, action, alternative=alternative))
        worlds = {
            (b and (a or c)) if alternative else (a and b and not c)
            for a, b, c in itertools.product(
                *[(v,) if v is not None else (False, True) for v in values]
            )
        }
        expected = "yes" if worlds == {True} else "no" if worlds == {False} else "conditional"
        assert result["answer"] == expected, result
        assert [f["phase"] for f in calls] == [service.ITEM_PHASE, "scenario"]


@pytest.mark.parametrize("negative", [False, True])
def test_source_fact_has_no_model_observation_or_modal_bridge(negative):
    public, catalog, program, binding = fact_fixture()
    if negative:
        text = "An assistance hotline does not exist."
        public = public.model_copy(update={"policy_text": text})
        cat = catalog.model_dump(mode="json")
        cat["source_sha256"] = fingerprint(text)
        cat["clauses"][0].update(kind="negative", statement=text)
        catalog = SourceCatalog.model_validate(cat)
        program = program.model_copy(
            update={"source_sha256": catalog.source_sha256, "catalog_sha256": fingerprint(catalog)}
        )
        binding = bind(program, catalog, binding.goal)
    result, calls = decide((public, catalog, program, binding))
    assert result["answer"] == ("no" if negative else "yes"), result
    assert len(calls) == 1 and result[service.TRACE_KEY]["automatic_grounding"]


@pytest.mark.parametrize("unknown", [False, True])
def test_unrelated_unsupported_scope_requires_complete_source_and_question_evidence(unknown):
    result, calls = decide(unrelated_fixture(COMPLETE, unsupported=True, unknown=unknown))
    assert result["answer"] == ("abstain" if unknown else "yes"), result
    ledger = result[service.TRACE_KEY]["dependency_slice"]
    assert ledger["gap_relevance"][0]["query_relevant"] is unknown
    assert ledger["gap_relevance"][0]["source_unit_ids"] == ["u0006"]
    assert len(calls) == (1 if unknown else 2)


def test_unrelated_executable_rules_are_retained_but_their_safe_observations_are_not_requested():
    values = unrelated_fixture(COMPLETE)
    result, calls = decide(values)
    assert result["answer"] == "yes", result
    ledger = result[service.TRACE_KEY]["dependency_slice"]
    assert "parking_pass" in ledger["all_primitive_symbols"]
    assert "parking_pass" not in ledger["observation_symbols"]
    public, catalog, program, binding, _ = values
    _, _, policy, _ = compile_binding(public, document(public, catalog, program), binding)
    assert any(r.route_id == "r_parking" for r in policy.routes)
    assert "parking_pass" not in {c["symbol_id"] for c in calls[-1]["payload"]["facts"]}


def test_query_slice_cannot_hide_an_unrelated_potential_contradiction():
    public, catalog, program, binding, scenario = unrelated_fixture(COMPLETE, conflict=True)
    text = "The participant has a parking pass."
    start = len(public.scenario) + 1
    public = public.model_copy(update={"scenario": public.scenario + " " + text})
    scenario = scenario.model_copy(
        update={
            "observations": (
                *scenario.observations,
                Observation(
                    assertion=Expr.ref("parking_pass"),
                    evidence=(Citation(start=start, end=start + len(text), quote=text),),
                    interpretation="The scenario expressly confirms parking-pass possession.",
                ),
            )
        }
    )
    result, calls = decide((public, catalog, program, binding, scenario))
    assert result["answer"] == "abstain", result
    ledger = result[service.TRACE_KEY]["dependency_slice"]
    assert "parking_pass" in ledger["observation_symbols"]
    assert ledger["consistency_target_ids"]
    # The unchanged support preflight can stop the inconsistent source even
    # before observations. Either way, retaining the unrelated rules is vital.
    assert result["stop_code"] == "source_support_stop"
    assert result["proof_support"]["problems"]
    assert [f["phase"] for f in calls] == [service.ITEM_PHASE]


def test_returned_observation_outside_the_computed_slice_is_an_error_without_retry():
    public, catalog, program, binding, scenario = unrelated_fixture(COMPLETE)
    text = "The participant has a parking pass."
    start = len(public.scenario) + 1
    public = public.model_copy(update={"scenario": public.scenario + " " + text})
    scenario = scenario.model_copy(
        update={
            "observations": (
                *scenario.observations,
                Observation(
                    assertion=Expr.ref("parking_pass"),
                    evidence=(Citation(start=start, end=start + len(text), quote=text),),
                    interpretation="This extra observation was not among the supplied primitive cards.",
                ),
            )
        }
    )
    result, calls = decide((public, catalog, program, binding, scenario))
    assert result["status"] == "error" and result["repair_plan"]["owner"] == "scenario", result
    assert [f["phase"] for f in calls] == [service.ITEM_PHASE, "scenario"]


def test_preflight_collects_independent_faults_before_one_repair():
    public, catalog, program, _binding, _scenario = fixture(COMPLETE, nested=True)
    raw = program.model_dump(mode="json")
    raw["source_sha256"] = "0" * 64
    raw["predicates"][0]["unit_ids"] = ["unknown_unit"]
    raw["predicates"][1]["subject"] = "a different actor"
    raw["predicates"] = [p for p in raw["predicates"] if p["symbol"]["symbol_id"] != "local"]
    next(m for m in raw["clauses"] if m["clause_id"] == "active_pass")["applies_when"] = None
    next(m for m in raw["clauses"] if m["clause_id"] == "entry").update(kind="context")
    next(m for m in raw["clauses"] if m["clause_id"] == "entry").pop("when")
    with pytest.raises(PreflightFailure) as caught:
        compile_program(public.policy_text, catalog, raw)
    report = caught.value.report
    codes = {v["code"] for v in report["issues"]}
    assert {
        "source_binding",
        "primitive_evidence",
        "observation_subject",
        "missing_primitive",
        "nested_composition",
        "catalog_role",
    } <= codes
    frame = service.program_request(public.policy_text, catalog)
    repair = service.repair_request(frame, raw, caught.value)
    assert repair["payload"]["structural_diagnostics"]["report"] == report
    assert service.canonical_frame(repair) == repair
    with pytest.raises(ValueError, match="one structural repair"):
        service.repair_request(repair, raw, caught.value)


def test_surplus_declarations_are_warnings_missing_inputs_are_errors():
    public, catalog, program, binding, scenario = fixture(COMPLETE)
    raw = program.model_dump(mode="json")
    extra = dict(raw["predicates"][0])
    extra["symbol"] = {**extra["symbol"], "symbol_id": "surplus"}
    raw["predicates"].append(extra)
    program, _, policy, report = compile_program(public.policy_text, catalog, raw)
    assert report["valid"] and any(i.get("symbol_id") == "surplus" for i in report["warnings"])
    assert "surplus" not in {f.symbol_id for f in policy.facts}
    binding = bind(program, catalog, binding.goal)
    assert decide((public, catalog, program, binding, scenario))[0]["answer"] == "yes"
    raw["predicates"] = [p for p in raw["predicates"] if p["symbol"]["symbol_id"] != "local"]
    with pytest.raises(PreflightFailure) as caught:
        compile_program(public.policy_text, catalog, raw)
    assert any(
        i["code"] == "missing_primitive" and i["symbol_id"] == "local"
        for i in caught.value.report["issues"]
    )


def test_unknown_target_link_blocks_and_a_fabricated_exclusion_is_rejected():
    public, catalog, program, binding, scenario = fixture(COMPLETE)
    raw = binding.model_dump(mode="json")
    raw["links"][0].update(disposition="unresolved", question_symbol_id=None)
    unresolved = QuestionBinding.model_validate(raw)
    result, calls = decide((public, catalog, program, unresolved, scenario))
    assert result["answer"] == "abstain" and result["stop_code"] == "unresolved_source_relevance"
    assert len(calls) == 1
    raw["links"][0].update(disposition="excluded", exclusion_basis="decision_facet")
    with pytest.raises(PreflightFailure) as caught:
        compile_binding(public, document(public, catalog, program), raw)
    assert any(i["code"] == "unsupported_exclusion" for i in caught.value.report["issues"])


@pytest.mark.parametrize("level", ["eligibility", "approval", "award"])
def test_question_binding_cannot_upgrade_permission_to_another_decision_level(level):
    public, catalog, program, binding, _ = fixture(COMPLETE)
    raw = binding.model_dump(mode="json")
    raw["goal"]["contract"]["targets"][0]["level"] = level
    raw["goal"]["symbols"][0]["kind"] = "eligibility"
    with pytest.raises(PreflightFailure) as caught:
        compile_binding(public, document(public, catalog, program), raw)
    assert any(i["code"] == "decision_facet" for i in caught.value.report["issues"])


def test_nested_exemption_is_composed_without_becoming_a_grant_exception():
    result, _ = decide(fixture({**COMPLETE, "active": False, "exempt": True}, nested=True))
    assert result["answer"] == "yes", result
    assert "exemption" in result[service.TRACE_KEY]["dependency_slice"]["query_clause_ids"]


@pytest.mark.parametrize(
    "role,observed,expected",
    [
        ("grant", True, "yes"),
        ("grant", False, "abstain"),
        ("grant", None, "conditional"),
        ("negative", True, "no"),
        ("negative", False, "abstain"),
        ("necessary", False, "no"),
        ("necessary", True, "abstain"),
        ("discretion", True, "abstain"),
        ("procedure", True, "yes"),
    ],
)
def test_signed_open_world_and_necessary_meanings(role, observed, expected):
    result, _ = decide(simple_fixture(role, observed))
    assert result["answer"] == expected, result


def test_temporal_preflight_reports_missing_anchor_and_nested_composition_together():
    public, catalog, program, _binding, _scenario = fixture(COMPLETE, nested=True)
    cat = catalog.model_dump(mode="json")
    next(c for c in cat["clauses"] if c["clause_id"] == "local_scope")["kind"] = "temporal"
    catalog = SourceCatalog.model_validate(cat)
    raw = program.model_dump(mode="json")
    raw["catalog_sha256"] = fingerprint(catalog)
    next(c for c in raw["clauses"] if c["clause_id"] == "active_pass")["applies_when"] = None
    with pytest.raises(PreflightFailure) as caught:
        compile_program(public.policy_text, catalog, raw)
    assert {"temporal_anchor", "nested_composition"} <= {
        i["code"] for i in caught.value.report["issues"]
    }


def test_program_request_is_question_scenario_and_answer_mode_independent():
    public, catalog, program, binding, _ = fixture(COMPLETE)
    frame = service.program_request(public.policy_text, catalog)
    assert (
        not {"question", "scenario", "reference_context", "answer_mode", "expected_answer"}
        & frame["payload"].keys()
    )
    assert service.canonical_frame(frame) == frame
    doc = document(public, catalog, program)
    first = service.item_request(public, doc)
    changed = service.item_request(public.model_copy(update={"scenario": "A new context."}), doc)
    assert first["request_sha256"] != changed["request_sha256"]
    assert first["payload"]["source_document"] == changed["payload"]["source_document"]
    assert not {"routes", "clauses", "predicates", "units"} & QuestionBinding.model_fields.keys()
    assert not {"goal", "question", "scenario", "answer_mode"} & SourceProgram.model_fields.keys()
    assert json.loads(json.dumps(frame))["request_sha256"] == frame["request_sha256"]


def test_executable_source_is_compiled_once_and_its_reports_are_not_shared_mutable_state(
    monkeypatch,
):
    from app.translation import source_program_compiler as compiler

    public, catalog, program, binding, _ = fixture(COMPLETE)
    compiler._compiled_program.cache_clear()
    lower = compiler._lower_program
    calls = []

    def counted(*args):
        calls.append(1)
        return lower(*args)

    monkeypatch.setattr(compiler, "_lower_program", counted)
    doc = document(public, catalog, program)
    for _ in range(3):
        _, _, _, ledger = compile_binding(public, doc, binding)
        ledger["source_preflight"]["warnings"].append({"code": "caller_mutation"})
    assert calls == [1]
    assert not compile_program(public.policy_text, catalog, program)[3]["warnings"]
    changed = program.model_copy(
        update={"interpretation": program.interpretation + " New proposal."}
    )
    compile_program(public.policy_text, catalog, changed)
    assert calls == [1, 1]


def test_equal_gap_quotes_and_explanations_do_not_merge_different_factual_scopes():
    public, catalog, program, binding, _ = simple_fixture()
    cat, raw = catalog.model_dump(mode="json"), program.model_dump(mode="json")
    for sid in ["left_scope", "right_scope"]:
        cat["clauses"].append({**cat["clauses"][0], "clause_id": sid, "kind": "unsupported"})
        predicate = raw["predicates"][0]
        raw["predicates"].append({**predicate, "symbol": {**predicate["symbol"], "symbol_id": sid}})
        raw["clauses"].append(
            {
                "clause_id": sid,
                "kind": "unsupported",
                "cause": "unsupported_operator",
                "scope": "catalog_targets",
                "applies_when": Expr.ref(sid).model_dump(mode="json"),
                "interpretation": "This unsupported meaning is scoped to the stated primitive observation.",
            }
        )
    catalog = SourceCatalog.model_validate(cat)
    raw["catalog_sha256"] = fingerprint(catalog)
    program = SourceProgram.model_validate(raw)
    binding = bind(program, catalog, binding.goal)
    _, _, _, ledger = compile_binding(public, document(public, catalog, program), binding)
    assert {"permit", "left_scope", "right_scope"} == set(ledger["observation_symbols"])


def test_catalog_conflict_has_one_cited_document_revision_instead_of_an_invalid_grant():
    public, catalog, program, binding, scenario = procedure_catalog_conflict_fixture()
    result, _ = decide((public, catalog, program, binding, scenario))
    assert result["answer"] == "yes", result
    review = result[service.TRACE_KEY]["dependency_slice"]["source_preflight"]["catalog_review"]
    assert len(review["diagnosed_clauses"]) == len(review["revisions"]) == 1
    assert review["revisions"][0]["original"]["subject"]["level"] == "eligibility"
    assert review["revisions"][0]["replacement"]["subject"]["level"] == "application"
    assert catalog.clauses[0].subject.level == "eligibility"
    assert service.program_request(public.policy_text, catalog)["payload"]["catalog_diagnostics"]
    doc = document(public, catalog, program)
    frame = service.item_request(public, doc)
    assert frame["payload"]["source_targets"][0]["target"]["level"] == "application"
    raw = binding.model_dump(mode="json")
    raw["goal"]["contract"]["targets"][0]["level"] = "eligibility"
    raw["goal"]["symbols"][0]["kind"] = "eligibility"
    with pytest.raises(PreflightFailure) as caught:
        compile_binding(public, doc, raw)
    assert any(i["code"] == "decision_facet" for i in caught.value.report["issues"])


def test_unflagged_necessary_clause_cannot_be_promoted_by_catalog_revision():
    public, catalog, program, _, _ = simple_fixture("necessary")
    raw = program.model_dump(mode="json")
    raw["catalog_revisions"] = [
        {
            "clause_id": "pump",
            "kind": "grant",
            "subject": catalog.clauses[0].subject.model_dump(mode="json"),
            "governs": [],
            "evidence_unit_ids": ["u0001"],
            "interpretation": "This attempted promotion is not a permitted correction of a diagnosed catalog conflict.",
        }
    ]
    raw["predicates"][0]["subject"] = "different actor"
    with pytest.raises(PreflightFailure) as caught:
        compile_program(public.policy_text, catalog, raw)
    assert {"unjustified_catalog_revision", "observation_subject"} <= {
        i["code"] for i in caught.value.report["issues"]
    }


def test_catalog_revision_must_keep_all_original_source_unit_evidence():
    public, catalog, program, _, _ = procedure_catalog_conflict_fixture()
    raw = program.model_dump(mode="json")
    raw["catalog_revisions"][0]["evidence_unit_ids"] = ["unknown_unit"]
    with pytest.raises(PreflightFailure) as caught:
        compile_program(public.policy_text, catalog, raw)
    assert any(i["code"] == "catalog_revision_evidence" for i in caught.value.report["issues"])


def test_procedure_can_supply_an_explicit_governing_condition_without_a_decision_grant():
    public, catalog, program, binding, scenario = fixture(COMPLETE)
    cat = catalog.model_dump(mode="json")
    governor = next(c for c in cat["clauses"] if c["clause_id"] == "local_scope")
    governor.update(
        kind="procedure",
        subject=next(c for c in cat["clauses"] if c["clause_id"] == "entry")["subject"],
    )
    catalog = SourceCatalog.model_validate(cat)
    program = program.model_copy(update={"catalog_sha256": fingerprint(catalog)})
    binding = bind(program, catalog, binding.goal)
    result, _ = decide((public, catalog, program, binding, scenario))
    assert result["answer"] == "yes", result
    _, _, policy, _ = compile_binding(public, document(public, catalog, program), binding)
    assert not any(r.route_id == "r_local_scope" for r in policy.routes)
    assert any(g.condition_id == "g_local_scope" for r in policy.routes for g in r.prerequisites)


def test_shared_primitive_cards_are_grounded_to_the_bound_question_actor():
    public, catalog, program, binding, scenario = simple_fixture()
    raw = binding.model_dump(mode="json")
    raw["goal"]["symbols"][0]["actor"] = "Alice"
    raw["goal"]["contract"]["targets"][0]["actor"] = "Alice"
    binding = QuestionBinding.model_validate(raw)
    doc = document(public, catalog, program)
    _, goal, policy, _ = compile_binding(public, doc, binding)
    frame = service.scenario_request(public, goal, policy, binding, document=doc)
    context = frame["payload"]["facts"][0]["observation_context"]
    assert context["subject"] == "Alice" and context["source_subject"] == "operator"
    assert context["bound_targets"][0]["question"]["actor"] == "Alice"


def test_one_factual_vocabulary_cannot_merge_two_people_from_the_same_source_role():
    public, catalog, program, binding, _ = unrelated_fixture(COMPLETE)
    raw = binding.model_dump(mode="json")
    sid = raw["goal"]["symbols"][0]["symbol_id"]
    first = raw["goal"]["contract"]["targets"][0]
    first["actor"] = "Alice"
    raw["goal"]["symbols"][0]["actor"] = "Alice"
    second = {
        **first,
        "symbol_id": "question_parking",
        "actor": "Bob",
        "action": "park",
        "object": "vehicle",
    }
    raw["goal"]["contract"]["targets"].append(second)
    raw["goal"]["symbols"].append(
        {
            **raw["goal"]["symbols"][0],
            "symbol_id": "question_parking",
            "actor": "Bob",
            "object": "vehicle",
        }
    )
    raw["goal"]["query"] = Expr(
        op="and", args=(Expr.ref(sid), Expr.ref("question_parking"))
    ).model_dump(mode="json")
    parking = next(
        t for t, value in source_targets(catalog).items() if value["target"].action == "park"
    )
    link = next(value for value in raw["links"] if value["source_target_id"] == parking)
    link.update(disposition="mapped", question_symbol_id="question_parking", exclusion_basis=None)
    with pytest.raises(PreflightFailure) as caught:
        compile_binding(public, document(public, catalog, program), raw)
    assert any(i["code"] == "multiple_source_instances" for i in caught.value.report["issues"])
