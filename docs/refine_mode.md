# Refine mode

> **Benchmark-isolation status (current runner): two reporting regimes.**
> `--refine-bundle DIR` is intentionally a strict superset of
> `--consume-bundle DIR`: it runs the complete consume pipeline and prints the
> same **pre-refinement** verdict, then emits query-guided refinement packs from
> verifier/question-derived diagnostics. That current verdict remains the
> ordinary one-pass score. If a returned refinement is later applied with
> `--apply-refine-all`, any subsequent score is adaptive to that benchmark item and
> must be reported separately from the one-pass score. The runner records this
> distinction in `manifest.json` instead of silently treating the two regimes as
> comparable.


Specification of `--refine-bundle`, `--apply-refine-car`, and `--apply-refine-all` (`bench/arc_bench.py`).
Stage 1 has two independent producers: the refine_car signals (§2.1–2.2, for a
verdict that looks wrong) and the core check (§2.4, for a definite yes/no).
Compilation semantics referenced here (`⟦·⟧`, firing condition, §7.x) are
defined in `docs/rule_encoding_semantics.md`.

## 1. State machine

> **Current control-flow authority:** see
> [`VERIFIER_FIRST_REFINEMENT.md`](VERIFIER_FIRST_REFINEMENT.md). The pack
> formats below remain accurate, but the old "rules first before Phase 3"
> interpretation is superseded: a typed provisional claim reaches the verifier
> even when translation diagnostics already force the final answer to DEFERRED.

Bundle directory phases are `formalize_car` → `scenario` → `question` →
consume/verify. Refine mode may add `refine_car`, `core_check`, the auxiliary dry-run reviews
`refine_action_identity` / `refine_scenario_grounding` / `refine_policy_materiality`, `refine_scenario`, or
`refine_question`. The localization order is:

1. SAT countermodel suspect rules → `refine_car`.
2. UNSAT-core policy rules → `core_check`.
3. On a matched SAT/non-entailed target, direct antecedent dependencies with strong
   scenario overlap may emit an auxiliary `refine_scenario_grounding` review. Plain
   open inputs do not. This review is dry-run-only and does not compete with CAR repair.
4. For a conclusive matched result hidden by the unsupported-policy overlap gate,
   review the exact overlapping fragments with auxiliary `refine_policy_materiality` before
   sending them through generic CAR repair. Only source-validated `unrelated` fragments are
   ignored in the dry-run; material/uncertain/missing-rule fragments remain fail-closed.
5. Outside that conclusive materiality cohort, strongly query-relevant retained unsupported
   policy source → `refine_car`.
6. Only if no policy target exists, emit the scenario/question refinement pack(s)
   already justified by phase-local translation diagnostics. SAT near-miss diagnostics
   use the narrower grounding review instead of a generic whole-scenario retry.
7. If a policy audit/refinement returns unchanged atoms, any stored phase-local
   diagnostics are emitted next; unrelated phases are not automatically refined.

| command | reads | writes |
|---|---|---|
| `--consume-bundle DIR` | `formalize_car.json`, `scenario.json`, `question.json` | verdict/trace |
| `--refine-bundle DIR` | same as consume | same verdict/trace plus the narrowest applicable refinement pack(s) |
| `--apply-refine-car DIR` | filled `refine_car.json` only | non-destructive CAR preview plus fresh `refine_scenario` / `refine_question` rebuild packs |
| `--apply-refine-all DIR` | current filled top-level `refine_*.json` batch | atomic promotion, nested history archive, then a fresh verifier/refinement round |

`--refine-bundle DIR` is a strict superset of `--consume-bundle DIR`: it
recomputes the full consume pipeline itself. Passing both flags with the same
directory is one action. `--no-core-check` disables only the UNSAT-core audit;
it does not disable SAT suspect-rule localization or phase-local fallback.

## 2. Stage 1: `--refine-bundle` — deciding what to refine

`identify_refine_targets` returns a list of `{rule_id, reason}` from two
independent signals. The signals are mutually exclusive by construction
(different findings), and the union is deduplicated by `rule_id`
(suspect-rule attribution takes precedence).

### 2.1 Signal A — suspect rules

