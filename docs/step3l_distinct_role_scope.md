# Step 3L — Distinguish role membership from participant binding

**Status:** implemented; read-only research audit. Step 3K and Step 3J remain compatible. No CAR, scenario, question, SMT, gate, or release semantics changed. No benchmark ID appears in runtime Python; tests are synthetic.

## Why the change is necessary

An agency-worker **domain-membership** claim such as `agency_worker(daughter)` does not establish a distinct **participant/actor-binding** claim such as `covered_payment_rule(agency, daughter)`. They are different statements. Step 3K allowed the same unary proposition to satisfy both Step 3J obligations when an annotator supplied it twice. Step 3L disallows this aliasing, and makes the second claim a typed relation between at least two distinct entities. Actor, recipient and beneficiary must be grounded separately where relevant.

Step 3K previously accepted implication rules *only* from Step 3J unsupported fragments. A source clause directly used by a bound proof can also contain the scope of a participant relation. Step 3K now accepts **either** `source_fragment_id` or `source_rule_id` (never both) when both `source_quote` and exact Step 3J evidence agree. The latter must identify a replay-bound `core_source_scope_completeness` clause. This is a new admissible *annotation anchor*, not a new inference rule in the production policy solver.

For each positive annotated goal, Step 3L also requires the derivation to pass through the appropriate source-backed rule: a domain goal through an unsupported-fragment definition rule, and an actor/beneficiary binding through the replay-bound core clause. Merely asserting a role as a scenario fact cannot complete the corresponding source obligation.

## What is and is not checked

- Checks: immutable Step 3J evidence digests, replay dossier digests if present, all item/mode coverage, exact source/scenario quote presence, well-typed entities, explicit positive/negative facts, rule-source provenance, goal kind and arity, and finite Horn entailment.
- Checks: no unknown facts are inferred as negative; missing prerequisites and explicit conflicts remain visible; no equivalence of permission and obligation is introduced.
- Does **not** check: natural-language meaning of an asserted fact or annotated implication, adequacy of a quotation for a legal conclusion, whether every governing rule was extracted, or the materiality of the remaining 26 non-domain source obligations.
- Guarantees: `source_applicability_certified=false` and `release_certified=false` for every result, even where an annotation-only chain entails all four goals.

## Reproduce on the supplied Step 3J archive

```bash
export PYTHON="$(pwd)/.venv/bin/python"
bash scripts/validate_step3l_local.sh --full
bash scripts/run_step3l_role_scope.sh ~/Downloads/step3j-results.zip \
  --output "$(pwd)/b0plus-step3l-analysis"
cat b0plus-step3l-analysis/role_scope_summary.md
```

Expected without independent annotations: 6 reports; 2 domain goals and 2 actor-binding goals (one of each in each mode for the agency-payment example), all still unannotated; zero releases. Other cases have zero typed goals; zero is not a proof.

If independently reviewed semantic annotations are available:

```bash
cp -R b0plus-step3l-analysis/review_templates b0plus-step3l-reviewed-inputs
# Fill *all six* JSON files independently with exact replay-bound evidence.
bash scripts/run_step3l_role_scope.sh ~/Downloads/step3j-results.zip \
  --reviews "$(pwd)/b0plus-step3l-reviewed-inputs" \
  --output "$(pwd)/b0plus-step3l-reviewed-results"
```

The review directory must contain exactly one JSON file per bound item/mode; missing or extra files fail rather than silently becoming unreviewed. In each file retain its `step3j_evidence_sha256`. An actor-binding goal must be a relation with at least two *distinct* participants. A review rule can have `source_rule_id` **or** `source_fragment_id` and must quote text from that exact bound clause. The domain goal remains separate.

## Findings and research decision

The recorded scenario provides facts about signing up with a modelling agency and performing two jobs, but it does not explicitly establish a formal employment contract, nor does it by itself prove the semantic implication `signed_up_with => has_contract`. Do not supply that fact merely because the word *agency* appears. A reviewer can explore alternative sufficient definitions (e.g. searching for work through an entertainment or modelling agency) **only if** the source implication and the scenario's relevant antecedent can both be justified independently. A source quote is not self-certifying. The remaining 26 scope/fragment obligations still need separate treatment.

Before a full 285-item evaluation, use a controlled, **targeted** analysis of scenario-grounding quality and source-definition completeness; do not introduce a broad new release gate or a gold-label-based shortcut. This stage makes the logic of the annotations more faithful but does not increase release coverage by itself.
