# Combined ConditionalQA Portfolio Replay

The replay applies the same selection procedure to all registered ConditionalQA cases using saved captures. It needs Python 3.12 or later, the project's declared development dependencies, the original ConditionalQA corpus, and the local November 25 and November 26 evidence directories. The saved publisher and scope receipts must be present in their registered paths beneath the parent of the November 26 directory.

Run from the repository root with the project's Python environment active.

```sh
python -m bench.portfolio_aggregate_replay \
  --corpus ../ConditionalQA/v1_0 \
  --november25 evidence/research-full-corpus-2026-11-25 \
  --november26 evidence/research-full-portfolio-2026-11-26 \
  --output evidence/combined-portfolio-replay-local
```

The command writes `ledger.json`, `comparison.json`, and `preservation.json`. It verifies corpus and artifact identities. Use a fresh output directory when changing inputs or code. An identical run can reuse its sealed output directory.

## Selection

The offline candidate order is original direct, November 17, ordinary retrieval, Sol-selected retrieval, saved compact-first, exact repeat, fresh anchor, and a checked publisher-rule recovery. A single eligible candidate is enough. The anchor fills an execution failure in the compact-first comparison, while an explicit compact abstention stays an abstention in that comparison. The integrated portfolio may find an independent candidate for either row. The ledger retains each lane's original capture, including missing and failed rows.

The selector consumes only case-bound candidate and method evidence. A veto attaches to the exact archived result, including identical copies under another lane alias. Verified criteria and qualified routes remain visible alongside independent candidates and may accompany an abstention. A bound route check can defeat a categorical NO when the reviewed target asks about availability and the negative candidate cites that same viable route. Globally necessary numeric checks preserve the reviewed target, measurement, units, operator, and applicable scope. The archived publisher-rule addition enters only when the original inputs, passage, and separate scope receipt reproduce the prior checked answer.

## Reading the results

The fixed 106-case comparison scores the four historical controls and the integrated method against published binary labels. The same-pool comparison omits the local checks and checked publisher recovery to isolate their aggregate effect. The separate historical source table uses saved source judgments and records commitments on source holds. The all-position ledger is the denominator for operational failures, missing captures, and selected answers outside the published subset. An abstention with a checked condition remains an abstention in the binary table.

The archive includes retrospective data from several transports. The November 17 artifact supplies polarity for 106 cases and has no reply text in this join. A retained quotation establishes text binding. The semantic judgment about what it supports comes from the archived candidate or an explicitly identified archived method review. The replay uses the existing cache without model generation or reviews. A future live route would start compact-first and request only the additional work needed for the case, with its cost and answer behavior measured separately.
