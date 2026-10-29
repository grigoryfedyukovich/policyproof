# Completed 0.12.30 measurement and citation-only replay

The original run is frozen across all 285 items: **267 ABSTAIN, 18 ERROR**, no
COMMITTED or CONDITIONAL results. Its 336 first replies and every raw archive are
preserved. Evaluator annotations were opened only after the final decision freeze.

| Same 106 unconditional items | TP | TN | FP | FN | Abstain | Error | Conditional | Coverage |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| September baseline | 19 | 3 | 4 | 0 | 80 | 0 | 0 | 24.53% |
| Original 0.12.30 | 0 | 0 | 0 | 0 | 93 | 13 | 0 | 0% |
| Same receipts, citation validation fixed | 2 | 0 | 0 | 0 | 95 | 5 | 4 | 1.89% |

The original run has no selective accuracy or correct/wrong ratio because it has
no commitments. The replay has two correct commitments and no committed errors;
that small result does not qualify or establish general accuracy. Both fail the
required coverage improvement over September. The 37 official conditional items
remain separate and are not counted by first-label agreement.

The raw original freeze SHA-256 is
`b6ad0436811304dcd667092173c45f0c066b1eb806e274899cbc721f4b4037ee`.
The canonical freeze fingerprint printed by its controller is
`6d5239c6f42e60e39aa1c00ca4583d837c1e4959b1cef61853e14a7c7acd5dc7`.
These intentionally describe different byte/canonical encodings.

## Implementation fault found at final intake

`Situation.diagnostics[*].evidence` uses `InputCitation`, whose schema includes
`source: "scenario"`. The direct controller supplied only default text to the
citation aligner; the aligner therefore rejected a schema-valid phase-named
citation before the validator/kernel. This caused all seven final scenario errors
and one earlier scenario error. Earlier reports attributing that rejection to
invalid filling were incorrect.

0.12.31 fixes the phase context explicitly. Scenario processing permits only its
scenario text; policy processing permits only policy text. Question bindings may
use the public inputs actually supplied to that phase. Quote offsets retain the
existing exact-match/unique-alignment rules, and raw replies remain unchanged.
Cross-phase references are still rejected, even if quotation text is identical.

`bench/direct_citation_replay.py` verifies the frozen parent and replays only the
eight rejected scenario receipts under this correction. It changes no request,
source model, question, scenario text or reply; it makes zero model calls. It
produces a separate complete freeze before its score. Across all 285 items the
replay has **269 ABSTAIN, 10 ERROR, 2 COMMITTED Yes, 4 CONDITIONAL**.

## Larger architecture failure

The citation bug does not explain the dominant losses. Remaining source review
findings stop 184 items. Another 44 questions lack their asked meaning after the
source models cleared review; 38 questions are unsupported. Source repair was
spent before those question demands were collected. All 138 old gaps in the
accepted repair cohort remained unchanged, despite 113 added rules.

[Joint source repair agendas](BATCH_REFINEMENT.md) changes that scheduling and
makes gap reassessment explicit. It retains the typed semantics and verification
kernel. Its future corpus performance remains unmeasured. No label, item ID or
case-specific translation is added to production logic.
