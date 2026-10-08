# PolicyProof "B0+" — Sep-15 Architecture Plus Four Structural Protections

**Date:** 2026-10-07
**Hypothesis:** a small, expressive representation with a few structural soundness constraints can outperform a heavily gated refinement pipeline, and the Sep-15 run (30/3/4/0) is existing evidence that this is plausible.
**Implementation base:** `main`. Commit `20bc2b52bea2f7c3b9c393c9428d74e13ed2360b` (B0) is a historical code comparator candidate, not the branch point. The archived Sep-16 30/3/4/0 execution does not record its exact Git SHA.

**Evidence labels used below.** *Verified* means read directly in code or observed in the archived Sep-15 run. *Inferred* means derived from verified structure but not yet measured in a fresh B0+ corpus run. *Unknown* means it still requires that run. The non-solver prompt/coercion/metadata tests are executable independently; full Z3 fixtures require the project solver dependency.

---

## 1. Assessment of the direction

The direction is sound, and B0's own code shows why. B0's IR already supports three of your four protections, but its composer leaves those fields empty.

| Protection | IR field exists in B0? | What B0's composer does today (verified) |
|---|---|---|
| Typed actor/role | **No.** `AtomCondition` and `AtomAction` have only `label`, `polarity`/`modality`, `group` | Actor is whatever words land in the label slug |
| Guarded eligibility conditions | Yes, `Rule.guard` and `Expr.and/or` | Every rule gets `guard = TRUE`, and each atom carries exactly **one** condition |
| Exception/override attachment | Yes, `Rule.exceptions` is compiled in `z3_compiler`, typechecked, rendered, linted | `exceptions` is **never populated**; `relation: "exception"` becomes `implies(¬C, A)` |
| Clause-level provenance | Yes, `Rule.provenance` with `start`/`end` | Every rule gets `{span_id, start: 0, end: 0}` (whole span) |

So the work is mostly in the **composer and the atom prompt**, not the solver. That fits "keep the solver simple."

### Three caveats before corpus evaluation

1. **The 30 B0 TPs were not all scenario-conditioned proofs (verified).** Log audit found 21 policy-only/unconditional proof cores and 9 scenario-dependent TP cores. Recovering the raw count of 30 is therefore not the objective; B0+ should recover correct answers for source-faithful reasons.
2. **The four B0 FPs are now identified (verified).** `dev-65` lost an exception, `dev-125` lost actor/role identity, `dev-167` detached eligibility/list scope from the permission, and `dev-281` omitted a load-bearing 12-month restriction. See `b0plus_sep15_decision_drivers.md`. These directly motivate P1–P5.
3. **Precision at B0 scale is not statistically settled.** 33/37 = 89.2% (Wilson 95% interval roughly 75–96%). A smaller claim ("each demonstrated mechanism is fixed and fixture-tested; no new B0+ gate was added") remains more defensible until the fresh B0+ corpus run.

---

## 2. The four failure mechanisms (as they appear in B0 code)

| # | Mechanism | Where it comes from (verified) | Consequence (inferred) |
|---|---|---|---|
| M1 | **Actor collapse** | No actor field; "only the Court may X" becomes one action label | The restriction is swallowed into an unconditional action symbol; wrong actor can match a question |
| M2 | **Conjunction collapse** | One condition per atom, so "A and B grant O" is split into `A → O` and `B → O` | Compiles to `A ∨ B → O`; a scenario with only A is VALID |
| M3 | **Exception becomes an alternative** | `relation_expr("exception")` returns `implies(¬ant, cons)` as a standalone rule | The exception never defeats the main rule; B ∧ C still yields A |
| M4 | **Scope swallowed into the label** | Labels like "claim AIA … apart from cars" accepted as one clean action | Restriction lost; unconditional rule asserted |
| M5 | **No clause locality** | Provenance is whole-span | Cannot check where an exception sits relative to its rule; weak audit trail |

`relation: "necessary"` compiles to `¬ant → ¬cons` (`necessity_implies`). That is sound and should be kept unchanged.

