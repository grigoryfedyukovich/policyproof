from __future__ import annotations

import sys
from types import SimpleNamespace

import pytest
from app.compiler import smtlib_compiler
from app.compiler.smtlib_compiler import (
    VerificationQueryKind,
    policy_to_smt2,
    verification_query_to_smt2,
)
from app.dsl.ast import Claim, Expr, PolicyModule
from app.solvers import cvc5_runner
from app.solvers.cvc5_runner import CVC5Rechecker, RecheckStatus, _with_explicit_logic


class RecordingSolver:
    instances: list[RecordingSolver] = []

    def __init__(self) -> None:
        self.add_calls: list[tuple[object, ...]] = []
        self.__class__.instances.append(self)

    def add(self, *items: object) -> None:
        self.add_calls.append(items)

    def to_smt2(self) -> str:
        flattened: list[str] = []
        for call in self.add_calls:
            for item in call:
                values = item if isinstance(item, list) else [item]
                flattened.extend(str(value) for value in values)
        return "SMT2:" + "|".join(flattened)


@pytest.fixture
def fake_compiled() -> SimpleNamespace:
    return SimpleNamespace(
        base_constraints=["base-a", "base-b"],
        rule_constraints=["rule-a"],
        activations={"r1": "activate-r1", "r2": "activate-r2"},
        context=object(),
    )


@pytest.fixture
def module_and_claim() -> tuple[PolicyModule, Claim]:
    module = PolicyModule(module_id="m", declarations=(), rules=())
    claim = Claim(
        claim_id="c",
        premise=Expr.boolean(True),
        conclusion=Expr.boolean(False),
        source_text="claim",
    )
    return module, claim


def install_fake_z3(monkeypatch: pytest.MonkeyPatch) -> None:
    RecordingSolver.instances.clear()
    monkeypatch.setattr(
        smtlib_compiler,
        "z3",
        SimpleNamespace(Solver=RecordingSolver, Not=lambda value: f"NOT({value})"),
    )


def test_policy_to_smt2_adds_constraints_in_stable_layers(
    monkeypatch: pytest.MonkeyPatch,
    fake_compiled: SimpleNamespace,
    module_and_claim: tuple[PolicyModule, Claim],
) -> None:
    install_fake_z3(monkeypatch)
    module, _ = module_and_claim
    result = policy_to_smt2(module, compiled=fake_compiled)
    assert result == "SMT2:base-a|base-b|rule-a|activate-r1|activate-r2"
    assert RecordingSolver.instances[-1].add_calls == [
        (["base-a", "base-b"],),
        (["rule-a"],),
        (["activate-r1", "activate-r2"],),
    ]


def test_policy_to_smt2_compiles_when_precompiled_policy_not_supplied(
    monkeypatch: pytest.MonkeyPatch,
    fake_compiled: SimpleNamespace,
    module_and_claim: tuple[PolicyModule, Claim],
) -> None:
    install_fake_z3(monkeypatch)
    module, _ = module_and_claim
    calls: list[PolicyModule] = []
    monkeypatch.setattr(
        smtlib_compiler,
        "compile_policy",
        lambda value: calls.append(value) or fake_compiled,
    )
    policy_to_smt2(module)
    assert calls == [module]


@pytest.mark.parametrize(
    ("kind", "expected_tail"),
    [
        (VerificationQueryKind.PREMISES, "PREMISE"),
        (
            VerificationQueryKind.PREMISES_AND_CONCLUSION,
            "PREMISE|CONCLUSION",
        ),
        (
            VerificationQueryKind.PREMISES_AND_NOT_CONCLUSION,
            "PREMISE|NOT(CONCLUSION)",
        ),
    ],
)
def test_verification_query_to_smt2_kind_matrix(
    monkeypatch: pytest.MonkeyPatch,
    fake_compiled: SimpleNamespace,
    module_and_claim: tuple[PolicyModule, Claim],
    kind: VerificationQueryKind,
    expected_tail: str,
) -> None:
    install_fake_z3(monkeypatch)
    module, claim = module_and_claim
    compiled_exprs: list[Expr] = []

    def fake_compile(expr: Expr, _context: object, **_kwargs: object) -> str:
        compiled_exprs.append(expr)
        return "PREMISE" if len(compiled_exprs) == 1 else "CONCLUSION"

    monkeypatch.setattr(smtlib_compiler, "compile_expr", fake_compile)
    monkeypatch.setattr(smtlib_compiler, "canonicalize_expr", lambda expr: expr)
    result = verification_query_to_smt2(module, claim, kind, compiled=fake_compiled)
    assert result.endswith(expected_tail)
    assert compiled_exprs == [claim.premise, claim.conclusion]


