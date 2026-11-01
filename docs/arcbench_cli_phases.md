# Benchmark runner phases

The CLI keeps the original command-line parser, operation order, conditions,
provider selection, error exits, solver calls, review routing, and reporting.
`bench/arcbench/cli.py` now contains an 18-statement `main()` that calls 17 named
phase functions. These are ordinary Python functions; the runner does not
interpret or execute generated source at runtime.

## Layout

| Module | Responsibilities |
|---|---|
| `cli_setup.py` | Parse options, load runtime dependencies and the selected item, configure the provider and trace directory |
| `cli_policy.py` | Prepare full-document evidence, dispatch bundle operations, formalize and validate policy rules |
| `cli_translation.py` | Encode the scenario and question, apply structural/semantic checks, construct the claim |
| `cli_verification.py` | Run primary verification, SAT diagnostics, and confirmatory support checks |
| `cli_diagnostics.py` | Compute optional frontier, grounding, and action-identity diagnostics |
| `cli_assessment.py` | Assess translation completeness, collect semantic reviews, compute answer gates |
| `cli_review_reports.py` | Write materiality, trust, fidelity, and core-check reports |
| `cli_refinement.py` | Route and emit refinement packs, record controller completion |
| `cli_report.py` | Print verdict/scoring/accounting and write final reports |
| `cli_context.py` | Declare the 121 bindings shared across phase boundaries |

The largest new phase module is under 500 lines. The parser stays in
`cli_args.py`; the existing domain-specific modules continue to own their
individual functions.

## Binding and control-flow preservation

The original `main()` has no return, yield, break, or continue that crosses a
phase boundary. Every conditional, loop, `try`, and `with` statement remains
whole. Calls execute in the original statement order, and existing exceptions
and `SystemExit` values propagate through the orchestrator.

Only bindings shared by multiple phases move into `RunContext`. The remaining
locals stay inside their owning phase. Ten reused temporary names are explicitly
kept private because each phase assigns them before reading them. The generator
pins the exact input-main AST hash so changes to the source require reviewing
these boundaries and binding lifetimes.

Context fields have no default value. Assigning `None` is distinct from a field
that has never been assigned. An uninitialized ordinary local read still raises
`UnboundLocalError`; a generator, lambda, or nested function's uninitialized
free-variable read still raises `NameError` with the original name and message.
Generator/free-variable reads remain live and observe later assignments.

Lazy imports remain at their original execution sites. Shared aliases are
captured immediately after their imports. In the fixed input, failure before
capture exits or unwinds the original branch before any partially imported alias
could be read. Exception-handler targets remain ordinary locals so Python still
deletes them when the handler exits.

The one `"routing_plan" in locals()` check remains in the same helper as all
assignments to `routing_plan`; its original membership semantics remain intact.

## Verification

From the repository root:

```bash
python tools/arcbench_split/verify.py
python -m pytest tests/test_arc_cli_phases.py tests/test_arc_bench_split_compat.py
```

The verifier first checks the full generated AST of the orchestrator, context,
and phase modules, including helper signatures, call order, import captures,
error handling, and manifest membership. It then reverses the checked context
accesses and captures, concatenates the phase bodies, and runs the existing
comparison against the exact original `main()` and all other moved definitions.
It does not simply ignore unfamiliar helper syntax.

The regression tests deliberately change a phase's behavior, a phase call, an
import capture, the unbound-local exception, and a manifest module entry. Every
mutation must be rejected. Additional tests compare unbound-local/free-cell
behavior with Python itself and check that generator cells observe later
assignments.

Existing source-inspection assertions remain unchanged. Their source accessor
removes context qualifiers only at AST source spans; prompt strings and comments
remain visible, including to leakage tests. The compressed original is used for
structural comparison, not substituted for current source in those assertions.

Two additional source-inspection tests in `tests/test_refine_bundle.py` used
`inspect.getsource(main)`, which now sees only the orchestrator. Their imports
and source-read lines use `arc_bench_main_source` instead; all assertions remain
unchanged. This accessor follows the actual phase calls and reads current helper
function bodies in order. Negative controls change the live target-eligibility
guard and reintroduce an early apply-refinement exit; the respective original
regression assertions must fail. With this file included, 11 existing test files
have source-access adaptations across the two refactor stages.

End-to-end behavioral comparisons are provided by
`tools/arcbench_split/offline_compare.py`; see the delivered validation report
for the concrete cases and results of the current run.
