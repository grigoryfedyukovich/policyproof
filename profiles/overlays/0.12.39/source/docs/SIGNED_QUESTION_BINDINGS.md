# Signed question bindings — 0.12.39

Compile an explicit question target instead of selecting a related source
output. Reuse a policy's inherited source program. Represent question polarity,
source aliases, comparisons and scope separately, run usable formulas, then use
SAT disagreement evidence to focus one bounded refinement.

The completed 0.12.38 sequence is retained: on the same 106 unconditional items,
first 20 correct/10 wrong, R1 25/12, R2 12/4, R3 26/12. R3 answers 38 items versus
September's 26, but its ratio 2.17 falls below September's 5.50. Detached queries
drop from 189 to 12 while wrong/opposite targets remain. The new method is
implemented and tested; its performance is **unmeasured** until actual replies
return. It is not a promoted default.

## Reply and compilation

Return `QuestionBindingReply`, one policy reply covering all requested cases.
There is no CAR, FormulaReply or SharedProgramReply wrapper.

Shared fields are `added_declarations`, `added_rules`,
`inherited_numeric_units`, `interpretation`, `uncertainties`. Additions may
construct precise source predicates, typed terms, definitions and missing
routes. They cannot replace/redeclare inherited symbols, remove inherited
rules or copy individual case observations into the shared theory.

Each case has `id`, `intent`, `atoms`, `comparisons`, `observations`,
`disposition`, `explanation`, `uncertainties`:

- `intent.statement` states the exact proposition a YES would affirm.
- `intent.target` is a tree of `atom`, `compare`, `all`, `any`, `if`. Every node
  requires an explicit `sign=positive|negative`. Atom/comparison IDs refer to
  independently represented intent entries, rather than source symbol IDs.
- An atom has a positive `Meaning`: actor, action, object, modality, stage,
  time and scope. The corresponding source binding names a Boolean symbol,
  its `symbol_sign`, its positive meaning, evidence and a concrete explanation.
- A comparison has its actual relation (`eq/ne/lt/le/gt/ge`), domain
  (`truth/quantity/entity`), unit/domain name, and both semantic operands. Its
  binding supplies two typed source expressions. A Boolean OR cannot replace
  a pair of entity terms in an identity comparison.
- Observations keep exact evidence tagged `question` or `scenario`. Unknown
  facts remain free. Observed decisions/unexplained eligibility bundles are
  flagged, not treated as a source-faithfulness certificate.

For example, source symbol `no_levy` is true when no levy is owed. A positive
question “Does the member owe a levy?” uses positive question sign and negative
source alias sign; the compiler produces `NOT no_levy`. A negative question
over the same positive debt proposition independently negates that expression.
The implementation does not infer signs from identifier prefixes or keywords.

Meaning slots expose differences between the independently represented intent
and binding. Within one model reply these are not authenticated independent
model judgments. Matching slots or formal equivalence cannot certify English
meaning. In particular, obligation/permission/prohibition are distinct; no
implicit modal closure or not-banned-to-permitted axiom is added.

## Quantities and nominal identities

New numeric declarations require units. Comparisons reject mixed dimensions
even when SMT sorts match, and check exact numeric boundary operators. Numeric
literals inherit the comparison's stated unit; dimensional source terms need
their own matching unit. Arithmetic on nominal identity terms is rejected.

For an identity comparison, declare Int source terms with units such as
`entity:authority` and use intent domain `entity`, unit `authority`. Source
rules may define two authority terms using consistent finite integer codes.
The same entity needs the same code. Distinct codes are a fallible, explicit
source interpretation; different spellings do not prove different identities.
“Same procedure?” must compare procedure meanings, not merely authority names.
Entity terms permit equality/inequality, never numeric ordering or arithmetic.

## SAT before metadata and the inherited-query comparison

Inherited formulas execute first. Each usable new binding compiles to the
existing expression language and executes through global/query-component SAT
diagnostics. Exact citations, meaning-slot differences and full reply-schema
status are checked after execution; they do not veto usable formulas. Missing
executable signs, symbols, operands or incompatible units remain real errors.
An unusable case does not prevent sibling cases from running. Missing/duplicate
case IDs are explicit errors; unknown extra IDs never enlarge the cohort.