def test_verification_query_rejects_unknown_kind(
    monkeypatch: pytest.MonkeyPatch,
    fake_compiled: SimpleNamespace,
    module_and_claim: tuple[PolicyModule, Claim],
) -> None:
    install_fake_z3(monkeypatch)
    module, claim = module_and_claim
    monkeypatch.setattr(
        smtlib_compiler, "compile_expr", lambda expr, context, **kwargs: str(expr.op)
    )
    monkeypatch.setattr(smtlib_compiler, "canonicalize_expr", lambda expr: expr)
    with pytest.raises(ValueError, match="unsupported verification query kind"):
        verification_query_to_smt2(module, claim, "BOGUS", compiled=fake_compiled)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("(check-sat)\n", "(set-logic ALL)\n(check-sat)\n"),
        ("(set-logic QF_LIA)\n(check-sat)\n", "(set-logic QF_LIA)\n(check-sat)\n"),
        (
            "; (set-logic in comment)\n(check-sat)",
            "(set-logic ALL)\n; (set-logic in comment)\n(check-sat)",
        ),
    ],
)
def test_with_explicit_logic(source: str, expected: str) -> None:
    assert _with_explicit_logic(source) == expected


class FakeCommand:
    def __init__(self, name: str, output: str | Exception) -> None:
        self.name = name
        self.output = output

    def isNull(self) -> bool:
        return False

    def invoke(self, solver: object, manager: object) -> str:
        if isinstance(self.output, Exception):
            raise self.output
        return self.output

    def getCommandName(self) -> str:
        return self.name


class NullCommand(FakeCommand):
    def __init__(self) -> None:
        super().__init__("", "")

    def isNull(self) -> bool:
        return True


class FakeInputParser:
    commands: list[FakeCommand] = []
    last_input: tuple[object, ...] | None = None

    def __init__(self, solver: object, manager: object) -> None:
        self._commands = list(self.__class__.commands)

    def setStringInput(self, *args: object) -> None:
        self.__class__.last_input = args

    def done(self) -> bool:
        return not self._commands

    def nextCommand(self) -> FakeCommand:
        return self._commands.pop(0)


class FakeCVC5Solver:
    options: list[tuple[str, str]] = []

    def setOption(self, name: str, value: str) -> None:
        self.__class__.options.append((name, value))

    def getVersion(self) -> str:
        return "fake-1.0"


def fake_cvc5_module(commands: list[FakeCommand]) -> SimpleNamespace:
    FakeInputParser.commands = commands
    FakeInputParser.last_input = None
    FakeCVC5Solver.options = []
    return SimpleNamespace(
        Solver=FakeCVC5Solver,
        SymbolManager=lambda solver: object(),
        InputParser=FakeInputParser,
        InputLanguage=SimpleNamespace(SMT_LIB_2_6="SMT_LIB_2_6"),
    )


