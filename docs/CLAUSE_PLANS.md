# Typed clause plans — 0.12.27

The full-assembly contract required models to reconstruct source roles,
governance, executable owners, guards and inventories in several places. Its
bounded repairs often disagreed with the catalog or missed governing bindings.
This protocol removes those duplicate choices, retaining source/target checks
and the existing proof kernel. English meaning remains a model proposal.

`app.translation.clause_plan_service` exposes `run_document`, `run_item` and
`run_live`. Source extraction keeps its complete `source-obligations-v1` request;
item planning/grounding use the separate `clause-plans-v1` protocol.

## Contract and compilation

The plan has an exact catalog hash, typed question goal, primitive predicates,
one meaning per source clause, optional complete-source absence account and an
alignment explanation. Models do not write routes, force, polarity, owner/guard
IDs, fact-card partitions or unit inventories.

| Meaning | Model supplies | Compiler derives |
| --- | --- | --- |
| decision | source clause ID, question target, factual antecedent | stable route, catalog force/polarity and governing bindings |
| condition | factual assertion and any necessary applicability scope | prerequisite/scope/exception bindings and inherited targets |
| definition | factual symbol and global equivalence expression | derived card, definition identity and expansion |
| exhaustive | source clause ID and target | source-graph alternatives, signed target and coverage owner |
| excluded | applicability boundary and explanation | source accounting without a rule |
| unsupported | specific cause, explanation and factual scope | named gap and bound source evidence |

Selecting a clause closes all transitive governors. An excluded governor cannot
silently disappear. A required missing meaning fails; code never invents an
English predicate from a graph edge. Operative antecedents have separately
checked generated bindings; the old model-written assembly schema gains no new
binding permission. The old source-role/facet and final inventory checks remain.

Only direct governors become independent route guards. Nested qualifiers must
appear explicitly in their parent's Boolean assertion or necessary applicability
scope; the compiler binds the matching subexpression and its exact evidence.
It never flattens an exemption from a necessary condition into an exception to
the whole grant. An omitted nested composition fails structural validation.

Necessary clauses with a decision subject become signed constraints, joining
every route for the same target. Source-scoped qualifiers remain route-local.
Explicit negatives produce negative heads. Discretion is not a definite grant.
Failed sufficient routes imply No only with source-exhaustive coverage or another
independently supported negative constraint. No implicit modality bridge is added.

Primitive predicates are separately observable factual symbols with source unit
IDs, subject/property/question, sort/unit and any temporal event/reference anchor.
Definitions are computed. Query symbols are outputs, never primitive observations
in this new protocol. Historical defaults retain their original behavior.
Numerical units and expression types remain checked by the kernel path.

Temporal antecedents require matching anchors on their primitive cards. Effects
cannot be promoted to eligibility prerequisites: unsupported effects have a
specific gap cause. Only acyclic global factual equivalences are supported;
scoped/one-way definitions require a supported formulation or an explicit gap.
`applies_when` scopes necessary constraints; a route qualifier must express its
complete factual scope in its assertion, avoiding an unstated implication.

`source_absence` must review every catalog clause ID and its applicability
disposition. One excerpt is insufficient, and selected executable meaning cannot
coexist with an absence claim. Valid catalog graphs, interpretations, exclusions
and predicate decompositions are not certificates of English fidelity.

## Finite algorithm

1. Extract one catalog per complete source request, or reuse one from a verified
   frozen parent only when the entire request is identical. Preserve original
   source attempts, including the one allowed source repair.
2. Request one fresh clause plan per question. Compile deterministically. After
   structural failure allow one `plan_repair`; preserve both attempts. Repeated
   invalid proposals or another failure terminate the item as an error.
3. Stop unconditional query gaps or absent executable source support before facts.
4. Reuse only an identical complete scenario request. Otherwise obtain primitive
   observations once. Empty vocabularies complete locally; unknowns stay unknown.
   There is no scenario repair loop.
5. Prove with the existing kernel. Freeze every cohort item before scoring reads
   evaluator annotations. Errors, abstentions and conditional outputs remain
   distinct and retain the full cohort denominator.

Goal diagnostics use owner `goal`. The new scenario schema accepts only
scenario-owned `missing_fact`, `ambiguous_observation`, `unsupported_semantics`;
`unresolved_reference` belongs to the goal phase. Prompts and runtime agree.

## Public contextual validator

Each new filling ZIP contains `VALIDATE.txt`. With the matching source release:

```bash
python bench/validate_clause_pack.py --archive /returned/filled.zip --report /outside/validation.json
```

It reads only that public ZIP. It checks membership, duplicate JSON keys, exact
canonical request/prompt/schema identity, envelopes and contextual compilation,
or primitive-only observation citations/types/owners. It needs no evaluator,
operator directory, network, model call or expected answer. Unique exact quote
alignment matches runtime behavior; raw replies remain unchanged. The bound is
512 MiB uncompressed and 8 MB per response.

Exit 0: all replies are filled and pass. Exit 1: unfilled/invalid replies. Exit 2:
malformed archive/request. Validation reports bind exact archive/receipt hashes;
they do not certify English meaning. Preserve and return the first generated
reply even if invalid; let the controller issue its one recorded repair. Do not
edit attempted replies in place or hide additional model generations as drafts.

Operator-bound validation adds the exported frontier and request authority:

```bash
python bench/plan_measurement.py --action validate --out /operator/run \
  --archive /returned/filled.zip --report /outside/bound-validation.json
```

It leaves the run unchanged. Import then preserves the raw ZIP/context report
and records submitted attempts, including schema-valid/contextually invalid
ones. Changed requests, extra members or replaced replies fail before admission.

## New runs and exact next commands

Standalone inputs have only `id`, `policy_text`, `question`, `scenario`:

```bash
python bench/source_decision.py --input public.json --out /new/run --action prepare
```

The default is `--protocol plans`. Choose `--protocol obligations` for historical
full assembly. Offline and live paths share the compiler. Changed protocol,
public input, answer mode or token cap require a new directory.

Create a new child from a completed parent and its exact source:

```bash
python bench/plan_measurement.py --action prepare --parent /frozen/run \
  --parent-source /exact/parent/source --out /new/run
python bench/plan_measurement.py --action export --out /new/run --archive /new/plans.zip
```

Verified matching catalog journals are copied intact and sealed as inputs; do
not refill accepted sources. Every cohort ID remains. Evaluator files are copied
opaquely outside filling packs. New clause plans are fresh dependencies, not
repairs or reuse of old assemblies. Old scenario receipts cannot be reused when
the new prompt/schema/card context changes their complete request identity.

Validate returned replies, import, advance, then export only actual dependencies:

```bash
python bench/plan_measurement.py --action import --out /new/run --archive /returned/plans-filled.zip
python bench/plan_measurement.py --action advance --out /new/run
python bench/plan_measurement.py --action export --out /new/run --archive /new/dependencies.zip
```

After all items are terminal, run `python bench/plan_measurement.py --action score
--out /new/run`. The frozen parent is never overwritten. This does not restart
the 285 legacy CAR/question/scenario JSONs. Generic controls establish compiler
behavior; dataset accuracy requires the completed new frozen measurement.
