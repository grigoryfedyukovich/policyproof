# Typed routes and conditional answers — 0.12.19

`bench/source_decision.py` now defaults to `source-routes-v1`. A question contract
binds actor, action, object and decision level before source compilation. The
caller chooses `--answer-mode conditional` (default) or `determinate`; the model
cannot change that output contract. Application permission, a possible route,
eligibility, approval, award, obligation and descriptive fact remain distinct.

This implements the compiler stages identified by the
[cohort audit](COHORT_FAILURE_PATTERNS.md). It does not revise the frozen 0.12.17
translations, receipts, labels or scores. Existing fills do not automatically
contain a route contract and cannot be admitted as new route responses.

## Algorithm

1. **Bind the question.** `RouteGoal` declares exactly the symbols in the query
   and a typed target for each. Exact question citations and any contextual
   reference bindings remain explicit. Boolean compositions are preserved.
2. **Assemble source routes.** The policy model receives the entire original
   source, its deterministic heading outline, and the resolved question contract.
   It receives no scenario or evaluator annotations. Each `DecisionRoute`
   repeats the exact target identity. Its prerequisites, factual scope and
   exceptions have separate source citations. Every governing HTML/Markdown
   heading touched by the citations needs an explicit scope disposition,
   including parent headings. A governing disposition names its factual guards.
3. **Join governing restrictions.** A `Requirement` is necessary, not a grant.
   All requirements for a signed target are joined into every sufficient route
   for that target before producing `guard => head`. A conditional requirement
   contributes `applies_when => condition`. Exceptions contribute their negation
   to a route guard; their absence is never assumed. A discretionary route
   creates no executable grant.
4. **Preserve open alternatives.** A failed sufficient route does not prove No.
   `ExhaustiveRoutes` can produce a necessary coverage constraint only with
   separate source evidence certifying that its listed routes exhaust the signed
   decision. These coverage constraints also guard every affected grant, so an
   extra grant cannot manufacture an unstated factual alternative.
5. **Check support before scenario work.** Quantified completion diagnostics ask
   whether any consistent factual completion can prove each query polarity while
   decision outputs remain universally quantified. Neither polarity being
   supported sends the question/source routes to policy review, rather than
   scenario filling. Each sufficient route must also have a consistent guard
   region: it cannot hide factual cases by making the policy inconsistent there.
   A legitimate source need not support both answer polarities.
6. **Ground stated observations.** Only the scenario and typed symbols enter
   this phase. Numeric equalities and supported bounds (`<`, `<=`, `>`, `>=`)
   are preserved with explicit units. A lower bound is never converted into an
   invented exact value. Normative conclusions cannot be observations.
7. **Prove residual branches.** Build candidate conditions from sufficient
   source routes and the contrapositives of necessary constraints. Compose them
   according to the Boolean question. Remove conditions proved by observations
   and factual background alone, including explicitly source-defined factual
   relations. Normative conclusions cannot establish missing factual prerequisites.
   A branch must be consistent, entail its answer in the
   existing kernel, and admit a policy model for **every** observationally allowed
   factual completion satisfying its condition. Unknown solver results do not
   certify a branch. Conditions cannot assume the query or another decision head.
8. **Release the requested form.** A fully proved current decision returns Yes
   or No. Conditional mode may return both Yes-if and No-if branches, each with
   an executable condition, symbol meanings/units, source evidence and kernel
   verification. `conditional_coverage_complete` is separately proved over
   factual observations. Partial conditional coverage is explicitly identified.
   Determinate mode abstains when new information is needed.

The totality check in step 7 prevents a subtle unsound shortcut: ordinary
`T and condition => answer` can succeed because policy rules exclude a factual
counterexample. Rule activation variables are fixed to true before projection;
they are never treated as hypothetical factual inputs.

## Refinement and stopping

Live/offline standalone runs allow one source-only support review before scenario
grounding. The request contains the previous route proposal and the diagnosed
support defect, without a preferred answer. The source response is validated as
a whole. A normalized semantic fingerprint ignores renamed rule IDs, rewritten
explanations and citation offsets while retaining formulas, typed identities,
source quotations and unresolved semantics. A repeated unsupported proposal
stops; an altered but still unsupported proposal also stops after the bounded
review. The scenario is generated once, after source support is ready.

