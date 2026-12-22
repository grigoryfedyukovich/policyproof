# Grounded-034 initial versus plain-direct comparison

The registration covers the 106 unconditional Boolean ConditionalQA cases, two methods, and two independent rounds. Both methods receive the complete original policy, scenario, and question. The formal method uses the empty-seed `grounded-034` request and its native deterministic solver. The direct method uses the existing plain-direct request and exact citation admission. The native stage-0 request retains its internal calibration label. The comparison closes generation at that stage.

## Preparation and qualification

Use the existing Python environment. Run the focused tests from an isolated `gpt-6-luna` worker.

```sh
.venv/bin/python -m pytest tests/test_initial_comparison.py \
  tests/test_fresh_grounded_campaign.py tests/test_solver_first_replay.py \
  tests/test_portfolio_direct_contract.py
```

Use a new local, untracked output directory. The cohort input is either a JSON array of the official 106 IDs or the existing plain-direct qualification manifest, from which preparation takes only the assessment group IDs. The expected ID set and official evaluator digest are built into the protocol. Preparation uses public text and a label-free manifest. It emits all 424 exact requests and their execution order.

```sh
.venv/bin/python -m bench.initial_comparison --out evidence/initial-comparison-local prepare \
  --inputs fresh-public-inputs.json \
  --cohort evidence/policyproof-fixed106-plain-qualification-2026-12-10/qualification.json
```

Save the returned registration SHA-256. In the commands below, set `RUN_DIR` to the output path and `RUN_SHA` to that digest.

```sh
.venv/bin/python -m bench.initial_comparison --out "$RUN_DIR" --registration "$RUN_SHA" status
```

## Resource allowance and dispatch

Use the current authorized all-worker token cap and its verified balance. Supply an allowance JSON object with `cap_tokens`, `request_reserve_tokens`, `overhead_reserve_tokens`, `authority`, and `windows`. The authority field identifies the actual authorization and balance record. Each native window has `name`, `role`, `session`, `journal`, and an optional exact `start` event timestamp. Include the coordinator window and every isolated testing and preparation window, treating closeout within the coordinator window unless it has its own session. Enter each session once. The reservation must cover 424 generation requests and up to 212 assessment requests, plus preparation, testing, coordination and closeout. Historical study allowances apply to their recorded runs.

```sh
.venv/bin/python -m bench.initial_comparison --out "$RUN_DIR" --registration "$RUN_SHA" authorize allowance.json
.venv/bin/python -m bench.initial_comparison --out "$RUN_DIR" --registration "$RUN_SHA" costs
.venv/bin/python -m bench.initial_comparison --out "$RUN_DIR" --registration "$RUN_SHA" claim generation "$JOB_ID"
```

Set `JOB_ID` to the next ID in the `order` field of `generation.json`. Launch one fresh isolated `gpt-6-luna` worker at low reasoning effort with a single turn and a 300-second deadline measured from the claim. Provide the exact chunk paths from the returned delivery manifest. Instruct the worker to read only the prepared chunks in manifest order, returning two chunks per `functions.exec` call with each chunk printed separately and enough output budget for the full pair. Use one chunk for an odd final group. The worker returns the first model reply directly and may append the registered terminal footer `**Next step** test.` on a separate paragraph. The unchanged native message and journal are stored alongside the captured response. The runner admits at most 65,536 UTF-8 response bytes for either method. Interrupt a worker at the deadline and keep its first output and meter if available. The native transport has no hard token ceiling. Dispatch uses the frozen job ceiling, deadline, response limit and per-job reserve, and stops when observed usage or incomplete metering puts remaining reservations beyond verification.

```sh
.venv/bin/python -m bench.initial_comparison --out "$RUN_DIR" --registration "$RUN_SHA" collect \
  generation "$JOB_ID" --session "$WORKER_SESSION" --journal "$WORKER_JOURNAL"
```

For a terminal interruption, timeout or missing reply, pass `--failure interrupted`, `--failure timeout` or `--failure missing_response` and include the native session and journal whenever available. A worker with an unmetered outcome stays in the ledger and blocks further dispatch. An operator interruption after claim leaves the claim in place. Collect its saved native journal, or explicitly record the terminal failure when its disposition is known, before claiming the next slot. Use the same registration after an interruption. The collector keeps the first saved response and the native journal, and seals failed positions alongside valid ones.

After both generation rounds have terminal records, freeze the cohort, replay its native evidence, and export the blinded packets.

