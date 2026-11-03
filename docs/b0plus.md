# PolicyProof B0+

**Status:** implemented on top of `main` (composer, schema, prompt, audit, fixtures).
B0 (`20bc2b52bea2f7c3b9c393c9428d74e13ed2360b`) is the historical comparison
point, not the implementation branch. The Sep-16 archived benchmark does not
record its Git SHA, so this commit must not be represented as the verified
execution state. The 143-item B0 logs have now been audited;
full B0+ re-extraction still requires a fresh CAR extraction pass over ConditionalQA.

The hypothesis and the four mechanisms are in
[b0plus_design.md](b0plus_design.md). This page is the executable contract.

## What landed

All five protections keep B0's philosophy: Boolean policy symbols, positive
labels, polarity/modality carrying negation, solver unchanged.

| Protection | Mechanism | Where |
|---|---|---|
| P1 typed actor/role | M1 | `AtomCondition.actor` / `AtomAction.actor` plus action `exclusive`; non-applicant action ids become `may_{actor}_{stem}` and condition ids become `has_{actor}_{stem}` while applicant ids stay byte-identical. `_deterministic_semantic_audit` abstains with `actor_mismatch`. `exclusive` is diagnostic only. |
| P2 guarded eligibility | M2 | `conditions` + `condition_logic`; composer emits one `And`/`Or` rule with `guard = TRUE`. Conjunction is never split into independent grants. |
| P3 attached exceptions | M3 | Inline `exceptions` and `overrides` populate `Rule.exceptions`. Unattached exceptions go to `unsupported_fragments` and taint the queried action (`unattached_exception`). |
| P4 clause provenance | M5 | `source_quote` resolved with exact `str.find`; unresolved quotes are a non-blocking `provenance_unresolved` diagnostic. |
| P5 scope-swallow guard | M4 | Action labels matching restriction syntax (`apart from`, `unless`, `only if`, …) are unsupported, not unconditional grants. Bare `before`/`after`/`only` are **not** hard-rejected (they appear in legitimate labels). |

`--exception-default {classical,normal-case}` (default `classical`) is applied
at premise construction, not in the solver. Every committed `PASS`/`FAIL` is
tagged `Assumptions: exception_default=…; assumed_absent={…}`.

## How to run

```bash
# Composer + Z3 mechanism fixtures (no LLM, no network)
python -m pytest tests/test_b0plus.py tests/test_car_prompt_schema_contract.py
python bench/b0plus_fixtures.py

# Optional: TP-at-risk on a B0 artifact directory (skipped if absent)
python bench/b0plus_tp_at_risk.py --artifacts artifacts/b0-sep16

# Bench flag
python bench/arc_bench.py --item dev-12 --exception-default classical
```

`bench/b0plus_api.py` is a JSON stdin/stdout helper for composing and verifying
hand-written atoms. It is not a product UI.

## Abstention policy

An answer may abstain only with an **item-local** artifact (quote, symbol, or
rule). B0+ adds two such reasons:

- `actor_mismatch: question actor 'applicant' vs sink may_court_… actor 'court'`
- `unattached_exception: <exception text>` (only if the queried action is tainted)

Question-actor detection uses **subject position** (`can the Court…`, `may my
employer…`, plural roles, and `local authority`). A role mentioned inside a
condition (`can I apply if the court has issued an order?`) stays applicant.
For roles outside the closed actor enum (for example `gambling operator`), the
extractor/coercion path uses `actor="other"` plus `actor_label`, and the answer
audit requires that label to be the question subject rather than merely appear
somewhere in the question. Typed actor identity is also preserved on policy
conditions; a condition-level actor on an expression tree scopes every fact node
in that tree.

Actor identity is part of the module semantic hash whenever it changes answer
matching. Redundant actor metadata already encoded by a symbol id such as
`may_court_*` is normalized away; `exclusive` remains diagnostic-only and does
not perturb the hash.

`source_quote` provenance is exact-only: offsets always index the original source
text. Whitespace-normalized near-matches are reported as non-blocking
`provenance_unresolved` diagnostics rather than emitting transformed offsets.

