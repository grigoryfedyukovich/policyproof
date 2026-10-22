# Source-preserving front-end pilot (0.12.5)

This release responds to the completed Step 4 baseline: TP=4, TN=0, FP=1, FN=0,
138 abstentions among 143 binary questions. It adds source/candidate review work
before commissioning another full extraction. Solver semantics and answer gates
are unchanged. Improved model-generated extraction accuracy remains to be measured.

## What changed

- CAR guidance explicitly covers passive duties, preposed conditions, source
  accounting, inherited heading/list scope, and descriptive text that must not
  become a permission or obligation. The existing live schema is unchanged.
- The question compiler separates identifying the speech act, finding the faithful
  target, and satisfying its conditions. An unmatched yes/no question keeps its
  yes/no kind. Passive wording and genuine paraphrases are reviewed for equivalence;
  actor, object, modality and outcome qualifiers remain binding.
- Candidate rule context includes the CAR's quoted source, labeled as translation
  evidence. Candidate selection stays structural and question-blind. Source quotes
  do not certify complete scope or semantic correctness.
- `app.llm.frontend_review` accounts for exact source citations, identifies missing
  normative-cue source units, and locates possible lost scope, descriptive modality,
  broad quotes and question-kind conflicts. It never changes atoms or conclusions.
- `--advance-bundle` writes `car_preflight.json` before composing or writing Phase 2.
  `--car-preflight report` is the default; `strict` stops on missing/nonverbatim citations and schema failures. In preflight v2,
  unaccounted modal-cue text is a review warning: it does not establish an omitted norm. This is an optional authoring preflight, not a new answer-release gate.
  `off` retains the prior advancement path. The frozen consume path is unchanged.
- `bench/frontend_audit.py` audits completed or CAR-only bundles without reading
  gold, scores, solver outputs or history. It selects a reproducible development
  pilot across diagnostic strata and distinct policy texts. `--emit-pilot` emits
  fresh CAR tasks through the existing isolated pack writer.

## Validate

From repository root:

```bash
python3 -m pip install -e '.[dev]'
bash scripts/validate_frontend_pilot.sh
```

The tests include actual CLI workflows on independently authored laboratory,
employment, licensing and service policies. They check conditional scope, passive
obligations, explicit prohibitions, unknown facts and unmatched targets. Their
fills are explicit fixtures; these are not fresh-model translation accuracy tests.

## Audit the frozen baseline and emit a small pilot

Set the existing experiment root and a new output directory. The audit never
modifies those frozen inputs. It needs neither the original corpus nor credentials.

```bash
export PP_OLD=/absolute/path/to/baseline-285-full-20261021
export PP_AUDIT="$PWD/runs/frontend-pilot-01"
python3 bench/frontend_audit.py \
  --work "$PP_OLD/frozen" --output "$PP_AUDIT" \
  --pilot-size 12 --seed frontend-pilot-v1 --emit-pilot
```

If the fill model is already known, add `--external-model ACTUAL_MODEL_VERSION` to
record it in new manifests. Otherwise retain actual model/version, settings and
response receipts when the tasks are filled; a generic translator ID is not model
provenance. No model is invoked by the audit or emission command.

Outputs:

- `summary.json`: exact input fingerprints, completion/errors and diagnostic counts.
- `review.csv`: diagnostic rows, with source-unit IDs and excerpts. No gold labels.
- `items/<item>/car_preflight.json`: source units with exact half-open offsets,
  citation accounting and review hints.
- `items/<item>/question_preflight.json`: original question shape diagnostics.
- `pilot.json`: deterministic selection and reasons. Previously inspected dev
  cases remain development data; selection does not create a holdout.
- `pilot-packs/<item>/`: a fresh CAR placeholder and manifest, plus its isolated
  sibling `<item>_formalize_car.zip`. Old CAR responses are not copied.

Upload each isolated CAR ZIP in its own new model session. Do not upload the
whole audit folder or multiple tasks together. The CAR task contains only policy
text and the schema/guidance; it receives no old CAR, scenario, question, gold,
solver verdict or diagnostic report. A transport archive is only a container.

## Complete each selected policy, in order

