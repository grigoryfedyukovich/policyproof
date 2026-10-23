# Governing-block filling and translation acceptance (0.12.10)

## Diagnostic agreement correction

Version 0.12.10 corrects the acceptance scorer, not the production translator or
ordinary answer-release path. Two development scenarios contain text outside
their policy-only vocabulary: an explicit speaker role, and an intention rather
than an actual request. Their private annotations now require that exact text
to remain in `unsupported_fragments`, with a grounded explanation. The premise
must still match the annotated facts. Removing those diagnostics is a failure;
adding unsupported text to unrelated cases is also a failure.

For an annotated unmatched question, a source-grounded blocking ambiguity can
explain the missing target instead of an unsupported fragment. The expected
kind, matched flag and conclusion must still match. A blocking ambiguity cannot
pass a matched question. A diagnostic must quote actual question text and give
a nonempty reason. These are translation-agreement checks, not committed answers.

The 0.12.9 first-pass CAR scores remain 7/8 in each profile. Both one-attempt
schema repairs subsequently passed, yielding 8/8 after repair. The 28 dependent
replies returned inside the scored evidence archive are exploratory: isolation
is unestablished and their model identity was not separately recorded. Replaying
those exact bytes with corrected scoring does not establish a model/prompt gain.
Do not compare a 0.12.9 report with a 0.12.10 report as a paired model experiment.
Keep original frozen runs and their implementation hashes intact; use a new
0.12.10 workspace for replay. The cohort still has four missing dependent tasks
for the two section-scope items, and does not justify rebuilding all 285 items.

The following original workflow remains applicable to newly emitted runs.

The 285-item generations remain frozen. This release changes the first-pass
filling procedure and supplies a measured acceptance workflow before another
corpus refill. It establishes no fresh-model TP/TN gain by itself.

## Filling procedure

The CAR task now follows an explicit sequence: read the complete policy; locate
the governing heading/introduction/list and local rule; establish actor, outcome,
force, complete Boolean condition, relation direction and exceptions; then emit
CAR. A list item is interpreted with its introduction. A genuinely unencodable
governing restriction makes the affected block unsupported rather than leaving
its children as broad unconditional grants. The final check considers missing
conjuncts, excluded cases, actor reversal and necessary/sufficient direction.

The existing closed CAR schema is retained. The prompt does not inject a
scenario, question, gold answer, synonym equivalence or factual eligibility head.
No deterministic English parser or runtime source-faithfulness certificate is
claimed. The semantic quality of returned fills must be measured.

Whole-policy tasks now have a whole-policy coordinate space. In offline
`car_monolithic` mode, a normalized document with several sections is presented
and validated as one complete source span, rather than validating the full
reply against only the first section. Existing single-span identities are kept.

Live integrations can explicitly request a complete policy:

```python
source_document, result = service.propose_whole_document(
    document=document, proposal_id="proposal", proposer_id="translator",
    max_output_tokens=16_000,
)
```

Use the **returned source_document** for intake/provenance validation. The old
selected-span API remains local; it does not acquire outside context silently.
Choose an appropriate output budget for the actual policy/provider. The document
helper preserves the normalized text and does not infer governing relationships.

Question guidance also preserves every requested answer component. A request
for permission plus a procedure/value must not become a complete Boolean answer
by dropping the second component. This is guidance tested by source annotations,
not a keyword patch or an automatic English-language guarantee.

## Acceptance suite and isolation

`evals/translation_acceptance/public.json` contains eight independent, authored
development policies and eight scenario/question items. They cover conjunction
with negation, cumulative lists, alternative lists, necessity, exceptions and
explicit prohibition, actor distinction, multipart questions, and cross-section
scope. A policy-only glossary stabilizes predicate labels for comparison; it
does not assert their truth. This isolates structural interpretation and does
not measure unrestricted predicate discovery.

`reference.json` contains the separate authored CAR/translation annotations.
These are reviewable semantic judgments, not a certified English semantics or
held-out benchmark. The scorer checks both directions of Boolean theory
equivalence, reports countermodels, and tests complete/partial/negative fact
assignments against the reference theory. Rule activations are asserted during
comparison. Expression comparisons for scenario/question translations do not
assume the policy theory: an unconditional permission cannot make a wrong TRUE
question target appear correct. Required unsupported source text is checked too.

Emission opens public inputs only. Each CAR ZIP contains exactly its prompt and
placeholder; it sees no scenario, question or annotation. After CAR advancement,
each scenario and question is emitted in its own isolated pair. Do not upload
the repository, reference file or whole acceptance workspace as a filling task.

