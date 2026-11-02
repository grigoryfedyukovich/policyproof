# PolicyProof — neurosymbolic policy verification research kernel

**Version 0.12.39** (signed question targets and SAT-guided binding refinement)

PolicyProof converts natural-language policy evidence and claims into a **typed PolicyDSL**, then checks logical entailment with **Z3**. The LLM proposes formalizations; deterministic validation and the solver check their types and logical consequences. They do not certify English-source fidelity.

The current experiment is [signed question binding](docs/SIGNED_QUESTION_BINDINGS.md).
Reuse the shared source program, represent the literal question independently,
and compile its explicit polarity, source alias signs and typed comparisons.
Run inherited and usable new formulas immediately, then expose meaning-slot
differences and SAT disagreement countermodels. A separate fallback view marks
inherited reuse after an unexecutable new binding; it never undoes abstention.
This is an explicitly registered new method on exposed development data, with
one first binding check and at most one refinement. Its performance is unmeasured.

The completed [shared source-program run](docs/SHARED_SOURCE_PROGRAM.md) reaches
38 answers (26 correct / 12 wrong) on the same 106 unconditional items, versus
September's 26 answers (22 / 4). Detached queries fall from 189 to 12, but the
returned bindings still lose polarity, comparisons and target scope. Its 3/3
budget and all 912 first replies remain intact. The new method changes the
question projection rather than repeating that construction prompt or resetting
its completed budget. No source approval chain precedes SAT.
Historical instructions below apply to their saved releases, not to the current
experiment; none is a prerequisite for the current pack.

Version 0.12.34 added [live-predicate grounding and stage statistics](docs/GROUNDED_REFINEMENT.md).
Execute formulas first, show which observations actually touch the query's
policy rules, and ask for grounded values of those exact input IDs. Earlier
hypotheses may be retained, revised or rejected with explicit source evidence;
missing facts do not by themselves retire them. Full source/query rewrites are
reserved for actual semantic defects. The same formula schema is shared with
the initial controller. No kernel proof semantics or unknown-fact defaults change.
`bench/proof_refinement_measurement.py` preserves bounded, append-only rounds;
`bench/solver_first_progress.py` reports every stage and all TP/TN/FP/FN/abstain
transitions. The returned first refinement regressed from 28 correct / 4 wrong
to 25 / 5; 149 of 159 replies left all observations disconnected from policy.
The new second refinement is unmeasured until its replies return. Existing
recorded first checks and that regression remain visible, with no automatic
promotion of an answer-retention heuristic.

Version 0.12.33 adds [solver-first conversion and calibration](docs/SOLVER_FIRST.md).
Run recorded or newly proposed formulas immediately, before source-approval and
identity-metadata warnings. Report global and query-component SAT results,
checked witnesses, counterexamples, cores and all remaining interpretation risks.
One combined calibration prompt can revise source rules, facts and the actual
query. It receives public inputs and SAT feedback, never evaluator labels.
The query-local September comparison gives 27 correct / 4 wrong provisional
answers. Merging an additional current factual candidate gives 28 / 4 across
32 provisional answers on the same 106 items, versus 22 / 4 across 26 originally. All 22 old correct
answers are retained. Query-local answers report off-component contradictions
and remain provisional. This is adaptive retrospective evidence, not a fresh
model result or a whole-policy soundness claim. Strict workflows and the kernel
are unchanged. Use `bench/solver_first_measurement.py` and its separate scorer.
The 0.12.32 run is paused after 728 replies: 136 ABSTAIN, 21 ERROR, 128 PENDING;
zero solver decisions. Its old pending packs are not prerequisites for this path.

