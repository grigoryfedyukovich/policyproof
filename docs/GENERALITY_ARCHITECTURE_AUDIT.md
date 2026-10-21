# PolicyProof generality and architecture audit

**Date:** 2026-10-21. **Audited input:** `policyproof-main(6).zip`.
**Cleanup release:** 0.12.1. **Disposition:** retain the logical kernel; repair
experiment infrastructure; consolidate refinement before further semantic expansion.

## Assessment

The recent regression is real in the recorded experiments. The evidence points
to translation/representation losses and accumulating acceptance gates, rather
than a demonstrated inability of the solver to reason about the encoded theory.
Many later stages improved diagnostics or packaging without improving ordinary
answers. A new source-review stage is not the next justified investment.

The backend is substantially reusable: it has a typed closed DSL, deterministic
composition, modal coherence, consistency checks, entailment/refutation, proof
cores, countermodels, and an independent model evaluator. However, the complete
natural-language workflow is still embedded in a benchmark driver. Its language
heuristics and role vocabulary are not a generic semantic interpretation layer.
Absence of item IDs in backend source does not establish generality.

This cleanup changes tooling and code ownership. It deliberately preserves
verifier/compiler semantics, extraction prompts, language safeguards, and answer
release gates. It does not claim that those gates are optimal. Their replacement
needs a controlled semantic change and a broader evaluation, not deletion during
an architecture cleanup.

The supplied full corpus and a fresh set of independent CAR/scenario/question
fills are unavailable here. Consequently, **no new full-corpus accuracy result is
claimed**. The delivered workflow supports rebuilding and measuring them.

## Scope and evidence

The uploaded archive has SHA-256
`480c895ecad51a404218fe7c891c7f2d6bea46b34f551aa4c9b6d3d66f658b35`.
Its ZIP comment identifies source commit
`2ae11d99204782c721518157565e6aed80576f66`; this is archive metadata,
not proof of the execution identity of an older benchmark.

The review covered the source tree and import boundaries; DSL/compiler/verifier;
CAR schema, normalization, safeguards and composition; scenario/question mapping;
refinement routing and application; all experiment-tool entry points; documentation
navigation and local links; regression tests; and pinned research evidence. Critical
paths and experiment histories were read directly. Static scans and executable
checks covered the broader tree; this is not a formal proof of every source line.

