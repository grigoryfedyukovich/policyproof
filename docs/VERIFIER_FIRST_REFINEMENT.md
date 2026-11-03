# Refinement: current routing and a bounded algorithm

Version 0.12.3, 2026-10-21. Typed planning and bounded persistent control are
implemented. Verifier semantics and answer gates remain unchanged.

## Invariants

1. Extract policy independently of question and scenario. Compile CAR
   deterministically; retain unsupported clauses and their source evidence.
2. Translate scenario and question independently against the policy vocabulary.
   Unmatched `false` placeholders are not negative policy answers.
3. Check consistency before entailment. Missing antecedents are unknown.
   Countermodels localize dependencies; they cannot supply omitted facts.
4. Accept a semantic change because source/scenario evidence warrants it. Never
   accept it because it produces VALID, matches gold, or releases an answer.
   Explicit positive and negative literals have the same evidence requirement.
5. CAR changes invalidate dependent Phase-2 work. Freshness is a dependency
   property, not the presence of an old JSON file. Preserve complete generations.
   Research judgments and previews do not become release certificates.

## Implemented control flow

The owner is `bench/arc_bench.py`: `main`, `maybe_write_refine_bundle`,
`maybe_write_core_check_bundle`, `apply_refine_car_only`,
`apply_refine_all_bundle`, and `apply_scenario_grounding_bundle`.
This is a distributed operator-driven workflow, not one bounded fixed-point algorithm.

| Observation | Current route | Meaning |
|---|---|---|
| No typed claim | Translation diagnostics / abstention | No policy answer was verified |
| Malformed multi-sink question | Question repair first | Do not diagnose CAR from a weakened target |
| Matched SAT/non-entailment | Classify direct blockers | Missing information alone creates no repair |
| Scenario near-miss with evidence candidates | Grounding review | Exact quotes required; entailment still reviewed |
| Actionable policy defect / enabled load-bearing fragmentation risk | CAR repair | Countermodels only localize |
| Risky conclusive core / materiality-release preview | `core_check` | Unchanged atoms can be a successful no-op |
| Relevant unsupported source behind higher-priority review | Pending CAR fallback | Stored in current manifest |
| Concrete Phase-2 diagnostics without a policy target | Scenario/question repair | Revisit implicated owner |
| Conclusive finding blocked by overlap | Materiality/trust preview | Ordinary gate stays enabled |

The legacy action-identity, Step-22 proof-trust, and Step-23 target-fidelity
runtimes are disabled by constants; helpers/tests remain for history.
`app.verifier.refinement` revises free-text answers against a fixed module;
it is a different API from the benchmark's CAR repair engine.

CAR review follows `--apply-refine-car`, provisional CAR and fresh Phase-2 packs,
both Phase-2 fills, then `--apply-refine-all`. A Phase-2-only change uses
`--apply-refine-all` directly. Grounding uses its dedicated apply command after
a current dry-run. The CAR preview leaves live base JSON unchanged.

Application validates and archives a batch, then writes files sequentially.
This is recoverable batch application; it is not a filesystem-atomic multi-file
commit. Recovery previews and backs up live state before restoring a generation.

## Implemented bounded control

As of 0.12.3, the extracted planner and bounded state machine are installed in the
canonical CLI. See [the controller runbook](refinement_controller/CONTROLLER.md).
The state machine implements reserve -> validate -> prepare -> finish, backed by
an exact candidate journal. It is driven by the existing manual/offline pack
workflow; it does not add an autonomous model-calling loop. Requests, owner budgets,
no-ops, cycle detection and terminal reasons now persist across invocations.

The standalone 0.12.1 architecture audit records the earlier design state.
