# Ledger-authored commitment repair v3.3

The additive `commitment-repair-034-v33` profile supplies initial generation and
repair with one cited observation ledger, frozen multipart question targets,
typed uncertainty, replayable release receipts and exact retention. It is a
development component. A prospective contract pilot precedes an evaluative run.
Historical v1–v3.2 profiles and experimental artifacts retain their definitions.

## Contracts and ownership

`bench/repair_evaluation.py` defines a public target capsule. Create it with
`seal_target(public, target)` before preparing an initial job. The identity
includes anchored actor/action/scope/time, polarity, modality, quantifier and
compound composition. Explanatory wording is excluded from reference identity
comparison. Meaningful differences require independent adjudication; source
anchors alone do not certify interpretation. The capsule has no answer or
reference fields. Its question/scenario hash and full target digest bind every
generation/repair request.

Every target part needs an affirmative formula binding; operator code applies
the frozen sign and combines all parts. A reply cannot silently omit a conjunct,
change eligibility to a contact route, or author a new target beside its binding.
The initial interpretation itself remains a fallible hypothesis.

`Initial` authors declarations, source rules and observations. `Patch` inherits
unchanged declarations and uses explicit add/replace/remove operations. It
authors a complete observation ledger or reuses validated parent entries by ID.
Operator code constructs the premise; there is no separately authored premise
or flat premise-evidence substitute. Existing global consistency, live-input,
primitive-role, citation, exact withdrawal, semantic-delta and target checks
still execute. Rule omission inherits only from a verified release receipt.

Executable observations have `origin=external_fact`. Reported beliefs and
asserted policy conclusions have a separate non-executable representation.
Their exact quotations establish what was said, not entitlement or truth of an
asserted rule. No name/keyword heuristic can prove that an author correctly
classified a statement; source/target fidelity still needs semantic review.

Uncertainty is a tagged union. A primitive unknown names fact symbols and a
missingness reason, with separate scenario context and policy relevance/domain
evidence. `not_supplied` needs no invented quote proving absence. It cannot
assert a negative fact. Source-rule, source-scope and target-meaning records
have schema-owned citation types and remain blocking. Dependency rule IDs are
derived by the operator, rather than being confused with edited rules.

The existing v3.2 complete-domain robustness engine assesses primitive unknowns
after ledger and delta validation. Numeric domains carry policy evidence and an
explicit justification. Domain/source interpretation remains conditional on
that hypothesis. Consistency holes, material unknowns, timeouts or failed checks
withhold a new answer. The registered robustness budget is 64 checks with the
same total timeout as formula assessment.

## Publication and retention

A solver `COMMITTED` diagnostic is provisional. A release receipt binds public
input, target capsule, normalized formula, the complete factual ledger, source
identity, answer, budget and a flattened replay recipe. Verification reruns the
validation path instead of trusting an editable `validated=true` flag. Hashes
bind artifacts; they are not signatures or independent semantic certification.

`retain` names the exact verified parent receipt and returns the same formula
and answer without re-authoring them. A malformed child, including a transport
rejection, with no cited semantic
objection preserves an already validated release and records its failure. A
legacy parent with missing provenance cannot gain authority through fallback.
Invalid, stale, foreign or suspended receipts fail closed.

`suspend` records a cited source/target/fact objection and the revoked receipt
digest. The operator must carry the cumulative revocation set forward using
`--revoked DIGEST` (repeatable). Review objections are not proof the parent is
wrong, but suspend its publication while unresolved. Callers must preserve the
append-only decision history; supplying an obsolete revocation set is not a
supported way to reactivate a receipt. Material semantic objections in a patch
also withhold fallback. OPEN parents remain abstentions until supported facts
or justified source/target repairs decide the exact query.

Receipts establish that these software checks passed. They do not certify
English-policy truth, source completeness, legal currency or model precision.

## Native lifecycle

