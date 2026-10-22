# PolicyProof translation repair: 0.12.6–0.12.7

Historical release report. The current continuation and source-alignment results
are in [the 0.12.8 report](../source_alignment/VALIDATION.md); its run instructions
supersede the small-cohort recommendation below.

Date: 2026-10-22. Base: the delivered 0.12.5 source-preserving front-end pilot.

## Delivery chain

| ZIP | Contents | Commit message |
|---|---|---|
| policyproof-0.12.6-target-status.zip | Typed target states, placeholder short-circuit, truthful question-only refinement context, citation preflight v2 | Separate unresolved targets from logical verifier findings |
| policyproof-0.12.7-source-bound-conditions.zip | Cumulative; source-bound condition reuse, deterministic expansion, complete refinement persistence, tests, example and runbook | Reuse source-bound Boolean conditions without changing rule direction |

Use **0.12.7** for the complete implementation. Both ZIPs are complete repository
snapshots with root `msg.txt`, `rem.txt` and tracking CSV. There are no removals or
renames. No original filled JSON or result archive was repaired in place.

## Implemented behavior

An unmatched literal Boolean now produces `NO_TARGET`, or
`UNSUPPORTED_QUESTION_FORM` when the translator classified it OTHER. It stops
before Claim construction and Phase 3, with a completed ABSTAIN and no logical
finding. Explicitly matched constants retain their logical semantics. Meaningful
typed candidates rejected by translation audits remain `DIAGNOSTIC_ONLY` and
reach the verifier under the existing release gates. Logs, trace JSON, manifests,
experiment records and summaries carry target status separately from findings.

Question-only refinement can still be issued for a missing binary target when
there is positive candidate evidence or unresolved ambiguity. Its prompt states
that no solver ran. Unsupported open forms stop. The existing six-total and
two-per-owner request limits, source-bound validation and semantic-cycle checks
remain in force. Gold stays outside classification, refinement and acceptance.

Citation preflight v2 keeps missing/nonverbatim quotes and invalid bindings as
errors. Unaccounted modal-cue text is a classified review warning, with
`semantic_omission_established=false`; it can indicate incomplete citation
metadata rather than a missing norm. Schema failures still stop strict advance.
`source_review_required` and `semantic_fidelity_certified=false` prevent a clean
citation count from being presented as a semantic certificate. Runtime answer
gates were not loosened.

The new optional CAR `scope_definitions` field declares a reusable Boolean
condition, its direction, exact governing source evidence and explicit child
members. Atoms reference it with `scope_refs` and exact `source_evidence`.
Parents are explicit; no scope relationship is inferred from proximity.

For local condition A, reused condition S and modal outcome M, expansion gives
`(A AND S) -> M` for enables, and `M -> (A AND S)` for necessary. A reference must
match the rule's declared direction. There is no inferred converse, eligibility
fact, synonym equivalence or unstated scenario fact. Existing guards, exceptions,
actors and modality distinctions remain separate. Direct enables/necessary
action rules are supported; unbound discourse-tree references are rejected.

All references are checked before composition. Bad IDs, duplicates, cycles,
excessive nesting, incorrect Unicode offsets, reversed source order, unbound
members and direction changes reject the generation. Repeated text is bound to
the specified occurrence. Scoped input cannot silently fall through partial
atom salvage. Refinement fingerprints include definitions, and a definition-only
change survives preview/application and forces dependent translations to be
rebuilt. Legacy inline scope metadata retains its original behavior.

## Validation results

| Check | Result |
|---|---|
| 0.12.6 complete suite | 1,566 passed; 2 optional skips |
| 0.12.7 complete suite | **1,609 passed; 2 optional skips** |
| New scope checks | 43 passed, including actual CLI rebuild/refinement workflows |
| Clean extracted final ZIP | 77 targeted translation/refinement tests passed |
| Scoped Ruff and Python compilation | Passed |
| Historical source/proof replay | 6 reports, 26 reviewed obligations, 13 anchors; zero certifications/releases |
| Frozen branch challenge | 5 conditions checked; zero certifications |
| Captured frozen-input executions | **579 completed; zero unexpected score/verdict/finding changes; zero process errors** |
| Original frozen input hashes | All **1,995 unchanged** |
| Compiler/verifier/DSL implementation bytes | All 19 Python files unchanged from 0.12.5 |

