# Scoped observation repair profile v1

`bench/source_observation_profile.py` adds a versioned authoring profile and outer release certificate over the unchanged V4.2 boundary. Historical validators, observation contracts and job artifacts retain their original semantics. This profile is for development use.

An observation scope review explicitly names supplementary entailed checks with a source-audit rationale. The profile seals the original complete observation contract, a derived release contract, the scope reviews, and the source-condition contract hash. It computes dependencies from frozen target bindings, necessary conditions, world tests, source-issue alternatives and required primitive uncertainties. A check that touches any such dependency cannot become supplementary. Uncertainty checks remain mandatory. Missing disconnected release checks require scope review before dispatch.

Required checks retain V1 observation qualification. Supplementary checks use the observation ledger with all candidate rules omitted:

- established: the source-audited expression follows from observations;
- unobserved: both its expression and its negation remain possible; no extra assertion is demanded;
- contradicted: observations refute the source-audited expression; release is blocked;
- unresolved or inconsistent context: release is blocked.

This separates optional completeness from contradictory assertions without letting candidate-selected rule omissions weaken the frozen source dependencies. Scope reviews remain fallible interpretations of the supplied source; dependency checks cannot prove that the source contract captures all English requirements.

`prepare` validates the initial bundle and bound profile, computes actual parent rule and observation qualifications, and adds failed check IDs, expected/observed statuses, predicates and owned citation IDs to `source_repair_feedback.source_repair_agenda`. Structural/interpretation blockers also appear. Feedback contains validator results, not private reference labels. Rule edits cannot establish observations; the prompt requests minimal supported observation edits when mandatory checks fail.

All profile fields, prompt additions and feedback are finalized in memory before request and registration files are written. The outer job and its native subjob have byte-identical request/registration files. The model reads only the outer request and saves one outer response. Collection freezes those bytes, copies them unchanged to the native validator, replays feedback, and retains first-capture bindings and native artifacts. Interrupted collections are preserved for inspection without an implicit retry.

A profile release certificate nests the V4.2 certificate and binds the full scoped observation profile and its qualification. Verification replays both boundaries and rejects supplementary contradictions, changed proof data and revoked outer certificates. Native intermediate certificates in `native/` are not the profile workflow's release authority. The outer `result.json` and outer certificate describe its final outcome. A native release can be withheld by the outer profile.

## Commands

Use the repository's existing Python environment without changing executable permissions or packages:

```sh
.venv/bin/python -B bench/source_observation_profile.py prepare \
  --public public.json --parent parent.json --target target.json \
  --source-contract source-contract.json --profile observation-profile.json \
  --initial-job initial-job --out repair-job \
  --requested-model gpt-6-sol --development
.venv/bin/python -B bench/source_observation_profile.py collect --out repair-job
```

Profiles are created programmatically with `seal_profile(public, target, parent, source_contract, original_observation_contract, scope_reviews)`. This is an explicit source-contract review step before the next repair dispatch, not a post-hoc rewrite of a scored experiment. No function dispatches models.
