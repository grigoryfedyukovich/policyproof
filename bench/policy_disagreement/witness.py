"""Compare alternate decisions under the same typed inputs and replay every model."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import product

import z3
from app.compiler.evaluator import evaluate
from app.compiler.z3_compiler import Z3Context, compile_expr
from app.dsl.ast import BOOL, INT, Expr, PolicyModule, SymbolDecl
from app.dsl.typecheck import TypeEnvironment, infer_sort

CEDAR_FIELDS = ("member", "owner", "restricted", "suspended", "edit", "approved")
SARA_FIELDS = ("joint_return", "surviving_spouse", "tax_year", "agi_usd")
SARA_INCOMES = (0, 299998, 299999, 300000, 300001, 300002, 300135, 600000, 700000)
TIMEOUT_MS = 2_000


@dataclass(frozen=True)
class Theory:
    decision: Expr
    rules: tuple[Expr, ...] = ()


@dataclass(frozen=True)
class Possible:
    status: str
    values: tuple[bool, ...] = ()
    examples: tuple[dict[str, bool | int], ...] = ()
    reason: str | None = None


class Domain:
    """Registered finite valuations, shared by the solver and an independent interpreter."""

    def __init__(self, fields: dict[str, type], rows):
        self.fields = fields.copy()
        if not fields or any(kind not in (bool, int) for kind in fields.values()):
            raise ValueError("a finite domain needs Boolean or integer inputs")
        self.names = tuple(fields)
        self.rows = tuple(dict(zip(self.names, values, strict=True)) for values in rows)
        self.row_keys = {tuple(row.values()) for row in self.rows}
        if len(self.row_keys) != len(self.rows) or any(
            type(value) is not fields[key] for row in self.rows for key, value in row.items()
        ):
            raise ValueError("domain rows must be unique and typed")
        self.values = {name: tuple(sorted({row[name] for row in self.rows})) for name in fields}
        self.env = TypeEnvironment.from_module(
            PolicyModule(
                module_id="disagreement_domain",
                rules=(),
                declarations=tuple(
                    SymbolDecl(
                        symbol_id=name,
                        name=name,
                        description=name,
                        sort=BOOL if kind is bool else INT,
                    )
                    for name, kind in fields.items()
                ),
            )
        )
        self.variables = {
            name: z3.Bool(name) if kind is bool else z3.Int(name) for name, kind in fields.items()
        }
        self.context = Z3Context(self.variables, {})
        self.constraint = z3.Or(*(z3.And(*self.equalities(row)) for row in self.rows))

    def equalities(self, facts):
        if not isinstance(facts, dict) or any(
            name not in self.fields or type(value) is not self.fields[name]
            for name, value in facts.items()
        ):
            raise ValueError("facts must use declared symbols and exact types")
        return tuple(self.variables[name] == value for name, value in facts.items())

    def term(self, expr):
        if infer_sort(expr, self.env) != BOOL:
            raise ValueError("a decision or theory rule must be Boolean")
        return compile_expr(expr, self.context)

    def table(self, expr):
        if infer_sort(expr, self.env) != BOOL:
            raise ValueError("a decision must be Boolean")
        outputs = tuple(evaluate(expr, row) for row in self.rows)
        if any(type(value) is not bool for value in outputs):
            raise ValueError("interpreter produced a non-Boolean decision")
        return outputs

    def solver(self, *conditions):
        solver = z3.Solver()
        solver.set(timeout=TIMEOUT_MS)
        solver.add(self.constraint, *conditions)
        return solver

    def from_model(self, model):
        facts = {}
        for name, variable in self.variables.items():
            value = model.eval(variable, model_completion=True)
            facts[name] = z3.is_true(value) if self.fields[name] is bool else value.as_long()
        if tuple(facts.values()) not in self.row_keys:
            raise RuntimeError("solver assignment lies outside the registered domain")
        return facts

    def _probe(self, solver: z3.Solver):
        result = solver.check()
        if result == z3.unknown:
            return "unknown", solver.reason_unknown()
        if result == z3.unsat:
            return "unsat", None
        # Minimize each coordinate in the registered order through satisfiability
        # checks. The raw model from a satisfiable XOR is not a stable selection.
        for name, values in self.values.items():
            variable = self.variables[name]
            low, high = 0, len(values) - 1
            while low < high:
                middle = (low + high) // 2
                solver.push()
                solver.add(z3.Or(*(variable == value for value in values[low : middle + 1])))
                trial = solver.check()
                reason = solver.reason_unknown() if trial == z3.unknown else None
                solver.pop()
                if trial == z3.unknown:
                    return "unknown", reason
                if trial == z3.sat:
                    high = middle
                else:
                    low = middle + 1
            solver.add(variable == values[low])
        result = solver.check()
        if result == z3.unknown:
            return "unknown", solver.reason_unknown()
        if result != z3.sat:
            raise RuntimeError("canonical witness refinement lost satisfiability")
        return "sat", self.from_model(solver.model())

    def compare(self, original: Expr, alternative: Expr) -> dict:
        """Use XOR for total Boolean decisions. Do not infer equivalence from a timeout."""
        left, right = self.term(original), self.term(alternative)
        if not self.rows:
            return {"status": "inconsistent"}
        status, witness = self._probe(self.solver(z3.Xor(left, right)))
        if status == "unsat":
            return {"status": "equivalent"}
        if status == "unknown":
            return {"status": "unknown", "reason": witness}
        predictions = [evaluate(expr, witness) for expr in (original, alternative)]
        if sorted(predictions) != [False, True]:
            raise RuntimeError("independent interpreter rejected the solver witness")
        return {"status": "distinguished", "facts": witness, "predictions": predictions}

    def possible(self, theory: Theory, observed: dict) -> Possible:
        """An omitted fact permits all registered completions compatible with its theory."""
        decision = self.term(theory.decision)
        terms = tuple(self.term(rule) for rule in theory.rules)
        given = self.equalities(observed)
        evidence = []
        values = []
        for expected, goal in ((False, z3.Not(decision)), (True, decision)):
            status, facts = self._probe(self.solver(*given, *terms, goal))
            if status == "unknown":
                return Possible("unknown", reason=facts)
            if status == "unsat":
                continue
            if (
                any(facts[key] != value for key, value in observed.items())
                or not all(evaluate(rule, facts) is True for rule in theory.rules)
                or evaluate(theory.decision, facts) is not expected
            ):
                raise RuntimeError("independent interpreter rejected a possible-outcome witness")
            values.append(expected)
            evidence.append(facts)
        status = {0: "inconsistent", 1: "decided", 2: "open"}[len(values)]
        return Possible(status, tuple(values), tuple(evidence))

    def compare_partial(self, original: Theory, alternative: Theory, observed: dict) -> dict:
        left, right = self.possible(original, observed), self.possible(alternative, observed)
        statuses = {left.status, right.status}
        if "unknown" in statuses:
            result = "unknown"
        elif "inconsistent" in statuses:
            result = "inconsistent"
        elif left.values != right.values:
            result = "distinguished"
        else:
            result = "same_possible_outcomes"
        return {"status": result, "observed": observed, "original": left, "alternative": right}


def cedar_domain():
    return Domain(dict.fromkeys(CEDAR_FIELDS, bool), product((False, True), repeat=6))


def sara_domain():
    values = (
        (joint, spouse, year, income)
        for (joint, spouse), year, income in product(
            ((False, False), (False, True), (True, False)),
            range(2013, 2031),
            SARA_INCOMES,
        )
    )
    return Domain(dict(zip(SARA_FIELDS, (bool, bool, int, int), strict=True)), values)
