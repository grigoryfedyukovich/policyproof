# Live policy grounding and stage-by-stage measurement — 0.12.34

Execute formulas first. Refine their actual predicate grounding and meaning,
then measure every sealed stage on the same cohort. Improvements are measured,
not assumed; raw refinements and selection experiments are reported separately.
All outputs remain provisional, and the strict kernel is unchanged.

## What the returned first refinement actually did

All 159 first replies validate structurally. The first recorded SAT check had
23 TP, five TN, three FP and one FN on the same 106 unconditional questions:
32 answers, 28 correct and four wrong. The returned refinement has 16 TP, nine
TN, four FP and one FN: 30 answers, 25 correct and five wrong. Thus it regressed.

Relative to that first check: four abstentions became TN and one FP became
ABSTAIN, but seven TP became ABSTAIN and two abstentions became FP. No old wrong
answer became correct. Simple answer retention is also insufficient: it gives
32 correct / six wrong and is an unpromoted diagnostic.

The first global-only SAT subcheck already has 28 answers, 24 correct / four
wrong, compared with September's 26 answers, 22 / four. The query-component
subcheck raises it to 32, 28 / four. These checks reuse recorded hypotheses from
earlier model work. They are not a fresh, one-call initial-generation experiment.
The 37 conditional and 142 other questions remain outside the Boolean score.

The common missing step is visible mechanically: 149 of 159 replies introduce
only observations outside the query's policy component. Every reply has at least
one unused observation. Many atoms mean "the scenario reports this sentence";
quoting a sentence exactly does not connect it to a policy predicate. Twenty-one
queries occur in no source rule. No factual completion can force YES in 74
formulas; in 25 it can force neither polarity. Missing source routes or a wrong
query cannot be fixed merely by adding more unconnected narrative atoms.

## Next refinement algorithm

1. Preserve original executable hypotheses and the first returned refinement,
   with their hashes and origins. Do not silently replace a useful formula
   with an inconclusive rewrite. Do not promote unconditional answer retention.
2. Run global and query-component SAT diagnostics for each hypothesis. Expose
   exact live input IDs, descriptions, rule uses, missing inputs, unused
   observations, absent query heads, models and cores.
3. Ask the model to **retain** T/Q and ground those SAME live input IDs against
   exact scenario evidence. An empty observation list deliberately leaves facts
   free; null preserves the old premise. No new narrative-only IDs or assumed
   decisions may stand in for input grounding.
4. Permit **revise** only for an actual semantic defect, with a complete new
   FormulaReply and exact public evidence. Permit **reject** only for a specific
   cited wrong meaning/scope/observation assumption. Missing facts, failed
   entailment or absent metadata alone do not retire a hypothesis. A revision
   can correct the source theory and query together; no early frozen-query veto.
5. Run attempted formulas before applying grounding or revision dispositions.
   Invalid input IDs, decision observations, missing evidence or nonexecutable
   replacements leave the prior hypothesis intact and record the failed update.
   Source-semantic judgments remain model claims, not certified English truth.
6. Retain every original node in the pool. A valid changed candidate creates a
   child with a parent hash; rejection records an explicit retirement. Active
   decisive hypotheses that disagree yield CONFLICT/ABSTAIN. Global inconsistency
   and query-component omissions remain visible.
7. Freeze every public item for each completed round. Report all category
   transitions, including losses and newly introduced errors. The default total
   refinement budget is three: the recorded first calibration, then at most
   rounds two and three. A round cannot be replayed as a new first response.

This uses one request per item per round, not another source-inventory or
pre-SAT approval workflow. The reply normally contains compact grounding updates;
a full formula is needed only for a semantic revision. The FormulaReply schema
is shared with the initial solver-first controller, without changing its fields.

## Use

The prepared operator checkpoint already imports the actual earlier freezes and
contains the new second-round requests. Send only its current public filling
pack to a fresh session. Return GroundingRefinementReply directly with the bound
pool hash and one retain/revise/reject update per active candidate. Preserve
first replies and actual self-reported provider/model/settings. No self-retry,
web search, model API or evaluator access is used by the controller.

```bash
python bench/proof_refinement_measurement.py --action import \
  --out /operator/proof-refinement-run --archive /returned/grounding-filled.zip
python bench/proof_refinement_measurement.py --action advance \
  --out /operator/proof-refinement-run
python bench/solver_first_progress.py --run /operator/proof-refinement-run \
  --annotations /operator/official-annotations.json \
  --baseline-freeze /operator/september-decision-freeze.json \
  --report /new/stage-statistics.json --markdown /new/stage-statistics.md
```

`advance` requires every issued reply, then writes an immutable whole-cohort
stage freeze. The scorer verifies history, requests, raw first replies and
canonical caches before reading annotations. Reports include TP/TN/FP/FN,
abstentions, errors, answer coverage, selective accuracy, correct/wrong ratio,
gold-class rates, full transition matrices, retained correct answers, new errors,
newly correct answers and replies consumed. Conditional outcomes stay separate.

Export round three only after measuring round two and inspecting its public
diagnostics. A new round gets new bound requests; no old reply is refilled.
The old 0.12.32 approval chain stays paused. The returned 0.12.33 first
refinement and all its raw replies remain intact in their original checkpoint.

The source ZIP is a scoped overlay for 0.12.33. It contains changed/new code and
documentation, `msg.txt`, `rem.txt` and the tracking update, without unchanged
large benchmark datasets. Filling packs, statistics and private evidence are
not for commit. No second-refinement accuracy result is claimed before replies.
