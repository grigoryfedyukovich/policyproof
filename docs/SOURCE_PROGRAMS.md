# Shared executable source programs — 0.12.28

The completed 0.12.27 development experiment committed no Yes/No answers.
Most compiled plans stopped before observations: unsupported source meanings and
missing executable support dominated. Removing surplus primitive declarations
alone produced no additional scenario-ready item in the diagnostic control.
This release changes that boundary; it does not claim a measured accuracy gain.

## Three separate contracts

1. **Catalog:** one complete document, its clause roles, subjects and governance.
   The `source-obligations-v1` extraction request is unchanged. A verified exact
   parent request can supply its original accepted catalog and attempt journal.
2. **SourceProgram:** one executable interpretation of that complete catalog and
   source, independent of questions, scenarios and answer modes. Meanings cover
   every clause. Targets are derived from catalog subjects. Models supply factual
   antecedents, necessary assertions, global Boolean definitions, explicit
   exhaustive statements, context or precise unsupported meanings. Code owns
   targets, force/polarity, routes, bindings, inventories and observation cards.
3. **QuestionBinding:** a typed question goal plus one disposition for every
   derived source target. A target maps to a question symbol, has a cited
   actor/action/object/decision-level boundary, or has unresolved relevance.
   A binding cannot rewrite clauses, select individual alternatives, supply
   new predicates or change the program. All routes for a mapped target remain.

Models do not choose whether a necessary condition becomes a grant. Catalog
roles retain their force. Facts cannot grant normative decisions; procedures
cannot grant eligibility, approval or award. There is no new modal bridge or
implicit negative closure. Failing an open sufficient route does not imply No.

The new protocol is **`source-programs-v1`**. Use `--protocol programs` with the
standalone runner, or the dedicated `bench/program_measurement.py` controller.
Historical `plans`, `obligations`, construct, route and CAR contracts remain
explicitly available. The standalone default remains `plans` for existing run
compatibility while the replacement contract undergoes blind qualification.

## Diagnosed catalog conflicts

The retained-catalog audit found a contract trap: 1,168 of 1,263 procedure
clauses carry subjects outside application/permission; five descriptive facts
have non-factual subjects. Those procedures cannot all be compiled as decision
grants. This is not proof that every English clause or catalog entry is wrong:
145 have governance edges and can instead be conditions; 1,023 lack those edges.
The program request reports these conflicts together. It permits a procedure
to supply an explicit governing factual condition, preserving its role.

For a diagnosed procedure/fact conflict, the model may propose a **cited catalog
revision** of that clause's role, subject or edges within the source program.
Every original evidence unit must remain; IDs, source statements and original
attempts are immutable. The old and effective catalogs and the explanation are
recorded together. Unflagged clauses, including an ordinary necessary condition,
cannot be revised through this path. Revised catalogs pass the same role,
force/facet, complete source accounting and governance checks. A revision is an
English interpretation proposal, not an automatic promotion to a grant.

## Relevance and consistency

The query dependency ledger closes all mapped alternatives, negatives,
transitive governors and referenced definitions. Question symbols are separate
from source symbols. A binding must account for every source target once; an
identical claimed exclusion boundary fails. Reference context resolves question
referents only, never policy rules or scenario observations.

Primitive cards carry the bound question actor and the original source role,
with the exact source/question target mapping. The present propositional
vocabulary supports one instantiation of each shared actor/object role per
item. Conflicting mappings to several people or objects are diagnosed as
unsupported multi-instance queries; they require unresolved relevance and a
goal diagnostic. This prevents shared facts from being assigned to multiple
individuals. Explicit multi-instance expansion remains outside this release.

An unsupported meaning may declare `scope=catalog_targets` only when a source
subject or forward governance path establishes its affected targets. This is an
explicit model claim that the scope is complete. Its source units and all
affected targets are retained in the ledger. Only complete, definitely excluded
target scopes can leave the query's gap set. `scope=unknown`, incomplete scope,
and unresolved target relevance continue to block a definite answer. Scoping is
not a certificate that the English interpretation or catalog is correct.

**All supported executable rules remain in the formal theory.** The query slice
does not discard unrelated constraints or contradictions. Only observations
are narrowed. After definitions expand, code requests inputs used by query
supports/gap scopes and inputs of any target with both positive and negative
forcing supports. A one-polarity component admits an output assignment for
every input valuation because all guards are factual and heads are independent
single signed outputs. Components that could conflict retain their observations
even when unrelated to the question. The unchanged proof-support preflight may
already stop a potential source contradiction before observations.

The kernel still requires consistency and entailment, including consistency of
every factual completion within a released conditional branch. An observation
outside the computed request is rejected even if that symbol exists elsewhere
in the retained program. Unknown observations remain unknown.

## Structural preflight and finite repairs

The source ledger collects all established independent schema/role, complete
source/catalog binding, primitive evidence, subject, reference/type, temporal
anchor, nested Boolean composition, definition/governance-cycle and exhaustive
target/force conflicts. The binding ledger collects goal, complete program
binding, symbol collision, missing/duplicate target, citation, decision-level
and exclusion conflicts. Surplus primitive declarations are warnings; missing
executable inputs remain errors. Original proposals are never edited.

