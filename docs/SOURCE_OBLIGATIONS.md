# Source obligations before route assembly — 0.12.26

This is the retained `source-obligations-v1` assembly protocol. Since 0.12.27,
new standalone runs default to [typed clause plans](CLAUSE_PLANS.md), reusing the
unchanged source-catalog contract and generating binding structure in code.
Select this historical path explicitly with `--protocol obligations`.

The completed 0.12.25 review did not increase correct binary commitments or
eliminate either false positive. Of its 84 abstentions, 80 stopped before
grounding. Its source-unit accounting could approve a candidate while excluding
governing restrictions because they did not independently answer the question.
These observations motivate a new extraction/assembly algorithm. They are not
case-specific runtime rules, and this release has no new dataset accuracy result.

## Source first, then question, then observations

`app.translation.obligation_service` supplies the shared pure controllers used
by the public API, standalone CLI and measurement runner.

1. `run_document(policy_text, take)` requests one `source_obligations` catalog.
   The request contains only the complete source string, exact original source
   units and heading structure. It contains no question, candidate, scenario,
   previous solver answer or evaluator reference. Each clause records a role,
   source-unit IDs, its complete meaning and, for operative clauses, the source's
   actor/action/object/decision facet. Qualifier-to-clause `governs` edges join
   scope, necessary conditions, exceptions, time and definitions across sections.
2. The extractor accounts for every original unit. Clauses can share a unit;
   separate predicates and their grant must not be hidden in one undifferentiated
   label. Unknown IDs, duplicate identities and invalid links fail validation.
   One `source_repair` is allowed for an invalid catalog. An identical invalid
   repair or another failure terminates that document and remains in every
   affected item's denominator. Catalog validation is structural, not an English
   semantic certificate.
3. `run_item(public, catalog, take)` requests a fresh `assembly`. It contains the
   original question, its reference context and the independently extracted
   catalog, with no previous candidate to endorse. The assembly returns a
   question contract, executable constructs and one applicability account per
   catalog clause. It must preserve what the user actually asks: applying,
   possibility, eligibility, approval, award, permission, obligation or fact.
   Reference context is not an observation or a source rule.
4. Selecting a clause requires the transitive closure of its governing clauses.
   Each governor must bind an actual guard, shared necessary constraint, used
   definition, explicit exhaustive coverage or a query-relevant gap affecting
   that construct. A qualifier attached only to an unrelated target does not
   satisfy the obligation. Excluding it as not independently decisive also
   fails. Source force and decision-facet checks prohibit turning discretion
   into a sufficient grant, a fact into a normative grant, or a procedure into
   eligibility/approval/payment. No implicit modality bridge is added.
5. Model bindings name only owners and guard condition IDs. The compiler derives
   their relation kinds and every exact citation/unit intersection from the
   actual constructs. It then invokes the existing construct compiler, including
   primitive/derived fact partition, heading scope, acyclic global definitions,
   factual-only guards and all citation checks. Applicability and representability
   are independent: an applicable clause can bind an explicit gap without a
   conflicting model-written inventory row. One `assembly_repair` can correct
   an invalid proposal; no further semantic-review loop is introduced.
6. An unconditional query gap stops before grounding. Source support preflight
   also precedes grounding. Otherwise only primitive cards reach the scenario
   grounder. A complete matching parent request can reuse its original receipt;
   changed cards/questions/types require a new scenario task. An empty vocabulary
   produces an explicitly deterministic empty receipt, without an LLM call.
7. The existing kernel proves the result. Unknown factual guards remain residual
   conditions; there is no scenario rewrite. A negative answer needs explicit
   negative support, a violated necessary constraint, or source-certified
   exhaustive alternatives. Missing an affirmative grant is not No.

The source relationship graph is a model proposal. Formal closure checks cannot
discover a link the extractor omitted or prove an exclusion/AST faithful to
English. Finite reachability handles shared or cyclic clause relationships;
existing factual definition cycles remain invalid. These are different graphs.

## Bounds and ownership

