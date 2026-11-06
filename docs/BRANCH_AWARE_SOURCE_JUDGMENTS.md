# Branch-aware source judgments

`bench/source_branch_judgment.py` is an additive source-reference layer for cases
where an observed quantity admits more than one threshold branch. It does not
change the committed v3 program-review contract, historical replies, comparison
scores or publication authority.

The contract separates two questions that a single applicability category can
conflate:

1. **Which factual branch holds?** A request explicitly registers the admitted
   threshold sides (`below35`, `atleast35`). One admitted side corresponds to an
   exact measurement; both sides represent a fact-uncertain measurement.
2. **What does the source license on each branch?** Every response contains
   exactly one record per admitted side. The record gives the source-supported
   route, its factor-only YES/NO answer, a `policy_scope` value of `licensed` or
   `unresolved`, an explanation and bound citation handles. An unresolved policy
   branch must preserve its source qualification.

The validator derives three statuses. `determined` requires every admitted branch
to have licensed source rationale and the same factor-only answer. The routes may
be different. `fact_undetermined` means every branch is source-licensed but the
branch answers differ. `source_unresolved` means at least one admitted branch has
unresolved source meaning; agreeing branch answers do not override that source
uncertainty. This keeps unknown case facts from being mislabeled as uncertain
policy meaning and prevents agreement pressure from resolving a genuine source
ambiguity.

Branch coverage is exact: missing, duplicate or foreign branches fail. Request and
citation-catalog hashes remain exact 64-character bindings, and every evidence ID
must belong to the request's catalog without duplication. The implementation uses
v3's public/target validation and citation catalog but has a separately versioned
protocol and response schema. It never constructs or authorizes a program.
Validation reconstructs the complete canonical request through v3, including
public-field restrictions, the sealed target and exact source citation spans.
Recomputing request/catalog hashes cannot admit fabricated spans, an invalid
target or extra public/operator fields. Construction and validation therefore use
the project's existing solver-backed review dependencies.

The offline controls in `tests/test_source_branch_judgment.py` cover the intended
boundary cases: two NO branches with different routes remain NO; mixed YES/NO
branches remain fact-undetermined; unresolved policy meaning stays unresolved;
missing/duplicate/foreign branches fail; one-branch exact measurements require
only that branch; shortened request hashes fail. A separate regression confirms
that the historical v3 exact-hash contract is unchanged. These are authored
fixtures, not a relabeling or repair of any historical study response.

A comparison experiment should still wait for a source with a clearly licensed
ordinary-rule boundary (or separately documented human interpretation) and for a
balanced registered set containing preservation, guard-error and measurement-error
controls. Equivalent symbol encodings are consistency checks, not independent
policies or source situations.
