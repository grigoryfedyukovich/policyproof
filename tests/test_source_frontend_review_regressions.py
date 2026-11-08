"""Cross-stack and adversarial controls found by reviewing the source frontend."""

import pytest
from app.dsl.ast import Expr
from app.translation.formula_models import FormulaReply, FormulaRule, FormulaSymbol
from app.translation.source_frontend import (
    ConditionalFactualGuard,
    FrontendPreflightError,
    SourceInventoryDraft,
    TargetOutputBinding,
    compile_guard,
    validate_neutral_formula_skeleton,
)
from test_source_frontend_admission import denver_inventory, denver_source
from test_source_frontend_pilot import author_complete, common, run_case
from test_source_frontend_preflight import inventory, source_request


def test_legacy_benchmark_exports_match_the_prospective_native_schemas():
    from bench import solver_first_measurement as legacy

    # The historical entrypoint is hash-pinned; extraction must not rewrite it.
    assert legacy.FormulaReply.model_json_schema() == FormulaReply.model_json_schema()
    assert legacy.FormulaSymbol.model_json_schema() == FormulaSymbol.model_json_schema()
    assert legacy.FormulaRule.model_json_schema() == FormulaRule.model_json_schema()


def test_legacy_benchmark_bytes_still_match_the_registered_base():
    import hashlib
    import json
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    manifest = json.loads((root / "profiles/base-stage2-manifest.json").read_bytes())
    entry = next(e for e in manifest["files"] if e["path"] == "bench/solver_first_measurement.py")
    assert hashlib.sha256((root / entry["source"]).read_bytes()).hexdigest() == entry["sha256"]


def test_shared_citation_retains_exact_text_validation():
    from app.translation.formula_models import Citation

    cite = Citation(start=0, end=4, quote="Pass")
    cite.check("Pass required.")
    with pytest.raises(ValueError, match="does not match"):
        cite.check("Fail required.")


@pytest.mark.parametrize("guard", [False, True])
def test_numeric_requirement_and_applicability_are_not_boolean_conditions(guard):
    raw = inventory(source_request()).model_dump(mode="json")
    raw["predicates"][0]["sort"] = "Int"
    if guard:
        raw["requirements"][0]["assertion"] = dict(
            op="gt", left=dict(op="ref", symbol_id="has_pass"), right=dict(op="int", int_value=0)
        )
        raw["requirements"][0]["applies_when"] = dict(
            kind="conditional",
            expression=dict(op="ref", symbol_id="has_pass"),
            predicate_ids=["has_pass"],
        )
    with pytest.raises(ValueError, match="Boolean expression required"):
        SourceInventoryDraft.model_validate(raw)


@pytest.mark.parametrize(
    "bad",
    [
        dict(op="and", args=[dict(op="ref", symbol_id="has_pass"), dict(op="int", int_value=1)]),
        dict(
            op="and",
            args=[
                dict(op="ref", symbol_id="has_pass"),
                dict(op="forall", group_id="undeclared", attribute="eligible"),
            ],
        ),
    ],
)
def test_nested_sort_and_undeclared_group_errors_fail_locally(bad):
    raw = inventory(source_request()).model_dump(mode="json")
    raw["requirements"][0]["assertion"] = bad
    with pytest.raises(ValueError, match="requires Bool|unknown group"):
        SourceInventoryDraft.model_validate(raw)


def test_valid_numeric_threshold_remains_expressible():
    raw = inventory(source_request()).model_dump(mode="json")
    raw["predicates"][0]["sort"] = "Real"
    raw["requirements"][0]["assertion"] = dict(
        op="lt", left=dict(op="ref", symbol_id="has_pass"), right=dict(op="int", int_value=44)
    )
    assert SourceInventoryDraft.model_validate(raw)