Defined for `Finding.SATISFIABLE_BUT_NOT_ENTAILED` only
(`Evidence.suspect_rule_ids`, `Evidence.suspect_rule_reasons`; empty for
every other finding). Let `σ_F` be the Q₃ witness (premise holds,
conclusion false; `rule_encoding_semantics.md` §6) and `Q = symbol_refs(conclusion)`.
A rule `r` is suspect iff all of:

1. `symbol_refs(consequent(r)) ∩ Q ≠ ∅`, where `consequent(r)` is
   `assertion.consequent` if `assertion.op = implies`, else `assertion`.
2. **Polarity gate.** If `consequent(r)` is exactly `ref(X)`, `not(ref(X))`,
   or `eq(ref(X), lit)` / `eq(lit, ref(X))`, it pins `X ↦ v`
   (`True`, `False`, `lit`). Then `⟦conclusion⟧ₑ(σ_F[X ↦ v])` must be
   `True`; if it is `False`, `r` is excluded (firing `r` cannot make the
   conclusion true). For any other consequent shape the gate does not
   exclude.
3. **Firing gate.** `r` does not fire in `σ_F`, where firing is
   `guard ∧ ¬(exception₁ ∨ …) ∧ antecedent` (antecedent = `⊤` for a
   non-`implies` assertion), evaluated by the independent evaluator
   (`rule_encoding_semantics.md` §4, §5). If any component cannot be
   evaluated the rule is skipped.

`reason` is the first failing component in evaluation order: `guard
evaluated FALSE in the SAT model` → `an exception evaluated TRUE in the SAT
model` → `premise/antecedent evaluated FALSE in the SAT model`. The rule
identifier is the exact rule; attribution is direct.

### 2.2 Necessary-guard diagnostic

`discharge_necessary_guards_with_scenario` is retained as an optional
extraction diagnostic, not a verdict or refine trigger. For a recognized
necessity rule it checks whether the source guard can be established from
the scenario without deriving it through the queried outcome. Relation
identity comes only from explicit `Rule.source_relation/source_condition/
source_outcome` provenance; neither assertion shape nor `rule_id` text is
used.

The main benchmark reports this check under `--necessity-diagnostic` and
does not turn a failure into PASS/FAIL/DEFERRED or automatically target
rules for refinement. This keeps the verifier's four-way logical finding
separate from extraction-robustness heuristics.

### 2.3 Outputs of Stage 1

`refine_car.prompt.txt` = `build_refine_car_prompt()` + `INPUT` JSON:
`translator_id`, `proposal_id`, `existing_atoms` (the exact contents of
`formalize_car.json` read at that moment), `refine_targets`. Contract given
to the model: locate the atom(s) behind each `rule_id`; revise **only**
those; leave every other atom unchanged unless another clear error is
found; return the **full** `{"atoms": [...]}` list, not a diff. The zip is
produced by the same isolated-pack mechanism as the other phases (leak
check, prompt hash recorded in the manifest).

### 2.4 Stage 1b: core check (definite yes/no)

Signals A and B look for a rule that is probably wrong *because the verdict
looks wrong*. The core check covers the opposite case: the solver reached a
definite answer, and the rules that answer rests on are re-validated against
the source text before it is trusted.

**Trigger.** An UNSAT query produced the answer:

| Solver result | Bench answer | Core taken from |
|---|---|---|
| `Finding.VALID` (`Rules ∧ P ∧ ¬C` UNSAT) | yes | `result.evidence.sufficient_rule_ids` |
| `Finding.INVALID` (`Rules ∧ P ∧ C` UNSAT) | no | `result.evidence.sufficient_rule_ids` |

The trigger is the solver's finding, not the final bench verdict: it fires
even if a later gate downgrades the answer to DEFERRED, because a mis-encoded
core rule is also a plausible reason that gate fired.

**Which rules.** `verify_claim` returns a minimized core
(`_shrink_core`: each rule is dropped in turn and kept out if the query stays
UNSAT) and has already re-checked it (`_recheck_unsat_core`). These are the
exact rules the answer depends on. `deontic_axiom_*` rules are verification-only
and cannot be mis-encoded by the formalizer, so they are split off and passed
as `background_axioms` context instead of being audited. An empty core (nothing
but base constraints) writes nothing.