```sh
.venv/bin/python -m bench.initial_comparison --out "$RUN_DIR" --registration "$RUN_SHA" freeze-generation
.venv/bin/python -m bench.initial_comparison --out "$RUN_DIR" --registration "$RUN_SHA" replay /private/tmp/initial-comparison-replay
.venv/bin/python -m bench.initial_comparison --out "$RUN_DIR" --registration "$RUN_SHA" export-assessment
```

Each substantive answer is assessed by two fresh independent workers. A packet contains answers to a single case under anonymous IDs. The rubric independently grades source support and adequacy for the whole original question. Use the same `claim` and `collect` commands with stage `assessment` and the IDs in `assessment.json`. Missing, malformed and disagreeing judgments stay visible.

## Closeout and evidence

```sh
.venv/bin/python -m bench.initial_comparison --out "$RUN_DIR" --registration "$RUN_SHA" conclude official-annotations.json
```

The evaluator reads the pinned labels after both generation rounds and the assessment ledger have closed. `results.json` contains all four case tables, paired gains and losses, polarity errors, repeat transitions, blinded source-review outcomes, and the measured cost snapshot. Its request count measures native worker requests, with judgment counts reported separately. Dollar charges are unavailable from the native transport. Each formal answer points to its canonical formula and to the diagnostic with consistency, both query polarities, witnesses or cores, and global or query-component scope. Timing separates native import, native evaluation, and replay. If a formal reply never reached native admission, the native replay uses its supported snapshot path and the outer comparison still seals that position's terminal failure.

The frozen decision rule requires more correct formal answers and no increase in either polarity error class in both rounds. Source support, whole-question adequacy, and repeat transitions are reported alongside that rule. A completed comparison that misses the rule closes as `CLOSED_NO_GAIN`.

## File-based submission with mechanical preflight

Register `native-file-preflight-v1` separately for a formal-only qualification. Give each worker a job directory containing its unchanged native `request.json` and an operator-written `submission.json`. The latter contains `request_sha256`, `provider`, `model`, and `settings`. Copy the request hash from the native frame and pin both files before dispatch. Use the verified profile's `backend` with the repository's `bench` package on the Python import path.

`bench.formula_submission.Submission(job)` builds the envelope from those inputs. Its `evidence(source, quote)` returns one exact span or an empty list when the text cannot be located. The source keys are `policy_text`, `scenario`, and `question`. Record unresolved evidence as uncertainty and preserve the candidate. Build expression nodes with the native `Expr` constructors and `operation(op, *operands)`.

Call `submit(candidate)` to seal the first draft. A clean preflight publishes `response.json`. A failed preflight allows one mechanical correction within the same worker turn. Both materialized drafts and their diagnostics are retained. Preflight checks native schema, static sorts and declarations, and literal spans. It runs no SAT probes and uses no labels. After terminal native capture, the operator can call `seal_last_draft()` to publish the last materialized draft byte-for-byte. Keep missing and unbound responses in the denominator and evaluate the captured envelope with the unchanged native profile.

## Draft capture from the native final message

Register `native-final-formula-v6` separately. From the registered Python environment, generate and freeze `bench.formula_final_capture.worker_prompt(request)` in the instruction file and `worker_launcher(instruction, request)` as the dispatch message. The launcher permits one read call and one separate submission call. The instruction file supplies the shell wrapper and executable examples for `Expr.ref`, `Expr.boolean`, `Expr.integer`, `Expr.rational`, and `operation`. `stage_submission(job, response)` serializes the formula, seals `first-submission.bin`, and checks the native schema. It can also seal raw bytes for strict JSON diagnostics. The first staged bytes remain authoritative when the validator returns a failure. Without a staged draft, the first final message supplies one JSON object followed only by the workspace footer.

The operator verifies the worker journal against the claim, model, and settings, then calls `capture(job, journal_bytes)`. Capture seals the journal and first final message, recompiles the assigned draft, and publishes its native envelope only on completion. Scoring verifies the hashes of the journal, staged draft if present, and first final message separately. Missing, malformed, unbound, interrupted, and explicit worker-abstention outcomes remain distinct. Interrupted submissions retain their staged bytes for inspection.

The wire format carries the request hash and either a native formula with literal quote strings or an explicit abstention with a reason. The parser accepts one exact workspace footer after the JSON object, inline or on its own line, with an optional final period. The operator binds verbatim quotes to native offsets. Unmatched quotes stay in the original draft and in the receipt with the source and field path. The native evidence arrays carry the bound citations in their original order. A formula that reaches the solver can still have gaps in source support.