@pytest.mark.parametrize(
    ("raw", "expected_status", "detail_fragment"),
    [
        ("unsat", RecheckStatus.CONFIRMED_UNSAT, None),
        ("UNSAT\n", RecheckStatus.CONFIRMED_UNSAT, None),
        ("sat", RecheckStatus.DISAGREED_SAT, "countermodel"),
        ("unknown", RecheckStatus.UNKNOWN, "time limit"),
        ("garbage", RecheckStatus.ERROR, "no check-sat"),
    ],
)
def test_cvc5_recheck_result_matrix(
    monkeypatch: pytest.MonkeyPatch,
    module_and_claim: tuple[PolicyModule, Claim],
    raw: str,
    expected_status: RecheckStatus,
    detail_fragment: str | None,
) -> None:
    module, claim = module_and_claim
    monkeypatch.setitem(
        sys.modules,
        "cvc5",
        fake_cvc5_module([FakeCommand("set-logic", ""), FakeCommand("check-sat", raw)]),
    )
    monkeypatch.setattr(cvc5_runner, "verification_query_to_smt2", lambda *args: "(check-sat)")
    result = CVC5Rechecker().recheck_validity(module, claim, timeout_ms=321)
    assert result.status == expected_status
    assert result.solver == "cvc5"
    assert result.solver_version == "fake-1.0"
    assert result.query_kind == VerificationQueryKind.PREMISES_AND_NOT_CONCLUSION
    assert result.raw_result == raw.strip().casefold()
    assert result.elapsed_ms >= 0
    assert FakeCVC5Solver.options == [("tlimit-per", "321")]
    assert FakeInputParser.last_input == (
        "SMT_LIB_2_6",
        "(set-logic ALL)\n(check-sat)",
        "policyproof:m:c",
    )
    if detail_fragment is None:
        assert result.detail is None
    else:
        assert detail_fragment in (result.detail or "")


def test_cvc5_recheck_returns_unavailable_without_bindings(
    monkeypatch: pytest.MonkeyPatch,
    module_and_claim: tuple[PolicyModule, Claim],
) -> None:
    module, claim = module_and_claim
    monkeypatch.delitem(sys.modules, "cvc5", raising=False)
    real_import = __import__

    def rejecting_import(name: str, *args, **kwargs):
        if name == "cvc5":
            raise ImportError("not installed")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr("builtins.__import__", rejecting_import)
    result = CVC5Rechecker().recheck_validity(module, claim, timeout_ms=10)
    assert result.status == RecheckStatus.UNAVAILABLE
    assert result.solver_version is None
    assert "not installed" in (result.detail or "")


def test_cvc5_recheck_stops_on_null_command(
    monkeypatch: pytest.MonkeyPatch,
    module_and_claim: tuple[PolicyModule, Claim],
) -> None:
    module, claim = module_and_claim
    monkeypatch.setitem(
        sys.modules,
        "cvc5",
        fake_cvc5_module([NullCommand(), FakeCommand("check-sat", "unsat")]),
    )
    monkeypatch.setattr(cvc5_runner, "verification_query_to_smt2", lambda *args: "(check-sat)")
    result = CVC5Rechecker().recheck_validity(module, claim, timeout_ms=10)
    assert result.status == RecheckStatus.ERROR
    assert result.raw_result is None


@pytest.mark.parametrize(
    "error",
    [
        RuntimeError("parser failed"),
        ValueError("invalid command"),
        OSError("native boundary failed"),
    ],
)
def test_cvc5_recheck_converts_native_exceptions_to_typed_error(
    monkeypatch: pytest.MonkeyPatch,
    module_and_claim: tuple[PolicyModule, Claim],
    error: Exception,
) -> None:
    module, claim = module_and_claim
    monkeypatch.setitem(
        sys.modules,
        "cvc5",
        fake_cvc5_module([FakeCommand("check-sat", error)]),
    )
    monkeypatch.setattr(cvc5_runner, "verification_query_to_smt2", lambda *args: "(check-sat)")
    result = CVC5Rechecker().recheck_validity(module, claim, timeout_ms=10)
    assert result.status == RecheckStatus.ERROR
    assert type(error).__name__ in (result.detail or "")
    assert str(error) in (result.detail or "")


def test_cvc5_recheck_converts_smt_export_failure_to_error(
    monkeypatch: pytest.MonkeyPatch,
    module_and_claim: tuple[PolicyModule, Claim],
) -> None:
    module, claim = module_and_claim
    monkeypatch.setitem(sys.modules, "cvc5", fake_cvc5_module([]))

    def fail_export(*args, **kwargs):
        raise RuntimeError("export failed")

    monkeypatch.setattr(cvc5_runner, "verification_query_to_smt2", fail_export)
    result = CVC5Rechecker().recheck_validity(module, claim, timeout_ms=10)
    assert result.status == RecheckStatus.ERROR
    assert result.raw_result is None
    assert "RuntimeError: export failed" == result.detail
