# Translation-Pipeline Audit

Use when someone reports that a change to an LLM-to-DSL translation or
composition pipeline improved a benchmark or metric, and the change needs
confirming before it is trusted or shipped.

## Inputs

- prior and updated source (diffable);
- the specific item(s) whose verdict changed;
- a full trace of the updated run (requests, responses, composed rules,
  premise, conclusion, finding);
- replay capability, or enough of the trace to reconstruct one.

## Procedure

1. Diff prior vs. updated source. Do not skim — read every changed
   function.
2. From the trace, find the exact rule, premise fact, or conclusion term
   that is decisive for the changed verdict. If the verdict follows from
   the rules alone regardless of the premise (a tautology), say so
   explicitly — that is a red flag, not a strength.
3. For that decisive piece, check:
   - Is it produced by a hardcoded, item-specific keyword/alias table
     checked into "general" code?
   - Is it produced by a prompt worked-example that reuses the target
     item's exact vocabulary?
   - Does it assert a natural-language connective's direction that the
     source text does not actually license (necessity vs. sufficiency)?
4. Re-run the *previous* translation/composition path against the same
   input (via a legacy bridge, replay, or direct call). If it still
   produces the older, more conservative verdict, the new verdict is
   coming from the new logic under audit, not from improved language
   understanding — attribute it accurately.
5. Stress-test generality: hand-build one example in an unrelated domain
   with unrelated vocabulary that exercises the same underlying pattern.
   Confirm the fix behaves correctly there too, with no hardcoded path
   available to lean on.
6. If a real defect is found (overclaiming rule, hardcoded vocabulary,
   undocumented/unhandled code path), fix it at the general level, not by
   special-casing the item that surfaced it.
7. Re-verify the original item after the fix — a corrected, more
   conservative verdict on that item is an acceptable and expected outcome
   of this audit; do not treat "the item stopped passing" as a regression
   without checking whether the earlier pass was ever sound.
8. Report findings using `templates/translation-audit-report.md`.

## Output contract

State plainly whether the improvement is genuine, partially genuine, or an
artifact of overfitting/unsoundness. Do not soften a negative finding to
avoid conflicting with a prior claim of success.
