# V3.4.2 reading-specific proposals and independent revalidation

V3.4.2 is an opt-in successor experiment to the V3.4/V3.4.1 interpretation-aware path. It does **not** weaken or rewrite the existing uniqueness/source-definiteness gate. Instead, it consumes the already frozen interpretation binding and fans answer generation out over every viable reading.

## Contract

For every `preferred_contextual` or `plausible_alternative` reading, `bench/answer_specific_reading_proposals_v342.py` prepares a separate source-cited answer request. `scope_mode_mismatch` rows remain visible as rejected readings and are never dispatched. Generation does not require a unique interpretation and does not require the interpretation author to have marked the reading `definite`. The old `support_status` is preserved in the sealed bundle for audit, but intentionally omitted from the generator request so that a fallible source-resolvability judgment cannot become either a veto or a polarity hint.

Each request binds one exact proposition, including its modality, quantifier, time, scope, explicit conditions and code-owned missing-fact catalog. Contextual preference is retained only as ranking metadata. Competing readings therefore coexist without being merged into a broader claim.

A valid binary proposal gets a separate `answer-specific-reading-revalidation-v3.4.2` request. The reviewer cannot replace the answer. It must independently check the decisive rule, reported facts, exact scope/modality, every recorded missing fact, relevant alternative bases for a negative claim, and permission-versus-completed-outcome preservation for permission/route claims. A retained binary answer is released only when those checks are compatible with retention. A model abstention receives no binary review call.

Resolution keeps four outcomes distinct: retained scoped answer, model abstention, independent-review rejection, and operational failure. Top-level output explicitly lists `resolved_readings` and `unresolved_alternatives`; ambiguity remains visible even when some readings are resolved. The optional empirical Boolean projection is separate: it uses only an independently retained `preferred_contextual` reading, otherwise it abstains. It also reports whether that preferred proposition differs from the original frozen target, so scoped success is not described as same-target repair.

## Frozen bounded contract comparison

The comparison under `evals/answer_specific_reading_v342/` freezes six new source-text controls before response fixtures: a fallible source-resolvability veto, opposite definite readings, a material unknown, a source gap, an explicit prohibition with an irrelevant unknown, and a route-versus-outcome control. It freezes case order, original Boolean labels, reading definitions, call caps, no-retry policy, denominators and decision rules in `bounded_manifest.json`.

The bundled response file is deliberately labeled `offline_contract_fixture_not_live_model`. It is used to exercise the complete request/validation/review/resolution/scoring path; it is **not** fresh model-quality evidence and must not be reported as such.

| Metric | V3.4.1 gate | V3.4.2 treatment |
| --- | ---: | ---: |
| TP | 1 | 2 |
| TN | 1 | 1 |
| FP | 0 | 0 |
| FN | 0 | 0 |
| Abstain | 4 | 3 |
| Correct binary commitments | 2 | 3 |

Treatment deltas on the six frozen fixtures:

- recovered abstentions: **1** (`ranked-permission-source-unresolved`)
- lost correct commitments: **0**
- new FP: **0**
- new FN: **0**
- validated reading-specific binary answers: **5**
- baseline-abstaining cases with at least one useful validated scoped answer: **2**
- operational-failure cases: **0**
- scope-changed empirical primary commitments: **0**

The deliberately ambiguous opposite-reading case remains an empirical Boolean abstention while retaining two independently validated scoped answers with opposite polarities. This is the intended behavior: useful reading-specific coverage increases without pretending the whole ambiguous question has acquired a unique answer.

The frozen run made 2 baseline candidate calls versus 8 treatment proposal calls plus 5 independent review calls (13 treatment calls total), within the preregistered 16-call treatment cap and with zero retries.

Reproduce with:

```bash
PYTHONPATH=.:backend python scripts/run_reading_v342_bounded.py \
  --manifest evals/answer_specific_reading_v342/bounded_manifest.json \
  --fixtures evals/answer_specific_reading_v342/bounded_fixture_responses.json \
  --out evals/answer_specific_reading_v342/bounded_results.json
```

In the delivery sandbox, the installed Python environment lacked the `z3-solver` Python package and outbound package installation was unavailable. Focused V3.4/V3.4.2 contract tests were therefore run with an import-only `z3` stub outside the repository; none of those tests or the bounded runner executes solver code. Solver-exercising tests were not certified under that stub.
