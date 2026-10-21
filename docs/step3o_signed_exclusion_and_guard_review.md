# Step 3O — Signed exclusions and converse-guard review

**Status:** research-only audit, built on the frozen Step 3J / completed Step 3M / Step 3N chain. Neither CAR semantics nor benchmark decisions are modified. `source_applicability_certified=false` and `release_certified=false` on every record.

## Why this step exists

The reviewed `dev-245` annotations have two independent issues. The agency-worker exclusion is encoded as a *positive* atom `excluded_from_agency_worker_definition(daughter)`. That atom is not logically `¬is_agency_worker(daughter)`. Also, each *positive* worker-membership rule includes `agency_engagement_not_permanent_or_fixed_term(daughter, agency)` as a required antecedent. The source says that finding permanent/fixed-term employment through an agency is an **exclusion condition**, not necessarily that evidence of non-permanent placement is required for either positive membership route. Classically, exclusion ⇒ ¬membership is equivalent by contraposition to membership ⇒ ¬exclusion. However, neither inference establishes ¬exclusion as an *observed* scenario fact, or by itself justifies adding a separate evidence prerequisite to every positive membership derivation. In a proof system requiring explicit negative evidence and conserving incomplete scenarios, such a guard can block otherwise applicable positive derivations and must be source-reviewed. The prior annotation's decision was conservative; this report identifies the need to review its semantic strength rather than editing it silently.

An unsupported *negative* cannot be inferred from absence of a fact. The reviewed scenario does **not** establish the agency contract, temporary work for the hirer, or looking for work through the agency. Nor does it establish a permanent/fixed-term placement. The “potential future nonpayment” concern is not an assertion that a hirer was unhappy or that the agency has refused pay.

## Implementation

`bench/b0plus_step3o_signed_exclusions.py` checks the hashes for every Step 3J row, assembled Step 3M typed review, Step 3L checked result, and Step 3N diagnostic. It recomputes typed annotation results against the original evidence before analyzing an alternative. The tool emits review candidates, keyed independently of classical/normal-case mode, and an empty review template for every bound report.

Two classes of candidates are *discovery heuristics only*:

- **`signed_exclusion`:** a positive `excluded_*`/`excluded_from_*` Horn head might be a signed negative of the domain-membership atom with matching typed arguments. The reviewer must check the actual source. The diagnostic alternative rewrites that **one head** to an explicit negative domain atom, leaving its original antecedents intact.
- **`possibly_overstrong_guard`:** a positive domain-membership rule containing a `not_*`/`*_not_*`/`non_*` antecedent in the presence of an exclusion rule might contain an unsupported converse guard. The reviewer must decide whether the source truly makes that antecedent necessary. The diagnostic alternative removes the chosen guard, but it refuses to create an unconditional domain-membership inference.

These predicates' spelling is used **only to suggest review candidates**, never to establish source meaning. A reviewed change requires an exact verbatim excerpt from the bound source clause and a substantive rationale. This validates evidence presence, not the interpretation; even reviewed alternatives have no certification status.

The diagnostic re-evaluates a **deep copy** of the typed annotation with the existing Step 3L checker. It does not rewrite the reviewed source/scenario packs, original Step 3M assembled outputs, frozen JSON, CAR, or the production verifier. Explicit negatives can yield `annotated_negative`, and incompatible positive and negative derivations yield `conflict`; both remain unreleased.

Cross-mode cases with identical source candidate IDs must receive consistent dispositions. Unreviewed candidates generate no model changes; exact input completeness and hash checks are fail-closed.

## Runbook

```bash
# From PolicyProof repository root; apply only if Step 3O is not present.
git apply ~/Downloads/policyproof-step3o-signed-exclusion-review.patch
export PYTHON="$(pwd)/.venv/bin/python"
bash scripts/validate_step3o_local.sh --full

# Pass the actual local Step 3J, reviewed Step 3M, and Step 3N archives:
J="$HOME/Downloads/step3j-results.zip"
M="$HOME/Downloads/step3m-reviewed-results.zip"
N="$HOME/Downloads/step3n-gap-diagnostics.zip"
OUT="$(pwd)/b0plus-step3o-unreviewed"
bash scripts/run_step3o_signed_exclusions.sh "$J" "$M" "$N" "$OUT"
cat "$OUT/signed_exclusion_summary.md"
```

For optional independent semantic review, copy the contents of `$OUT/review_templates/` to a new directory `REVIEWS` without changing the originals. For each candidate use:

- `disposition: "unreviewed"`: no inference or source claim; `source_excerpt` and `rationale` remain empty.
- `disposition: "retain"`: independently reviewed original rule is retained; supply a verbatim source excerpt and rationale.
- `disposition: "revise"`: independently reviewed diagnostic alternative is enabled; supply a verbatim source excerpt and rationale. This is **not** a patch to production semantics.

Every source review is checked against its annotation hash, Step 3N hash, exact source anchor, item/mode, and the full candidate list. Decisions must agree across exception modes. To assess these files without overwriting earlier results:

```bash
bash scripts/run_step3o_signed_exclusions.sh "$J" "$M" "$N" \
  "$(pwd)/b0plus-step3o-reviewed-diagnostic" "$REVIEWS"
```

Outputs: `signed_exclusion_results.json`, `signed_exclusion_frontier.csv`, `signed_exclusion_summary.md`, `review_templates/*.json`. The emitted review templates are intentionally **unreviewed**, regardless of whether an external reviewed directory was supplied; the separately hash-bound `decision_sha256` identifies the evaluated decision document.

## Six-report baseline observed in the supplied archive

- `dev-107` / `dev-136` (each mode): no domain exclusion candidates in this particular check; other source obligations remain unresolved.
- `dev-245` (each mode): one signed-exclusion candidate and two possible converse-guard candidates. Before independent semantic review, every candidate is `unreviewed`; no projection is applied and both typed goals remain unsupported.
- All six records retain `source_applicability_certified=false` and `release_certified=false`.

## Limits and next work

Positive membership routes, negative exclusions, and actual actor-binding evidence require independent source/scenario review. This step does not establish that the source is *complete* or every unsupported fragment is irrelevant. The Step 3N missing actor premises remain missing regardless of alternative polarity until independently grounded facts prove them. Avoid full 285-item evaluation until correctness gates and source fidelity have been qualified on the diagnostic cohort. No use of gold labels.