For each executable candidate, check whether its Q equals the private inherited
Q under the **new** T/P. Report equivalent, always-disagree, can-disagree,
inconsistent-context or unknown/unexecutable. Disagreement witnesses disclose
both Q values and are independently evaluated. Inconsistency is never reported
as proven equivalence. Neither Q is an automatic winner. This formal comparison
does not implement natural-language entailment.

An explicit `disposition=abstain` withholds after SAT and retains the underlying
computed result. Conditional targets with an impossible antecedent are flagged
for vacuity. Warnings do not add a document-wide approval phase.

The primary measured view contains compiled targets only. A separately frozen
`execution_fallback` view may reuse inherited SAT after an unexecutable new
binding. It never overrides an explicit abstention or an executable OPEN query.
Fallback reuse is marked; it is not counted as a successful new binding.

## A new method with a declared, bounded comparison

Preparation requires a completed shared-program parent at its original cap,
verified by its exact saved implementation. The delivered parent is complete
3/3 after 912 fresh-sequence first replies. Snapshot all parent files, preserve
actual old stages and bind the exact public texts, source programs, inherited
formulas and registered September baseline.

The new definition explicitly registers a **different method** on already-
exposed adaptive development data: method stage 0 is its first signed-binding
check, followed by at most **one** method refinement. It neither extends nor
resets the old 3/3 budget. It is not fresh policy generation or held out.
Reports retain the old first/R1/R2/R3 measurements separately from the new
method's first/refinement checks and disclose cumulative reply counts.

Initial requests contain full public text and inherited source declarations/
rules, but no old case queries, premises, predictions, annotations or scores.
The old queries are compared privately after first execution. A refinement
request may include the previous signed reply, SAT models/cores, meaning
differences and inherited query for interpreting the disagreement. It still
contains no evaluator labels. It asks for exact polarity/target/operand/guard
repairs rather than deleting rules or selecting a gold-matching answer.

Every policy reply must return before freezing the entire cohort. Both compiled
and fallback views freeze before evaluator access. The same 106 unconditional
items are Boolean-scored; 37 conditional and 142 other items remain separate.
Report all six transition directions, errors, TP/TN/FP/FN, abstentions, coverage,
selective accuracy and correct/wrong ratio at each actual check. The numerical
comparison remains more than 26 answers AND ratio above 5.5, with no automatic
promotion. Refinement improvement is measured, never assumed.

## First replies and interruption recovery

Keep the original returned ZIP, all response bytes/member hashes and actual
self-reported provider/model/settings. A malformed body with metadata is a
recorded first reply. Only a completely blank registered envelope is unfilled.
The entire archive and every envelope are checked before any intake writes.
Nonresponse membership and bytes, including `msg.txt`, stay protected.

First receipts bind the original archive, member hash and envelope in one
immutable record. A crash before the atomic state commit recovers those same
receipts, never replaces them. Partial SAT processing resumes from immutable
first results. Load/score verify original archives, requests, caches, source
snapshots, stage sequences and all freezes. No next pack is auto-exported.

## Commands

Prepare once using an unchanged saved predecessor checkout:

```bash
python bench/question_binding_measurement.py --action prepare \
  --parent /private/shared-program-run \
  --parent-code /saved/0.12.38/policyproof-main \
  --out /private/signed-target-run
python bench/question_binding_measurement.py --action export \
  --out /private/signed-target-run --archive /public/signed-targets.zip
```

The delivered checkpoint is already prepared/exported. Do not prepare another
run or export a duplicate initial pack. Return its filled first ZIP, then:

```bash
python bench/question_binding_measurement.py --action import \
  --out /private/signed-target-run --archive /returned/filled.zip
python bench/question_binding_measurement.py --action advance \
  --out /private/signed-target-run
python bench/question_binding_measurement.py --action verify \
  --out /private/signed-target-run
python bench/question_binding_score.py --run /private/signed-target-run \
  --annotations /private/official-annotations.json \
  --report /private/signed-first-measured.json \
  --markdown /private/signed-first-measured.md
```

Only after the first whole-cohort result is measured/reviewed, an explicit
`export` can issue the one registered refinement. Return a complete new
QuestionBindingReply, including all additive definitions and all case bindings;
copy retained entries instead of omitting them. Repeat import/advance/verify/
score using new output names. No second refinement or automatic restart exists.

Code is a scoped overlay on 0.12.38. The existing solver/compiler/workflow files
are unchanged. Apply/commit only the CODE ZIP; public filling packs and private
evidence are not repository overlays. Preserve old first replies without refill.
