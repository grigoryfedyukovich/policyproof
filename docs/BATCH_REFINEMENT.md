# Joint source repair agendas — 0.12.31

**Historical, paused and incomplete.** The latest intake has 245 pending and
40 abstaining items. Forty-one accepted revised models retain global gaps
blocking 206 pending items; all three returned post-revision audits have findings.
The 598 first replies and original budgets are preserved. Continue new work with
the separately registered [claim-first candidate](CLAIM_FIRST.md). Do not reset
this run, relabel it as a completed score or refill its historical packs.

The 0.12.30 run spent its source repair before most questions were interpreted.
It then stopped 184 items on remaining review findings and 44 on missing targets.
All 138 previous gaps in its accepted repair cohort remained unchanged. This
candidate fixes that scheduling/ownership problem; it does not relax proof gates
or claim an improved corpus score.

The source, typed target and rule contracts are retained. Source rules still have
code-owned sufficient/necessary/equivalent direction, one applicability condition,
signed heads and no duty-to-permission bridge. The whole source theory remains
in consistency checking. Primitive observations and independently checked factual
conditional branches use the existing kernel unchanged.

## Algorithm and finite limits

1. Propose one shared source per exact complete-document hash. Structure/type
   failure may use the document's single structural source correction.
2. Independently review that provisional model and interpret **all** questions
   against its inventory. These tasks may run concurrently. Review findings do
   not stop question collection or release an answer. Each item may use one
   structural question correction across all source generations.
3. Wait for the full document batch, then collect the initial review findings
   and every missing typed target in a deterministic `RepairAgenda`. Only exact
   question text, question citations and proposed actor/action/object/level pass
   to source repair. Scenario reference context, free-form question reasons,
   evaluator annotations and item IDs are excluded from the agenda payload.
4. If an agenda is needed, request one complete `SourceRevision`. It contains
   the new `DocumentPolicy`, a resolution for every agenda item, and a disposition
   for every pre-existing gap. Correct rules can be retained. A question does not
   authorize a rule: source-unsupported meanings stay unsupported. A source-named
   target can be metadata without an invented grant. Documents whose questions
   are all unsupported can terminate without a pointless semantic rewrite.
5. Validate complete ledger coverage, unique IDs, exact citations, referenced
   rules/targets/gaps and the policy itself. One structural source correction is
   shared between the initial proposal and revision formatting. It is distinct
   from the single semantic agenda. A second structural failure is ERROR.
6. Independently review the repaired model **and** its audit ledger against the
   source. A remaining material finding is ABSTAIN; an invalid review is ERROR.
   No second semantic round is issued. Rebind questions only after a clear review.
   Every changed policy hash changes its dependent question request. Identical
   complete requests reuse their original first reply with explicit lineage.
7. Request scenario facts once for each supported item. Invalid facts are ERROR;
   missing facts stay free. No scenario correction or hidden retry is allowed.
   Unknown-scope source gaps remain blockers. Keep all rules, then run the same
   consistency, entailment/refutation and conditional-totality checks.
8. Freeze every item before scoring. Report unconditional commitments, conditional
   outputs, abstentions and errors separately. Promotion still requires both
   greater coverage and greater correct/wrong ratio on the same cohort.

A gap disposition is one of:

| Disposition | Mechanical requirement |
|---|---|
| retained_unknown | Same old ID remains an explicitly unknown, unconditional gap |
| scoped | Named replacement gaps have source-validated target or factual scope |
| represented | Old gap is removed and named executable rules exist |
| unrelated | Old gap is removed; exact source evidence and a reason justify narrative exclusion |

Every old gap appears exactly once. New gaps remain possible. Every agenda item
also has exactly one referenced change or an evidenced retained/not-supported
interpretation. Mechanical checks establish accounting and references, not English
truth. Independent review must assess that truth; no disposition certifies itself.

## Exact parent reuse

`seed` creates a **new adaptive experiment**, not a reset of a failed run. It
requires a complete parent freeze, verifies public hashes, attempt hashes, result
rows, full request frames, canonical validation hashes and original submitted
archives. The parent directory remains untouched. The child keeps every old raw
receipt and rejection plus a hash-linked parent freeze/state under `history/`.

The child starts from each document's accepted source model. Initial reviews and
provisional questions reuse only identical complete request hashes. A parent's
rejected first reply can be re-evaluated under corrected code when the complete
contract is identical; it is labelled `replayed_from`, never silently refilled.
Old and new attempts, new replies and reuse counts stay distinct. The additional
semantic agenda belongs to the new protocol and is not presented as a fresh
single-attempt model result. Repeatedly inspected development data is not held out.

The request contract for initial source/review/question/scenario tasks remains
compatible where unchanged. The v2 journal and new SourceRevision/audited-review
requests have distinct protocols and code fingerprints. Different prompts,
schemas, policy hashes or reference contexts cannot acquire old replies.

## Run

Use the exact saved release for any checkpoint. No controller calls a model API.
To start new public data:

```bash
python bench/refinement_measurement.py --action prepare --input public.json \
  --out /new/v2-run --baseline-freeze /frozen/september/decision-freeze.json
```

To continue from a completed compatible run:

```bash
python bench/refinement_measurement.py --action seed --parent-run /frozen/parent-run \
  --out /new/v2-run
python bench/refinement_measurement.py --action export --out /new/v2-run \
  --archive /public/current-tasks.zip
```

Keep source revision/review filling sessions separate from question/scenario
sessions. The operator may split an export by phase while preserving every bound
request and blank response. Return all first responses with actual filling
metadata. Validate each whole intake before recording any task mutation:

```bash
python bench/refinement_measurement.py --action import --out /new/v2-run --archive /returned/filled.zip
python bench/refinement_measurement.py --action advance --out /new/v2-run
python bench/refinement_measurement.py --action status --out /new/v2-run
```

After all outcomes are terminal:

```bash
python bench/refinement_measurement.py --action freeze --out /new/v2-run
python bench/direct_score.py --run /new/v2-run --annotations /private/annotations.json \
  --baseline-freeze /frozen/september/decision-freeze.json --report /new/v2-score.json
```

Cancelled unreturned tasks are retired explicitly. Reviews and repair dispositions
can still be wrong; insufficient language expressiveness or missing source facts
can still limit coverage. This protocol remains an unqualified candidate until a
complete new freeze is measured.
