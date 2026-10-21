# Stage 1 — typed routing extraction (0.12.2)

`app.refinement.planner.plan_refinement` now owns primary CAR precedence,
core-audit eligibility, unsupported-policy fallback/defer, and Phase-2 owner
selection. The real benchmark calls it before primary emission and again with
actual writer outcomes. A failed writer therefore preserves the old fallback.

The planner has immutable closed typed inputs, no corpus IDs, gold or desired
answer field, no filesystem/provider imports and explicit terminal reasons.
Core-risk evidence extraction and pack writing retain their previous code.
Answer gates, prompts, solver and compiler remain unchanged. Empty-policy-route
logging changes; emitted pack selection retains the previous precedence.

Validation: 1,472 tests passed, 2 optional external-input checks skipped.
An independent reference enumerates all 1,024 Boolean routing combinations,
including question-shape overrides and failed emitters. New API rejects evaluation
fields. This is decision-table parity, not an accuracy measurement or a complete
frozen-corpus comparison; those corpus fills are not included in the source ZIP.

Next ZIP adds persisted budgets and application guards. This stage alone does
not enforce a global refinement budget.
