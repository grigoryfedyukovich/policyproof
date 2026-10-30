# Solver-first conversion and bounded calibration — 0.12.33

This explicit experimental path executes available T, S, Q formulas before
metadata or source-approval warnings. All reported answers are **provisional**.
The strict verifier, its defaults, kernel and historical controllers are unchanged.
The 0.12.32 chain is paused with its first replies and pending tasks intact.

## What the measured comparison established

All 285 September tapes and all 1,237 recorded request/reply pairs were reproduced
under the old runner and a modern kernel overlay. No fresh model calls were made.
An independent formula interpreter/compiler agrees with all 164 actual primary
kernel calls across the two implementations. Its SAT results also agree with
exhaustive truth tables on 300 Boolean examples. This does not prove that either
English conversion is faithful.

| Same 106 unconditional questions | TP | TN | FP | FN | Answers | Correct/wrong |
|---|---:|---:|---:|---:|---:|---:|
| September recording | 19 | 3 | 4 | 0 | 26 | 5.50 |
| Same recording, modern kernel | 16 | 2 | 3 | 0 | 21 | 6.00 |
| Ungated September formulas, modern coherence | 19 | 4 | 3 | 1 | 27 | 5.75 |
| Query-component provisional formula experiment | 22 | 5 | 3 | 1 | 31 | 6.75 |
| Implemented recorded-candidate merge | 23 | 5 | 3 | 1 | 32 | 7.00 |
| Current formulas without fabricated facts | 1 | 0 | 0 | 0 | 1 | undefined |
| Current formulas, unknown facts assumed true | 51 | 16 | 23 | 3 | 93 | 2.58 |

The query-component experiment retains all 22 September correct answers. It
adds five correct answers, removes one old FP and adds one FN. The implemented
merge also recovers one factual helpline question missed by the old vocabulary,
giving six additional correct answers overall and 28 correct / four wrong. Removing global
contradictions does not constitute a whole-policy proof: omitted rule IDs and
global inconsistency remain visible. Necessary-criteria completion brought no
additional decisions in the September experiments; it is not an answer default.
Defaulting unknown facts is deliberately measured as an unsafe diagnostic and
is not used by the controller. Observation-transfer hypotheses are also separate
from original replies, never claimed as identical-request reuse.

These are 14 frozen retrospective comparisons plus an adaptive merged-seed
prototype on repeatedly inspected data.
They are not held-out results, English soundness certificates, or measurements
of a new filling model. The 37 conditional questions and 142 other questions
remain outside this Boolean denominator. No conditional answer is scored by
its first label. Nothing is promoted automatically from these scores.

The unfinished 0.12.32 workflow has 136 ABSTAIN, 21 ERROR and 128 PENDING after
728 first replies, with zero solver decisions. On the same 106: five ABSTAIN,
13 ERROR, 88 PENDING. Of the 22 old correct questions, 13 await policy work,
eight await scenarios and one is a structural error. Current sparse formulas
and absent grounding are additional failures; bypassing bookkeeping alone is
not enough. Full private paired evidence is delivered separately from source.

## Algorithm

1. Take recorded formula candidates with explicit origins, or start from public
   policy/question/scenario input. Seeds are conversion hypotheses, never new
   accepted model responses. No evaluator fields enter generation.
2. Compile each literal formula immediately. Check T, S and T∧S consistency,
   T∧S∧Q and T∧S∧¬Q. Return both models or a rule core. A separate Python
   interpreter checks satisfying witnesses. Unknown/UNSAT premises never yield
   a vacuous answer.
3. Diagnose the query's undirected formula component. Keep shared symbols in
   either implication direction and constant constraints. Report every omitted
   rule and global contradiction. Prefer a global conclusive result; use a local
   conclusive result only as a labeled provisional candidate. Conflicting
   decisive seed candidates produce CONFLICT rather than a guessed consensus.
4. Retain citation/identity/English uncertainties as warnings **after SAT**.
   Missing actor/action/level target records do not prevent a formula query.
   A mistaken question meaning can be revised in a new candidate, rather than
   being locked before any proof exists. No old frozen claim is modified.
5. Send full public inputs, recorded alternatives, warnings, checked witnesses,
   counterexamples and cores in one combined calibration request. The model can
   revise rules, primitive facts and the asked query together, with source
   evidence and explicit uncertainty. Never tell it a preferred answer or pass
   evaluator labels. A satisfying model is not an observed scenario.
6. Preserve the first calibration reply and run SAT immediately. A malformed
   response remains rejected; an executable recorded seed remains available
   with that failure visible. A valid new candidate becomes the calibrated
   interpretation. There is one calibration reply per item and no self-retry.
7. Freeze the entire public cohort before scoring. Provisional predictions are
   reported separately from verified commitments. A seed snapshot and final
   calibrated freeze are separate measurements; pending strict runs stay pending.

FormulaReply uses symbols with a sort, description and fact/derived/decision
role, plain Boolean source assertions, premise and query expressions, citations,
an interpretation and uncertainties. There is no CAR target inventory, source
catalog, per-line disposition, separate frozen-claim approval or required
pre-solver audit. Necessary/sufficient directions and all governing meaning still
belong in the formulas; metadata relaxation does not establish those meanings.

## Run

The prepared public seed JSON contains exactly `id`, `policy_text`, `question`,
`scenario`, and `candidates`. Each candidate contains `candidate_id`, `formula`
and optional `warnings`/`origin`. A formula has declarations, rules, premise,
query and outputs. Empty candidates are allowed; `--scope all` requests a new
conversion for those inputs too. Use fresh directories and the exact saved code.

```bash
python bench/solver_first_measurement.py --action prepare \
  --input public-seeds.json --out /new/solver-first-run
python bench/solver_first_measurement.py --action snapshot \
  --out /new/solver-first-run
python bench/solver_first_score.py --run /new/solver-first-run --snapshot \
  --annotations /private/annotations.json --report /private/seed-score.json
python bench/solver_first_measurement.py --action export \
  --out /new/solver-first-run --scope executable --archive /public/calibration.zip
```

Fill the one combined pack in a fresh session. Read its complete guide and
requests. Preserve first responses, actual self-reported filling metadata and
every nonresponse byte. The private checkpoint and analysis report are never
filling inputs. Do not continue old claim-first packs as a prerequisite.

```bash
python bench/solver_first_measurement.py --action import \
  --out /new/solver-first-run --archive /returned/calibration-filled.zip
python bench/solver_first_measurement.py --action advance --out /new/solver-first-run
python bench/solver_first_measurement.py --action freeze --out /new/solver-first-run
python bench/solver_first_score.py --run /new/solver-first-run \
  --annotations /private/annotations.json \
  --baseline-freeze /private/september-decision-freeze.json \
  --report /private/calibrated-score.json
```

Retain a copy of a scored seed checkpoint before export if it must remain
independently rescorable. The scorer refuses changed attempts/diagnostics before
opening annotations. Final freezes require every issued calibration reply.
Source and experiment artifacts remain distinct; only the code ZIP is for commit.