Version 0.12.32 implements [claim-first compilation and governing-source audits](docs/CLAIM_FIRST.md).
Interpret and freeze the asked claim before compiling a compact typed source
module. Independently check rejected questions. Read the whole source, audit all
potentially governing restrictions and exceptions, and require evidence for
exclusions. Unknown governing gaps remain blocking; every submitted rule stays
in consistency checking. Structural corrections and one semantic repair have
separate finite budgets. Source-writing packs contain no scenario context.
Use `bench/claim_measurement.py` for this explicitly selected experiment,
`bench/validate_claim_pack.py` for read-only public validation, and
`bench/claim_score.py` only after every outcome is frozen. Historical defaults
and recordings retain their saved code. This implementation does not establish
improved coverage or accuracy; [validation](docs/CLAIM_FIRST_VALIDATION.md)
records code controls separately from the new unmeasured corpus run.

Version 0.12.31 added [joint source repair agendas](docs/BATCH_REFINEMENT.md).
Initial source review and all provisional question bindings complete before the
single semantic repair is spent. Each repair accounts for every previous gap;
structural corrections have a separate finite allowance. Changed sources require
an audited review and bound questions before scenario grounding. Schema-valid
single-phase diagnostic citations are now accepted without cross-phase evidence.
Use `bench/refinement_measurement.py`; `seed` creates an explicit child of a frozen
run and replays only identical complete requests, preserving original failures.
The completed 0.12.30 run failed coverage: zero commitments on 106 unconditional
items. A separate citation-fix replay recovers two correct commitments (1.89%
coverage), still below September's 26. The agenda workflow is paused and
incomplete: 41 accepted revised document models retain global unknown gaps
blocking 206 pending items. All three returned post-revision reviews report
material findings. Recorded replies and budgets are preserved without reset.

Version 0.12.30 added a [direct shared-policy comparison candidate](docs/DIRECT_POLICY_MERGE.md).
It combines a complete document model, typed question bindings and primitive
observations with the existing consistency and conditional-answer kernel.
One independent source review and finite owner repairs replace the candidate's
catalog/plan/program chain. Historical protocols and their defaults remain
available. The September implementation is a frozen comparator, not a blanket
replacement. Its frozen result and the separate citation replay are recorded in
[the completed measurement](docs/DIRECT_POLICY_FINAL_MEASUREMENT.md).
Use its saved exact release to reproduce the original run. The older controller
remains available, with the citation correction in this release.

Version 0.12.28 separates [shared executable source programs and question bindings](docs/SOURCE_PROGRAMS.md).
One source interpretation serves all questions for a document. Code closes each
query's dependencies, retains all supported rules for consistency, derives the
necessary observations and reports independent structural faults together before
one repair per owner. Unsupported scope remains blocking when relevance is
unknown. Start with the nine-document blind qualification pack before another
corpus round; fixture success is not evidence of improved model TP/TN rates.
Select this protocol with `--protocol programs` or `bench/program_measurement.py`.
The standalone default stays `plans` for existing runs while qualification is pending.

Version 0.12.27 replaced model-written assembly bindings with
[typed clause plans](docs/CLAUSE_PLANS.md). Models supply clause meanings and
primitive predicates; code derives stable owner/guard IDs, catalog force and
polarity, governing closure, heading/evidence bindings and source inventories.
The shared source-catalog request is unchanged. A public read-only validator
checks contextual constraints without private operator or evaluator files.
New goal/scenario diagnostic schemas agree with runtime owners. Standalone runs
now default to `plans`; the earlier `obligations` protocol remains explicit.
Generic controls establish compiler behavior; a new dataset TP/TN result requires
a complete, separately frozen clause-plan run.

Version 0.12.26 implements [source obligations before route assembly](docs/SOURCE_OBLIGATIONS.md).
One question-independent catalog records a policy's clauses and governing
relationships. A fresh question-bound assembly must attach the full governing
closure to actual guards, constraints, definitions or explicit gaps. The compiler
derives owner/guard/unit inventory rows. Primitive grounding follows source
support checks; an empty observation vocabulary completes deterministically.
This historical protocol is selected with `--protocol obligations`. The completed 0.12.25
measurement remains a separate frozen baseline; this implementation alone does
not establish a dataset accuracy gain.

