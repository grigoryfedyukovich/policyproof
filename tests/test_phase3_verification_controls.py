from __future__ import annotations

from types import SimpleNamespace

import pytest
from app.compiler.z3_compiler import CompiledPolicy, Z3Context
from app.dsl.ast import BOOL, Claim, Expr, PolicyModule, SymbolDecl
from app.dsl.hashes import module_semantic_hash
from app.dsl.typecheck import DSLComplexityError, DSLValidationError, TypeEnvironment
from app.solvers.cvc5_runner import RecheckStatus, SecondarySolverRecheck
from app.verifier import verification
from app.verifier.models import Evidence, Finding
from app.verifier.verification import QueryResult, _internal_error, _unknown, _validate_witness

SAT = object()
UNSAT = object()
UNKNOWN = object()


@pytest.fixture
def module_claim_compiled() -> tuple[PolicyModule, Claim, CompiledPolicy]:
    module = PolicyModule(
        module_id="verification-controls",
        declarations=(
            SymbolDecl(symbol_id="p", name="P", sort=BOOL, description="premise"),
            SymbolDecl(symbol_id="c", name="C", sort=BOOL, description="conclusion"),
        ),
        rules=(),
    )
    claim = Claim(
        claim_id="claim",
        premise=Expr.ref("p"),
        conclusion=Expr.ref("c"),
        source_text="P implies C",
    )
    compiled = CompiledPolicy(
        module=module,
        env=TypeEnvironment.from_module(module),
        context=Z3Context(symbols={}, enums={}),
        base_constraints=[],
        rule_constraints=[],
        activations={},
        semantic_hash=module_semantic_hash(module),
    )
    return module, claim, compiled


def install_control_fakes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        verification,
        "z3",
        SimpleNamespace(sat=SAT, unsat=UNSAT, unknown=UNKNOWN, Not=lambda value: ("not", value)),
    )
    monkeypatch.setattr(verification, "validate_claim_expressions", lambda *args: None)
    monkeypatch.setattr(verification, "canonicalize_expr", lambda expr: expr)
    monkeypatch.setattr(
        verification,
        "compile_expr",
        lambda expr, context, **kwargs: "P" if expr.symbol_id == "p" else "C",
    )


def query(
    status: object, *, model: object | None = None, core: list[str] | None = None
) -> QueryResult:
    return QueryResult(status=status, model=model, core_rule_ids=core or [])


@pytest.mark.parametrize(
    ("statuses", "expected_keys"),
    [
        ([query(UNKNOWN)], ("premises",)),
        ([query(SAT), query(UNKNOWN)], ("premises", "premises_and_conclusion")),
        (
            [query(SAT), query(SAT), query(UNKNOWN)],
            ("premises", "premises_and_conclusion", "premises_and_not_conclusion"),
        ),
    ],
)
def test_solver_unknown_at_each_query_stage(
    monkeypatch: pytest.MonkeyPatch,
    module_claim_compiled: tuple[PolicyModule, Claim, CompiledPolicy],
    statuses: list[QueryResult],
    expected_keys: tuple[str, ...],
) -> None:
    module, claim, compiled = module_claim_compiled
    install_control_fakes(monkeypatch)
    iterator = iter(statuses)
    monkeypatch.setattr(verification, "_query", lambda *args, **kwargs: next(iterator))
    result = verification.verify_claim(module, claim, compiled=compiled)
    assert result.finding == Finding.SOLVER_UNKNOWN
    assert tuple(result.evidence.solver_statuses) == expected_keys
    assert result.independently_validated is False
    assert result.error is None


@pytest.mark.parametrize(
    ("raised", "expected"),
    [
        (DSLComplexityError("too deep"), Finding.TOO_COMPLEX),
        (DSLValidationError("bad model"), Finding.POLICY_MODEL_INVALID),
        (ValueError("bad canonical value"), Finding.POLICY_MODEL_INVALID),
    ],
)
def test_validation_failures_are_typed(
    monkeypatch: pytest.MonkeyPatch,
    module_claim_compiled: tuple[PolicyModule, Claim, CompiledPolicy],
    raised: Exception,
    expected: Finding,
) -> None:
    module, claim, compiled = module_claim_compiled
    install_control_fakes(monkeypatch)

    def fail(*args):
        raise raised

    monkeypatch.setattr(verification, "validate_claim_expressions", fail)
    result = verification.verify_claim(module, claim, compiled=compiled)
    assert result.finding == expected
    assert result.error == str(raised)
    assert result.independently_validated is False


