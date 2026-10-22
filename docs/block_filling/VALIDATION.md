# PolicyProof 0.12.9 validation and handoff

Date: 2026-10-22. Base: delivered 0.12.8. Commit line:
`Interpret governing policy blocks and measure translation fidelity`.

## Implemented

- CAR filling follows an explicit governing-block interpretation sequence before
  serializing the existing closed CAR schema. It preserves Boolean grouping,
  actors, modal force, conditions, exceptions and necessary/sufficient direction.
- Offline whole-policy CAR processing retains every normalized section rather
  than assuming the first source span covers the full policy. Explicit live
  whole-policy calls return the bound source document for intake/provenance.
- Question guidance preserves all requested answer components, including mixed
  Boolean/procedure requests. Existing filled JSONs are not rewritten by guidance.
- The acceptance runner emits public isolated tasks, then separately scores the
  actual returned CAR/scenario/question translations against authored references.
  It checks both theory directions, reports counterexamples, checks partial and
  negative fact assignments, and compares phase expressions independently of the
  policy's conclusions. It binds sources, implementation, prompts and replies.
- Previous/current profiles use the same public suite and scorer. Missing fills,
  stale receipts and authored fixture controls cannot qualify a model gain.
  A full-regeneration decision requires a complete measured improvement, every
  candidate case passing, and no case regression.

The compiler, verifier, DSL and ordinary release gates are unchanged. There is
no new runtime review phase, synonym merging, arithmetic inference, factual-head
extension or automatic English-scope parser. Existing bounded refinement remains
in force; missing real-world facts are not invented to obtain a decision.

## Verification

| Check | Result |
|---|---|
| Full test suite | 1,642 passed; 2 optional skips |
| New acceptance/source-view checks | 22 passed |
| Clean extracted delivery | 48 focused acceptance/prompt/source-alignment checks passed |
| Authored fixture workflow | 8/8 CARs and 8/8 scenario/question items match annotations |
| Positive/negative/partial-fact probes in fixture control | 90 checked |
| Fixture model qualification | False; status is FIXTURE_CONTROL_ONLY |
| Scoped Ruff and Python compilation | Passed |
| Paired frozen-fill replay | 570/570 subprocesses exit zero; scores/verdicts unchanged |
| Copied phase inputs | All 3,420 unchanged |
| Original baseline inputs | All 1,995 unchanged |
| Compiler/verifier/DSL Python files | All 19 unchanged from 0.12.8 |
| Pinned source/proof replay | 6 reports, 26 obligations, 13 anchors; zero certifications/releases |
| Frozen branch challenge | 5 conditions checked; zero certifications |

The two optional skips need an external prompt-leak corpus and a real sensitivity
cohort. They are not counted as passes. The new controls include actual CLI
emission/advancement/consumption of a multi-section policy; live-API source
binding; Boolean condition, relation, actor and exception mutations; required
unsupported source retention; partial-answer rejection; stale receipt rejection;
and prevention of fixture-only regeneration qualification.

The independently captured classical replay preserves the old generation's
`TP 4, FP 1, ABSTAIN 280` and the latest generation's
`TP 1, MISMATCH 1, ABSTAIN 283`. This is compatibility evidence on frozen fills,
not improvement. Replay uses the previously reconstructed normalized public
corpus; the original corpus JSON is unavailable. The original supplied full run
had identical classical/normal-case results; this new replay is classical only.
Gold stays in the evaluator, not filling inputs.

## Measurement status and limits

**Fresh-model measurement is PENDING.** No filling-model credentials were
configured in this environment. The 8/8 controls above use authored reference
translations to exercise the implementation, not model-generated extraction.
The fixture report explicitly has `model_acceptance_passed=false`.

The eight public policies are development examples with reviewable authored
source annotations. A public policy-only glossary fixes predicate labels, so
this experiment tests structural interpretation and mapping rather than free
predicate discovery. Agreement with a reference theory does not certify the
English interpretation, broad source completeness or held-out generalization.
Receipts record declared filling provenance and hashes; they are not provider
attestations. Model IDs/settings should be retained for the paired measurement.

The old and latest 285-item generations remain frozen. No full-corpus refill or
TP/TN improvement is justified solely by the tests in this package.

## What to do next

1. Use the complete 0.12.9 repository and the separate **16 CAR-task ZIPs**.
   There are eight policies under `previous/` and the same eight under `current/`.
2. Fill each individual task in a separate fresh session, with the same actual
   model/settings across profiles. Supply only its isolated prompt/JSON pair.
   Return the filled task archive and the model identifier (or `not recorded`).
   Keep the saved prompts unchanged; do not iterate to force acceptance.
3. Grade the CAR stage before filling dependent tasks. Use `record`, `advance`,
   and `score --stage car` from [the exact runbook](../BLOCK_FILLING.md). Advancement
   emits scenario/question tasks without calling a model.
4. If the candidate CARs pass, complete the independent scenario/question tasks
   and run the all-stage paired comparison. Send the acceptance reports with any
   failures. The scorer reports counterexamples and keeps pending/failed results
   separate from model improvements.

The CAR-task transport archive contains no reference annotations, scenario,
question, gold answer or solver result inside any isolated CAR ZIP. Upload only
the individual task ZIPs for filling. The repository contains the separate
annotations for scoring; do not expose those to the filling session.

Run implementation validation from repository root:

```bash
python3 -m pip install -e '.[dev]'
bash scripts/validate_block_filling.sh
```

Detailed logs/hashes are in `fixture_control.json`, `frozen_replay.json` and
`packaging_checks.json` beside this report. No files were removed or renamed.
