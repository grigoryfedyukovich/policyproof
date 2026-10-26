# Source construct coverage and primitive facts — 0.12.22

`source-constructs-v2` adds a checked source inventory and observable factual
definitions above the existing routed compiler and verifier. The standalone
`bench/source_decision.py` CLI defaults to this contract. Historical `routes` and
`legacy` modes remain explicit. Frozen 0.12.21 decisions and source archives must
remain bound to their original implementation.

## Algorithm and meaning

1. Freeze deterministic nonblank original-line units, exact offsets and parent
   headings. No source bytes, HTML or whitespace are rewritten. A line may contain
   several clauses; this inventory is not a natural-language sentence parser.
2. The source-only proposal disposes every unit exactly once through `unit_ids`: structured with
   typed construct bindings, irrelevant with a reason, or unsupported with a gap.
   Irrelevant IDs can share a disposition and reason; coverage and duplicate checks
   still expand every ID. It receives policy text and the resolved question contract, without scenario
   observations or evaluator data.
3. A binding names an exact relation, typed owner and optional condition ID.
   Owners use `route:ID`, `requirement:ID`, `coverage:ID`, `definition:ID`,
   `fact:SYMBOL_ID`, `gap:ID` or `diagnostic:ID`. Every executable construct and
   every unit its evidence touches must be bound. Wrong directions, missing
   guards, mismatched owners, duplicate or missing dispositions fail validation.
4. Each factual input symbol has a primitive or derived card. Source-defined
   output heads are excluded even when their proposition kind is factual.
   Primitive cards identify
   separately observable properties, their units and an observation question.
   Compound criteria belong in AND/OR/NOT/comparison expressions. No word list
   attempts to prove that an English description is atomic.
5. Derived factual predicates need explicit global equivalences in an acyclic
   graph. The compiler expands them transitively into primitive expressions and
   carries definition evidence into every affected guard. Cycles, decision/query
   dependencies, incompatible types/units and oversized expansion are rejected.
   There are at most 128 definitions and 4,096 nodes per expanded expression.
6. Existing route compilation joins necessary requirements and closures, preserves
   exceptions/scopes, and checks source support before grounding. Definition
   evidence headings must also be accounted for in affected route/requirement scopes.
7. Grounding receives only scenario text and primitive factual cards. It cannot
   observe a derived qualification, normative conclusion or hidden symbol.
   Missing values stay unknown. The existing kernel proves residual branches and
   checks consistency for every allowed factual completion.

There is no minimum count of requirements, scopes, exceptions or exhaustive
declarations. A genuinely unconditional policy can have none. Negative grants
can still encode necessary constraints through their explicit contrapositives.
Exhaustivity still requires source evidence; a list alone is insufficient.

The source model's inventory and irrelevance judgments remain interpretations.
Mechanical coverage checks their consistency with the proposed IR; they do not
certify that the English policy was interpreted completely or correctly.

## Supported fragment and limits

Definitions are Boolean factual predicates over primitive facts, other derived
facts and supported numeric comparisons. They are global equivalences only.
One-way or context-dependent factual definitions must be represented in another
supported source construct or reported as a cited unsupported gap. They are not
silently strengthened into equivalences. Normative heads cannot define facts.

An explicit representation of hypothetical question premises and proposed-event
parameters remains a separate contract extension. This release does not assert
that a proposed act has occurred. The existing question-kind/decision-level
compatibility rules remain unchanged. Neither limitation is repaired by guessing
observations or rewriting a frozen goal.

## Run and exercise the contract

```bash
python bench/source_decision.py --input public-inputs.json --out /new/run --action prepare
python bench/construct_controls.py --out /new/controls.json --example /new/offline-example
```

The controls cover three action families and all 243 partial observations per
family. Their independent truth-table oracle checks every answer and residual
branch over five primitive facts. The offline example consumes real bound goal,
source and scenario receipts and leaves only the genuinely unstated active-pass
fact as its residual condition. These are deterministic synthetic controls, not
model accuracy or natural-language extraction measurements.

New frozen measurements can select the contract explicitly:

```bash
python bench/route_measurement.py --action prepare --base /path/to/original/corpus \
  --source-protocol constructs --out /new/measurement
python bench/route_measurement.py --action export --out /new/measurement \
  --archive /new/goal-tasks.zip
```

The measurement CLI defaults to constructs; its Python preparation API retains
the historical route default for existing callers. Both use identical track
selection, source-only generation, zero semantic reviews and freeze-before-score
rules. The paired legacy comparison retains its historical defaults.

The standalone live/offline workflow allows at most one source-support review.
An unchanged semantic proposal stops, and a changed but still unsupported proposal
also stops after that review. A changed policy invalidates its dependent scenario
request. First-pass measurements disable semantic review altogether.

## Upgrade without mislabeling refills as reuse

The goal request is deliberately identical to the existing v1 goal frame. A new
measurement may reuse its exact bound goal receipts. Source and scenario requests
change: old policy replies do not gain inventories/definitions automatically and
old scenario replies do not become primitive-grounding responses automatically.

```bash
python bench/route_measurement_replay.py --parent /old/frozen/run \
  --parent-source /exact/old/source --source-protocol constructs --out /new/replay
python bench/route_measurement.py --action export --out /new/replay \
  --archive /new/source-construct-tasks.zip
```

The replay helper validates the old implementation, seals the selected new
protocol in a separate identity, and reuses only complete unchanged request
frames. Incompatible replies stay pending for new fills. Preserve the complete
cohort and all original contract errors. Export scenarios only after new source
replies pass validation and support preflight. Score once all decisions are
terminal and frozen. Operator checkpoints and filling packs stay outside Git;
only the cumulative source ZIP is a repository update.