Each document consumes at most an extraction and one structural repair. Each
item consumes at most an assembly, one structural repair and one nonempty
grounding response. No-op repairs stop. Provider/transport failures are terminal;
an accepted structured proposal with a consistency defect can use its owner's
single repair. Model calls are never selected using an annotation or agreement
with a previous answer.

The benchmark indexes documents by the complete extraction request: source,
protocol, prompt and schema. A document is extracted once for all its questions.
The live API accepts a shared `source_cache` with the same complete identity
check. Unchanged English text under a changed extraction contract is a different
request. Parent scenario reuse also requires full frame equality. Receipts keep
their actual provider/model; deterministic steps are not attributed to a model.

## Standalone use

Select the historical obligation protocol explicitly:

```bash
python bench/source_decision.py --protocol obligations --input public.json --out /new/run --action prepare
```

Input is an object or list with only `id`, `policy_text`, `question`, `scenario`.
Preparation writes the shared document journal and prints the path of a filling
ZIP containing the current independent tasks. Fill its `response.json` files,
preserve requests/prompts, record actual filling model/provider, and return it:

```bash
python bench/source_decision.py --protocol obligations --input public.json --out /new/run \
  --action consume --archive returned.zip
```

This advances the finite dependency graph and emits only actual new tasks.
Repeat for a returned dependency ZIP; when pending_tasks is zero, the standalone
run is complete. It has no evaluator annotations and cannot produce a benchmark
score. `--action live` uses the configured provider and the same controllers.
Caller answer mode, token bound and public input are fixed for a run; changed
values require a new directory. Explicit `constructs-reviewed`, `constructs`,
`routes` and `legacy` modes retain their earlier implementations and contracts.

## Separate measured child

Keep the frozen parent and its exact source. The new runner verifies that parent
with its own implementation in a separate process, copies evaluation bytes
opaquely and seals the full parent inventory. Cohort IDs and both evaluation
tracks remain unchanged. Source catalog/assembly tasks receive no labels,
annotation conditions or previous proof outcomes.

```bash
python bench/obligation_measurement.py --action prepare \
  --parent /frozen/run --parent-source /exact/old/source --out /new/obligations
python bench/obligation_measurement.py --action export \
  --out /new/obligations --archive /new/source-tasks.zip
```

The current 143-item cohort has 52 distinct policy texts, so its first frontier
is **52 new source catalogs**, not another set of 285 CAR refills. On return:

```bash
python bench/obligation_measurement.py --action import \
  --out /new/obligations --archive /returned/source-tasks-filled.zip
python bench/obligation_measurement.py --action advance --out /new/obligations
python bench/obligation_measurement.py --action export \
  --out /new/obligations --archive /new/dependent-tasks.zip
```

Import validates the whole archive before writing an attempt. Raw return ZIPs,
first responses, request frames and admission hashes remain intact. A failed
shared document affects all its dependent items but consumes one shared attempt,
not one hidden model call per question. Generation provenance counts document
and item journals separately, with reused/deterministic receipts distinguished.

Only when every item is terminal does the controller freeze item journals,
document journals and raw returns before reading annotations:

```bash
python bench/obligation_measurement.py --action score --out /new/obligations
```

Scoring uses the existing shared metric implementation: 106 unconditional items
for TP/TN/FP/FN, 37 conditional/multiple-branch items for answer-and-condition
metrics. Errors, abstentions and conditional outputs remain distinct. The old
first-pass/reviewed harnesses cannot mutate the new child. The completed 0.12.25
run stays frozen and unchanged; no score improvement is inferred from structural
acceptance, tests, fewer requests, or source-gap stops.

## Validation

`tests/test_source_obligations.py` exercises governing closure, omitted guards,
unrelated targets, source force/facets, explicit gaps, exact dependent reuse,
empty vocabularies and an independent partial-observation truth table across
three action domains. `tests/test_obligation_measurement.py` covers shared-source
frontiers, private-reference isolation, atomic intake, bounded failures, unchanged
parents, freezing, scoring and the default CLI. The existing compiler/kernel
controls remain part of the full suite.
