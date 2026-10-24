# Fresh paired decision comparison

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
  mapping. Source-first phases are policy/question goal, policy/goal theory and
  scenario/vocabulary observations. Each provider call has a fresh payload;
  no chat history is passed between phases.
- Both arms use the same provider instance/configuration, requested output cap,
  one provider-adapter transport attempt and one generation per phase. Response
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

## Initialize the additional 30-case cohort

The shipped cohort excludes all items from the earlier interactive pilot. It has
30 distinct source URLs with six factual, six obligation, six eligibility and
twelve other permission questions, stratified using prior question classes.
Selection uses fixed SHA256 ordering within strata, not label polarity. This is
another development cohort; the corpus has prior exposure and is not held out.

```bash
python bench/paired_decision.py --action prepare \
  --base /path/to/ConditionalQA/v1_0 \
  --cohort evals/paired_decision/cohort.json --out /path/to/new-pair
```

The new directory contains sealed public inputs, an evaluator-only labels file,
experiment identity and the first ready requests. `prepare` makes no model calls.
The first frontier has 60 independent tasks: 30 legacy CAR and 30 source goals.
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

## Current disposition

The implementing environment has no configured external provider. The additional
30-case experiment is prepared, with 60 initial tasks and zero model calls; no
new TP/TN result is claimed. Deterministic provider doubles test the complete API
and three-round offline orchestration as controls, not as model-accuracy data.

Next task for the implementing agent: complete both arms through the configured
provider or returned independent-session fills, finish dependency rounds, then
score and source-review new commitments. Keep this 30-case result separate from
the earlier interactive pilot and from the full 285-item measurement.