Use the existing Python environment. No installation or permission change is
needed. `--development` is deliberately required while the prospective gate is
unmet. Materialize a new runtime; prepare and collect through that same path:

```sh
.venv/bin/python -B bench/policyproof_profiles.py materialize \
  commitment-repair-034-v33 --runtime /absolute/new/runtime
.venv/bin/python -B /absolute/new/runtime/bench/commitment_repair_v33.py prepare \
  --initial --public /absolute/public.json --target /absolute/target-capsule.json \
  --out /absolute/new/initial-job --development --requested-model MODEL
.venv/bin/python -B /absolute/new/runtime/bench/commitment_repair_v33.py collect \
  --out /absolute/new/initial-job
```

For repair, replace `--initial` with `--parent /absolute/parent.json`, optionally
adding `--certificate /absolute/certificate.json`. The certificate's exact
candidate is the parent. `--timeout-ms` registers 1–60000 ms (default 2000).
Write one schema-root response to `response.json`; collection preserves first
bytes and independently hashes raw, adapted, parsed and completion artifacts.
The existing exact single literal backslash-n trailer adapter is preserved.
Completed collection is idempotent and rejects changed source, request, response
or intermediate artifacts. Interrupted collection requires inspection; it is
never silently retried. API examples appear in the synthetic contract tests.

`tools/build_repair_v33_profile.py --check` verifies the deterministic code-only
overlay against current source. Its build mode regenerates only the v3.3 archive
and manifest; register their hashes explicitly. Older overlays are untouched.

## Reference measurement and dispatch

`SourceReview` separates target identity and answerability and requires policy
evidence. `reconcile` reports agreement/conflict without certifying references.
An operator-reviewed `Reference` explicitly carries its adjudication ID and
certification state. Model agreement alone is not reference certification.

`score` judges every released yes/no, including unsupported commitments on
certified conditional/source-insufficient cases. Ambiguous/composite or
unresolved references produce unknown correctness and precision bounds. It
reports all nine transitions, strata, known-correct yield, unnecessary
abstentions, evaluable-release fraction, descriptive Wilson intervals and
candidate-diagnostic coverage separately. Undefined metrics are null. The
caller must supply actual released parent outputs as `before`, not provisional
solver diagnostics.

`DispatchLedger` freezes request/argument bytes and runtime identity. Reserve
the actual collector's `identity` command output as the runtime identity; job
native registrations and request bytes must match it before admission. Reserve
the next unused tag before dispatch, finish it with its captured file hash,
verify each native result with `verify_collection(tag, result)`, and seal
completion. Finishing captures immutable first bytes; completion rejects later
changes. Exclusive state transitions enforce order, at most two
active jobs and one attempt; a crashed reservation consumes its attempt. It
requires at least 20 certified binary references by default for evaluation,
covering every requested case. Explicit diagnostic mode records the bypass.
The minimum is a feasibility gate, not a statistical precision guarantee.
No model is dispatched by these utilities.
`repair_agenda(result)` identifies the validation owner, live unobserved inputs
and differences between opposite-polarity witnesses for a bounded repair.
These are diagnostic clues; witness values never become observations or desired
answers automatically.

## Readiness and next experiment

Offline controls must cover validated and unvalidated retention, supported
grounding, genuine correction/withdrawal, belief versus fact, compound scope,
modality, relevant/irrelevant uncertainty, numeric domains, consistency and
source/runtime/transport binding. Successful synthetic cases establish software
behavior only. Use exposed cases for development without rewriting old results.

The next stage is a frozen 12-case contract pilot: four retentions, four
supported repair opportunities, and four material-uncertainty/unsafe-claim
controls. Require at least 11 complete assessments reaching semantic disposition,
zero parent-binding/protected-retention failures, unsupported claims blocked,
and successful correction/coverage examples before a larger paired comparison.
Report every case. The engineering threshold is not a precision estimate.
Representative mixed cases and a separately certified binary diagnostic cohort
have different denominators; retain that distinction in prospective evaluation.
