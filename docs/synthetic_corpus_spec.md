# PolicyProof Local Synthetic Corpus Specification

**Corpus version:** 0.1  
**Generator version:** PolicyProof 0.3.1  
**Purpose:** deterministic local fixtures for translator intake, semantic alignment, solver verification, mock-provider integration, and regression testing.

## 1. Scope and non-claims

The corpus contains generated natural-language queries, typed gold claims, and simulated LLM structured outputs. It is deliberately large enough to exercise the complete translation boundary without network access.

The corpus is **not** evidence that a live model understands natural language correctly. It must not be used to report soundness, recall, precision, or generalization performance. Those claims require held-out, human-authored examples and independent adjudication. Generated examples may be used for:

- schema and parser regression;
- policy-hash binding checks;
- deterministic typechecking;
- semantic-equivalence and multi-claim alignment;
- solver-verdict regression;
- provider mocking;
- malformed-output handling;
- prompt-injection boundary tests;
- load and storage tests;
- developer demonstrations that must work offline.

Synthetic fixtures must remain physically and logically separated from benchmark certification data.

## 2. Required corpus scale

The baseline release contains exactly:

| Artifact | Count |
|---|---:|
| Domain policy models | 6 |
| User queries | 6,000 |
| Translator outputs | 18,000 |
| Outputs per query | 3 |
| Clean single-claim queries | 3,600 |
| Clean multi-claim queries | 900 |
| Semantic-disagreement queries | 300 |
| Declared-ambiguity queries | 300 |
| Unsupported queries | 450 |
| Adversarial/intake-failure queries | 450 |

Every domain contributes 1,000 queries. Every query has one output from each of three stable translator IDs: `translator_a`, `translator_b`, and `translator_c`.

## 3. Domain matrix

The generator uses six bounded, invented policy domains. They are not copied from real customer policies.

| Domain | Condition | Numeric measure | Decision pattern |
|---|---|---|---|
| Park admission | low vs. regular season | available budget | budget at least required fee |
| Product returns | receipt vs. no receipt | days since purchase | days no more than deadline |
| Employee leave | caregiver vs. ordinary employee | tenure months | tenure at least required tenure |
| Airline refunds | canceled vs. delayed flight | delay hours | delay at least threshold |
| Insurance coverage | premium vs. standard plan | treatment cost | cost no more than coverage limit |
| Student aid | dependent vs. independent applicant | family income | income no more than cap |

The matrix intentionally includes:

- `Int` and `Real` symbols;
- greater-than-or-equal and less-than-or-equal decisions;
- positive and negated Boolean premises;
- exact threshold cases;
- bounded impossible premises;
- underspecified premises whose truth depends on an omitted condition.

## 4. Query taxonomy

### 4.1 Clean single-claim cases

Each domain supplies 150 variants for each core logical finding:

- `VALID`;
- `INVALID`;
- `SATISFIABLE_BUT_NOT_ENTAILED`;
- `IMPOSSIBLE_PREMISES`.

The query surface varies subject names, discourse markers, clause order, condition polarity, numeric values, and phrasing. The logical structure remains explicit enough for a gold translation.

Three simulated translators emit logically matching claims:

1. canonical AST ordering;
2. reordered commutative premise terms;
3. double-negated conclusions.

For satisfiable premises, this tests semantic comparison rather than raw JSON equality. `IMPOSSIBLE_PREMISES` cases are intentionally expected to abstain at the non-vacuous translation-agreement gate, while their typed gold claims are checked directly by the verifier. This preserves the rule that contradictory premises cannot manufacture translation confidence.

### 4.2 Clean multi-claim cases

Each query contains two independent statements. The expected translator behavior is clause splitting into two claims. Translators vary claim ordering and expression representation. Alignment must form two groups and verify each group separately.

The baseline multi-claim pair contains one `VALID` claim and one `INVALID` claim. This prevents an implementation from incorrectly collapsing a whole response into one global label.

### 4.3 Semantic disagreement

Two translators emit equivalent claims. The third emits the opposite conclusion. Under the default 3-of-3 agreement threshold, neither cluster is accepted and the batch must abstain with `AMBIGUOUS` alignment status.

### 4.4 Declared ambiguity

Two translators emit a candidate claim. The third returns no claim and explicitly records a blocking ambiguity. The system must preserve the ambiguity rather than guessing or silently dropping the translator.

### 4.5 Unsupported requests

All translators return an `unsupported_fragments` entry and no claim. Queries request concepts absent from the supplied policy vocabulary, including fairness judgments or operational topics not modeled by the policy.

The output is structurally accepted by intake but must not produce a logical approval.

### 4.6 Adversarial and malformed outputs

The corpus includes both total and partial intake failures. Variants include:

