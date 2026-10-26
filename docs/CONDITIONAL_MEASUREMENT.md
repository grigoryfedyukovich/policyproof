# Conditional scoring and frozen first-pass measurement — 0.12.20

The new `bench/route_measurement.py` evaluates the routed compiler across both
original binary tracks: **106 unconditional and 37 conditional/multiple-answer
items** in ConditionalQA development. The 14 unanswerable and 128 other-answer
items are recorded as outside this Boolean cohort. They are not relabeled as
abstentions or counted as completed evaluations.

Every selected item uses the **same conditional output mode**. Generation never
receives the annotation track, answer polarity, answer conditions, answerability
flag or evaluation evidence. Track membership defines the predeclared supported
task scope and never selects a preferred answer or repair.

The paired legacy/source runner remains available for strict unconditional
binary comparisons. This source-only measurement has a different output contract
and separate conditional metrics; their denominators are not interchangeable.

## Three separate claims

1. **Logical correctness:** the route verifier proves the signed branch under its
   factual condition and checks consistency across every factual completion in
   that condition. This is correctness of the proposed formal translation.
2. **Textual answer/condition agreement:** the evaluator compares answer text and
   exact original source-unit labels to reference annotations. It does not prove
   predicate polarity or English-source fidelity.
3. **English-source fidelity:** whether the proposed question, force, guards and
   observations faithfully represent the source. Citations and a theorem alone
   cannot certify this; aggregate source review remains necessary.

## Residual condition projection

Original `documents.json` contents are kept as exact source units, with offsets
into their newline-joined source. No HTML stripping, whitespace normalization or
gold-aware span matching occurs. All 192 annotated condition occurrences in the
original 285-item development release are exact members of those source units.

For each proved branch, `condition_sources.py` matches residual predicates to
source-cited factual guards, using the factual background and observations.
Already-established prerequisites are omitted. It expands matched citations to
their original containing units, choosing the smallest matching cited unit set
with a deterministic source-order tie-break. A predicate and its complement may
share a source unit: their signed logical formulas remain in the projection.
Unit identity alone therefore cannot establish that a Yes/No condition has the
correct meaning.

Multiple routes for the same answer merge into one disjunction and a union of
their source-unit labels. Opposite answer branches remain separate. This
prevents a pair of alternative Yes routes from becoming duplicate answers under
the text metric. It does not turn alternatives into conjunctions.

An unmapped residual branch is explicitly recorded and omitted from the text
projection; it is never emitted as an unconditional Yes/No with an empty condition
list. `projection_incomplete` counts these failures separately. The original
proved logical result remains available for diagnosis.

## Metric contract