For an expressly excepted implication, use `operation("implies", condition, effect, unless=(exception_a, exception_b))`. This lowers to a native implication guarded by the condition and the negation of each exception. A triggered exception makes that rule inapplicable and leaves the outcome available to other rules and premises.

For a procedural instruction, build its assertion with `procedure_assertion(condition, target)` using the existing `TargetIdentity` type. Application and permission are the allowed levels. Declare the procedure's output symbol and bind the query independently to the decision asked. The constructor checks the supplied level and emits a native implication. The author supplies the source interpretation and target identity.

For a question about a single Boolean target, use `response.update(question_query(target, polarity="positive", quote=question_quote))`. Declare the target symbol as the affirmative proposition. Use `positive` when a YES affirms that proposition and `negative` when a YES denies it. The author selects the proposition and polarity from the question. The constructor emits a reference or its negation together with the literal question quote. Use native expressions for compound targets and numeric comparisons.

Use `response.update(scenario_premise(observations, reported_claims=claims, uncertainties=notes))` to build the native premise fields. Supply each observation as a pair of a Boolean expression and its exact scenario quote. The function conjoins those expressions and preserves the quote order for span binding. It uses a true premise when the observation list is empty. The author classifies reported beliefs and unconfirmed conclusions, which the function records in uncertainties. If a rule depends on the reporting of a belief, model the report itself as a distinct observation.

The receipt lists JSON decoding errors, native schema errors including invalid operators and operands, and undeclared symbols referenced in the premise, query, rule assertions, or outputs. A decoded draft that fails the native schema or declaration checks is kept as `rejected-candidate.json` and counted as a technical failure. The query must contain a symbol reference, consistent with the native solver's admission rule. A reference-free query keeps the same rejected artifact and records `query_without_references`. Only `response.json` from a `candidate` receipt is eligible for native admission. Other static diagnostics accompany the candidate, and an explicit worker abstention is counted separately from abstentions returned by the solver.

The receipt's `query_only_symbols` lists declared query symbols absent from the premise and every rule assertion. The list describes the formula's references and leaves admission to the usual checks. This covers both intentionally unknown propositions and potentially omitted links. A symbol mentioned in a rule can still be unconstrained under particular scenario facts.

### Question polarity and scenario grounding

For the optional authoring intervention, register `native-final-formula-v6-polarity-grounding-v1` and freeze `polarity_grounding_prompt(request)` in the instruction file. It adds a checklist for expressing the precise YES proposition in the query, encoding relevant scenario facts in the premise, and following the direction and scope of the policy rules. The checklist uses the existing interpretation and uncertainties fields. Use the same launcher, submission, capture, and scoring paths.

When the rule and question compare the same quantity in the same scope, use a shared numeric symbol and the appropriate comparisons. For example, a minimum of two copies and the question about submitting only one copy can use `ge` and `eq` on the number of copies in a compliant submission. The scenario's observed submission count has its own meaning and symbol when relevant.

## Offline semantic checks against reviewed source contracts

Call `bench.formula_semantics.check_semantics(public, formula, contract)` on a saved `FormulaReply` and an independent `SemanticContract`. Supply a cited single Boolean question target with explicit polarity, cited `RuleExpectation` records matched by rule ID, and any independently cited scenario observations to check. A rule expectation specifies its relation, applicability scope, and exceptions. Supply `symbols` for reviewed predicates absent from the saved declarations. When a saved candidate has independently recorded target metadata, pass it as `candidate_target` to compare its actor, action, object and decision level.

For a compound question, use `CompoundQuestionExpectation` with the cited `and` or `or` operator and a signed, cited target for each component. The checker evaluates the whole expression under one reviewed theory. An `and` question needs every component for a YES and can be refuted by one false component. An `or` question can be entailed by one true component. If a candidate query expresses components through their definitions, pass one reviewed rule ID per component in `query_definition_rule_ids`. Only a matched, unguarded equivalence over factual inputs can align that component. The whole query still has to match. Candidate target metadata describes a single question target.

When a question qualifies a Boolean decision by amount or duration, set its `QuestionExpectation.threshold` to a cited `QuantityThreshold`. Supply the numeric symbol, the measured quantity with its units, comparison and exact bound. The checker conjoins the affirmative decision and its comparison before applying the question polarity. This works on individual branches of a compound question. Across candidates, the selector matches the cited quantity, comparison and bound while allowing different local numeric symbols.

