# Numeric proof policy and initial authoring

`commitment-repair-034-v36` extends the [v3.5 authoring
contract](COMMITMENT_REPAIR_V35.md) with a versioned numeric proof policy.
`commitment-repair-034-v37` uses that same semantic engine and supplies separate
instructions for initial generation. Both profiles are development components;
model authoring effectiveness and repair efficacy need prospective evaluation.

## Numeric uncertainty

The policy `unused-primitive-numeric-full-declared-sort-v1` admits a complete
mathematical proof domain for domainless primitive Int/Real uncertainties only
when the affected facts are absent from the executable premise, every rule and
the query. The validator still proves nonempty domain, a consistent policy
extension for every value and unchanged query polarity. Declaration constraints,
all rules and observations participate. Syntactic absence alone grants no
release authority. This domain is not a source-supplied physical range.

Unknown, inconsistent or exhausted proof checks withhold release. Connected
numeric uncertainties retain the source-supported-domain requirement. Source
rule, scope and target uncertainty remain blocking; the interface does not
validate alternative English readings. Evidence and solver receipts certify
checks within the authored encoding, not the truth of its English interpretation.

The engine certificate binds the exact validation policy and implementation.
The outer certificate additionally binds the selected authoring wrapper. Initial
assessment, full patch, typed edit and certificate replay share the validator.
A known revoked certificate cannot be reconstructed and issued again, including
when the repair supplies no parent certificate. An explicit semantic objection
can suspend a prior release. Exact retention requires an unrevoked, replayable
certificate for the same public input, target and candidate.

## Initial and repair requests

V3.7 initial jobs use a dedicated initial prompt and omit `authoring_view`,
`repair_agenda`, `diagnostics` and `symbol_roles`. Loading an initial bundle for
repair rejects those repair-only fields. Observed circumstances/events belong
in primitive facts; beliefs and policy conclusions belong in reported claims.
Actual approval content may support an outcome when a cited policy rule supplies
the connection. Unrelated narrative need not be asserted in the executable
premise. This does not relax withdrawal obligations for inherited repair facts.

Use complete `quote_options` records without shortening them. Repeated text can
require contextual expansion; in short sources two occurrences may safely share
one unique full-source quote. Ambiguous short quotes remain invalid. Native
validation does not automatically rewrite observations or citations.

Repair jobs retain the complete bound initial authoring view, agenda, diagnostics
and role inventory. V3.6 and v3.7 require a completed initial job from their own
exact runtime. Historical certificates and initial jobs are not migrated
automatically between profiles or changed source identities.
Known revocation state belongs to repair jobs; initial preparation rejects a
nonempty `--revoked` list rather than ignoring that state.

## Local lifecycle

Materialize the intended profile before preparing or collecting jobs:

```bash
.venv/bin/python -B bench/policyproof_profiles.py materialize \
  commitment-repair-034-v37 --runtime /absolute/new/runtime

.venv/bin/python -B /absolute/new/runtime/bench/commitment_repair_v37.py prepare \
  --initial --public /absolute/public.json --target /absolute/target.json \
  --out /absolute/new/initial --requested-model MODEL --development

.venv/bin/python -B /absolute/new/runtime/bench/commitment_repair_v37.py collect \
  --out /absolute/new/initial
```

Before collection, save the first schema-root response once as the job's
`response.json`. The target must already be sealed. These commands do not call
a model. To prepare a repair, supply `--parent` with the exact saved candidate,
`--initial-job` with the completed initial directory, and a new `--out` directory.
Supply `--certificate` only for a released parent. Both initial and repair jobs
require `--development` and the requested model selector. An OPEN parent conveys
context without granting retain or fallback authority.

Use `tools/build_repair_v36_profile.py --check` and
`tools/build_repair_v37_profile.py --check` to verify the deterministic overlays.
Archived earlier profiles keep their registered source inventories. Runtime
ablations of saved replies must preserve the original generation-request
provenance and be reported separately from fresh model responses.
