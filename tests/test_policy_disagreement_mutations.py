from app.compiler.evaluator import evaluate
from app.dsl.ast import BOOL, INT, Expr, PolicyModule, SymbolDecl
from app.dsl.typecheck import TypeEnvironment, infer_sort

from bench.policy_authoring_feedback.logic import formula
from bench.policy_disagreement.mutations import edits, expr_data


def environment(**fields):
    return TypeEnvironment.from_module(
        PolicyModule(
            module_id="mutant_tests",
            rules=(),
            declarations=tuple(
                SymbolDecl(
                    symbol_id=key,
                    name=key,
                    description=key,
                    sort=INT if kind is int else BOOL,
                )
                for key, kind in fields.items()
            ),
        )
    )


def test_strict_threshold_and_shifted_interval_keep_the_target_typed():
    fields = {"income": int, "year": int}
    original = formula("income > 100 and 2018 <= year <= 2025", fields)
    env = environment(**fields)
    mutations = list(edits(original, env))
    assert {edit.kind for edit in mutations} >= {
        "boundary_strictness",
        "integer_bound_down",
        "integer_bound_up",
        "and_or",
    }
    inclusive = next(
        edit
        for edit in mutations
        if edit.kind == "boundary_strictness" and edit.location == ("args", 0)
    )
    assert not evaluate(original, {"income": 100, "year": 2020})
    assert evaluate(inclusive.alternative, {"income": 100, "year": 2020})
    assert evaluate(original, {"income": 101, "year": 2025})
    shifted = [
        edit
        for edit in mutations
        if edit.kind == "boundary_strictness"
        and not evaluate(edit.alternative, {"income": 101, "year": 2025})
    ]
    assert shifted
    for edit in mutations:
        rebuilt = Expr.model_validate(expr_data(edit.alternative))
        assert infer_sort(rebuilt, env) == BOOL


def test_exception_scope_moves_both_ways_without_changing_the_input_vocabulary():
    fields = dict.fromkeys(("reader", "editor", "suspended"), bool)
    env = environment(**fields)
    wide = formula("(reader or editor) and not suspended", fields)
    narrow = formula("reader or (editor and not suspended)", fields)
    assignment = {"reader": True, "editor": False, "suspended": True}
    assert not evaluate(wide, assignment)
    assert evaluate(narrow, assignment)
    assert any(
        evaluate(edit.alternative, assignment)
        for edit in edits(wide, env)
        if edit.kind == "gate_one_branch"
    )
    assert any(
        not evaluate(edit.alternative, assignment)
        for edit in edits(narrow, env)
        if edit.kind == "gate_all_branches"
    )


def test_implication_equivalence_is_reversible_and_logs_root_edit():
    fields = dict.fromkeys(("a", "b"), bool)
    env = environment(**fields)
    implication = Expr.model_validate(
        {
            "op": "implies",
            "antecedent": {"op": "ref", "symbol_id": "a"},
            "consequent": {"op": "ref", "symbol_id": "b"},
        }
    )
    edit = next(
        edit for edit in edits(implication, env) if edit.kind == "implication_to_equivalence"
    )
    assert edit.location == ()
    assert evaluate(implication, {"a": False, "b": True})
    assert not evaluate(edit.alternative, {"a": False, "b": True})
    assert any(row.alternative == implication for row in edits(edit.alternative, env))