The checker compares the query and each reviewed assertion with the native solver over the declared sorts. Query and rule comparisons are independent of the scenario and other candidate rules, so a coincidental agreement under the current facts cannot hide a reversed requirement or an exception that was omitted. For a definition expressed directly in a query, supply its reviewed rule ID as `query_definition_rule_id`. The named rule must match a saved rule and define the affirmative question target by an unguarded equivalence over factual inputs. The comparison then uses that definition alone. Observation checks use the scenario premise. Findings under the contract question use the saved theory and premise. The result also reports query-only symbols, premise symbols disconnected from the contract query's rule component, and Boolean values whose compatibility differs between the two satisfiable question branches. A solver timeout yields an inconclusive comparison or an `UNKNOWN` finding.

The result also reports `reviewed_query_finding` from a second check using only equivalent reviewed policy assertions and reviewed observations established by the saved premise. It records the rule IDs and observation indices included. `reviewed_supports_saved_answer` requires a decisive result in the same direction under both theories, with each supplied contract expectation satisfied. This catches answers that depend on assumptions outside the reviewed subset even when every rule in the original proof has a literal citation.

When the reviewed query is open, `reviewed_conditionals` probes factual conditions, scopes and exceptions of the matching reviewed rules. Question targets, declared formula outputs and reviewed rule heads are excluded from those hypotheses. The checker evaluates the original condition and its negation against the reviewed subset. A result records the rule ID, hypothetical condition, and findings under each branch. It uses a normalized expression in the result only when the solver proves it equivalent over the declared inputs. It reports only feasible, determinate solver comparisons with different findings. These hypothetical checks leave the saved and reviewed premises intact.

Call `diagnose_reviewed_branches(public, formula, contract)` to inspect an open reviewed question. It independently verifies a satisfying assignment for each answer against the reviewed rules and observations. `differing_facts` lists question-connected factual symbols that differ in those two assignments. The values are examples. Use the solver findings in `reviewed_conditionals` to see what follows under a cited condition and its negation. When the witness checker cannot represent a value, the probe records its failure and retains the original semantic finding.

Use `check_same_fact_answers(public, formula, contract)` to test whether both answers can coexist under identical encoded facts. The solver checks two copies of the reviewed rules and observations, sharing the primitive fact symbols and allowing separate decision and derived values. The result records which symbols were shared. `possible` identifies the existence of a fact assignment that allows both answers. `impossible` means each feasible complete assignment to the shared facts permits at most one answer. The check keeps the current question open when its reviewed evidence leaves the facts unresolved.

When the review finds two or more plausible question readings, call `check_readings(public, formula, contracts)` with a separate cited contract for each distinct signed target. Each reading retains its own proof and diagnostics. The combined `reviewed_decision` is set only when every reviewed subset gives the same binary answer. To support the saved answer, the saved query must additionally match at least one of those readings and every reading's source expectations must pass. A nondecisive reviewed finding or opposite findings leave the combined decision unset. The supplied contracts define the scope of this check.

The independent review supplies the source meaning, rule-to-assertion mapping and scope. Exact citations bind that review to the public text. The checker produces diagnostics and leaves scoring, submission and capture untouched.

Pass independently grounded statements explicitly supplied by the question as `question_observations` to `check_semantics`. Each citation binds to the question and each assertion uses declared factual inputs independent of the saved and reviewed queries. `question_observation_findings` reports whether the saved premise already fixes a statement and what follows under that statement in both the saved theory and the reviewed subset. The reviewed result can stay open when a saved theoretical implication relies on an unreviewed rule or fact. The checker tests each statement separately and keeps the hypothetical findings outside the saved proof and source-review decision. For example, a question about filing during “the period we were dormant” can expose an omitted dormancy premise when its cited statement makes a reviewed filing rule decisive.

Use `diagnose_saved_query(formula)` to inspect the submitted rules, premise, and query directly. For an open query, it checks whether two models can disagree while sharing all non-output values, and whether they can disagree while sharing every value outside the query. A query is completely disconnected when all its references are absent from the rules and premise. In that case the diagnostic also lists any other Boolean outputs the submitted formula determines. A separate output can help locate a translation gap while the original query stays open.

For the same open query, `input_conditions` lists linked Boolean inputs whose true and false values are both feasible and yield different findings. The probe excludes declared outputs, the query's own symbols, and conditions already fixed by the saved rules and premise. A result such as `ENTAILED` when true and `OPEN` when false identifies a condition worth checking against the source. Each polarity is hypothetical. Use the separately cited source or question observation checks to verify a grounded statement.

