# Refine mode

> **Benchmark-isolation status (current runner): two reporting regimes.**
> `--refine-bundle DIR` is intentionally a strict superset of
> `--consume-bundle DIR`: it runs the complete consume pipeline and prints the
> same **pre-refinement** verdict, then emits query-guided refinement packs from
> verifier/question-derived diagnostics. That current verdict remains the
> ordinary one-pass score. If a returned refinement is later applied with
> `--apply-refine`, any subsequent score is adaptive to that benchmark item and
> must be reported separately from the one-pass score. The runner records this
> distinction in `manifest.json` instead of silently treating the two regimes as
> comparable.


Specification of `--refine-bundle` and `--apply-refine` (`bench/arc_bench.py`).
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
consume/verify. Refine mode may add `refine_car`, `core_check`,
`refine_scenario`, or `refine_question`. The localization order is:

1. SAT countermodel suspect rules → `refine_car`.
2. UNSAT-core policy rules → `core_check`.
3. If no formalized rule is localized, strongly query-relevant retained unsupported
   policy source → `refine_car`.
4. Only if no policy target exists, emit the scenario/question refinement pack(s)
   already justified by phase-local translation diagnostics.
5. If a policy audit/refinement returns unchanged atoms, any stored phase-local
   diagnostics are emitted next; unrelated phases are not automatically refined.

| command | reads | writes |
|---|---|---|
| `--consume-bundle DIR` | `formalize_car.json`, `scenario.json`, `question.json` | verdict/trace |
| `--refine-bundle DIR` | same as consume | same verdict/trace plus the narrowest applicable refinement pack(s) |
| `--apply-refine DIR` | one refinement stage (`refine_car`, `core_check`, `refine_scenario`, and/or `refine_question` for the same phase-2 stage) | updated policy or phase-2 JSON, backups, and regenerated downstream packs when policy changed |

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
`formalize_car.json`, and a concrete diagnosed problem goes first. After
`--apply-refine`, re-run `--refine-bundle` to audit the core of the revised
encoding. A failure while writing the pack (leak check, IO) is reported as a
warning and never aborts the verdict run.

**Stale fills.** `--refine-bundle` is a fresh diagnostic round. A Stage-1 pack
(`refine_car` or `core_check`) it does not regenerate is from an earlier round,
so a fill sitting in it is reset to a placeholder with a warning.

## 3. Non-flagged encoding risk (composition-level)

`detect_ambiguous_same_outcome_sufficiency` (`rule_encoding_semantics.md`
§7.4) emits non-blocking ambiguities during composition for ≥2 distinct
single-condition sufficiency rules asserting the same outcome. They are
printed (`[AMBIGUITY:review]`) but are **not** refine targets and do not
affect `force_abstain`.

## 4. Stage 2: `--apply-refine`

Precondition: one refinement stage is filled. A policy-stage fill is one of
`refine_car.json` or `core_check.json`; a phase-2 stage may contain
`refine_scenario.json`, `refine_question.json`, or both. Mixing a filled
policy-stage result with a filled phase-2 result is refused rather than guessed
at. Phase-2 fills replace only their corresponding `scenario.json` /
`question.json` (with `.prev.json` backups) and are re-verified on the next
`--refine-bundle` run. The text below describes the policy-stage branch. Let
`E` = `formalize_car.json["atoms"]` and `R` = `refine_car.json["atoms"]`.

Decision predicate: `R == E` — Python structural equality of the two atom
lists (dict key order irrelevant; **list order significant**). A
reordering of otherwise identical atoms is therefore "changed".

### 4.1 Branch A: `R ≠ E` (rules changed)

1. Copy `formalize_car.json` to `formalize_car.prev.json` (single backup
   slot; an existing backup is overwritten with a warning).
2. Write `{"atoms": R}` to `formalize_car.json`.
3. Reset `scenario.json` and `question.json` to placeholders,
   **unconditionally**.
4. Run `advance_frontier_bundle` with the item's scenario/question text and
   evidence: recomposes the module from the new atoms and writes fresh
   `scenario.prompt.txt`, `question.prompt.txt`, packs, and updated manifest
   (`policy_semantic_hash`, `outcome_candidates`).

