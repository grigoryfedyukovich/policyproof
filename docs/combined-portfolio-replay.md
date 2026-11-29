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

## Ordinary input

Use a JSON input with `question`, `scenario`, and `policy`. Optional `direct` holds an existing reply. Only these three input fields and the explicit direct-reply projection are sent to the binding producer.

```sh
python -m bench.portfolio_runtime request --input case.json --output request.json
python -m bench.portfolio_runtime collect --input request.json --response first-reply.json --output decision.json
python -m bench.portfolio_runtime check --input bound-case.json --output decision.json
python -m bench.portfolio_runtime recorded --input captured-case.json --output recorded-decision.json
```

For a live handoff, give the isolated Luna worker the exact generated `request.json` as its task input. The file includes the full response schema and original policy text. Save the worker's first output verbatim as `first-reply.json`. The `collect` command verifies the local request against the current generator, records both digests, and checks the reply. Its result labels transport delivery as unverified. Use the transport's own records to establish what reached the worker.

The collector preserves a valid answer and rationale when validation fails only in the optional binding. It records the binding errors and retains the answer with `unavailable_bindings`. This outcome supplies no grounds for automatic refinement. For `check`, provide `replies` in priority order or one `direct` reply. For `recorded`, provide one or two `captures` with `request_sha256`, `response_sha256`, and exact `response` text. The runner checks both digests against the active request version. The Python `run` entry point accepts a byte transport. Its default is one call and it permits a second only for a specific supported refinement obligation. It bounds request and response bytes. A live operator must meter the selected transport and enforce any overall allowance separately.

The checker shares the archived admission verifier for Boolean consequences. It binds clauses and scenario quotes to the supplied exact text and recomputes supported date and quantity relations. Subject, operation, route, time, jurisdiction, quantity, modality, and condition form the claim key. Equivalence outside identical normalized coordinates remains a semantic judgment. Measured comparisons support common literal operators and units. Unsupported syntax remains uncovered. A typed contradiction, material unknown, failed ground or target mismatch prevents a fallback commitment where independent checked grounds are unavailable.

## Baseline identity

The pre-change archive result was committed as `d1fd725`. Its local evidence is under `evidence/combined-portfolio-replay-2026-11-27/final/`. The validation receipt recorded 86 focused tests, Ruff, and an identical replay.

| Baseline file | SHA-256 |
| --- | --- |
| report.md | 5929245901016f8b92b28c248900c28b96857f000f90eced76660325846cea62 |
| ledger.json | 70258405d8875374513af290417005819cb5279fd3e141d58a95dea9221860a0 |
| comparison.json | 9eaee2acfb041f87a1937f93b5cb71fa1c04b6c25fa6c34f1196ad0aa6c146aa |
| preservation.json | dd7707b78d6c84251f88cf0d9cb06904fc41a3da010d0c2865c2c04cdf99a17e |
| usage.json | ded81d4291cfe9c372bf416ec70d092198c028a267a2ab987a86ce991bda5aea |

The replay emits both the preserved archive comparator and the complete-response result. Outcome-only records can contribute to historical comparison scores. A released binary requires an actual completed response with a rationale. The ordinary cached trace is reported separately and uses saved replies without the archived method reviews.