---

## 3. Design

All changes keep B0's philosophy: direct, readable policy propositions as Boolean symbols, with positive labels and polarity or modality carrying negation. The symbol ids for applicant-actor atoms must stay identical to B0 so existing behavior is unchanged where nothing is wrong.

### P1 — Typed actor/role (fixes M1, part of M4)

Schema (`backend/app/llm/schemas.py`):

```python
Actor = Literal["applicant", "employer", "agency", "court", "authority", "other"]

class AtomCondition(BaseModel):
    ...                                  # existing fields unchanged
    actor: Actor = "applicant"
    actor_label: str | None = None       # required when actor == "other"

class AtomAction(BaseModel):
    ...
    actor: Actor = "applicant"
    actor_label: str | None = None
    exclusive: bool = False              # "only <actor> may ..."
```

Composer: include the actor in the canonical id only when it is not `applicant`, e.g. `may_court_hand_over_management` for actions and `has_employer_approval_received` for facts. Applicant ids stay byte-identical to B0. A condition-level actor on a Boolean expression scopes every fact node in that expression; if different facts have different actors they must be represented as separate typed conditions rather than one actor-scoped tree.

Matching: the question's actor defaults to `applicant`. A candidate sink whose actor differs is not a match, and the result is an abstention with the concrete reason `actor_mismatch`. This belongs in the existing deterministic semantic audit (`_deterministic_semantic_audit` in `arc_bench.py`; confirm it exists in B0 before editing).

`exclusive` ("only the Court") is recorded and surfaced in the unsupported/diagnostic output but does **not** generate negative rules for other actors in v1. Add that only if a fixture demands it.

### P2 — Guarded eligibility conditions (fixes M2)

```python
class AtomEnvelope(BaseModel):
    ...
    conditions: list[AtomCondition] = []              # new
    condition_logic: Literal["all", "any"] = "all"
    # legacy single `condition` stays accepted and is folded into `conditions`
```

Composer: build `antecedent = And(conds)` or `Or(conds)` and emit one rule. **Keep the `implies(antecedent, action)` shape with `guard = TRUE`.** Downstream heuristics (sink detection, relevant-symbol extraction, evidence tracking) inspect that shape. The semantics are identical to putting the conditions in `guard`.

Update the atom prompt: "a clause with several conditions is ONE atom with `conditions` and `condition_logic`; never split a conjunction across atoms." This removes M2 at the source, so the fragmentation gate from the current repo is not needed.

### P3 — Explicit exception/override attachment (fixes M3)

```python
class AtomEnvelope(BaseModel):
    ...
    exceptions: list[AtomCondition] = []   # "unless ..." conditions of THIS atom's rule
    overrides: int | None = None           # for a separate exception clause: index of the atom it defeats
    source_quote: str | None = None        # see P4
```

Composer is two-pass:

1. Emit one rule per action atom, keyed by atom index and action symbol.
2. For each exception: attach `ref(C)` (or `not_ref(C)` for negative polarity) to `Rule.exceptions` of the target rule(s). A separate exception clause attaches via `overrides`; an inline "unless" via the atom's own `exceptions`.

The existing compiler already semantics-checks this: `Implies(And(guard, Not(Or(exceptions))), assertion)`.

If an exception **cannot** be attached (no `overrides`, no matching action), do not emit it as an alternative rule. Instead:

- add it to `unsupported_fragments` with reason `exception without attachable target`;
- record the affected action symbol in a taint set;
- abstain **only** when the queried action is in that taint set, with reason `unattached_exception` and the exception text. This is concrete, item-local evidence of incompleteness.

### Decision D1 — what an unmentioned exception means (the main lever)

With attached exceptions, a scenario that is silent about C leaves C free, so `B → A` is no longer entailed. The result is SAT-but-not-entailed and an abstention, and TPs that B0 got through M3 disappear.

