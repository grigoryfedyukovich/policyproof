# Frozen source-condition qualification — V4.1 development successor to V3.9

## Why this boundary exists

Native V3.9 certificate replay establishes that an authored formal program is internally valid under the versioned mathematical checks. It does **not** establish that a repair preserved the source-conditioned meaning of the fixed target. The scope-and-ledger pilot exposed exactly that gap: an edited program can keep the target type, query text and uncertainty records while weakening or disconnecting the rules that make those uncertainties semantically necessary.

This development layer keeps the two questions separate:

1. **Mathematical qualification** — does the V3.9 program/certificate replay?
2. **Source-condition qualification** — does that same child program satisfy a source contract frozen before repair authoring?

A V4.1 binary workflow release requires mathematical replay, this rule-scope gate, and the separately frozen source-observation gate described in `SOURCE_OBSERVATION_QUALIFICATION.md`. A replay-valid V3.9 certificate remains available as `mathematical_certificate` even when the source gate blocks release. The source contract is itself a fallible, cited interpretation; no hash or solver check proves English meaning.

Historical V3.9 code, certificates and results are not migrated or rewritten.

## Frozen contract

`bench/source_condition_contract.py` defines `frozen-source-condition-contract-v1`. A contract binds:

- the exact public input, frozen target and pre-repair parent formula;
- every target part's fixed `part_id`, mode and polarity;
- a frozen candidate query and target-positive expressions;
- source-local quote IDs from the deterministic V3 source request;
- predicate IDs to exact child symbol IDs, roles and sorts;
- source-required necessary conditions with an explicit applicability expression;
- admitted/refuted source-supported worlds for exceptions and scope boundaries;
- any interpretation that remains explicitly unresolved.

A predicate may be marked `may_be_introduced` when the broken parent omits a source concept that the repair must add. The symbol name, role and sort are nevertheless frozen before dispatch and must exist in the child before qualification.

The contract does **not** make all old rules or unknowns irrevocably necessary. Only conditions deliberately included in this source-first artifact are enforced.

### Solver checks

For each represented necessary condition, qualification checks:

- the source theory is consistent;
- the applicability scope is SAT, preventing vacuous success;
- `rules ∧ applicability ∧ positive_target ∧ ¬condition` is UNSAT.

For every world test it separately checks:

- `rules ∧ world` is SAT, preventing a contradictory or disabled guard from passing vacuously;
- an `admit_positive` world remains SAT with the positive target;
- a `refute_positive` world is UNSAT with the positive target.

Unknown solver results, inconsistent theories, missing/renamed predicate mappings, role/sort drift, a changed frozen query, nonvacuous-scope failure, or an explicitly unresolved contract interpretation block semantic qualification.

## V4.1 repair release

`bench/commitment_repair_v40.py` now exposes a V4.1 successor around the V3.9 mathematical path. New requests reuse the stricter `counterexample_recovery.RetainingEdit`/`CorrectingEdit` authoring contract and bind its family/version/schema before dispatch. Historical V4.0 jobs stay pinned to commit `8e697d6` and their original schema. `prepare` requires both a sealed rule-scope contract and a sealed source-observation contract and includes their exact bytes/hashes in the immutable request before the first response is collected. The author may repair the program but cannot revise the bound contract in the response. A disputed contract requires a separately reviewed/versioned contract.

After typed authoring and V3.9 assessment, V4.1 records:

- `mathematical_answer`, `mathematical_disposition`, `mathematical_applied`;
- the replayable V3.9 object under `mathematical_certificate` when one exists;
- `source_condition_qualification` and `semantic_contract_qualified`;
- `source_observation_qualification` and `scenario_observation_qualified`;
- `source_fidelity_qualified` only when both source boundaries pass;
- a public V4.1 `certificate` only when mathematics and both source gates pass.