Version 0.12.25 [preserves explicit gaps in source review](docs/EXPLICIT_GAP_REVIEW.md).
Correctly cited, named unsupported units reach the existing query-local gap
checks. An unconditional query gap stops before requesting observations that
cannot resolve it. A separately sealed compatibility replay reuses unchanged
review replies while preserving the original phase journal and its errors.

Version 0.12.24 adds [bounded source-completeness review](docs/CONSTRUCT_COMPLETENESS_REVIEW.md).
Every policy, including one that could already prove Yes or No, receives a
source-wide review before scenario grounding or a commitment. Precise owner/unit
and factual input/output diagnostics guide one structural repair. Missing
observations stop without repeated scenario rewrites. Reviews remain model
proposals; a valid solver proof does not certify English-source completeness.

The legacy translation and replay entry point is the terminal harness:

```bash
python bench/arc_bench.py --base /path/to/ConditionalQA/v1_0 --item dev-12
```

The [reviewed source construct contract](docs/CONSTRUCT_COMPLETENESS_REVIEW.md)
remains available with `--protocol constructs-reviewed`. It binds every original source unit to an explicit
disposition, checks typed construct references, and expands global acyclic factual
definitions into primitive observations and expressions. Existing route and legacy
contracts remain available with `--protocol constructs` (unreviewed), `--protocol routes` and `--protocol legacy`.

The [typed route path](docs/ROUTED_DECISIONS.md) binds the question's actor,
action, object and decision level before building source-backed policy routes.
Its standalone runner now defaults to conditional answers with the existing verifier:

```bash
python bench/source_decision.py --protocol routes --base /path/to/ConditionalQA/v1_0 \
  --item dev-12 --out /path/to/new-run --action live
```

Version 0.12.19 joins shared necessary requirements into every affected grant,
accounts for governing heading scope, and checks proof support before requesting
scenario facts. It can return source-backed Yes-if and No-if branches, each with
factual conditions and kernel verification. Missing information stops without
another scenario rewrite; a bounded source review targets an actual support defect.
Use `--answer-mode determinate` for current Yes/No-only output. Run the exhaustive
synthetic controls and a complete local offline example with:

```bash
python bench/route_controls.py --out /new/controls.json --example /new/route-example
```

Version 0.12.18 restored the evaluation input contract and added a deterministic
[cohort failure audit](docs/COHORT_FAILURE_PATTERNS.md). The reconstructed corpus
had discarded answer conditions and alternative branches. Of its 143 first-label
Yes/No items, only 106 are single unconditional binary items in the official data.
New paired binary runs reject lossy, conditional and multi-answer inputs before
model generation. A lossless exporter preserves annotations outside public inputs.

The completed 0.12.17 adaptive cohort produced four No answers and 26 abstentions
under the historical flattened labels. Thirteen of those 30 tasks actually have
conditional answers. On the 17 truly unconditional items, unchanged predictions
are 4 TN and 13 abstentions. This subset correction is not a model improvement.
Earlier pilot and benchmark TP/TN figures used the old first-label projection;
they are historical development measurements, not faithful ConditionalQA scores.

The support audit shows that scenario completion cannot resolve seven of the
26 abstaining theories to either polarity. Restoring the data contract does not
repair those translations. The new route compiler addresses those missing stages;
its synthetic controls establish formal behavior, not a new ConditionalQA accuracy
gain or certified English-source fidelity. The old run and its exact 0.12.17
source remain frozen separately.

The [paired runner](docs/PAIRED_DECISIONS.md) defaults to the new routed source arm
for first-pass binary comparisons, with determinate output and zero semantic
reviews. Use original ConditionalQA annotations and its unconditional track.
The legacy harness remains a diagnostic/replay entry point; its historical
first-label scoring must not be described as full ConditionalQA evaluation.