## Sep-15 baseline audit and remaining operator work

The archived Sep-15 run is now identified with B0 and has been audited at the
proof-driver level. See [b0plus_sep15_decision_drivers.md](b0plus_sep15_decision_drivers.md).
The key counts are:

```text
TP=30 TN=3 FP=4 FN=0
21/30 TP used policy-only/unconditional proof cores
 9/30 TP were scenario-dependent
 3/3  TN were policy-only/unconditional
FPs: dev-65, dev-125, dev-167, dev-281
```

The implementation intentionally remains on `main`; B0 is only the comparator.

| Design step | Remaining work |
|---|---|
| 1 — exact per-item B0/B0+ transition table | The B0 log audit exists; the current tree still needs one fresh B0+ extraction/replay over the same 143 binary items. |
| 4 — re-extract 143 binary items | Run one CAR extraction under the frozen B0+ prompt, then replay both `classical` and `normal-case` from the same extraction. |
| 5 — held-out split | Freeze the B0+ configuration first, then run `bench/make_heldout_split.py`; do not tune release rules on the repeatedly inspected 285 items. |

No new corpus-level gate was added by B0+. Existing `main` gates remain available
for ablation, but B0+ structural semantics should be evaluated separately from
gate-policy changes.

## Fixture results

`docs/b0plus_fixture_results.json` is regenerated by `bench/b0plus_fixtures.py`.
The hand-written mechanism fixtures cover actor identity, conjunction, attached
exception semantics and defaults, swallowed scope, unattached exceptions, exact
provenance, coercion alignment, and actor/hash metadata. Corpus-level claims still
wait for the fresh Step-4 B0+ run.

## Local operator scripts

Use [b0plus_local_run.md](b0plus_local_run.md) for solver-backed preflight, fresh
isolated Phase-1/Phase-2 fills, frozen paired replay, assumption tracking, and
the 143-item B0 transition report. See also the repository root
the historical October 7 review notes (retained in local archive storage) for the original follow-up discussion.

## Next steps (ordered)

1. **Run the full solver-backed regression suite in the normal project environment.**
   This review container lacks `z3`, so only the solver-independent B0+ metadata,
   prompt/coercion, and CAR-shape tests were executed here. At minimum run:

   ```bash
   python -m pytest -q \
     tests/test_b0plus.py \
     tests/test_b0plus_metadata.py \
     tests/test_car_prompt_schema_contract.py \
     tests/test_car_atom_coercion.py \
     tests/test_services_boolean_combination_guidance.py
   ```

   Then run the full suite.

2. **Use a fresh work directory for the B0+ corpus run.** Actor identity now
   participates in the policy semantic hash when it changes answer matching.
   Reusing Phase-2 fills created under the old hash semantics risks mixing stale
   question/scenario artifacts with the new typed vocabulary. Regenerate rather
   than force-reusing stale fills.

3. **Extract once, replay twice.** Run one fresh CAR extraction over the 285 items
   (score the fixed 143 binary slice), freeze those CAR/scenario/question artifacts,
   then replay exactly the same extraction under:

   ```text
   exception_default=classical
   exception_default=normal-case
   ```

   Report TP/TN/FP/FN/ABSTAIN, committed coverage, selective accuracy, strict
   accuracy, verifier states, and the per-item transition table against B0.

4. **Audit the 37 historical B0 commitments first.** The highest-value checks are:
   - whether the four known FPs (`dev-65`, `dev-125`, `dev-167`, `dev-281`) are fixed;
   - which of the 21 policy-only/unconditional B0 TPs remain committed and for what
     proof core;
   - whether the 9 scenario-dependent B0 TPs are preserved;
   - whether any new FP/FN is introduced by typed actor/exception semantics.

5. **Only after that corpus run, tune anything.** In particular, do not broaden
   actor aliases, relax exceptions, or add new answer gates based on individual
   development examples before the transition table is frozen. If actor misses are
   common, add a measured alias/role-normalization layer with its own ablation.
