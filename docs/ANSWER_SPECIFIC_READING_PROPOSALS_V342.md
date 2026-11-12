# V3.4.2 reading-specific proposals and independent revalidation

V3.4.2 is an opt-in successor experiment to the V3.4/V3.4.1 interpretation-aware path. It does **not** weaken or rewrite the existing uniqueness/source-definiteness gate. Instead, it consumes the already frozen interpretation binding and fans answer generation out over every viable reading.

## Contract

For every `preferred_contextual` or `plausible_alternative` reading, `bench/answer_specific_reading_proposals_v342.py` prepares a separate source-cited answer request. `scope_mode_mismatch` rows remain visible as rejected readings and are never dispatched. Generation does not require a unique interpretation and does not require the interpretation author to have marked the reading `definite`. The old `support_status` is preserved in the sealed bundle for audit, but intentionally omitted from the generator request so that a fallible source-resolvability judgment cannot become either a veto or a polarity hint.

Each request binds one exact proposition, including its modality, quantifier, time, scope, explicit conditions and code-owned missing-fact catalog. Source-author materiality effects and reasons stay evaluator-side; model-visible missing facts contain only identity, description and citations. Contextual preference is retained only as ranking metadata. Free-text context is fallible and does not guarantee absence of hints. Competing readings therefore coexist without being merged into a broader claim.

A valid binary proposal gets a separate `answer-specific-reading-revalidation-v3.4.2` request. The reviewer cannot replace the answer. It must independently check the decisive rule, reported facts, exact scope/modality, every recorded missing fact, relevant alternative bases for a negative claim, and permission-versus-completed-outcome preservation for permission/route claims. A retained binary answer is released only when those checks are compatible with retention. The review catalog includes source facts (`mNNN`) and candidate-raised uncertainties (`uNNN`). Its schema advertises citation domains. Resolution reconstructs the expected review from the exact proposal result, preventing a review of another response or reading from releasing this response. The route check includes `route_exists`. A model abstention receives no binary review call; an unexpected review for one is rejected.

Resolution keeps four outcomes distinct: retained scoped answer, model abstention, independent-review rejection, and operational failure. Top-level output explicitly lists `resolved_readings` and `unresolved_alternatives`; ambiguity remains visible even when some readings are resolved. The optional empirical Boolean projection is separate: it uses only an independently retained `preferred_contextual` reading, otherwise it abstains. An absent first reply can be represented with `record_missing_proposal` without inventing empty response bytes. A preferred-reading collection failure has `status=operational_failure` and `answer=null`, and is scored separately from abstention. A failed alternative does not invalidate a retained preferred reading. The original-target match flag denotes exact target equality, not semantic equivalence. Scoped success is not same-target repair.

## Frozen bounded contract comparison

The comparison under `evals/answer_specific_reading_v342/` declares six authored source-text controls: a fallible source-resolvability veto, opposite definite readings, a material unknown, a source gap, an explicit prohibition with an irrelevant unknown, and a route-versus-outcome control. It freezes case order, original Boolean labels, reading definitions, call caps, no-retry policy, denominators and decision rules in `bounded_manifest.json`.

The bundled response file is deliberately labeled `offline_contract_fixture_not_live_model`. It is used to exercise the complete request/validation/review/resolution/scoring path; it is **not** fresh model-quality evidence and must not be reported as such.

The replay exercises the response slots and budget declared by the authored manifest, including no-call and abstaining cases. **It makes zero model calls.** These are authored contract controls, not independently adjudicated empirical recoveries or evidence of model-quality improvement. Generated results belong under local `evidence/`, outside Git.

Reproduce with:

```bash
PYTHONPATH=.:backend python scripts/run_reading_v342_bounded.py \
  --manifest evals/answer_specific_reading_v342/bounded_manifest.json \
  --fixtures evals/answer_specific_reading_v342/bounded_fixture_responses.json \
  --out evidence/answer-specific-reading-v342-bounded/results.json
```

Run qualification in the normal dependency-complete environment. Import stubs do not qualify solver-backed controls. Structural checks and scripted fixtures are not semantic proof; live first-response quality requires a separately registered experiment.