Version 0.12.20 adds [separate conditional scoring and frozen first-pass
measurement](docs/CONDITIONAL_MEASUREMENT.md). `bench/route_measurement.py` measures
the routed path across the 106 unconditional and 37 conditional binary items,
with the same conditional output mode for every item and no semantic review.
Use `bench/construct_refinement.py` for a separately identified reviewed child
of a completed frozen source-construct run; the first-pass runner cannot consume
or overwrite a reviewed child. Accepted replies are reused only by complete
request identity. See the [review workflow](docs/CONSTRUCT_COMPLETENESS_REVIEW.md).
It projects only residual factual guards to exact original source units, while
retaining their signed logical formulas. Terminal decision artifacts freeze
before evaluation annotations are read. Pending tasks are never abstentions.
The compatible text metrics and strict branch-set metrics remain separate from
logical proof and source fidelity; passing synthetic controls is not a new
dataset accuracy measurement.

`policyproof` (the package CLI) provides **development smoke-test and utility commands only** (`demo`, `llm-status`, `render-module`, `verify-json`); it is not an alternate product or experiment entry point.

Version 0.12.21 accepts exact repeated question declarations in a policy proposal
as imported references, while rejecting conflicting meanings and duplicate local
declarations. A [separately identified code replay](docs/ROUTE_CONTRACT_REPLAY.md)
reuses unchanged bound replies without rewriting the frozen first-pass baseline.
This compiler compatibility check establishes no new model accuracy result.