If mathematics releases YES/NO but rule scope or source-owned observations fail, the public answer is withheld as `SOURCE_CONDITION_BLOCKED`, `SOURCE_OBSERVATION_BLOCKED`, or `SOURCE_FIDELITY_BLOCKED`, while the mathematical certificate remains separate for audit.

Transport failure may preserve only an already replayable V4.1 parent release; a V3.9 certificate by itself is no longer enough on this path.

## Review accountability

`bench/source_fidelity_review_v4.py` keeps the V3 source inventory/citation request unchanged but strengthens candidate findings. Every finding must name the frozen target part/mode, the affected included commitment, and an executable frozen source-condition/world-test ID or a pre-recorded unresolved interpretation ID. Interpretation concerns must bind the same fixed target part/mode and may name affected commitments when applicable; this permits a pure unresolved target-reading concern without inventing a rule defect.

A demonstrated commitment defect must affect `included_commitment_fidelity`. An undecided scenario therefore cannot excuse an overbroad universal rule. Cited prose alone cannot mark a failed executable source condition as corrected.

## Reconstructed mechanism controls

The uploaded repository does not contain the frozen current five-call raw replies/native bundles for train-1694, train-158, train-1572, train-1448 or train-1054; the earlier train-395 evidence is likewise absent. The tests therefore **do not claim to replay those exact cases**.

Instead, provider-free synthetic controls reproduce the relevant mechanisms:

- litigation-friend target drift: a mathematically entailed YES is blocked when conflicting-interest and fair/competent-decision counterworlds become admitted;
- care scope: an ordinary below-threshold world remains refuted, while an existing-award temporary-continuation below-threshold world must remain admitted;
- bad care guards cannot pass by making the obligation inapplicable or contradictory;
- a missing source predicate may be required before dispatch and introduced by the repair with the frozen binding;
- petition chronology distinguishes an explicitly timely route, an explicitly late ordinary route, a separately permitted late route, and an unknown result-return anchor. The unknown anchor remains OPEN rather than inventing a date or permission.

The petition control is a synthetic representation test only. It does not change the frozen train-395 score/reference or adjudicate the real source wording.

## Exact frozen regression hook

`bench/source_condition_regression.py` is a read-only runner for a later evidence bundle. Its manifest declares `evidence_kind` as either `exact_frozen` or `reconstructed` and supplies SHA-256 hashes for every input fixture. The runner:

- refuses changed/missing fixture inventories;
- verifies the source contract and candidate qualification;
- optionally replays a V3.9 mathematical certificate;
- optionally checks a frozen source-observation contract and typed raw-reply acceptance/rejection separately;
- re-hashes every input after the run and requires byte-for-byte immutability;
- performs zero live model calls and zero input mutations.

This is the path for turning the actual frozen wrong litigation-friend reply and incomplete care reply into regression controls once those artifacts are supplied. Authored reconstructions cannot be relabeled as exact historical evidence.

## Offline commands

Generate the deterministic V3 source request/citation catalog:

```bash
python bench/source_condition_contract.py source-request \
  --public public.json --target target.json --out source-request.json
```

Author `draft-contract.json` from that source-first catalog, then seal it against the pre-repair parent:

```bash
python bench/source_condition_contract.py seal \
  --public public.json --target target.json --parent parent.json \
  --draft draft-contract.json --out source-contract.json
```

Qualify any candidate without a model call:

```bash
python bench/source_condition_contract.py qualify \
  --public public.json --target target.json --parent parent.json \
  --source-contract source-contract.json --candidate candidate.json \
  --out qualification.json
```

Prepare a new V4.1 repair job only after both source contracts are sealed:

```bash
python bench/commitment_repair_v40.py prepare \
  --public public.json --parent parent.json --target target.json \
  --source-contract source-contract.json \
  --source-observation-contract source-observation-contract.json \
  --initial-job /frozen/v39-initial --out /new/v41-job \
  --development --requested-model unassigned
```

The completed five-call pilot remains historical evidence only. This implementation makes no new model calls. Any fresh pilot still requires separate bounded authorization and both contracts frozen before dispatch.
