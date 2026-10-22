# Stage 3 — independent workflow validation (0.12.4)

The complete suite passes: **1,518 passed; 2 skipped**. Optional skips need an
external prompt-leak corpus and a separate real sensitivity cohort. They are not
counted as passed. This release adds sixteen workflow cases and a volatile-ID
idempotence test to the 0.12.3 controller suite.

## Independent cases

Five unrelated actions—archive entry, instrument use, shipment release, payroll
access and permit renewal—exercise the real emit/advance/preview/apply workflow.
Each starts with one omitted source condition. Restoring both source conditions
is accepted even though the former positive finding becomes non-entailment and
abstention because the scenario lacks the second fact. This is a correctness
control against answer-improvement-based acceptance.

Additional actual CLI cases cover fabricated CAR quotations (rejected before live
preview changes), changed source context, semantic no-op persistence and stopping,
zero-budget emission with an unchanged ordinary verdict, an unmatched false
placeholder, actor reversal, inconsistent base premises and an inconsistent repair
rejected before live commit. Three unrelated exception policies additionally test
explicit true/false and unmentioned exception facts: absence remains unknown.

These use explicit synthetic JSON fixtures. They test generic control/logic and
protocol mechanics, not the quality of a model's natural-language extraction.
No benchmark item supplies the repair or the expected controller decision.
The earlier 1,024-case routing truth table and state-machine budget/cycle/recovery
checks remain in the complete suite.

## Reproduce

From a clean extraction, after installing development dependencies:

```bash
bash scripts/validate_refinement_controller.sh
```

It runs the whole suite (including actual subprocess workflows), scoped Ruff,
Python compilation, pinned six-report replay and the archived branch challenge.
No corpus download, previous experiment output or model credentials are required.
The normal CAR/scenario/question rebuild commands remain in `docs/REBUILD_AND_REFINE.md`.
The controller contract and fresh-session/recovery limits are in `CONTROLLER.md`.

## Evidence and limits

The solver/compiler/DSL and existing source safeguards remain byte-identical to
the 0.12.1 baseline; existing prompt-builder function ASTs are unchanged. Pinned
research evidence is unchanged. Each ZIP is a cumulative source snapshot with
`msg.txt`, `rem.txt` and delivery tracking. This final snapshot is sufficient for
normal use; earlier snapshots expose the implementation steps for review.

No new ConditionalQA result or measured TP/TN gain is claimed. Default budgets
are fixed engineering bounds, not a tuned accuracy policy. Source binding and
quote checking are weaker than English-semantic faithfulness. Existing release
gates and the live/offline secondary-audit distinction remain in effect. Future
semantic improvements require a separately frozen extraction and evaluation.
