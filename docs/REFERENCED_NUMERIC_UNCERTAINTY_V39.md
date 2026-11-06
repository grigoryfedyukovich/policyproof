# Referenced numeric uncertainty: v3.9

`bench.commitment_repair_v39` is an additive native controller over
`bench.commitment_repair_v39_semantics`. It preserves v3.8's authoring prompts,
Initial/Edit/Patch schemas, observation ledger and conjunction projection.
Historical v3.8 source files, certificates, collectors and profiles remain fixed.

## Admission contract

V3.8 requires a domainless numeric unknown to be syntactically disconnected from
every rule, premise and query before using the complete mathematical sort. This
withholds an otherwise definite answer when an inactive correct rule references
that unknown. V3.9 allows a nonempty group of primitive Int/Real facts to enter
full-sort robustness even when referenced, without removing the correct rule or
asserting a guessed value.

The complete declared mathematical product sort is a conservative proof universe.
It is not an inferred physical range, a source-supplied bound or an observation.
Declaration bounds and policy constraints are not folded into this proof domain.
They remain in the theory, where inconsistent extensions must be detected.

Admission still requires all existing quote, role, source-delta, ledger, target
and solver checks. A primitive uncertainty cannot name an unknown or non-fact
symbol, remain asserted in the premise, or bypass a material validated factual
reading. Source-rule, source-scope and target-meaning uncertainties remain
blocking. A mixed Bool/numeric group without an explicit domain is not implicitly
admitted; separate groups retain their established domain rules.

For each admitted primitive group the unchanged robustness helper checks:

1. The admitted domain is nonempty.
2. Every admitted affected-fact valuation has a consistent extension to all
   remaining variables under the complete theory and observed facts.
3. No such theory valuation admits the opposite query polarity.

Whenever the new referenced numeric path is used, v3.9 additionally checks the
union of **all** primitive unknowns jointly. Its domain is the conjunction of
their individually validated domains, including Boolean and source-domain
groups. This prevents two per-group proofs from existentially filling one unknown
to conceal an impossible combination with another. For example, separate checks
for unknown integers `x` and `y` can each succeed under `x = y`; the joint check
must reject the excluded pair `x = 0, y = 1`.

Individual and joint checks share the same bounded solver-check budget and
deadline. Empty domains, domain holes, solver unknown, timeout and exhausted
budgets fail closed. A single newly admitted group normally uses three individual
and three joint checks. Two independent groups normally use nine total checks.
Existing paths that do not use the new admission rule retain their old behavior;
v3.9 does not claim to repair every historical per-group uncertainty limitation.

The nested `joint_primitive_robustness` receipt records the affected union,
authored uncertainty identities, domain and digest, checks and shared budget.
A joint failure preserves the individual result for diagnosis while blocking
release. Disabling the mandatory joint policy flag also blocks the new path.

## Identity and replay

The validation-policy identity is
`referenced-numeric-full-sort-robustness-v1`, with explicit
`allow_referenced_numeric_full_sort` and `require_joint_primitive_robustness` flags.
Engine and native protocols, inner/outer certificate formats and source hashes
are versioned separately from v3.8. The source identity retains historical v3.8
lineage and adds the two v3.9 modules. Cross-version certificates are rejected;
an old certificate remains replayable by its original validator.

The native entry point supports the existing development-only `identity`,
`prepare` and `collect` lifecycle:

```sh
.venv/bin/python -B bench/commitment_repair_v39.py identity
.venv/bin/python -B bench/commitment_repair_v39.py prepare --initial \
  --public /absolute/public.json --target /absolute/target.json \
  --out /absolute/new-job --development --requested-model MODEL
# Save the one first schema-root Initial reply as new-job/response.json.
.venv/bin/python -B bench/commitment_repair_v39.py collect --out /absolute/new-job
```

Certificate replay must use `commitment_repair_v39.verify_certificate`. After
independent replay, the unchanged fixed-v3 source-review packet can be built
from that exact candidate, certificate and observation ledger. V3 review's
structural provenance checks are not a substitute for native certificate replay
or an English-source truth guarantee.

`bench.model_job_requests` remains explicitly bound to v3.8 and rejects v3.9
jobs. A future live wrapper workflow needs a separately versioned adapter;
current v3.9 validation uses the direct native lifecycle. No new live model
experiment or source-reference relabeling is implied by this implementation.

## Validation and packaging scope

The authored tests cover both polarities and Int/Real/mixed numeric groups,
retained inactive rules, material thresholds, asserted unknowns, source/target
objections, declaration bounds, global/encoded-domain holes, empty domains,
independent and correlated groups, shared budgets and incomplete solver outcomes.
Direct CLI tests cover foreign working directories, first-response/cached
collection, certificate replay, Retain/no-op preservation, suspension, revocation
and tampering. These are encoding-level controls, not model precision estimates.

No new registered profile is supplied here. Before this change, the v3.8 profile
already failed its stage2 base inventory on `CHANGELOG.md`,
`docs/REFACTOR_VALIDATION.md`, `docs/b0plus.md`, `docs/index.md` and
`tools/arcbench_split/README.md`. Their historical bytes, source manifests and
profile loader have not been rewritten to conceal that mismatch. The v3.9 native
module is validated directly; profile packaging requires a separate preservation
and recovery change. Generated validation reports and historical-case replay
evidence belong in ignored local evidence directories.