**Rule → atom.** `compose_envelope_from_atoms` numbers rules `r-001, r-002, …`
in atom order, counting only atoms that carry both a condition and an action.
`map_rule_ids_to_atom_indices` replays that count over `formalize_car.json`,
parsing atoms as the consume path does (strict, else `_coerce_atom_dict`,
dropping unsalvageable ones), so it matches the module that was verified. Each
mapping is checked against the rule's name (`"<condition label> / <action
label>"[:80]`); on a mismatch `atom_index` and `atom` are `null` and the model
locates the atom from `compiled_rule`.

**Pack.** `core_check.prompt.txt` = `build_core_check_prompt()` + `INPUT`:
`translator_id`, `proposal_id`, `policy_text` (the same text Phase 1 saw),
`outcome` (rendered conclusion, context only), `core_rules`
(`{rule_id, atom_index, atom, compiled_rule}` each), `background_axioms`,
`existing_atoms`. Unlike `refine_car`, the source text is included, since
fidelity can only be judged against it. Scenario, question and the answer are
deliberately **not** included, so the audit cannot be steered toward or away
from a verdict; the prompt forbids changing an encoding for that reason. The
prompt gives the relation → logic table (`necessary` is `¬C → ¬A` and grants
nothing by itself; `enables` is `C → A`; `prohibits`, `exception`,
`alternative`, `obligation`) and five checks per rule: grounding, relation,
condition (polarity, dropped or split conjuncts), action (modality, scope
qualifiers) and overriding text no atom encodes.

**Response.** `{"reviews": [{rule_id, atom_index, verdict, evidence, issue}],
"atoms": [...]}` with `verdict ∈ {faithful, revise, uncertain}` and the **full**
atom list. Same isolated-pack mechanism as the other phases (leak check, prompt
hash, zip with only the prompt and a placeholder). Manifest entry
`phases.core_check` also records `decision` and `core_rule_ids`.

**Precedence.** If a `refine_car` pack is written in the same run, the core
check is deferred (printed, nothing written): both are edits of the same
`formalize_car.json`, and a concrete diagnosed problem goes first. After a CAR refinement, run `--apply-refine-car`, fill the rebuilt Phase-2 refinement packs, then `--apply-refine-all`. The latter immediately starts the fresh verifier/refinement round. A failure while writing the pack (leak check, IO) is reported as a
warning and never aborts the verdict run.

**Stale fills.** `--refine-bundle` is a fresh diagnostic round. A Stage-1 pack
(`refine_car` or `core_check`) it does not regenerate is from an earlier round,
so a fill sitting in it is reset to a placeholder with a warning.

### 2.5 Auxiliary scenario/antecedent-grounding review

For a matched `SATISFIABLE_BUT_NOT_ENTAILED` conclusion,
`sat_antecedent_blocker_diagnostics` inspects direct target rules and classifies
simple prerequisites as `satisfied`, `contradicted`, `open_input`,
`scenario_near_miss`, `policy_derived`, or `complex`. Only
`scenario_near_miss` dependencies are candidates for the auxiliary
`refine_scenario_grounding` phase. Ordinary `open_input` silence is not evidence
that another translation call can help.

The isolated grounding pack contains the scenario plus policy-derived candidate
literals and their scenario-overlap sentences. It never contains the question,
gold answer, or desired verifier result. The review labels every candidate
`entailed`, `contradicted`, `not_stated`, or `uncertain`. Positive/negative
grounding decisions require an exact scenario substring; otherwise the runner
downgrades the row to `uncertain`.

Validated `entailed`/`contradicted` rows are first applied only to a temporary
premise and re-verified. Existing explicit premise polarity wins on conflict. The
runner writes `scenario_grounding_preview.json` and logs the verifier transition.