| Option | Behavior | Trade-off |
|---|---|---|
| `classical` | exception free, so abstain | sound, lowest coverage |
| `normal-case` | assume `¬C` for exception symbols the scenario does not mention | restores coverage but is an explicit assumption; wrong when the scenario omitted a trigger |

Recommendation: implement both behind `--exception-default {classical,normal-case}`, default `classical` for soundness reporting, and measure `normal-case` as a separate configuration.

Implement `normal-case` at premise construction, not in the solver: before `verify_claim`, conjoin `Not(ref(e))` onto the premise for each exception symbol not mentioned by the premise. Tag every committed answer with its assumption set, for example `Assumptions: exception_default=normal-case; assumed_absent={...}`. Then precision can be computed per assumption class, which is the only way to learn whether `normal-case` is safe.

This is probably where most of B0's yes-coverage came from, so it should be tested early (Section 4, Step 1).

### P4 — Clause-level provenance (fixes M5)

Add `source_quote` per atom (verbatim). The composer resolves it with an exact `str.find` on the policy text and writes `{span_id, start, end}`. If the quote is not found, record `provenance_unresolved` as a **diagnostic only**: it is not an abstention gate. Use provenance for:

- reporting which clauses an unsat core relied on;
- checking that an attached exception sits in the same clause or an adjacent one (diagnostic).

### P5 — Scope-swallow guard on labels (small, proven, from Step 24)

Port the "scope in the label" check from the current repo (`restrictive` regex in `deterministic_target_structure_audit`, ≈ `arc_bench.py:5668`) to the composer. A label matching it is **not** accepted as an unconditional action; it goes to `unsupported_fragments` with the exact source text.

Limit the check to labels (not whole clauses). The pattern includes bare `only`, `if`, `when`, `before` and `after`, so measure how many B0 labels it would reject before adopting it.

---

## 4. Abstention policy for B0+

An answer may abstain only when the reason names a **specific item-local artifact** (a quote, symbol or rule). No corpus-level, lexical-topic or "possibly material" gates.

| Keep from B0 | Add (concrete evidence only) | Do not add |
|---|---|---|
| Phase-1 ERROR diagnostics | `actor_mismatch` | policy-overlap lexical gate |
| Unmatched question | `unattached_exception` (queried action only) | fragmentation gate (obsolete after P2) |
| Deterministic semantic audit failure | label with swallowed scope on the queried action (becomes unmatched) | scenario/question "structural issue" vetoes |
| `sink_load_bearing` | | unconditional ambiguity or question-leftover vetoes |
| Polarity, narrow-permission, tautology gates | | action-identity refinement |
| B0's conclusive-finding carve-outs for scenario/question leftovers and ambiguity | | policy-materiality review, proof-trust stages, core-check prompts, progressive refinement |

---

## 5. Implementation steps

### Step 0 — Setup

1. Continue on `main`; tag or record the exact main SHA used for each B0+ experiment.
2. Keep `20bc2b52bea2f7c3b9c393c9428d74e13ed2360b` as immutable B0 comparison data rather than rebasing implementation work onto it.
3. Preserve the audited Sep-15 item table and decision-driver report as the historical baseline for per-item transition analysis.

### Step 1 — TP-at-risk analysis on B0 artifacts (before writing P1–P4)

No LLM calls are needed. For each of B0's 30 TP, 3 TN and 4 FP, derive from the stored atoms and the proof core rule ids:

| Flag | Test |
|---|---|
| `core_uses_exception_atom` | any core rule built from an atom with `relation == "exception"` |
| `or_collapse_candidate` | the outcome symbol is concluded by ≥ 2 rules whose antecedents are different single conditions |
| `scope_in_label` | an action label matches the P5 regex |
| `actor_in_label` | the label contains an actor phrase ("the Court", "your employer", "agency", "only …") |

Report counts per class for TP, TN and FP. This answers three questions at once:

- how many of the 30 TPs sit on collapses P2/P3 will remove (the real ceiling for `classical`);
- whether the four FPs line up with M1–M4;
- whether `normal-case` (D1) is likely to be needed.

### Step 2 — Implement P2, P3, P1, P4, P5 as separate commits

