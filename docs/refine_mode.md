# Refine mode (`--refine-bundle`)

This document specifies exactly what `--refine-bundle` does, how it relates
to `--consume-bundle`, what it writes, what it does **not** do yet, and how
it was validated — including a concrete, realistic failure mode discovered
while validating it. It supersedes any looser description given elsewhere
in conversation.

## 1. What it is

`--refine-bundle DIR` is **not a second stage that runs after
`--consume-bundle` has already produced output.** It is a full replacement
for `--consume-bundle DIR` on the same bundle directory: it performs the
*entire* consume computation itself (parses `formalize_car.json` +
`scenario.json` + `question.json`, composes the `PolicyModule`, runs
`verify_claim`, runs the necessary-guard discharge check) — identical to
what `--consume-bundle DIR` does — and then, in that same run, if either of
two signals below fired, it additionally writes a refine pack. If neither
signal fired, it prints a message and writes nothing extra.

`--refine-bundle` is a **strict superset** of `--consume-bundle`. There is
no intermediate artifact that a prior `--consume-bundle` run "hands off" to
a later `--refine-bundle` run; each invocation recomputes everything from
the same three input JSON files.

### Practical usage

- Use `--refine-bundle DIR` from the start instead of `--consume-bundle
  DIR` — you get the same verdict output, plus the refine pack when
  warranted, at no extra cost (consume has no LLM calls; it is
  deterministic and cheap to rerun).
- Or run `--consume-bundle DIR` first, and if the console output shows a
  suspect-rule warning or `Guard discharge: FAIL`, rerun the same command
  with `--refine-bundle DIR` swapped in (or added — pointing both flags at
  the same directory collapses to one run, not an error).

## 2. The two "wrong rule" signals

`identify_refine_targets` (in `bench/arc_bench.py`) combines two
independent signals into a single `[{"rule_id", "reason"}, ...]` list. They
are attributed differently because they come from different mechanisms and
name the offending rule with different degrees of confidence.

### 2.1 Suspect rules (`Evidence.suspect_rule_ids` / `suspect_rule_reasons`)

Produced by `app.verifier.verification._find_suspect_rules`, **only when
the finding is `SATISFIABLE_BUT_NOT_ENTAILED`**. For each rule that shares
a symbol with the question's conclusion, the rule is reported as suspect if
it did not actually fire in the SAT witness where the conclusion came out
false — accounting for the rule's `guard`, `exceptions`, and antecedent
together (not the antecedent alone; see §5 on what this session fixed),
and only when firing that rule's consequent would actually have made the
conclusion true (a rule that asserts the *opposite* of the conclusion is
never flagged, however coincidentally it shares a symbol).

This directly names the exact rule. Reason text is one of: `"guard
evaluated FALSE in the SAT model"`, `"an exception evaluated TRUE in the
SAT model"`, or `"premise/antecedent evaluated FALSE in the SAT model"`.

### 2.2 Necessary-guard discharge failure (`necessary_guard_abstain`)

Produced by `discharge_necessary_guards_with_scenario`, **only when the
finding is `VALID`**. This is the "beer example" soundness gate: even when
the primary check says the conclusion is entailed, if the policy also
contains a *necessity* rule (`C → G`, i.e. "G is required for C") for some
guard `G`, that `G` must be independently derivable from the scenario
*without* relying on the very rules that derived `C` — otherwise an
over-broad sufficiency rule (e.g. "having $3 alone lets you buy beer,"
omitting the age requirement) can silently prove `C` while the necessity
rule then looks like it also "proves" `G`, when in fact the scenario never
established `G` at all.

**This signal does not name the exact offending rule** the way §2.1 does.
The necessity rule (`C → G`) is not at fault — it is what caught the
problem. The actual over-broad rule is *some other* rule that asserts the
conclusion. Because the verifier does not expose a proof trace, every
*other* rule that asserts the conclusion and is not itself necessity-shaped
is listed as a candidate, with the specific failed guard(s) named in the
reason so a reviewer can judge which one is actually over-broad:

> `"Candidate over-broad rule: asserts the conclusion, but the scenario
> cannot independently establish a condition the conclusion is supposed to
> require (<guard name> (rule <necessity rule id> → <finding>; ...)). This
> rule may be missing a required guard."`

If more than one other rule asserts the conclusion, all of them are listed
as candidates — refine mode does not guess which one is actually wrong.

## 3. What gets written, and where

When `identify_refine_targets` returns a non-empty list,
`maybe_write_refine_bundle` writes, into the same bundle directory:

| File | Contents |
|---|---|
| `refine_car.prompt.txt` | The system prompt (§4) — fixed, `build_refine_car_prompt()` |
| `refine_car.json` | Placeholder, to be filled by whatever process consumes the prompt |
| `dev-*_refine_car.zip` | Isolated pack: `refine_car.prompt.txt` + a leak-checked JSON blob containing `translator_id`, `proposal_id`, `existing_atoms` (the **exact, unmodified** contents of `formalize_car.json`, read fresh off disk), and `refine_targets` |

`manifest.json`'s `"phases"` map gains a `"refine_car"` entry (same shape
as `formalize_car`/`scenario`/`question` entries: prompt hash, path, etc.),
via the same `_write_isolated_phase_pack` mechanism used for the other
three phases.

When the target list is empty, nothing is written; the console prints
`Refine bundle: nothing to refine (no suspect rules, no necessary-guard
discharge failure).`

## 4. The `refine_car.prompt.txt` contract

`build_refine_car_prompt()` instructs the model to:

1. Given `existing_atoms` (the full prior `formalize_car.json`) and
   `refine_targets` (the `{rule_id, reason}` list from §2), find the
   atom(s) responsible for each flagged `rule_id` (rule ids are
   deterministic hashes of an atom's condition/action/relation; if a
   `rule_id` can't be mapped with confidence, revise whichever atom's
   condition/action most plausibly matches the reason given).
2. Revise **only** those atom(s).
3. Leave every other atom **exactly** as it was, unless an additional,
   clear error is found while reviewing — no speculative or stylistic
   changes.
4. Return the **full** corrected atom list (not a diff) in the same
   `{"atoms": [...]}` shape.

## 5. Current gap: no automatic apply-back

Refine mode only *writes* the prompt/placeholder/zip. There is currently
**no automated step** that takes a filled `refine_car.json` and (a)
applies its corrected `atoms` back into `formalize_car.json`, (b) resets
the relevant manifest entries, and (c) re-runs verification to confirm the
fix. That hand-off is manual today. (Flagged previously; not yet built —
say the word if you want an `--apply-refine DIR` command for this.)

## 6. Validation performed this session

Two things were checked, per the concern that changing `relation_rules.py`
(action-only atoms no longer compiling to unconditional `TRUE→outcome`
rules — see prior session notes) could change how rules/guards appear in
the compiled formula and thereby affect suspect-rule identification or
guard discharge.

### 6.1 Direct interaction: none found, one caveat

- Both composers (`compose_envelope_from_atoms`,
  `compose_envelope_from_trees`) always emit `guard = TRUE` and never emit
  `exceptions` — confirmed by grepping every `"guard":`/`"exceptions":`
  literal in `relation_rules.py`. This session's `_find_suspect_rules` fix
  (accounting for guard/exceptions, not just the antecedent) is correct
  and covered by unit tests, but for CAR-atom-derived policies it is
  currently inert: non-trivial guards only occur in hand-authored modules
  (e.g. `backend/app/examples.py`'s park-policy rules), not in anything
  `arc_bench.py` composes from LLM output.
- The action-only-atom fix means the specific "bare unconditional grant"
  failure mode now gets caught **earlier**, by the primary check itself
  (the conclusion symbol is simply unconstrained, so `F ∧ ¬conclusion` is
  trivially satisfiable → `SATISFIABLE_BUT_NOT_ENTAILED`), so
  necessary-guard discharge is invoked *less* often for that specific
  cause than before. This is expected and correct, not a regression: the
  two mechanisms cover overlapping but not identical failure modes (bare
  unconditional grants vs. under-conditioned-but-not-unconditional
  grants), and the primary check now handles the former on its own.

### 6.2 A real, realistic failure mode found by this validation

Composing actual CAR atoms (not hand-built `Rule` objects) surfaced a
concrete, pre-existing risk in the CAR atom schema itself, unrelated to
the `relation_rules.py` fix but directly relevant to how guards can appear
in the compiled formula:

A single CAR atom's `condition` is always one label → one symbol (or its
negation) — there is no native "AND of two existing symbols" condition.
`services.py`'s prompt guidance offers two ways to encode a source clause
with an AND/OR of conditions:

1. One atom whose condition **label** states the combination in prose
   (e.g. `"is at least 21 years old and has at least $3"`).
2. Multiple atoms that share the exact same action label, one per
   conjunct/disjunct.

Verified concretely (both by direct composition and by running the result
through `verify_claim` / `discharge_necessary_guards_with_scenario`):

- **Option 1** compiles the compound label into a **brand-new, disconnected
  symbol** (`is_at_least_21_years_old_and_has_at_least_3`) with no logical
  connection to the individually-declared `is_at_least_21_years_old` /
  `has_at_least_3` symbols used by separate `necessary` atoms for the same
  action. If the scenario only asserts the atomic facts (not the opaque
  compound symbol), the sufficiency rule never fires and the primary check
  correctly abstains — safe, but the resulting `suspect_rule_ids` entry
  points at "this rule didn't fire" rather than diagnosing the real
  cause (a missing bridge between the compound symbol and the atomic
  facts).
- **Option 2, applied to an AND-conjunction under `enables`, is a genuine
  bug**: two independent `X → C` rules encode `(X ∨ Y) → C`, not
  `(X ∧ Y) → C`. This was reproduced exactly: composing
  `is_at_least_21_years_old → may_buy_the_beer` and `has_at_least_3 →
  may_buy_the_beer` as separate atoms, then asking whether someone with
  only `has_at_least_3 = True` (not 21) may buy, returns `VALID` from the
  primary check (a real over-claim). `_find_suspect_rules` does **not**
  catch this (it only reports for `SATISFIABLE_BUT_NOT_ENTAILED`, and this
  case is `VALID`). `discharge_necessary_guards_with_scenario` **does**
  catch it: `guards_ok = False`, correctly naming
  `is_at_least_21_years_old` as the unestablished guard, forcing an
  abstain instead of the wrong `VALID`/PASS.

This is the clearest evidence that necessary-guard discharge is pulling
real weight, not just guarding against a hand-built hypothetical: it is
the only one of the two verifier-level signals that catches this
particular, realistic mis-encoding.

**Fixed this session** (was previously flagged as an open question, not yet
fixed — now resolved): `_CAR_ATOM_HARD_CONSTRAINTS` and `CAR_LIST_PROMPT`
in `services.py`, and the matching inline copies in `bench/arc_bench.py`'s
`build_atom_prompt()` and `build_policy_unit_prompt()`, now explicitly
restrict option 2 (parallel same-action atoms/rules) to the two
combinations where it's sound — OR with enables/obligation, AND with
necessary — and forbid it for the other two (AND with enables/obligation,
OR with necessary), instructing a single compound-label atom for those
instead. Locked in by
`tests/test_services_boolean_combination_guidance.py` and two new tests in
`tests/test_arc_bench_vocab.py`.

## 7. Step-by-step workflow (current state)

1. `--emit-bundle DIR` → fill `formalize_car.json`.
2. `--advance-bundle DIR` → fill `scenario.json`, `question.json`.
3. `--refine-bundle DIR` (or `--consume-bundle DIR`) → get the verdict.
4. If the console shows a suspect-rule warning or `Guard discharge: FAIL`,
   rerun with `--refine-bundle DIR` (if not already used in step 3) to
   write `refine_car.prompt.txt` + `refine_car.json` + the isolated zip.
5. Send `dev-*_refine_car.zip` to an LLM (or hand-fill `refine_car.json`
   directly) per the contract in §4.
6. **Manual step (§5):** copy the corrected `atoms` from `refine_car.json`
   into `formalize_car.json`, then go back to step 3 to re-verify.