The `previous` profile uses the archived 0.12.8 CAR/scenario/question prompts.
The `current` profile uses this release. Both use the same public inputs,
glossary, schema, whole-source preparation and scorer. This controls the prompt
procedure comparison; the multi-section intake fix is common to both profiles.

## Run next: CAR stage first

Install the repository dependencies, then emit two **new** runs:

```bash
python3 -m pip install -e '.[dev]'
python3 bench/translation_acceptance.py emit \
  --public evals/translation_acceptance/public.json \
  --contract previous --output runs/acceptance-previous
python3 bench/translation_acceptance.py emit \
  --public evals/translation_acceptance/public.json \
  --contract current --output runs/acceptance-current
```

The supplied CAR-task archive contains the 16 isolated task ZIPs, separated under
`previous/` and `current/`. Emit the two run directories above, then return the
filled JSONs to the matching `car/<policy-id>/` folders in those runs. You may
also return the filled task archive for grading. Keep the exact implementation
that emitted those runs while completing them; the harness binds runs to implementation,
public-input and prompt hashes. Do not regenerate tasks with a later version.

Fill **only the 16 isolated CAR ZIPs**, eight per profile, in separate fresh
sessions. Use the same actual model/settings in both profiles. Return each
`formalize_car.json` to its matching `car/<policy-id>/` folder. Do not overwrite
the saved prompt. Preserve the returned replies; do not iterate to force a pass.

For each run, set `PP_RUN` to its absolute path and record what actually filled
the files. If the model identifier was not retained, use `not recorded` rather
than guessing; no provenance-only refill is required.

```bash
python3 bench/translation_acceptance.py record --run "$PP_RUN" \
  --kind model --model-id 'ACTUAL_DISPLAYED_MODEL_ID'
python3 bench/translation_acceptance.py advance --run "$PP_RUN"
python3 bench/translation_acceptance.py score --run "$PP_RUN" \
  --reference evals/translation_acceptance/reference.json --stage car
```

`advance` emits dependent prompts but calls no model. `score --stage car` writes
`car_acceptance.json`. Inspect `policy_passes`, counterexamples and probe
differences before spending effort on dependent fills. The scorer does not repair
anything. A missing/invalid fill, stale identity/receipt or changed input fails
the relevant check. A CAR cannot change after successful advancement within the
same frozen run; use a new run for a repair generation.

## Dependent stage and paired decision

When the candidate CARs pass, fill its eight scenario and eight question ZIPs
independently. Complete the previous-profile dependent tasks for the paired
measurement as well. Return JSONs to `items/<item-id>/`. Record the actual fills
again, then score all stages:

```bash
python3 bench/translation_acceptance.py record --run "$PP_RUN" \
  --kind model --model-id 'ACTUAL_DISPLAYED_MODEL_ID'
python3 bench/translation_acceptance.py score --run "$PP_RUN" \
  --reference evals/translation_acceptance/reference.json --stage all
python3 bench/translation_acceptance.py compare \
  --before runs/acceptance-previous/acceptance.json \
  --after runs/acceptance-current/acceptance.json
```

Use the two emitted run paths above. A complete all-stage comparison requires the same public inputs,
annotations, implementation and stage. It reports improvements and regressions.
Full regeneration is justified by this development check only after a measured
gain with every candidate policy/item passing and no case regression. Equal
passing results are `NO_MEASURED_GAIN`, not an invented accuracy improvement.
This development gate still does not establish generalization beyond the suite.

Exit 0 means the requested scoring stage passed on declared model-produced
fills. Exit 2 means pending, failed, fixture-only or no measured paired gain;
read the JSON report. Missing work is never counted as an abstention success.
`--kind authored_fixture` is for implementation controls and cannot qualify a
model improvement. Receipts bind reply/prompt hashes and record operator-declared
provenance; they are not authenticated provider attestations.

## Refinement and ordinary answers

Keep the existing bounded refinement controller. Classify the first defect:
omitted expressible source structure, available-but-unmapped target, omitted
stated scenario evidence, genuinely missing information, unsupported language,
or release-only uncertainty. Repair the responsible artifact. A policy change
invalidates dependent translations. Preserve no-op/cycle stops and request
budgets. Missing facts and solver countermodels do not authorize invented rules.

The compiler/verifier, may/must/must_not distinctions and ordinary release gates
are unchanged. Authored fixture controls verify implementation behavior; they
cannot substitute for the actual-model experiment above. Do not refill all 285
items until that measurement supports the next step.
