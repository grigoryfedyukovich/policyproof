# Stage 2 — bounded persistent control (0.12.3)

New generic controller and canonical CLI adapter enforce a finite review-request
budget, persisted dependencies and requests, no-op stopping, normalized-generation
cycle rejection, immutable session inputs/budgets, and interrupted-write detection.
Pack issuance and CAR/Phase-2/grounding application use that adapter. Existing
pending requests remain finishable at an exhaustion cap. Dependent Phase-2 rebuilds
belong to the CAR request. Stopped bulk sessions are reported as terminal states.

Before base mutation, the adapter applies the candidate in an isolated copy,
validates schema/declared vocabulary/group bindings and policy/premise consistency,
and requires exact source quotations on changed supported CAR records and inherited
scope. It binds applications to the current issued prompt/request. Acceptance
never depends on a solver-answer improvement. Exact source binding remains weaker
than proving natural-language faithfulness; existing answer gates remain active.

State is written atomically, and a candidate journal precedes live execution.
Complete journaled writes can reconcile on restart; partial/untracked edits fail
closed. Lock recovery and fresh-session instructions are in `CONTROLLER.md`.
Legacy internal low-level mutation helpers keep their signatures; the supported
CLI wraps them. No model-generation service or release gate was added.

Validation: full stage-2 suite 1,501 passed, 2 optional external-input checks
skipped. This includes 1,024 planner combinations and 29 added controller/adapter
checks for restarts, finite budgets, no-ops, cycles, rejected receipts, concurrent
entry, prompt edits, source changes, mid-preflight input edits, preflight rejection and journaling.
Stage 3 adds the diverse actual policy workflow suite and one-command validation.
