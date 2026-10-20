# Step 3K — Typed, source-anchored domain bridge

**Status:** research-only semantic annotation checker; no policy-reply release or source-fidelity certification. No model calls, no frozen-file modifications, no solver or answer-gate changes.

## Input and observed Step 3J result

The six-report Step 3J archive verifies the core-rule and Boolean-premise evidence, but leaves 30 source obligations open: 5 per mode for `dev-107`, 6 for `dev-136`, and 4 for `dev-245`. Of these, only `dev-245` has typed actor/domain obligations (2 per mode). The *other 26 obligations* involve source-scope completeness or unsupported-fragment relevance and are **not resolved by Step 3K**.

Step 3K reads the Step 3J `scope_obligations.json` and accompanying `core_dossiers.json`. It checks their canonical evidence hashes and the replay-dossier link. It emits blank, digest-bound annotation templates for each item/mode. Empty templates never generate a proof. This ensures no facts or source meaning are invented on the user's behalf.

## A checked, finite relational fragment

Independent semantic review can explicitly declare:

- **Entities**, each with a type (`person`, `organization`, etc.) and an exact scenario anchor quote.
- **Typed relation signatures**, using 1–3 typed entity arguments, e.g. `works_for(person, organization)` or `agency_worker(person)`.
- **Signed scenario facts**, with exact literal evidence from the frozen scenario. An absent fact does **not** entail its negation; negative facts must be explicitly annotated.
- **Source implication rules** with a nonempty conjunction of signed antecedents and a signed consequent. Every implication must be tied to a verbatim substring of an already source-verified Step 3J unsupported fragment. This is *sufficiency only*: `P if Q` is not converted into `P iff Q`.
- **Obligation goals** bound exactly to the Step 3J participant/actor and source-domain obligation identifiers. The system checks that no required domain goal disappears.

The checker computes a monotone finite Horn closure and returns `annotated_positive`, `annotated_negative`, `missing_prerequisite`, `conflict`, or `not_annotated`. Missing-prerequisite results list which explicit antecedent atoms have not been derived. Contradictory positive and negative derivations fail closed. Cross-actor role merges, undeclared predicates, wrong arity/types, stale evidence, missing/extra goals, guessed source or scenario quotations, and unanchored rules are rejected.

The key epistemic boundary: **quotation presence is checked, semantic interpretation is not mechanically proven**. An analyst could still misinterpret a quote when asserting a relation or rule. Therefore `annotated_positive` means only that the supplied, typed *annotations* logically entail the goal. It is *not* a source-fidelity certificate and never removes `policy_overlap`.

### Why `dev-245` remains open

The scenario says the daughter was signed up with a modelling agency and worked two jobs. The source defines agency-worker status using contracts/temporary work and distinguishes forms of agency placement. The frozen Boolean symbol `has_modelling_agency_found_worker_paid_work` is not a general certificate of employment-contract status. Do **not** supply `has_contract` based merely on the words “signed up.” Instead annotate the actually supported facts and leave contract and exclusion questions unknown if they cannot be established. The checker will report missing prerequisites for any role rule that actually depends on them.

`dev-107` and `dev-136` have no Step 3J domain/actor obligations, so their Step 3K goal count is zero. Their remaining fragment/scope issues must be addressed through a different, source-grounded completeness analysis. Zero goals is not a passing certification.

## How to run on the completed Step 3J experiment

From your latest repository root:

```bash
export PYTHON="$(pwd)/.venv/bin/python"
bash scripts/validate_step3k_local.sh --full
export STEP3K_OUTPUT="$(pwd)/b0plus-step3k-analysis"
bash scripts/run_step3k_domain_bridge.sh ~/Downloads/step3j-results.zip
cat "$STEP3K_OUTPUT/domain_bridge_summary.md"
```

Expected with the as-delivered evidence and **no authored annotations**: six verified Step 3J reports, four unannotated role/domain goals (two `dev-245` goals in each mode), no source-applicability certificates and no releases.

To supply separately reviewed annotations, **copy** the emitted `review_templates` directory and edit the copy. Never modify the originals or the frozen bundle:

```bash
cp -R "$STEP3K_OUTPUT/review_templates" "$STEP3K_OUTPUT/reviewed_inputs"
bash scripts/run_step3k_domain_bridge.sh ~/Downloads/step3j-results.zip \
    --reviews "$STEP3K_OUTPUT/reviewed_inputs"
```

The evidence hash is deliberately included in every template; any change to Step 3J evidence invalidates an old annotation. For an annotation with no scenario text in a source-obligation record, the checker requires a digest-bound replay dossier. All six uploaded dossiers supply that text.

## Research acceptance tests

The regression suite uses only synthetic policies. It covers conjunctions, missing conditions, explicit exclusions, positive/negative conflicts, separate actor types, incorrect arity, source offsets represented by verified fragment identifiers, unanchored quotes, stale evidence, inconsistent goals, and no automatic releases. None of these synthetic successes establishes natural-language semantic fidelity.

## Next experiment

Do **not** run all 285 items or refill CAR. Once an independently checked `dev-245` annotation is available, compare its conditional role membership with the original policy definition and frozen scenario. Audit explicit actor, recipient and beneficiary bindings separately. If the scenario cannot establish a contract or employment status from its own text, retain `unknown`: the correct next extraction should be *targeted scenario grounding*, not an invented role-subtype rule.

Do not turn Step 3K into a gold-label-driven heuristic or a new arbitrary gate. Classical remains primary; normal-case remains diagnostic. Keep all current release decisions unchanged.
