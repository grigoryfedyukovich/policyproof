# Source-first decisions (0.12.17, source-decision-v2)

This document describes the historical Boolean protocol. Since 0.12.19, the
standalone runner defaults to [typed routes and conditional answers](ROUTED_DECISIONS.md).
Pass `--protocol legacy` explicitly for the commands and response schemas below.
Keep old experiment checkpoints bound to their exact saved source and receipts.

The legacy pipeline asks a question translator to select an existing CAR output.
When extraction omits a status or eligibility proposition, the question has no
target and the solver cannot answer it. This opt-in path removes that dependency.
It is implemented outside the legacy benchmark monolith and reuses the existing
PolicyDSL compiler, consistency checks, entailment/refutation and proof evidence.

## Algorithm and ownership

1. **Goal:** give the model the full policy, question and scenario context, without
   labels. Use scenario context only to resolve question references and record
   the exact mention and contextual evidence in `bindings`. Define the requested Boolean proposition, its actor/object, kind and
   exact question evidence. Its vocabulary may contain a new descriptive status
   or eligibility head. Preserve composite questions and material ambiguity.
   Missing ages/durations are factual prerequisites, not a defect in a question
   that need not repeat its scenario. No observations or answer are emitted here.
2. **Policy:** give the model the full policy and projected fixed goal, without scenario or
   labels. Reconstruct governing headings, definitions, lists and exceptions.
   Propose the rules and additional factual vocabulary needed for this goal.
   Unresolved governing passages become cited gaps; unrelated passages need not
   become query blockers.
   The projection excludes reference-binding quotes and upstream diagnostics.
   Every emitted gap is potentially governing. An optional `applies_when` must
   use only factual symbols and have exact `scope_evidence`; it is excluded only
   when scenario observations alone prove its scope false. Policy rules cannot
   exclude their own unsupported scope.
3. **Scenario:** give the model the scenario and declared vocabulary, without
   policy rules or labels. Translate stated facts and explain textual inferences.
   Missing information stays unknown. Scenario translation cannot directly
   assert eligibility, permission or obligation conclusions.
4. Validate the whole response and its references, types, units and citations.
   Preserve valid supplied offsets; otherwise locate a unique verbatim quote
   deterministically. Absent/ambiguous quotes and invalid schemas fail validation.
   A live phase receives at most **one validation repair**, containing its original
   input, prior response and error. It receives no gold or desired answer.
5. Compile `condition => head` for sufficient rules, `head => condition` for
   necessary rules and both directions for explicit equivalence. Heads are signed
   Boolean symbols. Exceptions must remain explicit in conditions.
6. Verify consistency and then entailment/refutation. Release `yes` for VALID and
   `no` for INVALID only when no unresolved semantic issue or active gap remains.
   New proposals must leave the historical `issues` list empty and instead use
   typed `diagnostics`: `missing_fact`, `unresolved_reference`,
   `unsupported_semantics` or `ambiguous_observation`, with their phase owner.
   A `missing_fact` must name factual symbols; it leaves their truth unknown and
   cannot veto an independent proof. Historical string issues remain blocking.
   Other findings abstain. Stop on underdetermination; do not cycle CAR rewrites
   until a preferred label appears. A changed goal invalidates downstream policy
   and scenario requests; changed policy vocabulary invalidates scenario requests.

First-pass provider/schema failures stop rather than entering a semantic-repair loop. A
transport/schema failure with no parseable response cannot use the citation/type
repair step. Provider adapters retain their own bounded transport retry settings.

The optional [source refinement adapter](SOURCE_REFINEMENT.md) uses the existing
finite controller after an initial generation. It records owners, staged
dependency rebuilds, atomic promotion and explicit stops. It accepts no labels.
`query_coverage` reports unconnected targets; it never creates a rule or alias.

## Supported meanings

| Kind / relation | Meaning |
|---|---|
| fact | Description, classification or source-defined status |
| eligibility | Qualification for the stated benefit/process, scoped to the question |
| permission | The specified actor may perform the specified act |
| obligation | The specified actor must perform the specified act |
| negative permission | Prohibition of that act |
| negative obligation | Absence of the stated duty |
| necessary condition | A failed requirement can refute the head; satisfying it alone does not grant it |

There is no automatic duty-to-permission, eligibility-to-permission or
not-required-to-prohibited bridge. Rule heads, actors, objects and causal scope
are proposed explicitly. No source/item-specific production branches are used.

