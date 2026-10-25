# Fresh paired decision comparison (paired-decision-v2)

From 0.12.19, new experiments default to the
[typed route source arm](ROUTED_DECISIONS.md), `source-routes-v1`. Its caller
contract is determinate and support review is disabled for first-pass measurement.
A failed support preflight is a completed structural abstention, without a
scenario call. `--source-protocol legacy` explicitly selects the historical
`source-decision-v2` arm. The selected protocol is sealed in the manifest.

## Evaluation contract from 0.12.18

Use original ConditionalQA rows with `not_answerable` and complete
`[answer, conditions]` branches. A paired binary cohort must have exactly one
Yes/No branch with an empty conditions list. Flat `[["yes"]]` reconstructions,
conditional branches, multiple answers and unanswerable rows are rejected before
a new run is created. Selected full annotations are sealed in
`evaluation/annotations.json`; public/model payloads remain label-free.

`python bench/conditionalqa_contract.py --input /path/v1_0/dev.json --out /new/split`
creates `public.json` and separate evaluator annotations/tracks. The official
285-item development corpus has 106 unconditional binary, 37 conditional binary,
14 unanswerable and 128 other-answer items. This export does not generate model
replies or implement conditional-answer scoring. Do not give its evaluation
folder or complete archive to filling models.

Historical paired v0.12.16 runs must be replayed with their exact frozen source.
Their old first-branch labels are not silently rewritten by this release. See
[the cohort audit](COHORT_FAILURE_PATTERNS.md) for the measured contract failure.


`bench/paired_decision.py` compares fresh legacy CAR translations with fresh
source-first translations. The previous 0.12.15 result compared frozen legacy
fills with adaptive interactive fills; this runner supplies the missing
same-provider protocol. It does not claim that protocol has already been measured.

## Fixed protocol

- Freeze explicit item ids, public policy/scenario/question inputs, evaluator
  labels, source files and dependencies before generation. Labels determine
  binary eligibility at initialization; polarity does not select or order items.
  Translation sees only the public projection. The scorer parses the labels
  after both arms reach terminal states.
- Legacy phases are policy-only CAR, scenario-only facts and question-only
  mapping. Source-first phases are policy/question/context goal, policy/goal theory and
  scenario/vocabulary observations. Each provider call has a fresh payload;
  no chat history is passed between phases.
  In 0.12.17, the goal phase receives scenario context to resolve question
  references with citations. The theory phase receives the resolved target but
  no binding quotes or upstream diagnostics. This is an explicit protocol change
  from the frozen 0.12.16 run; it is not scenario-blind goal extraction.
- Both arms use the same provider instance/configuration, requested output cap,
  one provider-adapter transport attempt and at most one generation per phase. A
  routed support failure stops before scenario generation. Response
  caching and validation/semantic retries are disabled for this comparison.
  Providers may enforce a smaller effective cap, such as Ollama's `num_predict`;
  those settings are recorded and shared by both arms.
- The comparison adapter uses JSON-object output plus the original local schema
  validators for both arms. This avoids uneven native-schema support for legacy
  diagnostic dictionaries and recursive expressions. It supplies the schema in
  the request and never falls back to an uncapped gateway call. Production
  provider behavior outside this comparison remains unchanged.
- Alternate the arm that runs first for consecutive items. Run the legacy
  deterministic consume path, with existing gates and secondary LLM audits
  skipped, in both classical and normal-case modes. Source-first performs one
  classical verification, compared separately to each legacy mode. This is not
  two independent new-path runs or an architecture-only ablation: prompts,
  schemas, extraction scope and representation also differ.
- Keep process/transport/schema failures as `ERROR`, separate from a completed
  `ABSTAIN`. Include all expected items in coverage's denominator. Do not score
  pending work. Record actual reported models/settings, usage, generation
  latency, input/response hashes and optional price estimates. Missing usage,
  duration and prices remain unknown rather than zero.

The existing ordinary scenario/question wire contracts were moved into
`app.llm.benchmark_schemas` without changing their fields. Ordinary translation
and this runner now share those definitions; ordinary release gates and source
interpretation are unchanged.

## Initialize a new unconditional binary cohort

Freeze an explicit list of IDs from the original unconditional binary track
before generation. The historical `evals/paired_decision/cohort.json` contains
13 conditional questions and cannot be used unchanged under the corrected binary
contract. It remains a record of the completed old experiment, not a recommended
new selection. Prior exposure to development examples is not erased by a new run.