After a filled review has been dry-run under the Step-20 freshness contract,
`--apply-scenario-grounding DIR` can commit its source-validated explicit literals
to `scenario.json`. The commit does not select facts by verifier effect: all
valid `entailed`/`contradicted` rows are handled uniformly, while `not_stated` and
`uncertain` remain no-ops. Base phase/review fingerprints and evidence are
rechecked before mutation, conflicts fail closed, and the old generation is
archived under `refinement_history/`. The command then runs an ordinary consume
pass for clean post-commit measurement. See `scenario_antecedent_grounding.md`
for the research design, Step-19 results, and application protocol.


## 3. Non-flagged encoding risk (composition-level)

`detect_ambiguous_same_outcome_sufficiency` (`rule_encoding_semantics.md`
§7.4) emits non-blocking ambiguities during composition for ≥2 distinct
single-condition sufficiency rules asserting the same outcome. They are
printed (`[AMBIGUITY:review]`) but are **not** refine targets and do not
affect `force_abstain`.


## 3.6 Query-local unsupported-policy materiality (Step 21)

When a matched query has a conclusive `VALID`/`INVALID` solver result but the answer
layer would abstain because retained unsupported policy text overlaps the resolved
action, refine mode emits an isolated `refine_policy_materiality` review. Candidates
are exactly the fragments already selected by the existing fail-closed overlap gate;
the stage does not broaden the lexical frontier.

The reviewer classifies each fragment as `affects_query`, `unrelated`,
`representable_missing_rule`, or `uncertain`, with exact source-context evidence
required for every non-uncertain decision. Only `unrelated` is removed from the
query-local overlap set in an in-memory preview. No policy/CAR/SMT file changes, and
all other classifications retain the gate. The preview reports whether the overlap
gate would disappear, the resulting yes/no/abstain answer-layer verdict, and any
independent gate reasons that still defer the item.

The first experiment intentionally excludes SAT/non-entailed and impossible-premise
items: releasing a coverage gate cannot make those solver findings conclusive.
`refine_policy_materiality` is auxiliary dry-run state and has no application command
in Step 21. See `docs/query_local_policy_materiality.md`.

## 3.7 Proof trust / question-target fidelity (Step 22)

Step 21 showed that an unsupported fragment can be genuinely unrelated while the
solver conclusion hidden behind the overlap gate is wrong for another reason. Step
22 therefore adds a second independent audit before any materiality release can be
considered safe.

The stage is entered only when a filled `refine_policy_materiality.json` makes the
query-local overlap set empty. The runner emits:

```text
refine_proof_trust.prompt.txt
refine_proof_trust.json
```

The review receives the natural-language question, scenario context, the selected
formal target, source-backed target-family metadata, the full policy source, and the
policy rules in the UNSAT core. It never receives benchmark gold or a desired
verdict.

The reviewer classifies:

```text
target: faithful | mismatch | uncertain
core rule: faithful | unfaithful | uncertain
```

Every non-uncertain target decision requires an exact question/scenario quotation;
every non-uncertain core decision requires an exact policy quotation. Invalid
evidence is downgraded to `uncertain`.

The combined dry-run release rule is:

```text
materiality gate fully released
AND target == faithful
AND every load-bearing policy rule == faithful
```

Anything else remains deferred. The runner writes `proof_trust_preview.json` and
prints the combined preview verdict, but does not modify any live policy, scenario,
question, or gate state. Step 22 intentionally has no application command.

Deterministic diagnostics such as lexical target mismatch, modal-sibling status, and
core-risk reasons are included only as localization context. They are not automatic
truth judgments: genuine paraphrases such as “opt out of VAT” vs “cancel your VAT
registration” must remain reviewable.

See `docs/proof_trust_target_fidelity.md` and
`docs/query_local_policy_materiality.md`.

## 4. Applying refinement: preview, then atomic commit

The old overloaded `--apply-refine` flag has been split so a CAR rewrite cannot
be confused with promotion of scenario/question repairs.

### 4.1 `--apply-refine-car DIR`

This is a **non-destructive preview/install-planning step**. It reads only the
filled top-level `refine_car.json` as refinement input. It does not edit or
remove that file and it does not commit any live base JSON.