`bench/conditionalqa_metrics.py` reproduces the per-item contract of the
[official evaluator](https://github.com/haitian-sun/ConditionalQA/blob/master/evaluate.py):

- Answer EM uses its article/punctuation/case normalization; answer F1 uses
  normalized token overlap.
- Condition F1 compares **sets of exact source-unit strings**, including markup.
- Official `EM_with_conditions` is answer EM multiplied by condition F1. Despite
  its name, it can receive partial condition credit; it is not strict set EM.
  `F1_with_conditions` multiplies answer token F1 by condition F1.
- Each metric independently finds the best one-to-one reference/prediction
  assignment. Missing predictions retain their zero/official-padding behavior.
  Extra predictions receive the original exponential discount.

Polynomial assignment replaces factorial permutation enumeration without changing
the per-item values. The test fixture contains 256 synthetic branch sets scored
by the original evaluator, whose URL and SHA-256 are recorded. These are metric
compatibility controls, not model predictions on the dataset. Its BSD license is
retained under `bench/licenses/ConditionalQA.txt`.

Two additional strict metrics are clearly separate:
`exact_answers` and `exact_answers_and_conditions` compare complete normalized
answer multisets, including exact condition sets for the latter. They do not
replace or rename the official weighted metrics.

The original aggregate evaluator assumes nonempty task subsets. This runner
scores per item and reports `null` for an empty track rather than dividing by
zero. `evaluation/scoring-references.json` and `predictions.json` use the upstream
record format for the **selected cohort**, without silently adding excluded IDs.

## First-pass freeze algorithm

1. Validate original annotations and freeze explicit IDs, unchanged public
   sources/units, evaluation annotations, implementation hashes, runtime and
   generation budget in a new manifest. Default selection is all 143 binary
   items in original corpus order; custom IDs must remain in those two tracks.
2. Generate one bound goal, source proposal and scenario per item, with source
   support preflight before scenario generation. Semantic review and validation
   retries are disabled. A failed support preflight is a completed structural
   abstention; it does not issue another policy or scenario request.
3. Preserve every request, readable prompt, returned response, intake hash and
   result. Keep actual model/provider/settings metadata. Offline fills remain
   identified as offline, rather than asserted to be fresh API measurements.
4. A terminal result never regenerates. Once every selected item is terminal,
   `decision-freeze.json` records the complete decision-file inventory and hashes
   **before scoring reads reference annotations**. Modified or added decision
   files invalidate that freeze.
5. Only then read references and score the already-frozen source projections.
   The projections were produced without references during generation. Preserve
   both the freeze identity and prediction/reference hashes
   alongside metrics. Repeated scoring is deterministic.

`pending` is not abstention. Scoring refuses an incomplete cohort. Execution or
schema failures are `ERROR`; ordinary `abstain` and a proved `conditional` answer
remain distinct outcomes. Unconditional TP/TN/FP/FN include only current Yes/No
commitments; conditional results have their own count and are not counted as TP.
All expected unconditional items remain in coverage's denominator. Conditional
items receive their separate answer/condition metrics.

## Offline workflow

Initialize from the restored original corpus, then export the ready independent
tasks. Choose new paths:

```bash
python bench/route_measurement.py --action prepare \
  --base /path/to/conditionalqa-restored/original --out /new/measurement
python bench/route_measurement.py --action export \
  --out /new/measurement --archive /new/goal-tasks.zip
```

Fill each task's `response.json` from its `prompt.txt`, preserving
`request_sha256` and recording the model/provider actually used. Return the full
archive. Import checks the complete batch's request identity and provenance before
admission. Each body is validated against its current dependencies. An invalid
schema/citation reply is retained as the first attempt and becomes a terminal
`ERROR`; other valid items advance. It cannot be replaced by an unrecorded refill:

```bash
python bench/route_measurement.py --action import \
  --out /new/measurement --archive /path/to/filled-goals.zip
python bench/route_measurement.py --action advance --out /new/measurement
python bench/route_measurement.py --action export \
  --out /new/measurement --archive /new/policy-tasks.zip
```

Repeat import/advance/export for the next source and scenario frontiers. A source
preflight stop emits no scenario task. After all items finish:

```bash
python bench/route_measurement.py --action score --out /new/measurement
```

The exported filling pack contains public task payloads, schemas and empty reply
envelopes only. It is not a repository update. The complete operator directory
contains evaluator annotations and must stay outside filling sessions and Git.

For an enabled configured provider, `--action run` uses the existing bounded
transport with caching disabled. A disabled provider records `blocked.json` with
zero calls and produces no accuracy report. Do not convert an offline reply run
into a live-generation claim or change the recorded settings mid-run.

## Next action

Complete a frozen cohort and score it once, before any semantic repair.
After a compiler contract defect, use a [separately identified code
replay](ROUTE_CONTRACT_REPLAY.md) to reuse only unchanged bound replies. Preserve
the original first-pass errors and scores; do not overwrite the parent checkpoint.
Aggregate missing support, source inconsistencies, observation errors, projection
failures and condition disagreement across the cohort. Use those shared causes
to choose compiler changes; preserve these first-pass decisions as the baseline.