```bash
python bench/paired_decision.py --action prepare \
  --base /path/to/ConditionalQA/v1_0 \
  --cohort /path/to/fixed-unconditional-ids.json \
  --source-protocol routes --out /path/to/new-pair
```

The new directory contains sealed public inputs, an evaluator-only labels file,
experiment identity and the first ready requests. `prepare` makes no model calls.
For N selected items the first frontier has 2N independent tasks: N legacy CAR
and N route goals. Evaluation annotations stay outside those tasks.
All code and dependency files are bound using the existing implementation
fingerprint; use a new experiment after implementation changes.

Optional `--rates rates.json` at prepare accepts exactly
`{"input_per_million": 0.0, "output_per_million": 0.0}` with the applicable
nonnegative USD rates supplied by the operator. No price is inferred. The score
estimates successful-call cost using those flat rates; discounts and failed-call
charges are excluded. Generation durations exclude deterministic verification.

## Configured provider

Use the existing OpenAI/Gemini/Ollama environment configuration, then:

```bash
python bench/paired_decision.py --action run --out /path/to/new-pair
```

The runner records configuration before generation and refuses configuration
changes on resumption. It also refuses to adopt manually supplied replies as
fresh provider generations. Failures are terminal for a phase; resumption does
not spend additional calls retrying them. A disabled/unconfigured provider writes
`blocked.json` with `status=not_run`, exits 2 and produces no accuracy result.

API keys, authentication headers and raw custom endpoint strings are excluded
from the public settings record. Endpoint/project fingerprints bind configuration
without publishing credentials. The runner disables its local response cache;
server-side prefix caching, if any, is a distinct provider behavior.

## Offline filling and import

```bash
python bench/paired_decision.py --action export --out /path/to/new-pair \
  --archive /path/to/frontier-1.zip
```

Each opaque task folder is one independent filling session. It has a standalone
prompt/schema and a response receipt with `request_sha256`, `model`, `provider`,
`settings` and `response`. Record the actual filling interface/model. If settings
are unknown, leave them unknown; identical model names alone do not qualify a
matched-settings experiment. Never load sibling tasks into the same session.

The export excludes evaluator labels, arm/item mappings, sibling inputs and
results. This isolates payloads; it cannot certify a human-operated session's
history or truthfulness of self-declared model metadata.

```bash
python bench/paired_decision.py --action import --out /path/to/new-pair \
  --archive /path/to/returned-frontier-1.zip
python bench/paired_decision.py --action advance --out /path/to/new-pair
```

Import binds returned receipts to a locally registered frontier and validates all
supplied schemas before writing any response. Empty placeholders stay pending.
It never overwrites a different existing response. Advance validates dependencies
and emits the next ready tasks; export them to a new archive. CAR composition may
stop an item before Phase 2. A response already taken into the experiment cannot
be edited in place to improve the measured result.

When every arm/item is terminal:

```bash
python bench/paired_decision.py --action score --out /path/to/new-pair
```

The report includes TP/TN/FP/FN/ABSTAIN/ERROR, coverage and selective accuracy per
arm/mode; reported model/settings agreement and provider-generation provenance;
tokens, latency and optional cost. Review new commitments against the original
policy/scenario/question before treating any gain as source-faithful. Same
reported model/settings do not establish independent semantic correctness.

## Completed 0.12.16 comparison and current disposition

The frozen paired-decision-v1 experiment was completed with 180 offline replies.
Legacy in each mode and the one classical source result all returned TP0/TN0/
FP0/FN0/ABSTAIN30/ERROR0: zero coverage, selective accuracy undefined. Reported
models agreed, recorded settings differed and independent sessions were not
verified. This did not reproduce the earlier interactive coverage gain.

Source code and the original run remain sealed in its separately delivered
checkpoint. Use that exact 0.12.16 source to replay it. The 0.12.17 runner binds
paired-decision-v2/source-decision-v2 and must initialize a new experiment.
No provider is configured here and no new v2 accuracy result is claimed.
Deterministic provider doubles exercise orchestration as controls, not accuracy.

The next source experiment is an explicitly adaptive, bounded repair of the
frozen drafts via `bench/source_refinement.py`, not a new untouched paired
comparison. Report it separately, including unchanged inputs, issued attempts,
dependency rebuilds, source review, and changes relative to the frozen baseline.