Set your actual corpus path. It must supply the same original policy text.
Use the emitted pilot bundle, not the original baseline bundle.

```bash
export PP_BASE=/absolute/path/to/ConditionalQA/v1_0
export PP_ITEM=dev-N
export PP_BUNDLE="$PP_AUDIT/pilot-packs/$PP_ITEM"
```

1. Independently fill `formalize_car.json` from its current prompt. Review every
   actual obligation/permission/prohibition, conditional, list and governing
   heading. Keep tentative eligibility tentative; retain unsupported content with
   exact text. Do not replace difficult rules with generic rejection templates.
2. Inspect the citation preflight before paying for dependent Phase-2 fills:

   ```bash
   python3 bench/arc_bench.py --base "$PP_BASE" --item "$PP_ITEM" \
     --formalize-mode car_monolithic --advance-bundle "$PP_BUNDLE" \
     --car-preflight strict
   ```

   If it stops, inspect `car_preflight.json`. Allow one source-review correction
   for this pilot, then record unresolved content explicitly as unsupported or
   record the task as incomplete. Do not keep refilling to force acceptance.
   A fresh rule's `source_quote` should be focused; quote a larger exact excerpt
   where needed to distinguish repeated sentences. A rule's governing condition
   belongs in condition/guard/scope_conditions, not only in quoted metadata.
3. If advancement succeeds, fill the emitted scenario and question packs in two
   separate fresh sessions. The scenario sees only its vocabulary and scenario;
   the question sees only source-backed outcomes/rules and the question.
4. Consume the completed bundle using existing checks, recording every exit code:

   ```bash
   python3 bench/arc_bench.py --base "$PP_BASE" --item "$PP_ITEM" \
     --formalize-mode car_monolithic --consume-bundle "$PP_BUNDLE" \
     --exception-default classical
   ```

   Record the actual filling method, source fidelity findings and per-item score.
   Compare to that item's immutable baseline row; include every selected task,
   including failures and abstentions. Do not compare only successful fills.
5. Only after preserving this fresh pilot extraction, use the existing bounded
   refinement controller on a copy if a specific source-backed defect remains.
   Its six-total/two-per-owner request limits and source-bound acceptance remain.
   Source citation accounting is not a reason to release an answer or to turn
   an unstated fact into false.

Send back the pilot folder with completed base responses, manifests, preflights,
logs and model/filling receipts. Audit all new commitments against source before
expanding to the rest of the corpus. Report changed targets, lost/gained correct
answers and new errors, rather than only the number of VALID findings.

## Limits of the preflight

The source-unit boundaries and modal/heading cues are heuristic localization.
An abbreviation can split a sentence, a possibility can contain a modal cue, and
short adjacent context need not be a governing heading. Citation gaps locate
unaccounted text, not a proof that a representable norm was omitted. Unsupported
units count as accounted text, without becoming rules. Do not add unsupported fragments just to silence a capability/heading hint.
A broad quote can cover
several clauses without correctly encoding any of them; it receives a review hint.

Repeated quotes account for text but remain ambiguous about occurrence/scope.
Passing strict citation accounting never certifies source completeness or semantic
faithfulness. In particular, an exact sentence quote can still lose its heading.
The report leaves `semantic_fidelity_certified=false` even when citation errors
are zero. Scope/force and target hints require judgment and never alter logic.

Old filled prompts must not be edited to look like new prompts. The canonical
writer binds prompt hashes and invalidates stale dependent fills. Frozen inputs
remain evidence of their original protocol. This pilot does not add numeric,
temporal, descriptive-definition, entity-binding, or factual-entitlement semantics.

## Fixed-input regression comparison

A replay of already filled JSON measures changes in consuming those artifacts,
not improvements in the new generation prompts. The user archive does not include
the original corpus JSON. For delivery validation, normalized public inputs were
reconstructed from its frozen prompts, with scoring labels used only by the
existing evaluator. All 1,995 frozen input files were copied byte-for-byte and
source-derived policy identities checked before the diagnostic replay. This is
explicitly a reconstructed development replay, not verification of the missing
original corpus bytes or a new independent accuracy result.

See [delivery validation](FRONTEND_PILOT_VALIDATION.md) for measured checks and the prepared task cohort.