Every final result has `repair_plan`. Missing query support belongs to policy
review; ambiguous or contradictory stated observations belong to scenario
review. A missing observation is a `stop_missing_information`, with the relevant
symbol IDs. It does not authorize another rewrite that guesses a fact. Source
gaps remain blocking unless observations alone exclude their cited factual scope.

For reproducible **first-pass** comparisons, the paired runner disables support
review altogether. A failed support preflight is a terminal structural abstention
and is counted as such, rather than an execution error or pending scenario task.

## Run a complete local demonstration

From the repository root, after installing the development dependencies:

```bash
python bench/route_controls.py --out /new/controls.json --example /new/route-example
```

This checks six independent Boolean truth-table families over all 27 partial
observations each (162 scenarios). It also writes and consumes a complete
synthetic offline example using the real request/receipt pipeline. The example
has one known route prerequisite and an unknown shared requirement; its result
contains Yes-if and No-if branches. Its receipts explicitly identify the
deterministic fixture builder. It makes no external model calls and is not an
LLM accuracy benchmark.

## New live or offline inputs

Public input is one JSON object or list with only `id` (optional), `policy_text`,
`question` and `scenario`. Preserve original source markup. Use a new directory:

```bash
python bench/source_decision.py --input public-inputs.json \
  --out /new/routes --action prepare
```

The next independent goal request is written for each item. Responses use the
same receipt envelope as the historical runner: `request_sha256`, actual `model`,
actual `provider`, and `response`. Rerun `prepare` after filling the current
requests. Dependent policy/scenario requests appear only after validation.
A support defect may emit `policy.review.request.json` and its prompt; its reply
is `policy.review.response.json`. No scenario request is emitted while support
review is pending or terminal. Use `--action consume` to require all current
responses, or `--action live` with the existing configured provider. Bound requests
reject changed inputs, changed output modes, stale responses and protocol mixing.

Use `--answer-mode determinate` for strict current Yes/No decisions. To reproduce
the historical Boolean interface, explicitly pass `--protocol legacy` and use its
original bound receipts/source. The old source-refinement checkpoint is not a
route run and must stay bound to its exact included source.

## First-pass binary measurement

```bash
python bench/paired_decision.py --action prepare \
  --base /path/to/original/ConditionalQA/v1_0 --cohort fixed-unconditional-ids.json \
  --source-protocol routes --out /new/paired-routes
```

Both the Python preparation helper and CLI default to routes for new experiments.
The manifest seals `source-routes-v1`, determinate mode, zero support reviews and
the unchanged strict single-unconditional-binary annotation contract. Use the
existing export/import/advance/score or live-run workflow. `--source-protocol
legacy` selects the historical source Boolean arm. Original annotations stay in
evaluation files and never enter generation payloads.

Keep the 106 unconditional binary items separate from the 37 conditional binary,
14 unanswerable and 128 other-answer items in the original development release.
TP/TN/FP/FN measure the first track. The paired binary scorer does not score
conditional answers. Version 0.12.20 adds [a separate conditional evaluator and
source-only first-pass runner](CONDITIONAL_MEASUREMENT.md) covering both binary
tracks. No new ConditionalQA accuracy result is established by implementation
or synthetic controls alone.

## Scope and next implementing action

This route layer supports question-local Boolean decisions with linear numeric
factual guards. Decision heads cannot be used as guards or silently bridged
across actors, actions or decision levels. Recursive derived-fact graphs,
unbounded event reasoning and arbitrary non-Boolean answers require an explicit
extension or a cited unsupported-semantics diagnostic.

Heading accounting, exact citations and solver proofs constrain a formal
proposal; they do not establish that every relevant English restriction was
found or that a quoted passage supports the proposed force. This remains a
semantic-fidelity obligation for generation and source review.

Next: freeze new first-pass route generations and measure their source fidelity
and unconditional accuracy before semantic repair. Evaluate conditional branches
and condition quality separately. Use support diagnostics to aggregate compiler
defects across that cohort, then repair common causes. Do not restart the old
per-case review loop or launch another 285-item refill from legacy replies.