The optional skips require an external prompt-leak corpus and an optional real
semantic-sensitivity cohort. They are not counted as passes. The full 0.12.7
suite took 57.19 seconds while the independent replay also ran. Validation used
Python 3.12.14, Pydantic 2.14.0 and Z3 4.16.0. A missing pytest installation was
resolved by installing the repository's dev dependencies; `socksio` supplies the
host proxy dependency. No repository workaround was added for that environment.

The 43 scope checks include unrelated access, employment, licensing and service
actions; positive, negative and unknown facts; conjunction/disjunction; necessary
versus sufficient conditions; explicit prohibition; exceptions; distinct actors;
nested scopes; repeated source text; Unicode/CRLF offsets; invalid references;
coercion; source immutability; and a real definition-only refinement that removes
an unjustified commitment after dependent fills are rebuilt.

## Frozen replay outcomes

These are executions on **unchanged filled JSONs**, not new model generations.
The 285-item public corpus was reconstructed previously from normalized frozen
prompts because the original corpus JSON is absent. This is diagnostic development
replay, not original-corpus byte verification, held-out evaluation or a live
secondary-audited run. Each result was parsed from captured subprocess output;
nonzero exits and missing final verdicts cannot count as abstentions.

| Cohort | Executions | Scores | Reached verifier |
|---|---:|---|---:|
| Baseline, classical | 285 | TP 4, FP 1, ABSTAIN 280 | 41 |
| Baseline, normal-case | 285 | TP 4, FP 1, ABSTAIN 280 | 41 |
| Submitted scored pilot, classical | 9 | ABSTAIN 9 | 3 |

Both baseline modes still have the same 143-item binary result: TP 4, TN 0, FP 1,
FN 0 and ABSTAIN 138. The all-item ABSTAIN count includes non-binary tasks.
Each baseline mode now reports 122 NO_TARGET, 122 UNSUPPORTED_QUESTION_FORM,
39 MATCHED and 2 DIAGNOSTIC_ONLY states. The 244 placeholders skip verification
instead of reporting vacuous logical findings. Other findings remain unchanged.

The pilot now reports two NO_TARGET, four UNSUPPORTED_QUESTION_FORM, two MATCHED
and one DIAGNOSTIC_ONLY state. Its six placeholders skip the verifier. The two
matched targets remain open, and the rejected meaningful target still produces
diagnostic evidence behind the release gates. None becomes an answer.

## Preflight recheck

Strict advance was rerun on copies of the three stopped CAR packs:

| Item | Exit | New behavior |
|---|---:|---|
| dev-133 | 0 | Phase-2 packs emitted; citation errors 0; 15 review issues retained |
| dev-240 | 0 | Phase-2 packs emitted; citation errors 0; 17 review issues retained |
| dev-12 | 2 | Six original scope-metadata schema errors retained; Phase 2 not emitted |

The first two are advancement checks only: their new dependent packs were not
filled or scored. They are not additional scored pilot items. `dev-12` was not
automatically altered by copying arbitrary conditions into scope metadata.

## Run and measure next

From the extracted 0.12.7 repository:

```bash
python3 -m pip install -e '.[dev]'
bash scripts/validate_translation_repair.sh
```

See `docs/TRANSLATION_REPAIR.md` for the contract, authored example and supported
boundaries. Use the existing isolated emit -> fill CAR -> strict advance -> fill
scenario/question -> consume workflow from `docs/FRONTEND_PILOT.md`. New schema
and guidance apply to newly emitted packs; old fills do not gain references
automatically. Preserve old fills and logs in separate experiment directories.

**No TP/TN gain is established by this release.** The implementation fixes
representation plumbing and diagnostics while preserving frozen-input decisions.
Fresh, independent fills on a small supported-fragment cohort are still needed
to establish whether the new source-bound contract improves extraction accuracy.
Full-corpus regeneration remains paused until that evidence exists. Exact source
spans establish provenance, not the correctness of the English interpretation.
