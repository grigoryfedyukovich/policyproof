# Checkpoint 0.11.4 report — Phase-3 formal-kernel test hardening

## Scope

Checkpoint 0.11.4 implements the third unit-test coverage tranche: the typed DSL, independent evaluator, SMT-LIB export, primary verification control flow, witness validation, and optional cvc5 replay adapter.

## Test expansion

The checkpoint adds **162 deterministic tests**:

- 104 type-system, complexity, publishability, evaluator, rule, and assignment-validation cases;
- 20 SMT-LIB and cvc5 adapter cases;
- 38 verification verdict, solver-status, unsat-recheck, secondary-solver, model, and witness-control cases.

The full repository collection increases from **527 to 689 tests**.

## Formal-kernel matrices

The new tests cover:

- every DSL expression operator across Bool, Int, Real, and Enum sorts;
- numeric promotion, exact rational division, static division-by-zero rejection, and arithmetic-degree limits;
- duplicate declarations, normalized names and aliases, unknown symbols/enums/members, bounds, duplicate rules, and Boolean rule requirements;
- publication requirements for sources, provenance, review state, blocking ambiguities, and identified authors;
- independent evaluation of all expression operators and the rule guard/exception/assertion truth table;
- assignment type, enum-membership, bounds, missing-symbol, and rule-failure diagnostics.

## Solver and evidence control flow

Native solver semantics remain covered by the existing Z3-backed suite. The new control tests isolate orchestration and failure precedence by substituting deterministic query results. They cover:

- `unknown` at each of the three primary query stages;
- impossible-premise, invalid, valid, and satisfiable-but-not-entailed paths;
- failed independent unsatisfiability rechecks;
- missing SAT witness models;
- witness-validation failures and unexpected evaluator errors;
- every cvc5 status under optional and required high-assurance policy;
- default cvc5 rechecker creation and secondary timeout propagation.

These tests do not replace native solver integration. They ensure that each typed solver result is handled conservatively and deterministically.

## Hardening changes

Two formal-export defects were corrected:

1. `verification_query_to_smt2` now raises for an unsupported query kind instead of silently producing a premise-only query.
2. `_with_explicit_logic` now recognizes only an actual SMT-LIB `set-logic` command at the start of a line; a comment containing that text no longer suppresses insertion of `(set-logic ALL)`.

## Local validation

In the constrained workspace:

```text
162 new Phase-3 tests passed
Python bytecode compilation passed
```

The tests were executed with a temporary, non-packaged import shim only because the Python `z3-solver` bindings are unavailable in this workspace. The new tests do not execute native Z3 semantics. No full-suite, native-Z3, native-cvc5, Ruff, or mypy pass claim is made from this local run.
