# Conjunctive observation validation

`commitment-repair-034-v38` is a development successor to v3.7. It keeps the
initial and repair prompts unchanged and versions one semantic policy:
`conjunctive-observation-atom-linkage-v1`.

Parent premises already identify retained facts by recursively decomposing
conjunctions. This successor applies the same decomposition when deciding which
atoms of an observation are retained and which are newly introduced. Every new
atom must still connect to the live query component. Disjunctions, implications
and negations remain complete atoms. The original observation and its citations
remain the ledger and provenance unit; the operator records the validation
projection without rewriting the first response.

All observations still participate in complete global consistency checks.
Source citations, primitive-role restrictions, premise equivalence, exact fact
withdrawals, target bindings and revocation checks remain required. Conjoining a
new unrelated fact with an old fact does not grant admission. The v3.6 numeric
uncertainty proof policy is retained, including complete robustness checks.
Source-rule, source-scope and target-meaning uncertainty remain blocking.

The new semantic policy has its own source identity and certificates. V3.6 and
v3.7 artifacts retain their original behavior and cannot be migrated by changing
a profile name. Initial generation, full patches, typed edits, retention and
certificate replay use the same successor validator. Initial authoring bundles
must come from this exact profile before they can supply a v3.8 repair parent.

Materialize and run the profile with the existing dispatcher:

```bash
.venv/bin/python -B bench/policyproof_profiles.py materialize \
  commitment-repair-034-v38 --runtime /absolute/new/runtime
.venv/bin/python -B /absolute/new/runtime/bench/commitment_repair_v38.py identity
```

Prepare/collect arguments follow the
[v3.6/v3.7 lifecycle](COMMITMENT_REPAIR_V36_V37.md). Both stages require
`--development`; these commands do not call a model. Use
`tools/build_repair_v38_profile.py --check` to check the deterministic code-only
overlay.

Reassessment of saved replies under this policy is exposed development
validation. Preserve each reply's original generation-request provenance and
report the new assessment separately. A solver certificate covers the encoded
program and its recorded checks; it does not prove that the English policy was
translated faithfully. A cited semantic objection can suspend a verified parent;
the operator must persist and supply known revocations to subsequent jobs.