Order: P2, then P3 (the largest behavior change), then P1, P4, P5. Each commit:

- touches only `schemas.py`, `relation_rules.compose_envelope_from_atoms`, the CAR prompt text, and (P1 only) the deterministic audit;
- keeps `exceptions`/`guard` consumers untouched, since the IR is already supported;
- includes composer unit tests that use recorded atoms (no LLM, no z3), e.g. an atom list with an `overrides` index producing a rule with `exceptions=[ref(C)]`.

Change the prompt only for the new fields and relation guidance; keep everything else byte-identical so the B0 comparison stays clean. Diff the prompt against B0 in the commit message.

### Step 3 — One fixture per mechanism (needs z3)

Hand-written minimal policies, run end-to-end through the compiler and `verify_claim`:

| Fixture | Policy | Scenario | Expected |
|---|---|---|---|
| M1 actor | "Only the Court can hand over management." | applicant asks "can I hand over management?" | not a committed yes (`actor_mismatch` or no sink) |
| M2 conjunction | "You can claim if you are over 18 and a UK resident." | over 18 only | not VALID |
| M3 exception | "You can claim if B. You cannot claim if C." | B and C | not VALID |
| M3 default | same | B only | `classical`: not VALID; `normal-case`: VALID with `assumed_absent={C}` |
| M4 scope | "Claim AIA on any equipment apart from cars." | any | label rejected into unsupported; no unconditional rule |
| M3 unattached | exception clause with no attachable target | any | abstain on the queried action with `unattached_exception` |

These are the "eliminate each mechanism individually" tests. Add one per FP once Step 0 identifies them.

### Step 4 — Re-extract and evaluate

1. Run CAR extraction once over the 143 binary items with the new prompt. This is the only LLM-heavy step.
2. Replay the solver offline under `classical` and `normal-case` on that single extraction (cheap).
3. Report, against B0 on the same 143 items: committed and pre-gate TP/TN/FP/FN, ABSTAIN, and the item-level transition table (B0 verdict → B0+ verdict).
4. Explain every lost TP by mechanism, and classify every remaining FP.
5. Track the schema-validation failure rate for the richer atom schema as its own number.

### Step 5 — Validation discipline

- Do not add or relax any gate to fix a single named item; every change needs a mechanism, a fixture and a prediction made before the run.
- Use the held-out split (`make_heldout_split.py`; restore it from git) once, on a frozen configuration.
- Report `normal-case` results separately from `classical`, tagged by assumption set.
- Fresh train-split items are the only route to a real precision claim; the 143 dev items were seen during B0's design.

---

## 6. Risks

| Risk | Mitigation |
|---|---|
| The fixes remove TPs that depended on collapses | Expected; quantified in Step 1; `normal-case` is the explicit, tagged lever |
| `normal-case` is an unsound assumption in some items | Tag every answer with its assumptions; measure precision per assumption class; keep `classical` as the sound reference |
| Richer atom schema raises LLM extraction errors (list-valued conditions, actor mislabels) | Measure schema failures; keep legacy `condition` accepted; add examples to the prompt only for the new fields |
| Actor typing over-restricts matching | Default `applicant`; mismatch is a concrete reason; review the abstentions it causes in Step 4 |
| Drift back toward many gates | Apply the Section 4 rule: no gate without a named item-local artifact |

## 7. Not verified

- No code was run, including the existing tests.
- That `arc_bench.py`'s `car_monolithic` path uses `compose_envelope_from_atoms` with no other pass attaching exceptions. Check by reading the call chain from `services.py` (≈ line 943) to the composer.
- That B0's `arc_bench.py` contains `_deterministic_semantic_audit`. It exists in the current repo; confirm in B0 before wiring P1.
- Exact corpus-level B0+ TP/TN/FP/FN under `classical` and `normal-case`; this requires one fresh B0+ extraction/replay.
- Which of the 21 policy-only B0 TPs remain source-faithful after P1–P5, and which were artifacts of structural collapse.
