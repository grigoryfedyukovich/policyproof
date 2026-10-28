# Historical September comparator

The restoration described below belongs to the frozen 0.12.29 experiment.
It is not the upgrade direction for 0.12.30. Keep its exact source and receipts
for comparison; use [the direct merge candidate](DIRECT_POLICY_MERGE.md) for the
new experiment. The newer source tree and historical protocols are retained.
No new accuracy improvement has been established yet.

---

# Restart from the supplied September snapshot

The active baseline is the direct `car_monolithic` path from commit
`20bc2b52bea2f7c3b9c393c9428d74e13ed2360b`, restored as release **0.12.29**.
The newer source-catalog, construct, route-plan and shared-program experiments
are outside this working tree. Their previous archives and journals remain
historical evidence. This is an intentional restart, not a measured improvement
to the September translations.

## Execution contract

1. Formalize the complete policy text into one list of self-contained CAR atoms.
   Each conditional atom owns its condition, action, relation and polarity.
2. Compile those atoms deterministically into the existing typed policy module.
   Necessary and sufficient relations keep their different directions.
3. Translate the scenario to facts in that module's vocabulary. Unknown facts
   remain unconstrained. The recorded path also uses a scenario-grounding audit.
4. Map the question to a governed conclusion, with the existing structural and
   semantic-link audits. The question and answer do not enter policy extraction.
5. Check consistency and entailment with the verifier. Preserve Yes, No,
   ABSTAIN and ERROR separately. A formal proof establishes a consequence of
   the proposed CAR model, not the correctness of its English interpretation.

The restart preserves the reasoning and prompting code from the supplied snapshot.
The package's version constant changes to 0.12.29.
It fixes one test's repository path, replaces an obsolete advisory-audit test
with a synthetic behavioral rejection test, and checks corpus-cue absence in
the transmitted prompt rather than in comments. Documentation, release metadata
and the commit/removal ledgers are updated. No new translation stage or release
gate is introduced.

## Recovered baseline

The supplied archive contains 285 console logs. An offline replay recovered
**1,237 recorded JSON responses** across **59 source documents**. Every replayed
request payload and every terminal-rendered prompt matches the corresponding
recorded request. All 284 completed log outcomes are reproduced; the remaining
log ends before a question response and is retained as ERROR, without generating
a replacement response.

| Full cohort | Items |
| --- | ---: |
| Yes | 36 |
| No | 3 |
| ABSTAIN | 245 |
| ERROR / incomplete recorded run | 1 |
| Total | 285 |

The comparable **106 unconditional Boolean questions** have:

| Metric | Result |
| --- | ---: |
| TP | 19 |
| TN | 3 |
| FP | 4 |
| FN | 0 |
| ABSTAIN | 80 |
| ERROR | 0 |
| Committed answers | 26 |
| Coverage | 24.53% |
| Accuracy among committed answers | 84.62% |

The frozen 0.12.27 run had zero committed answers on those 106 questions.
The question and scenario bytes match; complete policy content matches after
the September runner's deterministic linewise HTML stripping. Later runs used
HTML input and different model replies and contracts. This is a historical
comparison, not a controlled same-model causal experiment.

Keep the other task types separate. Eleven of the 37 conditional questions
received a Boolean Yes whose label matches the first annotated branch; those
are **not** eleven verified conditional answers. This baseline emits no answer
conditions and has zero strict conditional matches. Two more commitments are on
non-Boolean questions and are outside the Boolean confusion matrix. Do not count
an abstention as TN, a printed `PASS` as evaluator correctness, or every solver
`VALID` as a correct English-policy answer.

This is a replay of old model proposals, not fresh model generation. The logs
identify `Gemini / gemini-3.8-flash`; that metadata is self-reported. The terminal
logger preserved parsed JSON values and rendered prompts, not original transport
whitespace or API schema bodies. The exact uploaded archives are retained in
the separate private checkpoint.

## Run this baseline

Install the core package and the optional provider extra required for a live run.
Keep model credentials in the environment. Use the complete ConditionalQA source
documents and a frozen vocabulary:

```bash
python bench/arc_bench.py --base /path/to/ConditionalQA/v1_0 \
  --item dev-2 --formalize-mode car_monolithic
```

The separate replay checkpoint includes a gold-free reconstructed dataset and
per-item recorded responses. It can be used with the unmodified runner:

```bash
python bench/arc_bench.py --base /path/to/sep15-baseline/recovered/public-dataset \
  --item dev-2 --formalize-mode car_monolithic \
  --replay-dir /path/to/sep15-baseline/recovered/calls/dev-2
```

No new CAR, question or scenario filling is needed to reproduce this baseline.
Keep the checkpoint outside Git and filling sessions; it also contains private
evaluator annotations, raw logs and frozen outcomes.

## Next implementation, in bounded steps

1. Inspect the four unconditional false positives as one failure group, alongside
   successful commitments and generic counterexamples. Trace each proof through
   the source CAR, premise grounding and question mapping. Do not add item IDs,
   document keywords or gold labels to translation logic.
2. Make one small general correction in the existing direct path. Keep policy
   extraction independent of question/scenario and retain missing-fact freedom,
   rule direction, modality, negative polarity and consistency checks. Do not
   add another mandatory catalog or question-planning representation.
3. Replay all 285 retained inputs and publish correct commitments gained/lost,
   wrong commitments gained/lost, ABSTAIN, ERROR and calls. Code replay and fresh
   translation measurement are different experiments: a changed prompt requires
   fresh replies before making a model-quality claim.
4. Retain a change only for a defensible improvement in useful correct decisions
   at an acceptable wrong-answer rate. Turning outputs into abstentions or
   increasing schema acceptance alone does not meet that requirement.

First-pass recovery uses the existing recorded requests only. Future refinement
must name the failing owner, provide a source/structure diagnostic, permit at
most one recorded repair for that owner, and rebuild dependent artifacts only
when their complete request changes. No gold-directed repair, silent retry or
editing an attempted response in place is permitted. A repair protocol must be
measured before it becomes the default; the baseline does not enable one merely
because this document describes a future experiment.
