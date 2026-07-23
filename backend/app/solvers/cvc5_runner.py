from __future__ import annotations

import time
from enum import StrEnum
from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field

from app.compiler.smtlib_compiler import VerificationQueryKind, verification_query_to_smt2
from app.dsl.ast import Claim, PolicyModule


class RecheckStatus(StrEnum):
    CONFIRMED_UNSAT = "CONFIRMED_UNSAT"
    DISAGREED_SAT = "DISAGREED_SAT"
    UNKNOWN = "UNKNOWN"
    UNAVAILABLE = "UNAVAILABLE"
    ERROR = "ERROR"


class SecondarySolverRecheck(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    solver: str
    solver_version: str | None = None
    query_kind: VerificationQueryKind
    status: RecheckStatus
    raw_result: str | None = None
    elapsed_ms: float = Field(ge=0)
    detail: str | None = None


class ValidityRechecker(Protocol):
    solver_name: str

    def recheck_validity(
        self,
        module: PolicyModule,
        claim: Claim,
        *,
        timeout_ms: int,
    ) -> SecondarySolverRecheck: ...


def _with_explicit_logic(smt2: str) -> str:
    for line in smt2.splitlines():
        if line.lstrip().startswith("(set-logic"):
            return smt2
    return "(set-logic ALL)\n" + smt2


class CVC5Rechecker:
    """Replay the exact SMT-LIB validity query through cvc5.

    The adapter deliberately consumes the exported SMT-LIB instead of rebuilding
    the AST with a second compiler. This checks the primary compiler's emitted
    query against an independent solver implementation and keeps an auditable
    text artifact for offline replay.
    """

    solver_name = "cvc5"

    def recheck_validity(
        self,
        module: PolicyModule,
        claim: Claim,
        *,
        timeout_ms: int,
    ) -> SecondarySolverRecheck:
        started = time.perf_counter()
        query_kind = VerificationQueryKind.PREMISES_AND_NOT_CONCLUSION
        try:
            import cvc5
        except ImportError:
            return SecondarySolverRecheck(
                solver=self.solver_name,
                query_kind=query_kind,
                status=RecheckStatus.UNAVAILABLE,
                elapsed_ms=(time.perf_counter() - started) * 1_000,
                detail="cvc5 Python bindings are not installed",
            )

        try:
            smt2 = verification_query_to_smt2(module, claim, query_kind)
            solver = cvc5.Solver()
            solver.setOption("tlimit-per", str(timeout_ms))
            symbol_manager = cvc5.SymbolManager(solver)
            parser = cvc5.InputParser(solver, symbol_manager)
            parser.setStringInput(
                cvc5.InputLanguage.SMT_LIB_2_6,
                _with_explicit_logic(smt2),
                f"policyproof:{module.module_id}:{claim.claim_id}",
            )
            check_result: str | None = None
            while not parser.done():
                command = parser.nextCommand()
                if command.isNull():
                    break
                output = command.invoke(solver, symbol_manager)
                if command.getCommandName() == "check-sat":
                    check_result = str(output).strip().casefold()
            version = str(solver.getVersion())
            elapsed_ms = (time.perf_counter() - started) * 1_000
            if check_result == "unsat":
                status = RecheckStatus.CONFIRMED_UNSAT
                detail = None
            elif check_result == "sat":
                status = RecheckStatus.DISAGREED_SAT
                detail = "cvc5 found a countermodel for a Z3-valid claim"
            elif check_result == "unknown":
                status = RecheckStatus.UNKNOWN
                detail = "cvc5 returned unknown or reached its time limit"
            else:
                status = RecheckStatus.ERROR
                detail = "SMT-LIB replay produced no check-sat result"
            return SecondarySolverRecheck(
                solver=self.solver_name,
                solver_version=version,
                query_kind=query_kind,
                status=status,
                raw_result=check_result,
                elapsed_ms=elapsed_ms,
                detail=detail,
            )
        except Exception as error:  # boundary around optional native bindings
            return SecondarySolverRecheck(
                solver=self.solver_name,
                query_kind=query_kind,
                status=RecheckStatus.ERROR,
                elapsed_ms=(time.perf_counter() - started) * 1_000,
                detail=f"{type(error).__name__}: {error}",
            )
