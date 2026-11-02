# Shared source programs — 0.12.38

Construct a coherent source program for each exact policy, then bind every
question and scenario to its vocabulary in the same reply. Each projected case
reuses the same declarations and source rules with its own observations/query.
All usable cases reach the existing SAT diagnostics before citation/meaning
metadata is checked. No inventory, CAR approval or source-review chain is added.

The prior fresh sequence reached 30 answers (20 correct / 10 wrong), then 37
(25 / 12), then 16 (12 / 4) on the same 106 unconditional questions. The final
review stage lost 13 correct answers and gained none. All 29 scored revisions
only deleted rules; each lost correct answer became a detached query. The
review profile is stopped. This constructor is a different encoding method;
its performance is unmeasured, and it is not a promoted default.

## Construction reply

Every public request includes one complete policy and all its cases, with no
old formulas, predictions, SAT models, evaluator labels or author-chat context.
Return `SharedProgramReply`, not a per-case FormulaReply or refinement wrapper.

- Shared `declarations`, `rules`, `outputs`, `interpretation`, `uncertainties`.
- One `cases` entry for every requested `id`: `query`, `observations`,
  `question_evidence`, `interpretation`, `uncertainties`.
- Optional `completions`, each naming a Boolean output, all positive defining
  route rule IDs, a reason for exhaustiveness and exact source evidence.

Source-defined primitive IDs preserve actor, action, object, jurisdiction, time,
modality and stage. Resolve headings, shared conditions, definitions, alternative
grants and exceptions from the whole source. A supported grant is C=>H; an
only-if restriction is H=>C. Do not derive a grant from necessary criteria.
The prompt requires constructing a supported query route rather than deleting
its last connection or declaring an unrelated answer atom.

Each observation has an assertion, interpretation and exact `InputCitation`
evidence tagged `source=question` or `source=scenario`. This handles facts stated
in the question itself. Hypothetical conditions can instead appear in a query
antecedent when appropriate. Unknown observations remain free. Decisions and
unexplained compound eligibility predicates must not be asserted as observations.
Policy evidence belongs to source rules, not observations about a particular case.

## Two separately frozen encodings

The literal encoding uses the proposed rules exactly. It reports both global
and query-component SAT models/cores, missing/unused inputs and whether a factual
completion can force either query polarity. Query-component results disclose
omitted source rules; they are provisional and do not certify whole-policy truth.

The optional route-completed encoding adds H=>OR(C1,...,Cn) for an explicitly
proposed exhaustive set of existing positive routes Ci=>H. It does not introduce
new grants by reversing necessities. The target must be a declared Boolean
decision/derived predicate with known positive routes. Every syntactically
recognized positive defining rule must be included. Unsupported positive
constraints, duplicate targets, self-routes, missing routes, source-evidence
errors or unmodeled/necessary-only heads reject that optional completion while
leaving literal execution intact. An unconditional literal source fact remains
admissible. Unknown primitive facts are never defaulted false.

Route exhaustiveness is a fallible LLM assumption, recorded with the added rule
and evidence. It is not a source-faithfulness certificate or a default inference
from a policy's silence. Permission remains distinct from absence of prohibition.
Both encodings use the same first reply; completion is neither another model
round nor a winner automatically selected using evaluator labels.

## First replies, errors and provenance

The transport envelope retains `request_sha256`, actual self-reported
`provider`, `model`, `settings`, and `response`. Blank tasks have empty metadata
and null response. A null/string/list response with actual metadata is a recorded
malformed first reply, not a silent retry opportunity. Exact request bindings and
all protected ZIP members must remain unchanged. Duplicate JSON keys or changed
transport bindings are refused before any new receipt is written.

Executable core parsing is separate from evidence metadata. A malformed case
binding becomes ERROR for that case while its siblings still run. Malformed
shared executable syntax affects that policy's cases; other policies continue.
Missing/duplicate case IDs become explicit errors. Unknown extra IDs never add
items to the measured cohort. Citation/review warnings do not veto usable
literal formulas. Raw first envelopes/archives remain unchanged.

Preparation invokes the predecessor verifier using its exact saved release,
checks identical public source/question/scenario strings, then snapshots all
parent evidence. All actual earlier stages are copied byte-for-byte. Stage and
maximum round are inherited without a reset; the prepared dataset continues
from round 2 to round 3 with cap 3. It includes all 285 cases, including two with
retired old hypotheses, as new independent constructions. No retired hypothesis
is reactivated or supplied to the constructor.

The baseline is registered by hash before requests are issued. First archives,
receipts, processed caches, snapshots, freezes and budgets are checked on load.
Interrupted processing resumes from its already recorded SAT results rather than
overwriting a first result. No next round is automatically exported.

## Commands

Prepare/export once, using an unchanged saved predecessor checkout:

```bash
python bench/shared_program_measurement.py --action prepare \
  --input /private/source-program-public-inputs.json \
  --parent /private/fresh-proof-meaning-run \
  --parent-code /saved/0.12.37/policyproof-main \
  --baseline-freeze /private/september-decision-freeze.json \
  --out /private/shared-program-run
python bench/shared_program_measurement.py --action export \
  --out /private/shared-program-run --archive /public/shared-programs.zip
```

The delivered checkpoint is already prepared/exported. Consume its returned
first ZIP using 0.12.38:

```bash
python bench/shared_program_measurement.py --action import \
  --out /private/shared-program-run --archive /returned/filled.zip
python bench/shared_program_measurement.py --action advance \
  --out /private/shared-program-run
python bench/shared_program_measurement.py --action verify \
  --out /private/shared-program-run
python bench/shared_program_score.py --run /private/shared-program-run \
  --annotations /private/official-annotations.json \
  --report /private/measured.json --markdown /private/measured.md
```

All issued policy replies must return before sealing the entire 285-item cohort.
Literal and route-completed outcomes are both frozen before annotation access.
The scorer imports actual prior stages, reports every transition, keeps the 37
conditional and 142 other items separate, and Boolean-scores only the same 106
unconditional questions. It counts 59 new policy replies once, not 285 or 118.
The route-completed result is a separate encoding comparison at the same stage.

The numerical comparison requires more than 26 answers and correct/wrong above
5.5, with all lost correct answers and new errors disclosed. No numerical result
alone promotes a fallible source interpretation. These reused development data
are adaptive; this run is not held out. The strict solver/compiler is unchanged.
