# Refine mode

> **Benchmark-isolation status (current runner): disabled.** The historical
> `--refine-bundle` / `--apply-refine` design below selects suspect/core rules
> using the downstream question and verifier result. Feeding those signals back
> into policy formalization is query-guided adaptation, so `bench/arc_bench.py`
> now rejects both flags for comparable benchmark runs. Use `--consume-bundle`
> for scoring. The specification below is retained only to document the legacy
> diagnostic machinery; it must not be used to produce benchmark scores.


Specification of `--refine-bundle` and `--apply-refine` (`bench/arc_bench.py`).
Stage 1 has two independent producers: the refine_car signals (§2.1–2.2, for a
verdict that looks wrong) and the core check (§2.4, for a definite yes/no).
Compilation semantics referenced here (`⟦·⟧`, firing condition, §7.x) are
defined in `docs/rule_encoding_semantics.md`.

## 1. State machine

Bundle directory phases: `formalize_car` (rules) → `scenario` → `question`
→ consume. Refine mode adds three phases: `refine_car`, `refine_scenario`,
`refine_question`. Ordering invariants:

1. **Rules first.** `refine_scenario`/`refine_question` are never produced
   before `refine_car` has been filled and applied.
2. **Rules changed ⟹ scenario and question are re-derived, unconditionally**
   (§4.1), even if their previous fills were correct.
3. **Rules unchanged ⟹ scenario and question are refined** with new,
   refine-specific prompts (§4.2), because a rules-side fix has been ruled
   out.

| command | reads | writes |
|---|---|---|
| `--consume-bundle DIR` | `formalize_car.json`, `scenario.json`, `question.json` | verdict only |
| `--refine-bundle DIR` | same as consume | verdict **plus**, iff §2 yields ≥1 target: `refine_car.prompt.txt`, `refine_car.json` (placeholder), `*_refine_car.zip`, manifest entry `phases.refine_car` |
| `--apply-refine DIR` | exactly one of `refine_car.json` / `core_check.json` (filled), `formalize_car.json`, `manifest.json`, the matching `*.prompt.txt` | branch A or B of §4, or §4.3 |

`--refine-bundle DIR` is a strict superset of `--consume-bundle DIR`: it
recomputes the full consume pipeline itself; there is no artifact handed
from a previous consume run. Passing both flags with the same directory is
one action. `--refine-bundle` additionally writes a `core_check` pack (§2.4)
when the solver reached a definite yes/no; `--no-core-check` turns that off.
`--apply-refine` is a distinct action and takes the same
`--item`/`--formalize-mode` arguments as `--advance-bundle` (it needs the
item's scenario/question text and evidence to re-run advance).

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

Precondition: exactly one of `refine_car.json` / `core_check.json` is filled
(not the placeholder), else `BenchConfigError`; both filled is refused rather
than guessed at (see §2.4, Stale fills). The text below describes
`refine_car.json`; `core_check.json` is §4.3. Let `E` = `formalize_car.json["atoms"]` and `R` =
`refine_car.json["atoms"]`.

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

`formalize_car.json`, `scenario.json`, `question.json` are not modified.
For `phase ∈ {scenario, question}`, `write_refine_bundle_for_phase` writes
`refine_<phase>.prompt.txt`, a placeholder `refine_<phase>.json`, and an
isolated zip, where:

- **system prompt** = the original `<phase>.prompt.txt` system prompt,
  recovered exactly by `_split_phase_prompt_file` (inverse of
  `_write_isolated_phase_pack`: header, `"="*72`, `system_prompt`,
  `"\n\nINPUT:\n"`, JSON) + `build_refine_addendum(phase)`. Reusing the
  original prompt guarantees the response is held to the same schema
  variant (group handling, permission/ban and speech-act rules) that
  produced the original fill.
- **INPUT** = `translator_id`, `proposal_id`, `existing_<phase>` (current
  `<phase>.json`), `refine_targets` (recovered from `refine_car.prompt.txt`,
  i.e. the same diagnostic as Stage 1).

Addendum contract: the model is told the rules were found not at fault;
asked to check, per phase, whether the diagnostic could stem from the
translation (scenario: fact omitted, wrong polarity, outcome symbol
asserted as a bare fact; question: wrong outcome symbol selected, `matched`
misset, polarity/speech-act inverted); to return the full corrected content
if so, or `existing_<phase>` unchanged byte-for-byte if not. It must not
add fields: the scenario/question envelopes reject unknown fields
(`extra="forbid"`), so a filled `refine_<phase>.json` is a drop-in
replacement for `<phase>.json`.

Both refine packs are always written together; either may be returned
unchanged.

### 4.3 `core_check.json`

Let `E` and `R` be as above (`R = core_check.json["atoms"]`; `reviews` is
archived to `core_check.reviews.json` either way).

- `R == E`: the audit confirmed the core encoding. Nothing is modified and no
  Stage 2 is written. The verdict's rules were audited and kept, so there is no
  reason to suspect scenario/question the way branch B does. A `revise` verdict
  with unchanged atoms is warned about and treated as unchanged.
- `R ≠ E`: branch A (§4.1), unchanged. Warnings: atoms changed outside the
  audited `atom_index` set (the prompt only allows that for text no atom
  encodes), or atoms changed with no `revise` review.

Branch A now also resets the fill it consumed (`refine_car.json` or
`core_check.json`) to a placeholder once it is applied. Otherwise a second
`--apply-refine` would compare the stale fill against the already-updated
`formalize_car.json`, see them equal, and misread that as "rules unchanged".

After branch A the operator refills scenario/question and re-runs
`--refine-bundle`, which audits the new core. The loop ends at a fixed point:
the core check returns the atoms unchanged.

## 5. Files and manifest

| file | producer | notes |
|---|---|---|
| `refine_car.{prompt.txt,json}`, `*_refine_car.zip` | `--refine-bundle` | manifest `phases.refine_car` |
| `core_check.{prompt.txt,json}`, `*_core_check.zip` | `--refine-bundle` | manifest `phases.core_check` (+ `decision`, `core_rule_ids`) |
| `core_check.reviews.json` | `--apply-refine` (core_check) | last audit's reviews |
| `formalize_car.prev.json` | `--apply-refine` (A) | one slot |
| `refine_scenario.*`, `refine_question.*`, zips | `--apply-refine` (B) | manifest `phases.refine_scenario`, `phases.refine_question` |

## 6. Limitations

- Filled `refine_scenario.json`/`refine_question.json` are **not**
  applied automatically; the operator copies them over `scenario.json` /
  `question.json` and re-runs consume/refine.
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