Each ledger says which checks completed and whether checked kernel lowering was
blocked by structural errors. After static checks pass, the existing checked
assembly/inventory/kernel path remains authoritative and can report a further
contract failure. These checks do not establish English fidelity or exhaustive
semantic defect detection.

| Owner | First request | Maximum repair requests |
| --- | --- | ---: |
| Source catalog | `source_obligations` | 1 `source_repair` |
| Shared source meaning | `source_program` | 1 `program_repair` per document |
| Question binding | `question_binding` | 1 `binding_repair` per item |
| Primitive observations | `scenario` | 0 |

The structural repair request includes the complete established diagnostic
ledger, rather than only the first known error. A repeated invalid proposal or
invalid single repair is terminal. Every submitted envelope, provider/model
claim, raw return archive and validation report is preserved. Offline model
names are self-reported. There are no hidden generation retries.

The execution order is catalog -> source meaning -> question binding -> close
dependencies -> compile/preflight -> necessary observations -> prove -> freeze
every cohort outcome -> score. A missing executable program has an explicit
`source_support_stop`. ERROR, completed ABSTAIN, CONDITIONAL, committed Yes/No,
and PENDING remain separate. A metadata change from ERROR to ABSTAIN is not a
TP/TN improvement.

## Qualify before the next corpus round

The new blind suite has **15 items across 9 documents**: sufficient grants,
explicit negatives, standalone necessities, discretion, application procedures,
positive/negative facts, nested exemptions and alternative routes. Its catalogs
are hand-authored control inputs. It measures the subsequent contracts, not
fresh catalog extraction. The procedure control includes a deliberately
misclassified eligibility subject, exercising the cited revision path. Expected outcomes and fixture replies never enter
public filling packs.

Prepare once, using a new directory:

```bash
python bench/program_qualification.py --action prepare --out /operator/qualification \
  --archive /public/source-program-controls.zip
```

The initial pack has nine independent **fresh source-program** tasks. These are
new dependencies, not refills of the failed cohort or repairs of old plans.
Return the entire pack with requests/prompts unchanged and actual filling model
metadata. Preserve the first reply even when invalid; the controller owns its
single repair. No private operator files or fixture code belong in a filling
session.

Validate, import and advance each returned wave:

```bash
python bench/validate_clause_pack.py --archive /returned/filled.zip --report /operator/public-validation.json
python bench/program_measurement.py --action validate --out /operator/qualification \
  --archive /returned/filled.zip --report /operator/bound-validation.json
python bench/program_measurement.py --action import --out /operator/qualification --archive /returned/filled.zip
python bench/program_measurement.py --action advance --out /operator/qualification
python bench/program_measurement.py --action export --out /operator/qualification --archive /public/next-dependencies.zip
```

Export only while the frontier contains pending tasks. Shared program repairs
come before dependent bindings; binding repairs precede observations. Empty
observation vocabularies complete locally. After every item is terminal:

```bash
python bench/program_qualification.py --action report --out /operator/qualification \
  --report /operator/qualification-report.json
```

Reporting refuses to read expectations before the decision freeze. Exit 0 means
all 15 expected outcome states match; exit 1 means the gate failed. Structural
fixture replay is labeled separately and is **not** a fresh model-quality
measurement. A blind gate failure requires common-cause analysis before more
corpus filling. Even a passing small gate does not establish corpus accuracy.

## Later corpus run and exact reuse

Only after blind qualification, create a child of the frozen 0.12.27 run with
its exact old source. Do not overwrite that checkpoint:

```bash
python bench/program_measurement.py --action prepare --parent /frozen/run \
  --parent-source /exact/0.12.27/source --out /new/program-run
python bench/program_measurement.py --action export --out /new/program-run \
  --archive /public/source-programs.zip
```

Matching catalogs and their original attempts are reused unchanged. Their old
terminal results remain provenance inputs; the new source-program dependency
gets a new result journal. Accepted programs can also be reused when the entire
program request is identical. Query bindings are fresh. Old scenario replies
are reused only if the complete new request is identical; other observations
are fresh dependencies. This does not restart all 285 legacy CAR JSONs.

Use `program_measurement.py --action score` only for a completed corpus run with
sealed official annotations. Its unchanged scoring controller freezes all
outcomes before consulting annotations and retains the original track
denominators. Public validation and filling need no evaluator data or network.

## Implementation boundaries

`source_program_models.py`, `source_program_compiler.py` and
`source_program_service.py` implement the new contracts. The existing typed
clause compiler, bounded item executor, public ZIP validator and shared frozen
measurement controller are reused through explicit hooks. Their historical
defaults remain intact. The only permissive primitive option is explicit for
the new compiler; old clause plans retain exact-partition validation. An
explicit new-protocol option also permits source procedures to act as factual
governors; historical clause-plan role rules remain unchanged. A content-bound
compiler cache shares deterministic source compilation across questions without
caching model calls or repairing attempts. Fresh processes verify it again.

No evaluator item ID, expected label, lexical case patch or answer lookup enters
translation. Dependencies and solver semantics are unchanged. Code ZIPs contain
root `msg.txt`, `rem.txt` and the two-column commit ledger. Filling packs, operator
checkpoints, raw attempts and scoring evidence stay outside Git.
