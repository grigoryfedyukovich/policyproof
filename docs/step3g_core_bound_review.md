# Step 3G — Core-bound applicability review (research-only)

## Motivation

Step 3F inventories *possible* rule witnesses for B0+ conclusive-but-abstained
results. This inventory is wider than a replay's actual solver-reported supporting
rule set. In particular, two conditional rules for one target are not necessarily
both in a single proof. A candidate `must_not_X` rule may also be a modal sibling
rather than a genuine core member. A provenance quote alone cannot establish
that exclusions, actors, or source scope were adequately represented.

Step 3G adds a **read-only, fail-closed binding** between the existing replay
trace and the source-review frontier. It does *not* change the policy-overlap
gate, the verifier, or any freeze/hash semantics.

## Checks

1. Verify all files against the original freeze manifest. Unlisted, modified,
   or symlinked files fail the snapshot check.
2. Recompose each frozen CAR and inventory candidate witnesses (Step 3F).
3. Read the replay's `Rules`, `Finding`, `Solver checks`, `Matched`, and gate
   fields. Require a conclusive finding, matched target, a recognized UNSAT
   query status, policy-overlap abstention, and **every** replay-reported rule
   ID to be present in the witness inventory.
4. Verify the exact original-source offsets for all core witnesses and all
   inventoried overlaps. The source is read from the frozen CAR input, not
   inferred from the quoted atoms.
5. Bind an optional reviewer decision to the source text, original question,
   original scenario, selected frozen JSONs, replay log, core IDs, witness
   expressions and **every** overlapping fragment via `evidence_sha256`.
6. Reject missing, duplicate, unknown, stale or unsupported fragment judgments.
   Positive decisions require a verbatim evidence substring and rationale.
   Separate evidence anchors are required for question identity, scenario
   grounding, rule fidelity and governing scope. A fragment's evidence must
   come from that exact fragment, not a different passage in the policy.

The template defaults to `uncertain` everywhere. An optional **human-reviewed
candidate** flag requires all checks supported and all overlaps classified
`non_defeating`. It is *not* a source-fidelity certificate: truth of the human
semantic interpretation is outside what the checker can prove. Thus every
output has `release_certified=false` and the ordinary answer remains ABSTAIN.
This is not an added LLM-refinement phase.

## Mac commands

In the updated PolicyProof repository:

```bash
export PYTHON="$(pwd)/.venv/bin/python"
bash scripts/validate_step3g_local.sh --full
export EXP="$(pwd)/b0plus-step3d-frozen-replay"
bash scripts/run_step3g_frozen_review.sh "$EXP" \
  --item dev-107 --item dev-136 --item dev-245
```

Outputs are in `$EXP/analysis/step3g/`:

- `core_dossiers.json` — artifact-bound replay core and original-source fragments;
- `review_templates/dev-N__classical.json` and `__normal-case.json` — default
  fail-closed reviewer templates;
- `review_frontier.csv`, `review_assessments.json`, `summary.md` — check results.

For externally completed reviews (stored outside the generated template folder):

```bash
bash scripts/run_step3g_frozen_review.sh "$EXP" \
  --item dev-107 --item dev-136 --item dev-245 \
  --reviews "$EXP/manual_step3g_reviews"
```

Never copy a template across modes without rebinding its evidence hash;
classical and normal-case evidence can differ even when the scores do not.
The reviewer files do not modify any solver result or answer gate.

## Evidence from the uploaded earlier Step 3C package

The tool completed a 28-row smoke run against the **older** Step 3C archive;
all 98 frozen-file hashes verified. Four rows (two modes each of `dev-107`
and `dev-136`) were bound to recorded core witnesses. `dev-136`'s recorded
core uses **r-007**, not both available rule candidates. `dev-245`'s older
trace identifies **r-024** while recomposition inventories **r-025**, and was
correctly treated as *unbound*. This older trace cannot establish the newer
Step 3D/3F outcome; the Mac command above must use the Step 3D replay.

## Research decision

Continue holding the full 285-item extraction. The next substantive release
mechanism should be based on independently checked source-level applicability
and complete exception coverage, not lexical filtering or gold labels.
Step 3G makes such future reviews auditable without claiming that reviewer
assurance is itself a mathematical proof.
