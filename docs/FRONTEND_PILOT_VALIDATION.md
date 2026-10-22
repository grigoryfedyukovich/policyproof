# PolicyProof 0.12.5 — front-end pilot delivery

The source-preserving front-end pilot is implemented and validated. It adds CAR
citation review before Phase 2, clearer extraction/question guidance, and an
independent source-only task set for a small fresh extraction. Model-generated
accuracy gains have not yet been measured.

## Changes and boundaries

- CAR guidance covers passive obligations, preposed conditions, complete source
  accounting, inherited headings/lists and descriptive text without invented modality.
- Question guidance separates speech act, target equivalence and satisfaction of
  conditions. Unmatched yes/no questions retain their yes/no kind. Candidate rule
  context now includes the CAR's quoted source as translation evidence.
- `--advance-bundle` writes `car_preflight.json`. Default `report` exposes issues;
  optional `strict` stops before Phase 2 for missing/nonverbatim quotes or unaccounted
  explicit-duty cues. Capability, possibility and question-heading hints stay advisory.
  Existing semantic/answer gates and the frozen consume path retain their behavior.
- `bench/frontend_audit.py` audits inputs read-only, rejects evaluation fields in
  question responses, and selects distinct policy texts by diagnostic strata and
  a fixed seed. Volatile translator identity does not affect selection.
- `--emit-pilot` creates fresh CAR placeholders through the existing isolated pack
  writer. The new CAR tasks receive only their source policy and schema/guidance;
  no original CAR, scenario, question, gold, solver result or diagnostic report.
- Existing backend definitions are unchanged. 45
  existing backend Python files are byte-identical to 0.12.4. The only changed
  existing backend files contain the package version and CAR prompt text.

No solver, compiler, DSL, coherence, refinement-budget or release-check change is
included. There is no automatic synonym merger or invented factual entitlement.
Citation accounting never certifies source faithfulness and does not release answers.

## Validation

| Check | Result |
|---|---|
| Complete suite (source and clean ZIP extraction) | 1,555 passed; two optional external-corpus checks skipped |
| New test cases | 37; includes unrelated-policy actual CLI fixtures |
| Scoped lint and implementation compilation | Pass |
| Historical six-report replay / five branch conditions | Pass; zero source-audit certifications/releases |
| Original frozen files | All 1,995 unchanged |
| Captured canonical executions | 285 classical + 285 normal-case; all complete |
| Changed findings / verdicts / summarized scores | Zero |
| Added CAR/question instruction 4-grams found in supplied public inputs | Zero |

Runtime: Python 3.12.14, Pydantic 2.14.0,
Z3 4.16.0.0, cvc5 1.4.2.

The new tests exercise inherited source conditions, explicit unknowns, passive
obligations, unmatched targets, real prohibitions, citation ambiguity, partial/broad
quotes, input non-mutation, evaluation-field rejection and label/identity-independent
pilot selection. Their translations are authored fixtures, not fresh model results.

The archive did not include original corpus JSON. For fixed-input replay, normalized
public inputs were reconstructed from its source/scenario/question prompts, and
scoring labels supplied only to the existing evaluator. Policy identities and the
1,995 copied files were checked against the original artifacts. This verifies
consumption parity of those artifacts; it does not verify missing original corpus
bytes, constitute held-out evidence, or measure new extraction quality. Final
comparisons use captured subprocess output, requiring a real completed verdict
and zero exit. An explicit DEFERRED verdict is summarized as ABSTAIN, including
non-binary items without a printed score, using the existing summarizer convention.
No missing output is counted as abstention or success.

## The frozen baseline remains the reference

| Mode | TP | TN | FP | FN | Binary abstain | Coverage |
|---|---:|---:|---:|---:|---:|---:|
| Classical | 4 | 0 | 1 | 0 | 138 | 3.50% |
| Normal-case | 4 | 0 | 1 | 0 | 138 | 3.50% |

Identical old JSONs should retain these results. The source changes govern the
next generation/review of JSONs; they do not silently repair stored answers.

## Source audit and selected tasks

All 285 frozen-bundle audits completed without parse/I/O failures. Diagnostic
selection did not use benchmark labels or solver outcomes. Full per-item
replay records are in `docs/frontend_pilot/replay_verification.json` in the source ZIP. The audit
found citation accounting errors in 199 bundles,
2795 normative-cue citation gaps overall,
and 5 Boolean-kind review hints.
These are heuristic review candidates, not measured counts of semantic mistakes.
Soft cues and adjacent context can be benign. Retained unsupported text accounts
for citation coverage without becoming a logical rule. Broad/repeated quotations
and exact quotations with missing governing scope still require human/model review.
Every report keeps `semantic_fidelity_certified=false`.

The fixed seed `frontend-pilot-v1` selects 12 distinct source policies:

| # | Item | Selection stratum |
|---:|---|---|
| 1 | dev-133 | normative_citation_gap |
| 2 | dev-76 | unconditional_scope_review |
| 3 | dev-174 | preceding_context_review |
| 4 | dev-49 | boolean_kind_review |
| 5 | dev-138 | unmatched_target |
| 6 | dev-184 | other |
| 7 | dev-69 | normative_citation_gap |
| 8 | dev-12 | unconditional_scope_review |
| 9 | dev-240 | preceding_context_review |
| 10 | dev-209 | boolean_kind_review |
| 11 | dev-212 | unmatched_target |
| 12 | dev-232 | other |

The selection is reproducible development sampling. It does not create a holdout.

## Files and next execution

- `policyproof-0.12.5-source-preserving-frontend-pilot.zip`: complete cumulative
  repository, root `msg.txt` / `rem.txt`, tracking and runbooks. Use this source.
- `policyproof-0.12.5-frontend-pilot-12-car-packs.zip`: fresh task folders and 12
  isolated CAR ZIPs. All CAR answers are placeholders. Each task must be filled
  in its own independent session; the outer ZIP is a transport container.
- `PolicyProof_frontend_pilot_delivery_tracking.csv`: ZIP filenames and commit messages.

Validate the source with `bash scripts/validate_frontend_pilot.sh`.
Read `docs/FRONTEND_PILOT.md` for the exact audit, strict advancement, isolated
scenario/question rebuild and scoring commands. Fill the 12 CARs first; retain
actual model/version and filling receipts. Permit one source-review correction
in this pilot, record unresolved content and failed tasks, and preserve the fresh
extraction before scoring/refining a copy. Compare every selected item to its
frozen baseline and inspect every new commitment against source. Expand only
when these results justify the generation changes.
