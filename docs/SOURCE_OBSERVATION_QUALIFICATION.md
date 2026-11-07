# Source-owned observation qualification — V4.1 development boundary

## Purpose

The frozen source-condition contract checks the repaired program's **rule scope** by
executing source-required necessary conditions and admitted/refuted worlds without
scenario observations.  That is intentional: a current-case abstention must not hide
an overbroad universal policy rule.

It also means rule-scope qualification cannot detect a different failure: an authored
scenario observation may harden an approximate report, invent a status, or turn a
currently reported fact into a future guarantee.  `bench/source_observation_contract.py`
adds a separate pre-dispatch contract for that observation ledger.  Neither contract
is treated as certified English truth.

## Contract

`frozen-source-observation-contract-v1` is sealed against the same public input,
frozen target, pre-repair parent and deterministic source-request/citation catalog as
the rule-scope contract.  It contains:

- predicate IDs bound to exact child symbol IDs, roles and sorts;
- source-owned observation checks backed by scenario/question citations;
- an `entailed` expectation for facts the scenario expressly establishes;
- an `undetermined` expectation for predicates for which both polarities must remain
  possible from the observation ledger alone;
- required primitive-uncertainty records for source facts that must remain unknown.

Qualification removes policy rules from the probe formula.  It first requires the
observation ledger itself to be satisfiable.  For an `entailed` check, observations
plus the negated expression must be UNSAT.  For an `undetermined` check, both the
positive and negative expression must remain SAT.  Required primitive uncertainties
are checked structurally against their frozen symbol bindings and optional missingness
kind.

The checker accepts authored external facts and the native V3.9 `Observation`
projection, which omits the authoring-only `origin` tag. It validates that exact
projection shape and restores the tag only in its derived ledger. Assertions,
citations, interpretations and raw response bytes are preserved. An explicitly
supplied origin is validated as supplied; beliefs and conclusions cannot become
external facts through this projection adapter.

This separation is deliberate:

- source-condition counterfactuals answer whether the included policy theory has the
  required scope and exceptions;
- source-observation checks answer what the scenario itself is allowed to fix;
- mathematical replay answers whether the resulting formal candidate proves a binary
  answer.

A V4.1 binary release requires all three.

## Care control

The reconstructed care regression freezes these source-owned scenario judgments:

- “approximately 30 hours” does not fix either side of the 35-hour threshold;
- new-claim status remains unknown;
- existing-award status remains unknown unless separately supplied;
- temporary-reduction status remains unknown;
- current disability-benefit receipt is explicit when reported;
- current receipt does not establish future continuation or a qualifying component;
- the hours threshold remains represented as a primitive uncertainty.

Therefore the successful continuation **rule shape** can qualify while a retained
`not at_least_35` observation is independently blocked.  Removing that unsupported
definite observation while preserving the hours uncertainty qualifies the observation
boundary without inventing claim, award, reduction or continuation facts.

## V4.1 authoring binding

New `commitment_repair_v40.py prepare` requests use the already-established
`counterexample_recovery.RetainingEdit` and `CorrectingEdit` models:

- retaining edits require `intent=retain`, `defect_kind=none`, and both `uncertainties`
  and `uncertainty_reason` to remain null;
- correcting/withdrawing edits require one of the existing non-`none` defect kinds and
  source-owned evidence;
- existing scope guards are materialized through
  `counterexample_recovery.materialize_scope_guards` before native V3.9 assessment;
- the request binds the reply family, version, exact JSON schema hash and schema bytes,
  and collection verifies the same binding before validation;
- raw first-response bytes are captured before typed validation or guard materialization.

Historical V4.0 jobs are not migrated.  Their original request schema remains tied to
commit `8e697d6`; the current successor registers that pin explicitly for new V4.1 jobs.

## Offline use

Seal an observation contract:

```bash
python bench/source_observation_contract.py seal \
  --public public.json --target target.json --parent parent.json \
  --draft observation-draft.json --out source-observation-contract.json
```

Qualify a candidate and its frozen ledgers:

```bash
python bench/source_observation_contract.py qualify \
  --public public.json --target target.json --parent parent.json \
  --source-contract source-observation-contract.json \
  --candidate candidate.json --observations observations.json \
  --uncertainties uncertainties.json --out observation-qualification.json
```

A new V4.1 job requires both contracts:

```bash
python bench/commitment_repair_v40.py prepare \
  --public public.json --parent parent.json --target target.json \
  --source-contract source-contract.json \
  --source-observation-contract source-observation-contract.json \
  --initial-job /frozen/v39-initial --out /new/v41-job \
  --development --requested-model unassigned
```

No live response is generated by these commands.