def test_compiled_hash_mismatch_is_policy_model_invalid(
    monkeypatch: pytest.MonkeyPatch,
    module_claim_compiled: tuple[PolicyModule, Claim, CompiledPolicy],
) -> None:
    module, claim, compiled = module_claim_compiled
    install_control_fakes(monkeypatch)
    mismatched = CompiledPolicy(**{**compiled.__dict__, "semantic_hash": "wrong"})
    result = verification.verify_claim(module, claim, compiled=mismatched)
    assert result.finding == Finding.POLICY_MODEL_INVALID
    assert "compiled policy" in (result.error or "")


@pytest.mark.parametrize(
    ("first_status", "expected", "message"),
    [
        (UNSAT, Finding.IMPOSSIBLE_PREMISES, "impossible premises"),
    ],
)
def test_unsat_premises_with_successful_independent_recheck(
    monkeypatch: pytest.MonkeyPatch,
    module_claim_compiled: tuple[PolicyModule, Claim, CompiledPolicy],
    first_status: object,
    expected: Finding,
    message: str,
) -> None:
    module, claim, compiled = module_claim_compiled
    install_control_fakes(monkeypatch)
    monkeypatch.setattr(verification, "_query", lambda *args, **kwargs: query(first_status, core=["r1"]))
    monkeypatch.setattr(verification, "_recheck_unsat_core", lambda *args: True)
    result = verification.verify_claim(module, claim, compiled=compiled)
    assert result.finding == expected
    assert result.evidence.sufficient_rule_ids == ("r1",)
    assert result.independently_validated
    assert result.error is None


@pytest.mark.parametrize(
    ("sequence", "expected", "recheck_message"),
    [
        (
            [query(UNSAT, core=["r1"])],
            Finding.INTERNAL_VALIDATION_ERROR,
            "impossible premises",
        ),
        (
            [query(SAT), query(UNSAT, core=["r2"])],
            Finding.INTERNAL_VALIDATION_ERROR,
            "invalid conclusion",
        ),
        (
            [query(SAT), query(SAT, model={}), query(UNSAT, core=["r3"])],
            Finding.INTERNAL_VALIDATION_ERROR,
            "valid conclusion",
        ),
    ],
)
def test_failed_unsat_recheck_is_internal_error(
    monkeypatch: pytest.MonkeyPatch,
    module_claim_compiled: tuple[PolicyModule, Claim, CompiledPolicy],
    sequence: list[QueryResult],
    expected: Finding,
    recheck_message: str,
) -> None:
    module, claim, compiled = module_claim_compiled
    install_control_fakes(monkeypatch)
    iterator = iter(sequence)
    monkeypatch.setattr(verification, "_query", lambda *args, **kwargs: next(iterator))
    monkeypatch.setattr(verification, "_recheck_unsat_core", lambda *args: False)
    result = verification.verify_claim(module, claim, compiled=compiled)
    assert result.finding == expected
    assert recheck_message in (result.error or "")
    assert not result.independently_validated


def test_unsat_premises_and_conclusion_is_invalid(
    monkeypatch: pytest.MonkeyPatch,
    module_claim_compiled: tuple[PolicyModule, Claim, CompiledPolicy],
) -> None:
    module, claim, compiled = module_claim_compiled
    install_control_fakes(monkeypatch)
    iterator = iter([query(SAT), query(UNSAT, core=["r2"])])
    monkeypatch.setattr(verification, "_query", lambda *args, **kwargs: next(iterator))
    monkeypatch.setattr(verification, "_recheck_unsat_core", lambda *args: True)
    result = verification.verify_claim(module, claim, compiled=compiled)
    assert result.finding == Finding.INVALID
    assert result.evidence.sufficient_rule_ids == ("r2",)


class Rechecker:
    def __init__(self, status: RecheckStatus, detail: str | None = None) -> None:
        self.status = status
        self.detail = detail
        self.calls: list[int] = []

    def recheck_validity(self, module, claim, *, timeout_ms: int) -> SecondarySolverRecheck:
        self.calls.append(timeout_ms)
        return SecondarySolverRecheck(
            solver="secondary",
            solver_version="1",
            query_kind="PREMISES_AND_NOT_CONCLUSION",
            status=self.status,
            elapsed_ms=0,
            detail=self.detail,
        )