The runner composes the refined CAR in a disposable copy of the bundle and
builds Phase-2 prompts against the resulting provisional policy. Those prompts
are exposed as isolated `refine_scenario.prompt.txt` /
`refine_question.prompt.txt` packs with matching placeholder JSON files. Their
persistent zips are written next to the bundle, e.g.
`work/dev-7_refine_scenario.zip` and `work/dev-7_refine_question.zip`. Temporary
`bundle_scenario.zip` / `bundle_question.zip` paths printed by the disposable
preview are not operator artifacts and disappear when preview construction
finishes. `--apply-refine-car` validates that both persistent phase files and
zips exist and prints their exact paths before returning success. The
provisional base prompts and manifest are retained only under the nested
`.refinement_preview/` directory. Nested preview/history files are never
searched as live refinement inputs.

This means the operator workflow after receiving a CAR repair is:

```text
fill refine_car.json
    -> --apply-refine-car DIR
    -> fill refine_scenario.json + refine_question.json
    -> --apply-refine-all DIR
```

The live `formalize_car.json`, `scenario.json`, and `question.json` remain the
pre-refinement generation until the final commit.

### 4.2 Semantic no-op test

`--apply-refine-all` examines filled **top-level** CAR/scenario/question
refinement files. Leftover top-level `refine_action_identity` and `refine_scenario_grounding`
generations are auxiliary verifier state; they are archived before
promotable-phase validation and do not block the commit. Each promotable refinement is compared to its
corresponding live original:

- `refine_car.json` -> `formalize_car.json`
- `refine_scenario.json` -> `scenario.json`
- `refine_question.json` -> `question.json`

For scenario/question, provenance/identity fields (`schema_version`,
`translator_id`, `policy_model_id`, `policy_semantic_hash`) are excluded from
the semantic comparison. For CAR, atom order is treated as non-semantic and the
atom list is compared as a canonical multiset.

If **every** filled refinement is semantically identical to its original, the
review is recorded as a successful semantic no-op: the submitted refinement
artifacts are archived, the live theory is left unchanged, and the command
continues to a fresh verifier/refinement round. If no promotable refinement is
filled at all, the command likewise leaves the live theory unchanged and runs
the fresh verifier round. If at least one refinement is different, the whole
filled batch is promoted; semantically unchanged siblings are promoted too so
the generation stays internally consistent.

If `refine_car.json` is semantically different, both rebuilt
`refine_scenario.json` and `refine_question.json` are required and the stored
preview must correspond to the exact current `refine_car.json`. This prevents a
new policy from being committed with stale Phase-2 translations.

### 4.3 History and freshness guarantee

Before promotion, the current live generation is copied to:

```text
refinement_history/round-NNNN/originals/
```

The submitted top-level `refine_*` prompts/JSON are moved to:

```text
refinement_history/round-NNNN/submitted_refinements/
```

and the CAR preview state is moved into the same history round. The runner never
recurses into `refinement_history/` when discovering refinement inputs.

After promotion, **all consumed top-level `refine_*` artifacts have been
removed**. `--apply-refine-all` then continues in the same process as a fresh
`--refine-bundle` run. Consequently, any top-level `refine_*` prompt or JSON
visible when the command exits was generated by that new verifier round, not
left over from the just-applied round.

This is the main operational invariant of the split workflow.

### 4.4 Phase-2-only refinement

When `--refine-bundle` emits only `refine_scenario` and/or `refine_question`
against an unchanged policy, no CAR preview is needed. Fill the emitted JSON and
run `--apply-refine-all` directly. The same all-no-op check, nested history, and
fresh-round cleanup rules apply.

### 4.5 Recovering from a partially applied historical round

If an older runner committed only some items before later items failed, restore
the affected bundles from the `originals/` directory of the refinement-history
round that performed the partial commit before rerunning the experiment. The
repository includes `bench/restore_refinement_round.py`; it previews its actions
by default and requires `--apply` to overwrite the live generation. It first
backs up the current live/refinement state under
`refinement_history/recovery-backups/`.

For the seven bundles affected by the 2026-10-02 interrupted batch:

```bash
for i in 71 120 129 153 162 187 249; do
  python bench/restore_refinement_round.py --bundle "work-gpt8/dev-$i"
done
# inspect the plan, then repeat with --apply
```

### 4.6 Controlled scenario-grounding application

`refine_scenario_grounding` has its own application path and is not promoted by
`--apply-refine-all`:

```text
filled refine_scenario_grounding.json
    -> --refine-bundle DIR        # refresh Step-20 fingerprinted dry-run preview
    -> --apply-scenario-grounding DIR
```

The dedicated apply command revalidates exact scenario evidence and binds the
review to fingerprints of `formalize_car.json`, `scenario.json`,
`question.json`, the grounding review, and the candidate set. It commits every
source-valid `entailed`/`contradicted` literal uniformly; the dry-run verifier
transition is recorded but never used as an acceptance gate. `not_stated` and
`uncertain` are reviewed no-ops.

A changed premise archives the full prior base generation plus **all currently
visible query-guided refinement packs**, since those targets were selected
against the old premise/verifier state. A no-op archives only the grounding
review and leaves unrelated refinement work untouched. The command ends with an
ordinary verifier pass rather than automatically emitting another refinement
round.

Restore only the round corresponding to the interrupted application (the
default is the latest numbered `round-NNNN`). After restoration, rerun the
repaired `--apply-refine-car` / Phase-2 fill / `--apply-refine-all` sequence.

## 5. Files and manifest

| file | producer | notes |
|---|---|---|
| `refine_car.{prompt.txt,json}`, `*_refine_car.zip` | `--refine-bundle` | manifest `phases.refine_car` |
| `core_check.{prompt.txt,json}`, `*_core_check.zip` | `--refine-bundle` | manifest `phases.core_check` (+ `decision`, `core_rule_ids`) |
| `.refinement_preview/` | `--apply-refine-car` | provisional CAR-derived Phase-2 base prompts/manifest; nested, never live input |
| `refinement_history/round-NNNN/` | `--apply-refine-all` | immutable prior generation + submitted refinement artifacts |
| `refine_scenario.*`, `refine_question.*`, zips | `--refine-bundle` or `--apply-refine-car` | live top-level files always belong to the current pending/new round |

## 6. Limitations

- Phase-2 refinements are applied explicitly with `--apply-refine-all`; merely filling JSON never mutates the live generation.
- CAR semantic comparison ignores atom ordering; Phase-2 identity metadata is ignored, but substantive diagnostics/expressions remain part of the comparison.
- History is append-only by numbered round rather than a single `.prev.json` slot.
- Necessary-guard and fragmentation checks are advisory diagnostics only;
  they do not create refine targets.
- Necessity diagnostics require explicit relation provenance; assertion shape
  and rule-ID naming conventions are intentionally not used to infer it.
- Composition ambiguities (§3) do not feed refine targets.
- Core check audits only the rules in the minimized core. Redundant support (a
  second rule that would also have entailed the answer) is not audited, and a
  rule that is absent because it was never extracted is only caught by check 5
  of the prompt.
- Core check trusts the `r-NNN` numbering scheme; if composition changes how
  rules are numbered, the name cross-check degrades `atom_index` to `null`
  rather than mis-attributing.
- The core check is skipped when a `refine_car` pack is written in the same run
  (§2.4, Precedence).

## Step 23 target-fidelity dry run

When a filled Step-21 materiality review fully releases the query-local policy-overlap
gate, the runner now computes deterministic proof provenance and emits
`refine_target_fidelity` instead of relying on a new combined core/target trust review.

After filling `refine_target_fidelity.json`, rerun `--refine-bundle`. The runner previews
a release only when materiality is released, all load-bearing rules have trusted
compiler lineage, and the question-target review is `faithful`. This remains dry-run
only; there is no Step-23 apply command.

## Step 24 consolidation

Current refinement rounds no longer emit new `refine_proof_trust` or
`refine_target_fidelity` packs. Those artifacts remain readable as historical
experiment state and are retired by the normal stale-generation lifecycle.

For a conclusive answer whose Step-21 materiality review would release the policy
overlap gate, the current dry-run trust path uses:

1. compiler-native exact source lineage;
2. deterministic target-structure cleanliness; and
3. the existing `core_check` source-semantic review.

Such cases force a `core_check` audit even when the core has no prior structural risk
reason. A missing/unfilled core review keeps the consolidated preview fail-closed.
No Step-24 apply flag exists.