Why the reset is unconditional (vocabulary drift). A scenario/question fill
embeds `policy_semantic_hash` and refers to symbol ids drawn from the module
at that time; both are functions of the module. The existing staleness
check in `_write_isolated_phase_pack` resets a filled phase only when the
regenerated *prompt hash* differs, which is not implied by a changed
module (e.g. a revised condition polarity leaves the vocabulary text
identical while changing rule semantics). Consume performs no
cross-check between a fill's `policy_semantic_hash` and the recomposed
module, so a stale fill would be verified against a different rule set
without any error. The reset removes that possibility.

After Branch A the operator refills `scenario.json`/`question.json` from
the new prompts, then runs `--consume-bundle`/`--refine-bundle`.

### 4.2 Branch B: `R = E` (rules unchanged)

`formalize_car.json`, `scenario.json`, and `question.json` are not modified.
If verifier-first execution stored phase-local diagnostics, only those phase(s)
are emitted. Without stored phase-local diagnostics, the legacy fallback still
writes both scenario and question packs using the original rule-target
diagnostic.

For each emitted `phase ∈ {scenario, question}`,
`write_refine_bundle_for_phase` writes `refine_<phase>.prompt.txt`, a
placeholder `refine_<phase>.json`, and an isolated zip. The system prompt is
the original `<phase>.prompt.txt` system prompt plus the refinement addendum.
The INPUT preserves the original isolated phase INPUT (scenario or question
text plus its policy vocabulary/context), adds `existing_<phase>`, and adds the
refinement diagnostics/targets. The opposite phase's private input is not
introduced.

The model is told that a policy-rule audit/refinement returned the atoms
unchanged and is asked to revise only the implicated translation phase if
warranted. The response remains a drop-in replacement for the original phase
schema.

### 4.3 `core_check.json`

Let `E` and `R` be as above (`R = core_check.json["atoms"]`; `reviews` is
archived to `core_check.reviews.json` either way).

- `R == E`: the audit confirmed the core encoding. If the verifier-first run
  stored phase-local translation diagnostics, only those scenario/question
  refinement packs are emitted next; otherwise the core audit ends there. A
  `revise` verdict with unchanged atoms is warned about and treated as unchanged.
- `R ≠ E`: branch A (§4.1), unchanged. Warnings: atoms changed outside the
  audited `atom_index` set (the prompt only allows that for text no atom
  encodes), or atoms changed with no `revise` review.

Branch A resets the fill it consumed (`refine_car.json` or `core_check.json`)
to a placeholder once it is applied. Otherwise a second `--apply-refine` could
compare a stale fill against the already-updated `formalize_car.json` and
misread that as "rules unchanged".

After branch A the operator refills scenario/question and re-runs
`--refine-bundle`, which obtains fresh solver evidence.

### 4.4 Phase-2 refinement fills

A filled `refine_scenario.json` or `refine_question.json` is applied explicitly
with `--apply-refine`. The corresponding current phase JSON is backed up to
`scenario.prev.json` / `question.prev.json`, replaced with the refined content,
and the refinement fill is reset to a placeholder. The policy is not changed.
The operator then re-runs `--refine-bundle` so the revised typed claim reaches
Phase 3.

A filled policy-stage refinement and a filled phase-2 refinement in the same
directory are rejected rather than applied in an ambiguous order.

## 5. Files and manifest

| file | producer | notes |
|---|---|---|
| `refine_car.{prompt.txt,json}`, `*_refine_car.zip` | `--refine-bundle` | manifest `phases.refine_car` |
| `core_check.{prompt.txt,json}`, `*_core_check.zip` | `--refine-bundle` | manifest `phases.core_check` (+ `decision`, `core_rule_ids`) |
| `core_check.reviews.json` | `--apply-refine` (core_check) | last audit's reviews |
| `formalize_car.prev.json` | `--apply-refine` (A) | one slot |
| `refine_scenario.*`, `refine_question.*`, zips | `--refine-bundle` fallback or `--apply-refine` after unchanged policy audit | manifest `phases.refine_scenario`, `phases.refine_question` |
| `scenario.prev.json`, `question.prev.json` | `--apply-refine` (phase-2) | backup of replaced phase fill |

## 6. Limitations

- Phase-2 refinements are applied explicitly with `--apply-refine`; they are never auto-applied merely because a model filled the JSON.
- `R == E` is order-sensitive.
- One backup slot for `formalize_car.json`.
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