@pytest.mark.parametrize(
    ("status", "high_assurance", "expected", "validated"),
    [
        (RecheckStatus.CONFIRMED_UNSAT, False, Finding.VALID, True),
        (RecheckStatus.CONFIRMED_UNSAT, True, Finding.VALID, True),
        (RecheckStatus.DISAGREED_SAT, False, Finding.INTERNAL_VALIDATION_ERROR, False),
        (RecheckStatus.DISAGREED_SAT, True, Finding.INTERNAL_VALIDATION_ERROR, False),
        (RecheckStatus.ERROR, False, Finding.INTERNAL_VALIDATION_ERROR, False),
        (RecheckStatus.ERROR, True, Finding.INTERNAL_VALIDATION_ERROR, False),
        (RecheckStatus.UNKNOWN, False, Finding.VALID, True),
        (RecheckStatus.UNAVAILABLE, False, Finding.VALID, True),
        (RecheckStatus.UNKNOWN, True, Finding.SOLVER_UNKNOWN, False),
        (RecheckStatus.UNAVAILABLE, True, Finding.SOLVER_UNKNOWN, False),
    ],
)
def test_secondary_solver_policy_matrix(
    monkeypatch: pytest.MonkeyPatch,
    module_claim_compiled: tuple[PolicyModule, Claim, CompiledPolicy],
    status: RecheckStatus,
    high_assurance: bool,
    expected: Finding,
    validated: bool,
) -> None:
    module, claim, compiled = module_claim_compiled
    install_control_fakes(monkeypatch)
    iterator = iter([query(SAT), query(SAT, model={}), query(UNSAT, core=["r"])])
    monkeypatch.setattr(verification, "_query", lambda *args, **kwargs: next(iterator))
    monkeypatch.setattr(verification, "_recheck_unsat_core", lambda *args: True)
    rechecker = Rechecker(status, detail="secondary detail")
    result = verification.verify_claim(
        module,
        claim,
        compiled=compiled,
        high_assurance=high_assurance,
        secondary_timeout_ms=777,
        secondary_rechecker=rechecker,
    )
    assert result.finding == expected
    assert result.independently_validated is validated
    assert rechecker.calls == [777]
    assert result.evidence.solver_statuses["secondary_validity"] == status.value


def test_high_assurance_constructs_default_cvc5_rechecker(
    monkeypatch: pytest.MonkeyPatch,
    module_claim_compiled: tuple[PolicyModule, Claim, CompiledPolicy],
) -> None:
    module, claim, compiled = module_claim_compiled
    install_control_fakes(monkeypatch)
    iterator = iter([query(SAT), query(SAT, model={}), query(UNSAT)])
    monkeypatch.setattr(verification, "_query", lambda *args, **kwargs: next(iterator))
    monkeypatch.setattr(verification, "_recheck_unsat_core", lambda *args: True)
    rechecker = Rechecker(RecheckStatus.CONFIRMED_UNSAT)
    monkeypatch.setattr(verification, "CVC5Rechecker", lambda: rechecker)
    result = verification.verify_claim(module, claim, compiled=compiled, high_assurance=True)
    assert result.finding == Finding.VALID
    assert rechecker.calls == [2000]


@pytest.mark.parametrize(
    ("true_model", "false_model"),
    [(None, {}), ({}, None), (None, None)],
)
def test_sat_without_both_models_is_internal_error(
    monkeypatch: pytest.MonkeyPatch,
    module_claim_compiled: tuple[PolicyModule, Claim, CompiledPolicy],
    true_model: object | None,
    false_model: object | None,
) -> None:
    module, claim, compiled = module_claim_compiled
    install_control_fakes(monkeypatch)
    iterator = iter([query(SAT), query(SAT, model=true_model), query(SAT, model=false_model)])
    monkeypatch.setattr(verification, "_query", lambda *args, **kwargs: next(iterator))
    result = verification.verify_claim(module, claim, compiled=compiled)
    assert result.finding == Finding.INTERNAL_VALIDATION_ERROR
    assert "without returning both witness models" in (result.error or "")


def test_two_valid_witnesses_produce_satisfiable_not_entailed(
    monkeypatch: pytest.MonkeyPatch,
    module_claim_compiled: tuple[PolicyModule, Claim, CompiledPolicy],
) -> None:
    module, claim, compiled = module_claim_compiled
    install_control_fakes(monkeypatch)
    true_model, false_model = object(), object()
    iterator = iter([query(SAT), query(SAT, model=true_model), query(SAT, model=false_model)])
    monkeypatch.setattr(verification, "_query", lambda *args, **kwargs: next(iterator))
    assignments = iter([{"p": True, "c": True}, {"p": True, "c": False}])
    monkeypatch.setattr(verification, "decode_model", lambda *args: next(assignments))
    monkeypatch.setattr(verification, "_validate_witness", lambda *args, **kwargs: (True, None))
    result = verification.verify_claim(module, claim, compiled=compiled)
    assert result.finding == Finding.SATISFIABLE_BUT_NOT_ENTAILED
    assert result.evidence.supports_conclusion == {"p": True, "c": True}
    assert result.evidence.refutes_conclusion == {"p": True, "c": False}
    assert result.independently_validated


