# Current status — 3 November 2026

The fresh grounded experiment is recovered through round 2. Round 3 is paused
at the user's request; its partial replies are preserved. No further model
calls are running.

## Recent results

All rows use the same 106 unconditional Boolean development cases (63 YES,
43 NO). Accuracy means accuracy among answered cases.

| Stage | Correct | Wrong | Answers | Coverage | Selective accuracy |
| --- | ---: | ---: | ---: | ---: | ---: |
| Initial fresh generation | 37 | 2 | 39 | 36.79% | 94.87% |
| Calibration / round 1 | 34 | 3 | 37 | 34.91% | 91.89% |
| Grounded round 2 | 36 | 3 | 39 | 36.79% | 92.31% |

Round 2 has 16 TP, 20 TN, 1 FP, 2 FN, 67 abstentions and no execution errors
on this scored cohort. Across all 285 cases it has 99 provisional answers,
175 abstentions and 11 execution errors. The remaining cases comprise 37
conditional/multibranch Boolean references and 142 without evaluator references;
they are not assigned correctness scores here.

Round 2 gained three correct answers from abstention and lost one correct answer
to abstention: +2 net correct, unchanged wrong count, for 274 captured replies.
Across both refinements, 559 replies left one fewer correct and one more wrong
answer than initially. Every final correct case was already correct initially.
**Recommendation: keep round 3 paused and diagnose preservation/correction
failures before funding another unchanged full round.**

The historical peak reported 44 correct / 4 wrong / 48 answers. The present
shortfall is true-positive coverage (16 versus 27 TP); true negatives are
stronger (20 versus 17 TN). Different seeds, models and effort prevent a
controlled comparison. Test source-supported coverage expansion while preserving
the current refutation strength; do not impose answer quotas or merge cases
according to evaluator labels.

## Verification and limitations

The user authorized interim scoring before round 3, after both preserved-original
and current runtime replays passed. Each replay produced 276 diagnostic
comparisons and 22,784 probe-result records with zero evidence failures;
deterministic results matched and input inventories stayed unchanged. The old
exact-replay failure remains recorded. This is a separately registered
evidence-validity continuation, not an exact-byte replay.

Initial/calibration replies used Astra; round-2 workers requested `gpt-5.6-sol`.
These are exposed development results, not held-out accuracy or English-policy
fidelity certification. Round-2 selective accuracy has an item-assumption Wilson
95% interval of 79.68–97.35%. Tokens/costs and backend routing are not exposed.
Any later continuation is post-evaluation development.

Round 3 has 265 issued requests, six dispatched attempts, four saved first
replies/DONE receipts and two interrupted attempts without reply files. It has
not been collected or scored. Python executables and permissions remain
unchanged against the user's restoration baseline.

Detailed results, registrations, first replies, manifests and the improvement
plan remain local under
`evidence/fresh-grounded-astra-calibration-complete/recovery/resumption-2/`
(`INTERIM_RESULTS.md`, `NEXT_STEPS.md`, `interim-delivery-manifest.json`). They
are not included with this short status note.

## Repository layout and next work

Use the [profile catalog](HISTORICAL_PROFILES.md) and
[fresh campaign procedure](FRESH_GROUNDED_CAMPAIGN.md) for supported entry points.
Required Step 3R/3S replay fixtures remain tracked. Retired refactor diagnostics
are packed in the [historical source archive](../profiles/base-stage2/README.md);
their original manifests and runtime identities are unchanged. Obsolete local
scripts, logs and outputs are retained in ignored `local-archive/` storage.

Cleanup validation also identified three existing refactor-verifier test
failures: positive CLI reconstruction, foreign-directory reconstruction and
import-order tolerance. All three reproduce on untouched `9bcad47`; repairing
that verifier discrepancy is separate work. The historical reports retain their
original dated results.

Next: diagnose lost correct commitments and persistent errors; test fact/parent
preservation and explicit correction; then register matched variants combining
signed targets/units with connected grounding and blocking citations. Test the
candidate pool separately, report every variant, and validate a frozen successor
on genuinely new policies.

The [commitment-repair component](COMMITMENT_REPAIR.md) implements explicit
fact/rule/query deltas, question/scenario grounding, parent preservation and
target/solver review in a separate development profile. Seven authorized fresh
isolated reviews completed: two accepted retentions, one target-review result
and four rejected proposals. No corrective change passed validation; all seven
reported answers reproduce the initial parents, including rejected-parent
fallbacks. There is no new accuracy gain to report.

The pilot exposes avoidable citation/delta-bookkeeping friction and unresolved
target/reference disputes. The separately registered `commitment-repair-034-v2`
now computes structural receipts, requires explicit cited fact withdrawals,
separates factual premises from target alternatives, and withholds answers on
rejection while preserving parent artifacts. Source-only target jobs can be
sealed before repair and bound into its request. This is an implementation
improvement, not a measured coverage or precision gain.

The [successor evaluation design](COMMITMENT_REPAIR.md#frozen-evaluation-design)
requires policy-disjoint new material, independent target/reference adjudication
and equal response budgets. Known cases remain development regressions;
source-only review inputs are prepared locally, with no new model dispatches.
A provisional 12-policy pool has also been selected from the local ConditionalQA
training split without using answer metadata. Its policy URLs and normalized
texts do not overlap the 59 campaign policies; it still needs prior-exposure,
near-duplicate and independent adjudication checks. It is development material,
not a newly held-out public benchmark.
All first replies and strict results remain local and unchanged. The old
campaign, its scores and Python permissions are preserved; round 3 stays paused.
