# Step 3N — Role-scope prerequisite and core-consumer diagnostics

## Why Step 3N exists

The six independently reviewed Step 3M packs assembled successfully. Their source
rule annotations use the corrected `literal: {atom, positive}` shape and refreshed
`source_review_sha256`; this stage **does not edit** those reviews. Both
`dev-245` modes still had one missing domain-membership premise set and one
missing actor-binding premise set, while Step 3L's rule-anchor checker expected
the actor relationship to be **produced** by a core clause.

In the actual reviewed annotations, a **definition** rule produces
`bound_worker_agency_hirer_roles(daughter,agency,hirer)` and core rule `r-024`
**consumes** this relation (along with `is_agency_worker(daughter)`) in its
antecedent. Requiring the core rule to produce the role relationship itself is
the wrong direction of dependency. Step 3N repairs this structural provenance
check but **does not treat a structurally connected rule as entailed**.

## Structural scope semantics

- `core_clause_structural_consumer=true` means a replay-bound core rule has both
  the actor-binding goal and a source-domain goal as positive premises.
- `core_clause_consumes_binding=true` additionally requires a *positive*
  source-derived proof for the actor-binding goal. An asserted scenario fact or
  mere core-clause mention is not enough.
- `core_clause_anchored` is still true for a genuinely source-rule-produced
  role goal anchored to a core source clause (the original Step 3L method).
- `all_role_goals_annotation_entailed` remains true only when actual annotated
  facts derive all goal atoms through correctly anchored rules, with no missing
  condition or conflict. Neither source applicability nor release is certified.

This is an annotated-theory structural test, **not** evidence that the source
policy was translated correctly.

## Counterfactual minimal missing sets

Step 3N recursively computes bounded inclusion-minimal sets of positive or
explicitly negative **hypothetical** premises that could derive each goal
through existing reviewer-authored Horn implications. It never assumes them,
adds them to the scenario, reruns refinement, or queries gold labels. A
contradicting explicit fact blocks a hypothetical. A cycle does not authorize
an invented conclusion. If a goal has no producer, it is not suggested as a
new assertion. Enumeration is bounded (128 rule scan, 128 alternatives,
16 missing leaves), so results are diagnostics rather than completeness claims.

It also computes a **joint** hypothetical set for domain membership *and*
actor binding. Any missing set must be reviewed against the original scenario;
adding it merely to pass the benchmark would be unsound.

## Real Step 3M findings

- Six evidence-bound reports pass with identical source and scenario reviews.
- `dev-107` and `dev-136` have no typed domain goals. Their previous non-domain
  source obligations remain unresolved.
- `dev-245` in both modes has a structurally connected actor relation, but
  **not** a proved one. There are still two missing role goals per mode.
- The joint hypothetical support set for both goals is: contract with agency,
  temporary work for hirer, and evidence the agency placement is not of the
  excluded permanent/fixed-term type. **None is established by the scenario**.
- A separate reviewer-defined positive predicate
  `excluded_from_agency_worker_definition(daughter)` is not the same as the
  logical negation of `is_agency_worker(daughter)`. The tool flags this
  representation for semantic review; it does not silently rewrite it.

**Caution:** The original scenario describes fear of a possible future payment
refusal because of hirer dissatisfaction. It does **not** say that the hirer is
actually dissatisfied or that the agency has already refused payment. Do not
inject those propositions as factual prerequisites merely to complete a proof.

## Run locally

From the Step 3M repository:

```bash
# Apply only if not already installed.
git apply ~/Downloads/policyproof-step3n-scope-gap.patch
export PYTHON="$(pwd)/.venv/bin/python"
bash scripts/validate_step3n_local.sh --full
bash scripts/run_step3n_gap_diagnostics.sh \
  ~/Downloads/step3j-results.zip \
  ~/Downloads/step3m-reviewed-results.zip \
  "$(pwd)/b0plus-step3n-gap-diagnostics"
cat b0plus-step3n-gap-diagnostics/gap_summary.md
```

The runner requires exactly the Step 3J evidence and assembled Step 3M reviewed
outputs, checks the annotations and prior Step 3L hashes, and refuses to
clobber an existing nonempty output directory. It does not need the original
frozen CAR/scenario/question files and does not touch them.

Outputs: `gap_diagnostics.json`, `gap_frontier.csv`, `gap_summary.md`.

## Gate disposition

`source_applicability_certified=false`, `release_certified=false` for every
record. The classical mode remains the default. The 285-item run stays paused.
Any future change to Step 3M reviewed semantic annotations requires an
independent review and refreshed hashes; Step 3N itself makes no such change.