@pytest.mark.parametrize(
    ("validation_results", "message"),
    [
        ([(False, "true witness bad"), (True, None)], "true witness bad"),
        ([(True, None), (False, "false witness bad")], "false witness bad"),
        ([(False, None), (False, None)], "independent witness validation failed"),
    ],
)
def test_bad_witness_is_internal_error(
    monkeypatch: pytest.MonkeyPatch,
    module_claim_compiled: tuple[PolicyModule, Claim, CompiledPolicy],
    validation_results: list[tuple[bool, str | None]],
    message: str,
) -> None:
    module, claim, compiled = module_claim_compiled
    install_control_fakes(monkeypatch)
    iterator = iter([query(SAT), query(SAT, model=object()), query(SAT, model=object())])
    monkeypatch.setattr(verification, "_query", lambda *args, **kwargs: next(iterator))
    monkeypatch.setattr(verification, "decode_model", lambda *args: {"p": True, "c": True})
    validations = iter(validation_results)
    monkeypatch.setattr(
        verification, "_validate_witness", lambda *args, **kwargs: next(validations)
    )
    result = verification.verify_claim(module, claim, compiled=compiled)
    assert result.finding == Finding.INTERNAL_VALIDATION_ERROR
    assert message in (result.error or "")


@pytest.mark.parametrize(
    ("assignment", "expected_conclusion", "valid", "message"),
    [
        ({"p": True, "c": True}, True, True, None),
        ({"p": True, "c": False}, False, True, None),
        ({"p": False, "c": True}, True, False, "does not satisfy the premise"),
        ({"p": True, "c": False}, True, False, "disagrees with the solver"),
    ],
)
def test_validate_witness_semantics(
    module_claim_compiled: tuple[PolicyModule, Claim, CompiledPolicy],
    assignment: dict[str, bool],
    expected_conclusion: bool,
    valid: bool,
    message: str | None,
) -> None:
    module, claim, _ = module_claim_compiled
    result, detail = _validate_witness(
        module,
        claim.premise,
        claim.conclusion,
        assignment,
        expected_conclusion=expected_conclusion,
    )
    assert result is valid
    if message is None:
        assert detail is None
    else:
        assert message in (detail or "")


def test_validate_witness_reports_assignment_failures(
    module_claim_compiled: tuple[PolicyModule, Claim, CompiledPolicy],
) -> None:
    module, claim, _ = module_claim_compiled
    valid, detail = _validate_witness(
        module,
        claim.premise,
        claim.conclusion,
        {"p": True},
        expected_conclusion=True,
    )
    assert not valid
    assert "missing symbol c" in (detail or "")


def test_validate_witness_converts_unexpected_evaluator_error(
    monkeypatch: pytest.MonkeyPatch,
    module_claim_compiled: tuple[PolicyModule, Claim, CompiledPolicy],
) -> None:
    module, claim, _ = module_claim_compiled
    monkeypatch.setattr(verification, "get_assignment_failures", lambda *args: [])
    monkeypatch.setattr(
        verification,
        "evaluate",
        lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("boom")),
    )
    valid, detail = _validate_witness(
        module,
        claim.premise,
        claim.conclusion,
        {"p": True, "c": True},
        expected_conclusion=True,
    )
    assert not valid
    assert detail == "unexpected evaluator error: RuntimeError"


def test_internal_error_helper_preserves_evidence(
    module_claim_compiled: tuple[PolicyModule, Claim, CompiledPolicy],
) -> None:
    module, claim, _ = module_claim_compiled
    evidence = Evidence(note="kept")
    result = _internal_error(module, claim, "hash", evidence, "failure")
    assert result.finding == Finding.INTERNAL_VALIDATION_ERROR
    assert result.policy_semantic_hash == "hash"
    assert result.evidence is evidence
    assert result.error == "failure"


def test_unknown_helper_preserves_statuses(
    module_claim_compiled: tuple[PolicyModule, Claim, CompiledPolicy],
) -> None:
    module, claim, _ = module_claim_compiled
    result = _unknown(module, claim, "hash", {"premises": "unknown"})
    assert result.finding == Finding.SOLVER_UNKNOWN
    assert result.evidence.solver_statuses == {"premises": "unknown"}
    assert result.evidence.note == "Solver returned unknown or timed out."
