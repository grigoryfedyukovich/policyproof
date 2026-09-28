# Refine mode

Specification of `--refine-bundle` and `--apply-refine` (`bench/arc_bench.py`).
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
| `--apply-refine DIR` | `refine_car.json` (must be filled), `formalize_car.json`, `manifest.json`, `refine_car.prompt.txt` | branch A or B of §4 |

`--refine-bundle DIR` is a strict superset of `--consume-bundle DIR`: it
recomputes the full consume pipeline itself; there is no artifact handed
from a previous consume run. Passing both flags with the same directory is
one action. `--apply-refine` is a distinct action and takes the same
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

### 2.2 Signal B — necessary-guard discharge failure

Defined for `Finding.VALID` only, when `_SMART_DENIAL_DUAL_CHECK` is set
(consume/refine runs), the sink is not load-bearing, the question matched,
the deterministic audit passed, and the premise is not the constant `true`.
`discharge_necessary_guards_with_scenario` (`rule_encoding_semantics.md`
§7.2) returns `guards_ok = False` iff some guard `G` with a recognized
necessity rule cannot be proven from the scenario with the necessity rules
removed. Set `N` = the rule ids of all recognized necessity rules for the
conclusion.

This signal does **not** identify the offending rule (the necessity rule is
correct; it is what detected the problem). Targets are the *candidate
over-broad rules*: every rule `r ∉ N` whose `consequent(r)` is exactly
`ref(s)` with `s` a symbol of the conclusion. Rules with compound or
negated consequents are not candidates. The reason text names the failed
guard(s); candidates are not ranked.

### 2.3 Outputs of Stage 1

`refine_car.prompt.txt` = `build_refine_car_prompt()` + `INPUT` JSON:
`translator_id`, `proposal_id`, `existing_atoms` (the exact contents of
`formalize_car.json` read at that moment), `refine_targets`. Contract given
to the model: locate the atom(s) behind each `rule_id`; revise **only**
those; leave every other atom unchanged unless another clear error is
found; return the **full** `{"atoms": [...]}` list, not a diff. The zip is
produced by the same isolated-pack mechanism as the other phases (leak
check, prompt hash recorded in the manifest).

## 3. Non-flagged encoding risk (composition-level)

`detect_ambiguous_same_outcome_sufficiency` (`rule_encoding_semantics.md`
§7.4) emits non-blocking ambiguities during composition for ≥2 distinct
single-condition sufficiency rules asserting the same outcome. They are
printed (`[AMBIGUITY:review]`) but are **not** refine targets and do not
affect `force_abstain`.

## 4. Stage 2: `--apply-refine`

Precondition: `refine_car.json` is filled (not the placeholder), else
`BenchConfigError`. Let `E` = `formalize_car.json["atoms"]` and `R` =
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

## 5. Files and manifest

| file | producer | notes |
|---|---|---|
| `refine_car.{prompt.txt,json}`, `*_refine_car.zip` | `--refine-bundle` | manifest `phases.refine_car` |
| `formalize_car.prev.json` | `--apply-refine` (A) | one slot |
| `refine_scenario.*`, `refine_question.*`, zips | `--apply-refine` (B) | manifest `phases.refine_scenario`, `phases.refine_question` |

## 6. Limitations

- Filled `refine_scenario.json`/`refine_question.json` are **not**
  applied automatically; the operator copies them over `scenario.json` /
  `question.json` and re-runs consume/refine.
- `R == E` is order-sensitive.
- One backup slot for `formalize_car.json`.
- Signal B candidates are heuristic (§2.2); compound or negated consequents
  are never candidates.
- Guard discharge does not cover the antecedent-positive/consequent-negated
  gating shape (`rule_encoding_semantics.md` §7.2.2).
- Composition ambiguities (§3) do not feed refine targets.