Numeric facts use Int/Real and explicit units. Different units cannot be compared
or added, and multiplication is restricted to a literal scalar times an
expression. Numeric literals in comparisons use the adjacent field's unit.
Automatic calendar arithmetic, currency conversion, unbounded quantification and
general event/causal inference are outside this path. Boolean questions are the
supported interface; a non-Boolean question needs a blocking translation issue.

The result includes `decision_text`: the exact interpretation that was checked.
For example, availability of an application channel does not assert approval of
the application; permission to request cancellation does not assert that
cancellation is already effective. Return this interpretation with the answer.

## Live use

Use the repository's existing configured structured-output provider. For example,
with OpenAI credentials and an actual model identifier already set:

```bash
export POLICYPROOF_LLM_PROVIDER=openai
python bench/source_decision.py --base /path/to/ConditionalQA/v1_0 \
  --split dev --item dev-12 --out /path/to/new-run --action live
```

`OPENAI_API_KEY` and `OPENAI_MODEL` are read by the existing provider configuration.
Existing Gemini/Ollama settings are also supported. The runner records the model
reported by the provider, response identifiers, usage, validation attempts and
any exact-quote alignment. It refuses an existing live output directory.

Repeat `--item` for a fixed cohort. Omitting it processes all supplied items;
the current path is intended for Boolean questions. Source-first output does not
replace legacy CAR/scenario/question files or change legacy answer gates.

Generic inputs can instead be one JSON object or a list with `id`, `policy_text`,
`question`, `scenario`. The model input contract forbids answer/label fields:

```bash
python bench/source_decision.py --input public-inputs.json \
  --out /path/to/new-run --action live
```

The ConditionalQA loader projects only those four fields; translation does not
receive benchmark answers. This separation does not make previously inspected
development examples unseen.

## Offline use

`--action prepare` emits the next request for each item. A response file is named
`goal.response.json`, `policy.response.json` or `scenario.response.json` and has:

```json
{
  "request_sha256": "the hash from the corresponding request",
  "model": "the actual filling model",
  "provider": "the actual filling interface",
  "settings": "actual settings, or not recorded",
  "response": {}
}
```

`response` must satisfy the schema included in that request. Run prepare after
each filled phase to emit the next dependency-bound request. `--action consume`
replays completed packs and performs no model calls. Stale inputs, prompts,
schemas or responses are rejected; use a new run directory after changes.
Existing legacy CAR fills cannot be relabelled as source-first fills.

## Measured development result

The preselected cohort contains 30 distinct policies: six factual questions,
six obligations, six eligibility questions and twelve other permissions based on
the legacy question classification. Selection used a fixed SHA256 order within
strata, not the labels' polarity. Some newly interpreted kinds differ from those
legacy classifications. All translations were frozen before scoring them.

| Pipeline / generation | TP | TN | FP | FN | Abstain | Coverage |
|---|---:|---:|---:|---:|---:|---:|
| 0.12.14, frozen legacy fills | 1 | 0 | 0 | 0 | 29 | 3.33% |
| Source-first, interactive development fills | 9 | 5 | 0 | 0 | 16 | 46.67% |

The 60 legacy runs reproduced both archived modes. The new path performs one
classical verification per item and has no normal-case default assumptions; its
result is compared separately with both legacy baselines. These are not two
independent new-path measurements.

The current interactive assistant generated and reviewed these new proposals;
there was no configured external model API. It had prior project context and
inspected the public scenario/policy material. Consequently this is **adaptive
development feasibility evidence**, not a blinded staged extraction experiment,
an independent accuracy estimate or an architecture-only ablation. Generation,
schema and architecture all changed. Exact serving model/settings were not
exposed and are recorded accordingly. No gain is claimed on all 285 items.

The additional 30-case offline comparison under frozen 0.12.16 is now complete:
both paths returned 30 abstentions, zero committed answers and zero errors.
There were five conclusive source findings (four INVALID, one VALID), all blocked.
The offline fills had differing recorded settings and unverified session history.
This result failed to reproduce the interactive gain. It remains separate from
the interactive pilot and from the 285-item benchmark.

Version 0.12.17 changes the goal input and issue contract. It requires new bound
requests; it cannot resume a frozen 0.12.16 experiment. No 0.12.17 accuracy result
is claimed. Next implementing task: consume the isolated repair frontier,
rebuild affected dependencies, and report a separate adaptive measurement and
source review before another 285-item rebuild.
