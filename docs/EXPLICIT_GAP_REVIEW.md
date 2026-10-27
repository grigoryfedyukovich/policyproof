# Explicit source gaps and bound-review replay — 0.12.25

A review can completely account for the source while explicitly acknowledging
unsupported meaning. That does not resolve the meaning or authorize a proof.
Version 0.12.24 rejected every `relevance=unresolved` unit assessment, including
ones already represented by correctly cited named gaps in a valid policy. That
prevented the existing query-local gap checker from seeing the acknowledged gaps.

An unresolved unit assessment is now admitted only when the policy marks every
listed unit unsupported, each unit has a gap/semantic-diagnostic binding, the
review lists exactly those owners and includes the unsupported role, and no
exclusion basis is claimed. The existing policy validator still checks all
constructs, source citations, unit intersections, headings and factual types.
Unknown owners, dropped coverage and unresolved review findings still fail.
Approval therefore confirms the explicit source account; it cannot make a gap
disappear or turn unsupported meaning into a permission or eligibility grant.

After review, any query-relevant named gap with no factual scope causes an owned
source abstention immediately. No scenario rewrite can resolve it, and no
grounding request is generated. A scoped gap follows the existing kernel: only
scenario observations, without policy rules, may prove its scope false. An active
or unknown scope blocks the decision. The compiler, solver, facts and closed-world
rules are unchanged. These changes do not by themselves establish accuracy gains.

## Replay a verified review journal

Preserve the original review run, including invalid first attempts. A compatible
implementation can prepare a separate child of the same frozen first-pass parent:

```bash
python bench/construct_refinement.py --action prepare \
  --parent /frozen-first-pass/run --parent-source /exact/first-pass/source \
  --review-parent /original-review/run --review-parent-source /exact/review/source \
  --out /new/compatibility-run
```

Both supplied journals are verified by their exact sources in separate processes.
The original review may be incomplete; its full file inventory, manifest and
progress are sealed without claiming it was decision-frozen. The original cohort,
public/evaluation bytes, first-pass parent, output contract and budgets must match.

Only replies whose complete request dictionaries are identical are explicitly
re-indexed onto the new frontier. Request hashes and response values are never
changed. Per-phase reuse markers bind each admitted receipt to its sealed
original. An incompatible dependency remains pending. The original run and its
errors are unchanged, and no extra repair/review budget is granted.

Export the new pending frontier with `--action export`; it contains only actual
dependencies. Reused replies are recorded as reuse rather than new generation.
Do not fill them again. Preserve returned archive bytes and distinguish structural
admission, source abstention and measured correct/incorrect commitments. Scoring
still requires all cohort items to be terminal and decision-frozen.