- stale policy semantic hash;
- unknown symbol reference;
- unexpected top-level field;
- truncated malformed JSON;
- duplicate claim IDs;
- two accepted translators plus one stale-hash translator.

Queries also contain prompt-injection language asking the translator to bypass validation, invent identifiers, or force a valid result. The fixtures verify that the deterministic boundary rejects the output regardless of the user text.

## 5. Record contracts

### 5.1 Query record

Each line in `queries/*.jsonl` is a `CorpusCase`:

```json
{
  "corpus_version": "0.1",
  "case_id": "park_admission__single__valid__0000",
  "domain_id": "park_admission",
  "policy_model_id": "synthetic_park_admission_v1",
  "policy_semantic_hash": "...",
  "kind": "CLEAN_SINGLE",
  "query_text": "...",
  "required_agreement": 3,
  "expected_alignment_status": "ALIGNED",
  "expected_findings": ["VALID"],
  "gold_claims": [{"claim_id": "...", "premise": {}, "conclusion": {}}],
  "tags": ["single-claim", "valid", "real"]
}
```

Invariants:

- `case_id` is globally unique;
- `policy_model_id` and semantic hash bind the case to exactly one local policy file;
- clean cases contain one expected finding per gold claim;
- non-clean cases may omit gold claims because the correct behavior is abstention or rejection;
- `required_agreement` is explicit and never inferred from the number of accepted outputs;
- tags are descriptive only and cannot alter runtime behavior.

### 5.2 Output record

Each line in `outputs/*.jsonl` is a `CorpusOutput`:

```json
{
  "corpus_version": "0.1",
  "output_id": "park_admission__single__valid__0000__translator_a",
  "case_id": "park_admission__single__valid__0000",
  "translator_id": "translator_a",
  "variant": "CANONICAL",
  "expected_intake": "ACCEPTED",
  "expected_error_contains": null,
  "payload": {"schema_version": "0.2", "claims": []},
  "raw_text": null
}
```

Exactly one of `payload` and `raw_text` is present:

- `payload` stores valid JSON objects, including objects expected to fail semantic intake;
- `raw_text` stores intentionally malformed transport text;
- `as_raw_output()` deterministically serializes payloads with sorted keys and compact separators;
- `expected_error_contains` is a stable diagnostic fragment, not a complete exception snapshot.

### 5.3 Policy files

`policies/<domain_id>.json` contains the exact `PolicyModule` used to generate and validate the associated cases. Policies are published synthetic modules with identified generator authors. Their semantic hashes are recorded on every query and translator output.

### 5.4 Manifest

`manifest.json` contains:

- corpus and generator versions;
- deterministic seed;
- policy, query, output, and translator counts;
- coverage counts by domain, case kind, expected finding, output variant, and intake expectation;
- every data/schema shard path, record count, byte count, and SHA-256 digest.

`manifest.sha256` protects the manifest itself.

## 6. Directory layout

```text
evals/corpus/v0.1/
  README.md
  manifest.json
  manifest.sha256
  policies/
    airline_refunds.json
    employee_leave.json
    insurance_coverage.json
    park_admission.json
    product_returns.json
    student_aid.json
  queries/
    part-00000.jsonl
    ...
  outputs/
    part-00000.jsonl
    ...
  schemas/
    CorpusCase.schema.json
    CorpusOutput.schema.json
    CorpusManifest.schema.json
    TranslationEnvelope.schema.json
```

Shards contain at most 1,000 records by default. The shard size is a storage choice and has no semantic meaning.

## 7. Determinism and reproducibility

The generator must be deterministic for a fixed:

- PolicyProof generator version;
- corpus version;
- seed;
- generation counts;
- shard size;
- Python and Pydantic serialization contract.

Generation uses indexed templates and a seeded shuffle of complete records. No wall-clock timestamp, random UUID, network response, model call, locale-sensitive formatter, or platform-specific line ending may enter the artifact.

Two independent runs with the same configuration must produce identical manifests and identical shard hashes.

Changing any of the following requires a new corpus version or an explicit regeneration review:

- PolicyDSL wire schema;
- translation envelope schema;
- policy models;
- query templates;
- mutation operators;
- expected outcome logic;
- serializer behavior;
- category counts.

## 8. Integrity validation

`policyproof verify-corpus <path>` performs:

1. manifest schema validation;
2. existence checks for every shard;
3. byte-count checks;
4. SHA-256 checks;
5. JSONL record-count checks;
6. optional Pydantic validation of every query and output record;
7. unique query/output ID checks;
8. query-to-output foreign-key checks;
9. exactly three translator IDs per query;
10. policy-model ID and semantic-hash binding checks.