`rule_conditions` applies the same test to complete antecedents of linked implication rules that use two or more input symbols. It reports the originating rule ID and the findings under the guard and its negation. This can surface a joint condition even when varying any one input leaves the question open. The check uses guards already present in the submission, including encoded exceptions, and evaluates them against the full saved theory.

`defined_rule_conditions` covers guards that use directly defined Boolean inputs to the rule. Each expanded symbol must be declared as derived and have an unconditional equivalence to a statement over primitive inputs. The diagnostic records the original guard, its defining rule IDs, and the resulting input symbols. It tests the expansion after proving equivalence against the full saved theory. For example, a cancellation guard can depend on registration and turnover even when the submitted rule names a defined threshold predicate.

Use `diagnose_saved_proof(formula)` for a submitted query that already has a binary finding. It removes each premise conjunct and each rule individually and checks the opposite answer under the remaining constraints. `sat` marks a dependency worth tracing to its source, `unsat` means the original answer still follows, and `unknown` records an inconclusive check. Duplicate assertions or alternative proofs can make each individual removal immaterial. The diagnostic reports proof sensitivity under the submitted formula and leaves source validation to the cited checks.

Use `minimize_saved_proof(formula)` to find one sufficient subset of a binary proof. It tries discarding premise conjuncts in order, followed by rules in order, and keeps each deletion that preserves the finding. The result records zero-based indices into the flattened premise, retained rule IDs, and both solver branches under the subset. `inclusion_minimal` means every retained assertion is individually necessary within that subset. The order can select different sufficient subsets when alternative proofs exist.

## Selection among reviewed formulas

Use `bench.formula_selection.select_reviewed_answer(public, candidates)` when independently reviewed contracts are available for saved candidates. Create a `ReviewedCandidate` for each saved formula with its own symbol bindings and the same reviewed question readings. The selector compares the actor, action, object, decision level, polarity, evidence and compound structure of each reading. Candidate-local symbol names may differ.

If a saved query expresses a target through its definition, record the independently reviewed rule IDs in that reading's `SemanticContract.query_definition_rule_ids`. The same field works for single and compound questions and for each alternative reading. The checker uses definitions from the contract or from explicit check arguments. Supply them through one of those inputs.

Only an answer preserved by a candidate's reviewed proof can be selected. Opposing decisive reviewed findings cause withholding. The result retains the candidate IDs and per-reading diagnostics. Each proof uses one candidate's formula and reviewed evidence. Freeze the reviewed contracts and case membership before any evaluation against labels.

For an archived cohort, pass case-keyed `ArchivedPair` and `BoundReview` records to `bench.reviewed_formula_replay.replay_reviewed_pairs`. Each pair stores the exact public input, request hash, capture and native state of each arm, and its admitted formula and recorded global answer when available. Bind the review to the pair's `app.translation.decision.fingerprint` and supply the contracts by arm ID.

The replay returns one record per case. It reports whether the pair had a saved binary, whether a review is missing or invalid, and what happened when the selector ran. On cases with a saved binary, review every admitted formula, including an arm that abstained. A reviewed proof from that arm can veto a competing answer. Promotion still requires a recorded global answer in the same direction from a supporting arm.

The archived qualification step recomputes the sealed decisions from their input pairs and reviews. It requires complete valid review coverage for all eligible arms and a provenance record bound to the sealed reviews. The provenance record identifies the source of the reviews and attests that they were prepared independently of the outcomes. The score step verifies the qualification and input hashes before opening the pinned benchmark labels. It retains the entire cohort in the denominator.

## Comparing independent formalization authors

Use `python -m bench.formal_model_ensemble prepare BASE_RUN V5_ARCHIVE NEW_RUN` with the frozen solver profile on the Python import path. The manifest enrolls all 106 public cases for Luna, Sol and Astra, pins each request and author setting, and shuffles the 318 slots. Authors receive the same public task, staging interface and reasoning setting in separate native turns.

Run `launch NEW_RUN REGISTRATION_SHA256` to collect first attempts. The runner binds an admitted submission to its observed session, model and effort. Run `freeze NEW_RUN REGISTRATION_SHA256` to import each author's formulas into separate copies of the same solver checkpoint. Only global binary decisions vote. Two matching votes select the majority answer. Use `score NEW_RUN REGISTRATION_SHA256 DECISION_SHA256 LABEL_CSV` after freezing all decisions.