The [shared implementation chat](https://chatgpt.com/share/6ad91821-d288-83e9-8696-4b40c45a7106)
was retrieved directly after the web reader failed. It includes the full-corpus
B0+ regression, successive subset investigations, the operator path failures,
and the final instruction to prioritize generic architecture without changing
verifier semantics. Repo evidence includes `docs/experiment_history.md`, the
October 6 global checkpoint, `docs/b0plus_sep15_decision_drivers.md`, and the
Step 3D–3S records. Historical counts below are attributed to those records and
the chat; they were not independently regenerated from an unavailable full corpus.

Input size: 44 backend Python files / 14,341 lines; 29 benchmark Python files /
25,431 lines; 71 test files / 24,194 lines; three Python execution wrappers /
266 lines, plus shell scripts and evidence. `bench/arc_bench.py` alone has
19,028 lines. These counts explain maintenance exposure, not code quality by themselves.

## What the experiments actually established

| Checkpoint | TP | TN | FP | FN | Abstain | Evidence |
|---|---:|---:|---:|---:|---:|---|
| Historical B0 | 30 | 3 | 4 | 0 | 106 | Archived 143-item decisions reconstructed in the decision-driver document |
| Progressive first-pass baseline | 10 | 1 | 3 | 0 | 129 | Committed baseline in experiment history |
| Applied identity/qualifier-preserving repair | 9 | 1 | 2 | 0 | 131 | First complete applied round |
| Source-evidenced scenario grounding | 10 | 1 | 2 | 0 | 130 | Ordinary Step-20 measurement |
| Fresh B0+ experiment, classical | 8 | 0 | 2 | 1 | 132 | Full 143-item result reported in the shared chat |
| Same B0+ experiment, normal-case | 8 | 0 | 2 | 1 | 132 | Identical counts on the paired frozen extraction |

These are separate generations and experiments. They are not a controlled
single-variable progression. Historical B0's extraction and current B0+ extraction
both changed, and the historical execution SHA is unverified.

B0's 33 correct commitments out of 37 gave 89.2% selective accuracy and 25.9%
coverage. The reported B0+ run gave 8/11 correct, 72.7% selective accuracy and
7.7% coverage. Eliminating the four *old* FPs did not eliminate new FPs or retain
most correct answers. Of the historical 30 TPs, only two remained TPs; all nine
scenario-dependent historical TPs abstained. Some old TPs used incomplete or
unconditional policy theories, so recovering their labels alone is not a sound
engineering target.

The following experiments explain the trajectory:

- Selector pruning reduced unnecessary refinement while leaving decisions stable.
  That is a cost/selection result, not an accuracy improvement.
- The retrieved earlier history reports one stronger round with 73/77 semantic
  no-ops; its raw review files are not bundled here. This is historical evidence
  of low yield, not a newly verified measurement.
- Identity review found only 2/65 proposition equivalences. One useful-looking
  alias would have created an FP. An action family is not a Boolean equivalence.
- Applied CAR repair lost a TP while removing an FP and increased unsupported
  scenario/question coverage losses. The dominant bottleneck was not CAR identity.
- Grounding reviewed 16 candidates: two entailed, two contradicted, twelve not
  stated. It produced two extra VALID findings and one extra committed TP with
  no observed regression in that measured round. This was a small, specific gain.
- Materiality/provenance/target-trust experiments projected recoveries, but also
  exposed false releases and source-fidelity problems. They remained previews.
- The B0+ analysis reported 119 conclusive solver findings, 94 blocked solely by
  question matching. Many of those queried a `false` placeholder. Their apparent
  TN/FN labels are not valid measurements of the actual natural-language question.
- Later six-report investigations established replay binding, Boolean activation
  and review consistency. Step 3R still had zero certifications/releases; Step 3S
  was a fixed conditional-branch probe. Neither established broad answer gains.

## Architecture and ownership

| Layer | Current responsibility | Audit result |
|---|---|---|
| `app.dsl`, `app.compiler`, `verify_claim` | Typed theory and model-relative decisions | Retain; independent of corpus/research imports |
| `app.policy_builder` | CAR/discourse composition and source metadata | Mostly reusable, but B0+ contains language/domain-specific policies |
| `app.llm` | Provider transports, schemas, prompts, normalization | Reusable parts mixed with application-specific interpretation constraints |
| `bench/arc_bench.py` | Dataset adapter, all inference phases, gates, refinement, artifacts, scoring | Main coupling problem; extraction target for later modularization |
| `bench/b0plus_local_eval.py` and ordinary runner | Freeze/replay/report orchestration | Restored and hardened in this cleanup |
| `bench/b0plus_step3*.py` | Historical proof/source diagnostics | Research tools; no dependency from backend; later migration can preserve APIs |
| `research/b0plus` | Historical simulator and fixed-instance experiment | Separated in this cleanup |

A suitable destination is a generic pipeline receiving policy text, scenario and
question; a pure compiler; a typed verifier result; and a typed bounded refinement
planner/executor. The corpus adapter supplies only the public task and receives
an outcome. Gold and historical comparison stay in an evaluator. Existing
`verify_claim` is already generic over typed input; the missing boundary is the
complete translation/refinement orchestration.

## Findings and disposition

### G01 — Target construction can dominate both coverage and misleading diagnostics

**Priority P0; semantic redesign deferred.** Question envelopes can be unmatched
while retaining a typed conclusion, including a `false` placeholder. The current
answer gate prevents those findings from becoming denials. Preserve that gate.
Record `NO_TARGET` separately from a meaningful checked proposition in the next
pipeline API. Evaluate target accuracy and the matched subset separately from
raw conclusive solver counts. Do not recover apparent TNs by releasing placeholders.

The structural outcome vocabulary is selected before question translation; a
source-defined factual classification may have no normative outcome. Further
prompting cannot recover a target that the policy representation does not expose.

### G02 — Backend language checks contain genuine domain-specific behavior

**Priority P1; preserved and explicitly identified.**
`unresolved_action_scope_reason` recognizes complaint grants and complaint-subject
prohibitions specifically. `source_supported_generic_agency` has special handling
for recruitment/employment agency labels. `actor_mismatch_reason` handles a small
verb family for applicant patients. These are production safety behavior despite
having no literal benchmark IDs.

The complaint check is not invariant under replacing complaint vocabulary with
an otherwise structurally equivalent unrelated action. The agency rule is not a
general role-subtype checker. Unknown grammatical subjects can also fall back to
`applicant` through `question_actor`; a translator or secondary audit must catch
incorrect role mappings. These are scope limits, not evidence that every use is wrong.

Removing these protections could re-expose known wrong commitments. Replace them
only after explicit action scope, actor/patient/beneficiary and source-backed role
relations have a general representation and positive/negative fixtures across
unrelated domains. Start with the smallest supported fragment; keep unsupported
relations explicit. Do not substitute a larger synonym dictionary.

### G03 — Refinement has no unified termination contract

**Priority P1; algorithm specified, not implemented.** Router precedence, pending
manifest entries, auxiliary reviews, legacy helpers, generation archives and
application are distributed across the driver and operator utilities. Local
no-op handling exists, but no persisted global attempt budget or semantic-cycle
check governs all owners. `apply-refine-all` immediately generates a fresh round.
An empty frontier is not evidence of extraction completeness or improved accuracy.

The delivered algorithm reference states the current routes and a proposed
bounded controller. First extract a behavior-preserving planner with typed
inputs and terminal reasons. Then add budgets, repeated-defect suppression and
cycle detection as a separate implementation step. Do not add another semantic
review phase as a substitute for control flow.

### G04 — Reproducibility tools were missing or incomplete

**Priority P1; repaired.** The archive lacked `make_heldout_split.py`,
`restore_refinement_round.py` and `summarize_bench_logs.py`, despite tests and
runbooks depending on them. The initial suite had 13 failures: 12 repository
failures and one environment failure caused by an SDK encountering the host's
SOCKS proxy without `socksio`. Installing that environment dependency resolved
only the environmental failure; it is not a repository fix.

The restored utilities enforce immutable label-independent partitions;
preview/backup-first recovery with stale-plan checks; and distinct ordinary
scores, previews, missing output and process failures. Partitioning previously
inspected data does not make it unseen. Recovery validates a complete archived
generation, retains the old round, and reports a backup on interrupted writes.

### G05 — Ordinary evaluation destroyed output and assumed one fixed corpus shape

**Priority P1; repaired.** The previous shell script ran `rm -rf "$OUT"`, assumed
285 contiguous `dev` IDs, and consumed mutable original bundles. The replacement
requires explicit paths, refuses existing output, discovers IDs from the split,
preflights and snapshots the cohort, and runs ordinary consumption on copies.
It records per-process outcomes and expected/completed counts. A failed process
cannot contribute a commitment merely because its partial log contains one.

### G06 — Frozen experiments tracked only part of the execution

**Priority P1; repaired for new experiments.** The old seven-file source manifest
omitted the verifier, compiler, normalization and other dependencies. Freeze also
copied arbitrary JSON/TXT files apart from `refine_*`, admitting core reviews and
previews. `advance` skipped dependency revalidation when prompt files existed.

New metadata hashes all Python implementation files, dependency specifications,
policy vocabulary, comparator table, and Python/Pydantic/Z3/cvc5 versions. File-set
changes are checked. Advance delegates freshness checks every time. Freeze copies
an explicit replay allowlist, retaining optional secondary audit/repair responses
so a negative audit is never silently removed. Research reviews/previews are
excluded. The explicit code-ablation preparation script uses the same fingerprint
implementation and preserves old/new lineage. Legacy runs remain readable under
their original weaker metadata; the cleanup does not retroactively certify them.

### G07 — Offline and live audit protocols differ

**Priority P1; behavior preserved, documentation corrected.** `_raw_call` raises
`OfflineSecondarySkip` for missing secondary audits. Scenario/question callers
retain the translated expressions rather than treating that skip as a negative
review. Live runs execute semantic audits and can abstain on their judgments.
Thus replay of three files is not equivalent to live audited inference. Supplied
secondary responses must also belong to the right generation; byte freezing alone
cannot establish that. A later typed generation contract should bind every
secondary response to its actual inputs and record audit status structurally.

### G08 — Exact provenance and Boolean proofs do not certify source faithfulness

**Priority P1; preserve the trust boundary.** A quote can be exact while omitting
its heading, exception, temporal event, actor, or necessary condition. A proof
core is sufficient relative to the extracted theory, not a certificate that no
source restriction was omitted. Rendered-rule parity and exact offsets solve
identity/trace problems, not natural-language completeness. LLM review plus a
substring check is evidence for inspection, not a theorem of applicability.

### G09 — Active extraction is narrower than the underlying DSL

**Priority P1; representation work deferred.** CAR `ConditionExpression` exposes
Boolean facts and connectives. The lower DSL also supports numeric/enum terms and
finite group instantiations, but this does not automatically give CAR a checked
numeric comparison, temporal calculus, descriptive-definition language, or entity
binding. Opaque facts such as a duration threshold do not let the solver infer a
comparison from a differently phrased observation. Normative-head extraction can
also omit policy-defined factual statuses needed by classification questions.

Plan feature extensions from an explicit supported-language contract, with
independent examples and failure behavior. Preserve may/must/must_not distinctions,
necessary versus sufficient conditions, explicit negative evidence and unsupported
scope. A solver upgrade is not supported as the primary remedy by this audit.

### G10 — Documentation accumulated conflicting next-step plans

**Priority P2; consolidated.** The old `b0plus_design_and_plan.md` instructed
branching from historical B0, while the corrected `b0plus_design.md` identifies
`main` as the implementation base. A shorter experiment-history copy duplicated
the prefix of the current history. Both superseded copies were removed, with
entries in `rem.txt`. Missing CAR/refinement references were restored. README and
the index now lead to one current runbook, with historical stage reports separated.

### G11 — Experimental ownership and static hygiene

**Priority P2; first separation complete.** `compose_b0_collapse` deliberately
simulates old composer mistakes and belonged outside the application backend.
It moved to `research/b0plus/historical_composer.py`; its comparison callers were
updated. The fixed-instance branch challenge moved to the same research area,
with its original benchmark import preserved by a shim. Pinned evidence bytes
remain intact. The no-runtime-case-ID regression now passes without weakening it.
An architecture test prohibits imports from backend into bench/research/scripts.

The missing `AtomCondition` annotation import was fixed. Full-repository Ruff
initially reported 324 diagnostics; this release checks the touched cleanup
modules, not an unrelated whole-tree formatting rewrite. The final whole-tree scan still reports 310 diagnostics. Legacy diagnostics
remain a separate maintenance task. No production function body changed in
`b0plus.py` or `llm/services.py`; only the historical simulator was removed from
that backend module, and imports/layout were adjusted.

## Cleanup boundaries and compatibility

The compiler, verifier, DSL behavior, compose functions, prompts, overlap gate,
question-matched gate and domain safeguards retain their logic. AST comparison
confirmed all retained backend B0+ and service function/class bodies are unchanged.
Historical simulator output is exercised by existing fixtures. Its import path
changes to `research.b0plus.historical_composer`; it was a comparison helper, not
the live compiler. The old branch-challenge module import continues to resolve
to the same implementation object, including patched evidence paths in tests.

Other Step diagnostics remain in `bench`; relocating every historical module at
once would create unnecessary compatibility churn. The driver also retains dead
legacy branches and the optional sealed adapter. Extract or remove them after
characterizing their contracts, not as an untested broad deletion.

## Refinement and evaluation priorities

1. Use the restored fresh CAR -> independent scenario/question -> freeze -> replay
   workflow. Preserve the current mutable-generation ordinary result separately.
2. Extract the current diagnostic/router logic behind a typed generic interface;
   demonstrate unchanged frozen-input decisions and reason codes.
3. Implement the bounded controller from `VERIFIER_FIRST_REFINEMENT.md`. Acceptance
   depends on source evidence and generation validity, not improvement of the answer.
4. Rank real coverage failures by owner: absent target, missing source rule/scope,
   omitted scenario evidence, real open input, unsupported representation, gate-only
   uncertainty. A missing fact should stop; an omitted stated fact can be repaired.
5. Select one general representation defect per semantic change. Use independently
   constructed access-control, employment, licensing and service policies, including
   exceptions, unknown facts, negative facts and actor reversals. Current added
   Boolean fixtures test composition only; they do not validate natural-language
   extraction or broad domain generalization.
6. Freeze a new full baseline and a separately labeled refined result. Use genuinely
   untouched data for acceptance. All repeatedly inspected dev items remain development.

I interpret the requested FP/FT objective as FP/FN. Report TP, TN, FP, FN and
abstentions split by gold class; also report failed/unscored items. TP rate uses
all positive items as denominator; TN and FP rates use all negative items; FN
rate uses all positive items. Abstentions stay separate. Report committed coverage,
selective accuracy, correct committed answers / all binary items, and uncertainty
intervals for empirical error rates. Avoid optimizing selective accuracy simply
by discarding correct answers, or inflating TN by treating silence as false.

Use a preregistered safety/coverage tradeoff and report the full transition table.
A useful repair adds justified TP/TN with controlled FP/FN, not merely more VALID
labels. Gold must remain outside translation, planning, acceptance and stopping.

## Validation and practical limits

Runtime: CPython 3.12.14, Pydantic 2.14.0, Z3 4.16.0. The documented dependency
ranges admit that environment. Validation command:
`bash scripts/validate_generality_cleanup.sh`.

- Complete suite: **1,460 passed; 2 skipped**. The skips require an external leak
  corpus and an optional real sensitivity cohort. These checks were not silently
  represented as passes.
- Eleven new architecture/control tests, including 24 Boolean valuations across
  three unrelated synthetic actions; unknown grants do not become denials.
- Scoped Ruff and Python compilation passed.
- Five existing B0/B0+ fixtures passed.
- Pinned six-report replay: 6 reports, 26 reviewed obligations, 13 source anchors,
  zero certifications/releases. Frozen branch challenge: five checks, zero releases.
- Full synthetic CLI rebuild/freeze/replay/report and copied ordinary replay were
  exercised with approval, denial and open-information cases. These validate
  tooling mechanics, not real-corpus accuracy.
- Archive integrity, documentation links, untouched kernel bytes and evidence
  checksums were checked during packaging. See accompanying validation evidence.

No complete ConditionalQA regeneration, model-quality comparison, new held-out
estimate, or measured TP/TN gain is established by this cleanup. The next accuracy
claim must come from the frozen experiment, with the protocol and denominators
made explicit.