@pytest.mark.parametrize(
    "query",
    [
        dict(op="not", arg=dict(op="ref", symbol_id="answer")),
        dict(
            op="eq", left=dict(op="ref", symbol_id="answer"), right=dict(op="bool", bool_value=True)
        ),
        dict(
            op="eq",
            left=dict(op="ref", symbol_id="answer"),
            right=dict(op="ref", symbol_id="answer"),
        ),
    ],
)
def test_fixed_question_cannot_be_replaced_by_expression_over_same_output(query):
    with pytest.raises(ValueError, match="exactly the bound output reference"):
        TargetOutputBinding(
            target_sha256="1" * 64,
            output_symbol_id="answer",
            output_description="Frozen question.",
            query=Expr.model_validate(query),
        )


def test_public_guard_compiler_rechecks_actual_executable_inventory():
    inv = denver_inventory(denver_source())
    guard = ConditionalFactualGuard(
        expression=Expr.ref("is_educator"), predicate_ids=["has_primary_account"]
    )
    with pytest.raises(FrontendPreflightError, match="predicate inventory differs"):
        compile_guard(guard, inv)


def test_native_parser_boundary_rejects_a_numeric_question():
    raw = dict(
        declarations=[dict(symbol_id="age", sort="Int", role="fact", description="Age.")],
        premise=dict(op="bool", bool_value=True),
        query=dict(op="ref", symbol_id="age"),
        interpretation="Malformed numeric question.",
    )
    with pytest.raises(FrontendPreflightError, match="formula query"):
        validate_neutral_formula_skeleton(raw)


def test_output_name_collision_is_reported_without_an_initial_call():
    def author(request):
        raw = author_complete(request)
        raw["predicates"][0]["symbol_id"] = "answer"
        raw["requirements"][0]["assertion"]["arg"]["symbol_id"] = "answer"
        return raw

    dispatched = []
    result = run_case(**common(source_author=author, initial_dispatcher=dispatched.append))
    assert result["status"] == "SOURCE_ADMISSION_FAILED"
    assert result["error_code"] == "role_binding"
    assert result["calls"]["total"] == 2 and not dispatched


@pytest.mark.parametrize(
    "phase,expected", [("source_author", 1), ("source_review", 2), ("initial_dispatch", 3)]
)
def test_provider_failure_keeps_exact_attempt_accounting(phase, expected):
    def failed(_):
        raise RuntimeError("Synthetic provider failure")

    key = {
        "source_author": "source_author",
        "source_review": "source_reviewer",
        "initial_dispatch": "initial_dispatcher",
    }[phase]
    result = run_case(**common(**{key: failed}))
    assert result["calls"]["total"] == expected
    assert result["error_code"] == "provider_error" and result["phase"] == phase
    assert result["status"] == (
        "INITIAL_DISPATCH_FAILED" if phase == "initial_dispatch" else "SOURCE_ADMISSION_FAILED"
    )


def test_invalid_operator_source_request_consumes_no_calls():
    result = run_case(
        **common(citation_catalog=[dict(citation_id="bad", start=0, end=1, quote="wrong")])
    )
    assert result["status"] == "SOURCE_ADMISSION_FAILED" and result["calls"]["total"] == 0


@pytest.mark.parametrize("role,total", [("author", 1), ("reviewer", 2), ("initial", 3)])
def test_callback_cannot_mutate_an_already_frozen_request(role, total):
    from test_source_frontend_pilot import reviewer_complete

    def author(request):
        value = author_complete(request)
        request.inventory_schema.clear()
        return value

    def reviewer(request):
        value = reviewer_complete(request)
        request.review_schema.clear()
        return value

    def initial(request):
        request.formula_schema.clear()
        return {}

    key, callback = {
        "author": ("source_author", author),
        "reviewer": ("source_reviewer", reviewer),
        "initial": ("initial_dispatcher", initial),
    }[role]
    result = run_case(**common(**{key: callback}))
    assert result["error_code"] == "byte_binding" and result["calls"]["total"] == total