There is **no** multi-tenant SaaS app, OIDC/RBAC, FastAPI product API, or browser review/annotate UI in this tree. Those surfaces were removed; recover them only from [git history](https://github.com/grigoryfedyukovich/policyproof/commit/5d48cd0f11ab9dae47655a6f2df4e43d10b5a273) if needed.

## Trust boundary

```text
evidence spans
  → discourse / CAR formalization (LLM, schema-constrained)
  → composition + lint + typecheck
  → PolicyModule (content-addressed hash)

scenario + question
  → premise Expr + conclusion Expr
  → verify_claim (Z3; optional cvc5 in library)
  → Finding + offline HTML report + policy_<hash>.json
```

## Layout

| Path | Role |
|------|------|
| `backend/app/dsl/` | Typed AST, typecheck, canonicalize, hashes, renderer |
| `backend/app/compiler/` | Z3 compiler, SMT-LIB export, model evaluator |
| `backend/app/solvers/` | Optional cvc5 secondary recheck |
| `backend/app/verifier/` | `verify_claim`, findings, evidence; ensemble/alignment helpers (library) |
| `backend/app/policy_builder/` | `discourse`, `relation_rules`, `composition`, `linting`, `intake` |
| `backend/app/documents/` | `models`, `normalization` (source spans) |
| `backend/app/llm/` | Gemini / Ollama / OpenAI-compatible structured providers |
| `backend/app/cli.py` | Minimal local CLI (`demo`, `llm-status`, `render-module`, `verify-json`) |
| `bench/arc_bench.py` | ConditionalQA one-item research harness |
| `bench/batch_run.py` | Crash-resilient batch runner: drives `arc_bench.py` over many items in subprocesses |
| `bench/report.py` | Single-file HTML report writer |
| `bench/experiment_store.py` | Content-addressed policies + `experiments/runs.jsonl` |
| `docs/` | Architecture and ARc comparison notes |

## Install

```bash
# Core only (Z3; no LLM SDK)
python -m pip install -e .

# Gemini API path (no openai, no CUDA)
python -m pip install -e '.[gemini]'

# Ollama / OpenAI-compatible path
python -m pip install -e '.[llm]'

# Dev + both LLM extras
python -m pip install -e '.[dev]'
pytest
policyproof demo
```

Optional extras:

- `gemini` — Google Gemini via `google-genai` (does **not** install `openai`)
- `llm` — OpenAI SDK (for OpenAI cloud or local Ollama’s compatible `/v1` API)
- `assurance` — cvc5 secondary solver bindings
- `pdf` — pypdf (only if you add PDF ingestion later)

## Bench harness

### Live run (Gemini — recommended lightweight path)

```bash
# .env at repo root
POLICYPROOF_LLM_PROVIDER=gemini
GEMINI_API_KEY=...
GEMINI_MODEL=gemini-2.5-flash
OPENAI_TIMEOUT_SECONDS=180
POLICYPROOF_LLM_CACHE_ENABLED=false

python bench/arc_bench.py \
  --base /path/to/ConditionalQA/v1_0 \
  --item dev-12 \
  --formalize-mode preprocess
```

### Live run (Gemini via Vertex AI / ADC)

Same provider, no API key: authenticate once with Application Default
Credentials and point the SDK at Vertex AI.

```bash
gcloud config set project YOUR_PROJECT_ID
gcloud services enable aiplatform.googleapis.com
gcloud auth application-default login
gcloud auth application-default set-quota-project "$(gcloud config get-value project)"
```

```bash
# .env at repo root
POLICYPROOF_LLM_PROVIDER=gemini
GOOGLE_GENAI_USE_VERTEXAI=1
GOOGLE_CLOUD_PROJECT=your-project-id
GOOGLE_CLOUD_LOCATION=global
GEMINI_MODEL=gemini-2.5-flash
OPENAI_TIMEOUT_SECONDS=180
POLICYPROOF_LLM_CACHE_ENABLED=false

python bench/arc_bench.py \
  --base /path/to/ConditionalQA/v1_0 \
  --item dev-12 \
  --formalize-mode preprocess
```

`GEMINI_API_KEY` / `GOOGLE_API_KEY` are ignored in this mode; credentials come
from ADC. `GOOGLE_CLOUD_PROJECT` (or `GCLOUD_PROJECT`) is required,
`GOOGLE_CLOUD_LOCATION` defaults to `global`.

### Live local run (Ollama)

```bash
# .env at repo root
POLICYPROOF_LLM_PROVIDER=ollama
OLLAMA_MODEL=qwen2.5:14b
OLLAMA_BASE_URL=http://localhost:11434/v1
OPENAI_API_MODE=chat_completions
OPENAI_TIMEOUT_SECONDS=180
POLICYPROOF_LLM_CACHE_ENABLED=false

python bench/arc_bench.py \
  --base /path/to/ConditionalQA/v1_0 \
  --item dev-12 \
  --formalize-mode preprocess
```

Formalize modes: `monolithic` | `car_monolithic` | `preprocess`.

`--exception-default {classical,normal-case}` (default `classical`) controls how
unmentioned exception symbols are treated at premise construction. B0+ is layered
on `main`. The Sep-16 archived 30/3/4/0 run is the historical B0
comparator; `20bc2b52...` is a candidate code reference, **not a proven
execution SHA**. See [docs/b0plus.md](docs/b0plus.md) and the
[local frozen-evaluation runbook](docs/b0plus_local_run.md).

### Batch runs

`bench/batch_run.py` drives `arc_bench.py` over many items, each in its own
subprocess (so one item's crash or `sys.exit()` can't take the batch down),
and keeps scored (PASS/FAIL/PASS_HEURISTIC/DEFERRED) and attempted-but-unscored
(crashed/timed-out) items in separate buckets:

```bash
python bench/batch_run.py --item-range dev:0:34 --jobs 4 \
  -- --formalize-mode preprocess
```

Anything after `--` is passed through verbatim to every `arc_bench.py` call.

### Offline replay (no network / no model)

```bash
python bench/arc_bench.py \
  --base /path/to/ConditionalQA/v1_0 \
  --item dev-12 \
  --replay-dir bench/traces/<existing_run_dir>
```

### Artifacts

| Artifact | Location |
|----------|----------|
| LLM call traces | `bench/traces/<timestamp>_<item>/` |
| HTML report | `…/report.html` |
| Policy dump | `experiments/policies/policy_<semantic_hash>.json` |
| Run log | `experiments/runs.jsonl` |

Design notes: `bench/BENCH_SPEC.md`, `bench/BENCH_TUTORIAL.md`.

## Development CLI (utilities only)

Not a system entry point — use `bench/arc_bench.py` for experiments.

```bash
policyproof demo                          # deterministic park-policy findings
policyproof llm-status
policyproof render-module module.json
policyproof verify-json module.json claim.json
```

## Documentation

| Doc | Purpose |
|-----|---------|
| [docs/index.md](docs/index.md) | Doc map |
| [docs/system_reference.md](docs/system_reference.md) | Kernel subsystems |
| [docs/policyproof_vs_arc_analysis.md](docs/policyproof_vs_arc_analysis.md) | Mapping to the ARc paper |

## Relation to ARc and LINC

- **ARc-shaped:** separate policy formalization vs claim verification, SMT solver, conservative findings, optional multi-translator agreement in `app.verifier`.
- **Not LINC:** LINC is NL→FOL→Prover9 with majority vote over solver labels in one shot. PolicyProof uses a closed typed DSL and Z3 against an explicit policy module.

## Non-goals

- Multi-tenant database, RLS, OIDC, RBAC
- Product HTTP API and browser review/annotate workflows
- Skill-verification side corpus
- Claiming production soundness without held-out live evaluation

## License / contributing

See `CONTRIBUTING.md`. Prefer small PRs that preserve conservative verifier behavior and keep `bench/arc_bench.py` working under `--replay-dir`.

## Audit and current workflow

Start with [the repository-wide audit](docs/GENERALITY_ARCHITECTURE_AUDIT.md) and
[the rebuild and refinement runbook](docs/REBUILD_AND_REFINE.md). Version 0.12.4
repairs experiment tooling and separates historical code; it preserves the
verifier and the existing answer gates. It makes no new benchmark accuracy claim.

The CAR schema is generated from `app.llm.schemas.AtomListEnvelope`. Refinement
routing, application commands, and termination requirements are described in
[the algorithm reference](docs/VERIFIER_FIRST_REFINEMENT.md).

Historical B0 simulation and the fixed-input branch challenge live under
`research/b0plus/`. The old branch-challenge import remains compatible.
The bundled research evidence remains reproducible with
`bash scripts/run_step3r_verified.sh` and
`bash scripts/run_step3s_branch_challenge.sh`. These are archived diagnostic
experiments, separate from the ordinary benchmark. See [the documentation map](docs/index.md).

## Bounded refinement

The current CLI uses a typed planner and persistent bounded controller. Default
limits are six newly issued review requests total and two per translation owner.
See [the controller runbook](docs/refinement_controller/CONTROLLER.md) for budgets,
no-op/cycle stops, source-bound preflight, state recovery and limits of assurance.
Initial extraction and ordinary replay retain their existing verifier/gate behavior.

Validate the controller and complete source tree from a clean extraction:

```bash
bash scripts/validate_refinement_controller.sh
```

The three implementation snapshots are cumulative; use the latest for normal
work. Their scope and measured validation are in
[the stage-3 report](docs/refinement_controller/STAGE_3.md).

Version 0.12.5 added the [source-preserving front-end pilot](docs/FRONTEND_PILOT.md):
CAR citation preflight, source-quoted question context, and label-independent
small-pilot task preparation. Validate with `bash scripts/validate_frontend_pilot.sh`.

Current translation repair: [target states and source-scoped conditions](docs/TRANSLATION_REPAIR.md).

Version 0.12.8 aligns legacy CAR citation metadata with normalized policy sources
while preserving the submitted fills. See the [285-item advancement validation](docs/source_alignment/VALIDATION.md).

Version 0.12.9 adds [governing-block filling and translation acceptance](docs/BLOCK_FILLING.md):
complete source context, an explicit filling procedure, and separate measured
checks for returned CAR/scenario/question translations. Model accuracy remains
pending; fixture controls do not authorize another full regeneration.

Fresh first-pass generation from public texts alone is available in [docs/FRESH_GENERATION.md](docs/FRESH_GENERATION.md). The historical refinement budget is closed; the fresh285-item first pass and its first semantic refinement are now measured in [docs/PROOF_MEANING_REVIEW.md](docs/PROOF_MEANING_REVIEW.md).

[Semantic reconstruction after the first SAT check](docs/SEMANTIC_RECONSTRUCTION.md) reviews query bindings and applicability guards in one bounded refinement.