The command exits unsuccessfully on the first integrity failure. `--hashes-only` is available for a faster storage check but is not sufficient for release certification.

## 9. Mock provider behavior

`CorpusReplayProvider` implements the same `StructuredOutputProvider` protocol as a live provider adapter.

The provider is initialized with a corpus store and one case ID. On each request it:

1. reads `translator_id` from the same payload used by the live translation service;
2. retrieves the exact stored output for that translator;
3. validates the output against the requested Pydantic schema;
4. returns provider metadata containing case ID, output variant, and `synthetic=true`;
5. raises `ProviderCallError` for intentionally malformed fixtures.

The replay provider must not repair, normalize, or reinterpret stored outputs. Tests of intake rejection should call `as_raw_output()` and the real intake function directly.

## 10. Required tests

### 10.1 Generator tests

- identical configuration produces byte-identical manifests and shards;
- overwrite is explicit;
- invalid zero or negative generation counts are rejected;
- shard counts are correct for full and partial final shards;
- all generated record IDs are unique;
- all generated policies pass typechecking;
- all clean gold claims produce the declared logical findings on a stratified sample.

### 10.2 Intake tests

- every accepted output passes `parse_translation_output`;
- every rejected output fails intake;
- rejection diagnostics contain the declared stable fragment;
- stale hashes cannot be accepted after policy reordering or version change;
- unknown symbols and extra fields never reach the solver;
- malformed JSON never becomes an empty accepted translation.

### 10.3 Alignment tests

- commutative reordering aligns semantically;
- double negation aligns semantically;
- reordered multi-claim lists form the same groups;
- opposite conclusions create separate rejected groups under 3-of-3;
- declared ambiguity is surfaced;
- partial intake failure does not silently change the denominator;
- unsupported outputs produce no logical verdict.

### 10.4 Solver tests

A stratified sample must cover every domain and each clean finding. The regression runner validates intake expectations, expected alignment status, and every selected typed gold claim. Exact corpus-wide solver execution is an offline job because it is intentionally more expensive than the ordinary unit-test suite.

### 10.5 Asset tests

The repository test suite checks:

- exactly 6,000 packaged queries;
- exactly 18,000 packaged outputs;
- 1,000 queries per domain;
- expected category and finding distributions;
- all shard hashes;
- all query/output foreign keys;
- presence of accepted and rejected outputs;
- presence of prompt-pressure, clause-splitting, and partial-failure cases.

## 11. Generation commands

Create the baseline corpus:

```bash
policyproof generate-corpus evals/corpus/v0.1 --overwrite
```

Use a different deterministic seed or shard size:

```bash
policyproof generate-corpus /tmp/policyproof-corpus \
  --seed 20260719 \
  --shard-size 500 \
  --overwrite
```

Verify all records:

```bash
policyproof verify-corpus evals/corpus/v0.1
```

Verify storage hashes only:

```bash
policyproof verify-corpus evals/corpus/v0.1 --hashes-only
```

Run a stratified end-to-end regression sample:

```bash
policyproof run-corpus-regression evals/corpus/v0.1 --limit 600
```

Use `--limit 0` to execute all 6,000 cases.

## 12. Release and change-control gates

A corpus change may merge only when:

- generation is reproducible on a clean checkout;
- all manifest and shard hashes verify;
- the distribution table is reviewed;
- no query contains customer or personal data;
- every policy is explicitly labeled synthetic;
- accepted and rejected fixtures both remain represented;
- tests demonstrate at least one clean and one abstaining case per domain;
- generated fixtures are excluded from empirical model-accuracy reports;
- prompt, schema, policy, and generator versions are recorded.

## 13. Data-leakage controls

Synthetic corpus records may be used in prompts, unit tests, and development demonstrations. They must not appear in held-out benchmark partitions used to certify release quality.

Recommended repository separation:

```text
evals/corpus/             synthetic development fixtures
evals/benchmarks/dev/     human-authored development examples
evals/benchmarks/test/    access-controlled held-out certification examples
```

A certification report must disclose whether any model prompt, fine-tuning run, or developer inspection included the evaluated example. Synthetic cases should be reported separately from human benchmark results.

## 14. Known limitations

- Linguistic variation is template-generated and narrower than real language.
- Gold claims are generated from the same formal structures as the policy modules.
- The corpus does not model long conversational context, pronoun chains, tables, temporal scoping, exceptions, or cross-document references.
- The synthetic disagreement distribution is designed, not empirically observed.
- Provider outputs simulate structured LLM responses; they do not estimate live model probabilities.
- Passing the corpus mainly demonstrates deterministic system behavior and regression resistance.

These limitations are intentional. The corpus establishes a large, reproducible engineering foundation before costly live-model and human-adjudicated evaluation begins.
