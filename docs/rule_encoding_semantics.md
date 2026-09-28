# Rule encoding semantics: JSON `Expr`/`Rule` → SMT (Z3)

Formal specification of the compilation from the closed DSL AST
(`app.dsl.ast`) to Z3 terms and constraints (`app.compiler.z3_compiler`),
the independent evaluator over the same AST (`app.compiler.evaluator`),
and the decision procedure built on both (`app.verifier.verification`).
Source of truth is the code cited at each section; this document adds no
behavior, it states the existing behavior precisely.

Scope boundary: this document covers ⟦·⟧ (the Expr → Z3 semantic
function), the independent evaluator, and the decision procedure built on
them. It does **not** cover which `Rule` objects a natural-language atom
becomes — that step (`app.policy_builder.relation_rules`) runs entirely
before compilation and emits ordinary `Rule` objects with no distinguished
status. §7.3 states this boundary precisely: the compiler has no notion of
"necessity" or "sufficiency" and applies the identical ⟦·⟧ to every
`implies` node regardless of the composer-assigned relation.

## 1. Expr grammar

`Expr` (`app.dsl.ast.Expr`) is one closed, non-recursive-by-name pydantic
model; `op: ExprOp` selects which of its optional fields are populated and
meaningful (`FrozenModel`, `extra="forbid"`). Fields not listed for a
given `op` are `None`/empty and MUST be ignored.

| `op` | populated fields | arity | sort rule (`infer_sort`) |
|---|---|---|---|
| `ref` | `symbol_id: str` | 0 | sort of the declared symbol |
| `bool` | `bool_value: bool` | 0 | `Bool` |
| `int` | `int_value: int` | 0 | `Int` |
| `real` | `real_value: Rational` | 0 | `Real` |
| `enum` | `enum_id: str`, `enum_member: str` | 0 | `Enum(enum_id)` |
| `not` | `arg: Expr` | 1 | `arg: Bool → Bool` |
| `and` | `args: tuple[Expr,...]` | *n* | all `Bool → Bool` |
| `or` | `args: tuple[Expr,...]` | *n* | all `Bool → Bool` |
| `implies` | `antecedent: Expr`, `consequent: Expr` | 2 | both `Bool → Bool` |
| `eq`, `ne` | `left: Expr`, `right: Expr` | 2 | sorts compatible (§1.1) `→ Bool` |
| `lt`, `le`, `gt`, `ge` | `left`, `right` | 2 | both numeric, promoted (§1.1) `→ Bool` |
| `add`, `mul` | `args` | *n* ≥ 1 | all numeric, promoted `→ Int` or `Real` |
| `sub` | `left`, `right` | 2 | numeric, promoted `→ Int` or `Real` |
| `div` | `left`, `right` | 2 | numeric `→ Real` always (§2.4) |
| `forall`, `exists` | `group_id: str`, `attribute: str` | 0 | `Bool`; only in a `Claim`, never in a compiled `Rule` (§4) |

`Rational` is an exact reduced fraction (`numerator: int`,
`denominator: int`, GCD-reduced and sign-normalized by its own validator).

### 1.1 Sort compatibility and promotion (`typecheck._compatible`, `_promote`)

`Bool` and `Enum(e)` are compatible only with themselves. `Int`/`Real` are
mutually compatible; `_promote(Int, Real) = Real`, `_promote(Int, Int) =
Int`. `eq`/`ne` require `_compatible(left, right)`; `lt/le/gt/ge` and
`add/sub/mul` require `_is_numeric` after promotion (`ADD`/`MUL` reject a
non-numeric promoted result explicitly).

### 1.2 Complexity limits (`typecheck.py`, enforced pre-compilation)

`MAX_EXPRESSION_DEPTH = 64`, `MAX_EXPRESSION_NODES = 10_000`,
`MAX_ARITHMETIC_DEGREE = 4`, `MAX_GROUP_MEMBERS = 64`. Exceeding any of
these raises `DSLComplexityError` (→ `Finding.TOO_COMPLEX`, §6).

### 1.3 Well-formedness rejected before compilation (`validate_rule`)

A `Rule`'s `guard`, each of its `exceptions`, and its `assertion` must each
independently type as `Bool` and must contain no `forall`/`exists`
(`_reject_group_refs`): "rules are compiled once and reused across many
claims, but a group's cardinality is only known per-claim." Quantifiers
are legal only inside a `Claim.premise`/`Claim.conclusion`.

## 2. `Expr` → Z3: the semantic function ⟦·⟧

(`app.compiler.z3_compiler.compile_expr`, `symbols: Z3Context.symbols`
from `compile_policy`). One Z3 constant per declared symbol:
`Bool → BoolSort`, `Int → IntSort`, `Real → RealSort`,
`Enum(e) → IntSort` (ordinal-encoded, §2.3). `gi` below is
`group_instantiations: Mapping[group_id, GroupInstantiation]`, threaded
through recursively; empty for every compiled `Rule` (§1.3).

```
⟦ref(s)⟧            = symbols[s]
⟦bool(b)⟧            = BoolVal(b)
⟦int(n)⟧             = IntVal(n)
⟦real(r)⟧            = Q(r.numerator, r.denominator)
⟦enum(e, m)⟧          = IntVal(ordinal(e, m))
⟦not(a)⟧             = ¬⟦a⟧
⟦and(a₁..aₙ)⟧          = ⟦a₁⟧ ∧ .. ∧ ⟦aₙ⟧          (Z3 And([...]))
⟦or(a₁..aₙ)⟧           = ⟦a₁⟧ ∨ .. ∨ ⟦aₙ⟧          (Z3 Or([...]))
⟦implies(a, c)⟧        = ⟦a⟧ → ⟦c⟧               (Z3 Implies)
⟦eq(l, r)⟧            = ⟦l⟧ = ⟦r⟧
⟦ne(l, r)⟧            = ⟦l⟧ ≠ ⟦r⟧
⟦lt/le/gt/ge(l, r)⟧     = ⟦l⟧ </≤/>/≥ ⟦r⟧
⟦add(a₁..aₙ)⟧          = Σ ⟦aᵢ⟧                  (Z3 Sum)
⟦sub(l, r)⟧            = ⟦l⟧ − ⟦r⟧
⟦mul(a₁..aₙ)⟧          = Π ⟦aᵢ⟧    result sort Real iff any argᵢ has sort Real
⟦div(l, r)⟧            = toReal(⟦l⟧) / toReal(⟦r⟧)   (§2.4)
⟦forall(g, attr)⟧       = ⋀_{m ∈ members(gi[g])} V(m, attr)
⟦exists(g, attr)⟧       = ⋁_{m ∈ members(gi[g])} V(m, attr)
```

### 2.1 Enum encoding

Each `EnumDecl`'s members are mapped to `{0, .., |members|−1}` in
declaration order (`enumerate(enum.members)`, `compile_policy`). A base
constraint `Or([var == v for v in ordinals])` is added per enum-sorted
symbol (§3), so the underlying `IntSort` variable cannot take a value
outside the enum's range — Z3 has no native closed-enum sort here, this
disjunction is the closed-world encoding of one.

### 2.2 `add`/`mul` sort promotion

`ADD`: plain `Sum`, sort is whatever Z3 infers (mixed `Int`+`Real`
promotes to `Real` automatically). `MUL`: sort is `Real` iff **any**
operand's Z3 sort is `RealSort()`; the identity element (`RealVal(1)` or
`IntVal(1)`) is chosen accordingly before folding.

### 2.3 Bound constraints (`SymbolBounds`, added in `compile_policy`, not part of ⟦·⟧ proper)

For a declared symbol with `bounds.minimum`/`bounds.maximum`, a base
constraint `var ≥ min` / `var ≤ max` is added (§3). `_bound_value` requires
an *integral* `Fraction` for an `Int`-sorted symbol's bound
(`ValueError` otherwise) and coerces to Z3 `Q(num, den)` for `Real`.

### 2.4 `div` is exact rational division, unconditionally

`_as_real(x) = ToReal(x) if x.sort() == IntSort() else x`; `⟦div(l,r)⟧ =
_as_real(⟦l⟧) / _as_real(⟦r⟧)` **regardless of `l`/`r`'s declared sorts**
— `div` never performs integer truncation, even between two `Int`-sorted
operands. This is by design (comment in `compile_expr`): the independent
evaluator (§5) must agree bit-for-bit, and it computes
`Fraction(left, right)` for two Python `int`s — an exact rational, not a
truncated quotient — so the two semantics coincide. `infer_sort` rejects
`div` by a syntactic literal zero on the right (`right.op == INT and
right.int_value == 0`, or the `REAL` equivalent) at validation time,
*before* either evaluator/compiler runs; a *symbolic* right-hand side that
happens to be zero in a given model is a runtime `EvaluationError` in §5
and an unconstrained Z3 division term in §2 (Z3 defines division by zero
as an arbitrary but fixed value per its own semantics; the evaluator's
`EvaluationError` in that case causes `_validate_witness` to reject the
witness, see §6.2 — the two are not required to agree on this one
degenerate case, and the system does not claim they do).

## 3. `PolicyModule` → base constraints

(`compile_policy`.) For every declared symbol: (a) if `Enum`, the
disjunction of §2.1; (b) if `bounds` present, the inequalities of §2.3.
These are `base_constraints`, asserted unconditionally in every query
(§6), independent of any `Rule`.

## 4. `Rule` → constraint

(`compile_policy`, one iteration per `rule ∈ module.rules`.) For each
rule, a fresh Z3 Boolean `activation := Bool("activate__" + rule_id)` is
created, and the constraint asserted is:

```
activation → ( (⟦guard⟧ ∧ ¬(⟦exception₁⟧ ∨ .. ∨ ⟦exceptionₖ⟧)) → ⟦assertion⟧ )
```

(`guard` defaults to `bool(True)`; an empty `exceptions` tuple makes the
negated-disjunction term `¬BoolVal(False) = True`, i.e. no exception
clause at all.) **Every query asserts every `activation` as a positive
assumption** (`assumptions = list(activations.values())`,
`solver.check(*assumptions)`, §6) — `activation` never gates whether a
rule's constraint is *live*; every rule's implication above is in effect
in every query, unconditionally. Its only function is to let
`solver.unsat_core()` name, after an UNSAT result, the subset of rules
that Z3's proof actually used (`core_rule_ids` in `QueryResult`) —
"activation" is a core-extraction label, not a rule toggle.

Consequence for what "a rule fires" means precisely, used throughout §7
and by `verification._rule_fires_in_witness`: **rule `r` fires under a
total assignment `σ`** iff `σ ⊨ guard(r) ∧ ¬(exception₁(r) ∨ .. ) ∧
antecedent(r)`, where `antecedent(r) = assertion(r).antecedent` if
`assertion(r).op = implies`, else `⊤` (`assertion` itself is asserted
unconditionally by `guard`/`exceptions` alone — a "bare fact" rule).
`_rule_fires_in_witness` evaluates exactly this conjunction via the §5
evaluator, in this order, short-circuiting on the first `False` component
so its `reason` string names the specific failing component
(`"guard evaluated FALSE"` / `"an exception evaluated TRUE"` /
`"premise/antecedent evaluated FALSE"`). The antecedent alone is not the firing condition: a false `guard` or
a triggered `exception` also prevents firing.

## 5. The independent evaluator: a second, total semantic function ⟦·⟧ₑ

(`app.compiler.evaluator.evaluate`, over a concrete
`assignment: dict[symbol_id, value]`, `value ∈ bool | int | Fraction |
str(enum member)`.) Structurally identical to §2's per-case dispatch,
operating on Python values instead of Z3 terms:

```
⟦ref(s)⟧ₑ  = assignment[s]                 (EvaluationError if s ∉ assignment)
⟦not(a)⟧ₑ  = ¬⟦a⟧ₑ
⟦and⟧ₑ, ⟦or⟧ₑ, ⟦implies⟧ₑ                  as §2, Python bool ops
⟦eq/ne/lt/le/gt/ge⟧ₑ                       Python comparison on ⟦left⟧ₑ, ⟦right⟧ₑ
⟦add⟧ₑ = Σ, ⟦mul⟧ₑ                          Python +/*, Fraction-promoted if any operand is Fraction
⟦sub(l,r)⟧ₑ = ⟦l⟧ₑ − ⟦r⟧ₑ
⟦div(l,r)⟧ₑ = Fraction(l, r) if both int, else l / r     (EvaluationError if r = 0)
⟦forall(g,attr)⟧ₑ = ∧_{m} known(m,attr) ∪ assignment["__group__g__m__attr"]
⟦exists(g,attr)⟧ₑ = ∨_{m} …  (same source)
```

`evaluate_rule(rule, assignment) = ¬guard ∨ excepted ∨ ⟦assertion⟧ₑ` —
note this is the *rule's own constraint*, i.e. "the rule's implication
holds under this assignment," which is a different (weaker) statement
than "the rule fires" (§4): the constraint holds trivially whenever the
rule *doesn't* fire. `get_assignment_failures` calls this per rule plus a
per-symbol sort/enum-membership/bound check, and is the sole mechanism by
which a purported model is rejected as ill-typed (§6.2) — nothing about
Z3's own model output is trusted without this independent recomputation.

This evaluator exists specifically so that a Z3-reported model can be
checked by code that does not share Z3's implementation, and so that
`_find_suspect_rules` / `discharge_necessary_guards_with_scenario` (§7)
can ask counterfactual questions ("what if guard `X` were forced to
`True`?") by direct substitution into `assignment`, without a second
solver call.

## 6. Decision procedure (`verify_claim`)

Three SAT queries against one compiled policy, `p = ⟦canonicalize(premise)⟧`,
`c = ⟦canonicalize(conclusion)⟧`, all under `base_constraints ∧
rule_constraints` (§3, §4) plus the query-specific extra assumption:

| query | assumption | UNSAT means | SAT means |
|---|---|---|---|
| Q₁ | `p` | premises alone are inconsistent with the policy | premises are jointly satisfiable |
| Q₂ | `p ∧ c` | `Rules ∧ Premise ⊭ ◇Conclusion` (conclusion impossible given premise) | a witness exists where premise ∧ conclusion both hold |
| Q₃ | `p ∧ ¬c` | `Rules ∧ Premise ⊨ Conclusion` (conclusion **entailed**) | a witness exists where premise holds but conclusion is false |

Evaluated strictly in this order, each gated on the previous query's
status (`verify_claim`, `_query`):

```
Q₁ = unknown                          → SOLVER_UNKNOWN
Q₁ = unsat                            → IMPOSSIBLE_PREMISES     (after unsat-core recheck, §6.1)
Q₂ = unknown                          → SOLVER_UNKNOWN
Q₂ = unsat                            → INVALID                 (after unsat-core recheck)
Q₃ = unknown                          → SOLVER_UNKNOWN
Q₃ = unsat                            → VALID                   (after unsat-core recheck, §6.1; optional cvc5 §6.3)
Q₂ = sat ∧ Q₃ = sat                   → SATISFIABLE_BUT_NOT_ENTAILED  (after both witnesses independently
                                                                        re-checked by §5, see §6.2)
any DSLComplexityError                → TOO_COMPLEX               (raised before Q₁; no query run)
any DSLValidationError / ValueError   → POLICY_MODEL_INVALID      (raised before Q₁; no query run)
independent recheck (§6.1/§6.2) fails → INTERNAL_VALIDATION_ERROR (regardless of which query produced it)
```

This is the formal counterpart of the informal "F ∧ b" / "F ∧ ¬b" test:
`F = base_constraints ∧ rule_constraints ∧ p`; "F ∧ b" is Q₂, "F ∧ ¬b" is
Q₃; VALID/entailed corresponds exactly to Q₃ UNSAT.

### 6.1 Unsat-core independent recheck (`_recheck_unsat_core`)

Every UNSAT verdict (Q₁, Q₂, or Q₃) is rechecked before being trusted:
re-run `solver.check` restricted to *only* the rules named in
`core_rule_ids` (plus the same extra assumption) and require the SAME
status. Disagreement → `INTERNAL_VALIDATION_ERROR`, never silently
accepted. `core_rule_ids` itself comes from `_shrink_core`: repeatedly
drop one candidate rule and re-check UNSAT-ness, keeping the drop only if
UNSAT is preserved — a minimal (not necessarily minimum) unsat core.

### 6.2 Witness independent recheck (`_validate_witness`, only reached when Q₂ ∧ Q₃ both SAT)

Both `decode_model` outputs (§4's `Z3Context` values read back via
`model.eval(..., model_completion=True)`, §6.2 below) are separately
re-evaluated through §5's `evaluate`: `get_assignment_failures` must be
empty, and `⟦premise⟧ₑ = True` with `⟦conclusion⟧ₑ` equal to the expected
polarity for that witness (`True` for the Q₂ witness, `False` for the Q₃
witness). Either check failing → `INTERNAL_VALIDATION_ERROR`. Only after
both pass does `Evidence.supports_conclusion` / `refutes_conclusion` get
populated with the (now independently-confirmed) assignments, and the
finding becomes `SATISFIABLE_BUT_NOT_ENTAILED`.

`decode_model` (`z3_compiler.py`): `Bool` via `z3.is_true`; `Int` via
`.as_long()`; `Real` via `Fraction(value.numerator_as_long(),
value.denominator_as_long())`; `Enum` via reverse lookup of the ordinal
against §2.1's table. `model_completion=True` forces Z3 to supply a
concrete value for any variable left unconstrained by the query, so the
returned assignment is always total over every declared symbol.

### 6.3 Optional secondary solver recheck

When `high_assurance=True` (or a `secondary_rechecker` is explicitly
passed), a Q₃-UNSAT (candidate VALID) result is additionally replayed
through an independent solver (`CVC5Rechecker`). `DISAGREED_SAT` or
`ERROR` → `INTERNAL_VALIDATION_ERROR`; under `high_assurance`, anything
short of `CONFIRMED_UNSAT` → `SOLVER_UNKNOWN`. This is the only place a
*different* solver's semantics enter; it does not change §2/§5.

## 7. Suspect-rule identification and necessary-guard discharge

These operate strictly *after* §6 has produced a
`SATISFIABLE_BUT_NOT_ENTAILED` (§7.1) or `VALID` (§7.2) finding; both are
diagnostics over the *existing* compiled `Rule` set and a witness
assignment, computed with §5, never with a further Z3 query.

### 7.1 `_find_suspect_rules(module, false_assignment, conclusion)` (`verification.py`)

`false_assignment` is the Q₃ witness (§6, table row 3): premise holds,
conclusion is false. Let `question_refs = symbol_refs(conclusion)`
(all `ref` symbol_ids transitively reachable in the conclusion Expr, via
`arg`/`left`/`right`/`antecedent`/`consequent`/`args`). For each
`rule ∈ module.rules`:

1. Let `consequent = _rule_consequent(rule)` — `assertion.consequent` if
   `assertion.op = implies`, else `assertion` itself.
2. **Symbol-overlap gate:** skip unless
   `symbol_refs(consequent) ∩ question_refs ≠ ∅`.
3. **Polarity gate** (`_consequent_pin`): if `consequent` is exactly one of
   `ref(X)`, `not(ref(X))`, or `eq(ref(X), literal)` / `eq(literal,
   ref(X))`, it *pins* a value `v` for `X` (`True`, `False`, or the
   literal, respectively). Build `σ' = false_assignment[X ↦ v]` and
   require `⟦conclusion⟧ₑ(σ') = True`; if this pin can be computed and
   evaluates to `False`, the rule is **excluded** — firing it could not
   have made the conclusion true (e.g. it asserts the conclusion's
   negation), so it is not a "should have fired" candidate regardless of
   symbol overlap. When `consequent` is not one of these three shapes
   (a conjunction, disjunction, or a comparison other than `eq`), no pin
   is computed and this gate does **not** exclude the rule — the
   conservative default is to fall through to step 4, never to guess.
4. **Firing gate:** compute `(fires, reason) = _rule_fires_in_witness(rule,
   false_assignment)` (§4). If `fires = None` (some component could not be
   evaluated), skip. If `fires = False`, `rule.rule_id` is reported in
   `Evidence.suspect_rule_ids`, with `reason` in
   `Evidence.suspect_rule_reasons[rule.rule_id]`.

A rule is suspect iff it survives all four steps: shares a symbol with the
conclusion, firing it *would* make the conclusion true (or this cannot be
determined), and it did not fire in the specific witness where the
conclusion came out false.

### 7.2 `discharge_necessary_guards_with_scenario` (`bench/arc_bench.py`, gated on `Finding.VALID`)

Motivation restated formally: Q₃ (§6) can be UNSAT — i.e. `Finding.VALID`
— purely because some rule `r_s` with `assertion(r_s) = implies(X, C)`
fires from `X` alone, while a *separate*, independently-correct rule
`r_n` encodes "`G` is necessary for `C`" as
`implies(not(G), not(C))`. Neither Q₂ nor Q₃ nor §7.1 can detect this: Q₃
genuinely is UNSAT (the compiled formula, as given, does entail `C`), and
§7.1 does not run (finding is `VALID`, not
`SATISFIABLE_BUT_NOT_ENTAILED`). §7.2 is a second, independent entailment
check with a *modified* rule set, run only when Q₃'s own result cannot be
trusted to have used a sound `r_s`.

1. `collect_necessary_guards_for_conclusion(module, conclusion)`: for each
   `rule`, `_necessity_components(rule.assertion)` returns `(G, C')` iff
   `assertion = implies(not(G), not(C'))` **exactly** (both sides `not(ref(·))`
   — this is the *only* shape recognized; see the note below), and the
   rule is kept iff `C' ∈ symbol_refs(conclusion)` via `ref`-equality. This
   yields a list of `(guard_expr, rule_id)` pairs.
2. If the list is empty, return `(True, [])` — no necessity rule governs
   this conclusion, nothing to discharge.
3. Build `module' = module` with every rule in step 1's `rule_id` set
   removed (`thin_module`).
4. For each `(guard_expr, rule_id)`, run `verify_claim` again — a full,
   independent instance of §6 — with `premise = original premise`,
   `conclusion = guard_expr`, `module = module'`. `guards_ok` is `True`
   iff every one of these sub-verifications is itself `VALID`; a failure
   is reported as `"<guard> (rule <rule_id> → <finding>; scenario does not
   establish this necessary condition without C→G)"`.
5. `necessary_guard_abstain := ¬guards_ok`; if `True`, `force_abstain` is
   set regardless of Q₃'s own `VALID` result.

#### 7.2.1 Which compiled shapes carry gating intent

`relation_expr` (`relation_rules.py`) maps `(relation, condition polarity)`
to an `implies` shape. `ant` is `ref(X)` for positive and `not(ref(X))` for
negative polarity; `cons` is always a positive `ref(Y)` (action modality is
encoded in the symbol id, e.g. `must_not_y`, never as an Expr-level
negation). Exhaustively enumerated
(`tests/test_relation_encoding_shapes.py`; notation `A>C`, `+` = `ref`,
`-` = `not(ref)`, `--` = `not(not(ref))`):

| relation | cond. polarity `+` | cond. polarity `−` | producer of consequent negation |
|---|---|---|---|
| `enables`, `None`, `obligation` | `implies(ref X, ref Y)` `+>+` | `implies(not X, ref Y)` `->+` | none |
| `exception` | `->+` | `-->+` (emitted unsimplified) | none |
| `alternative` | `->+` | `->+` | none |
| `necessary` | `->-` | `+>-` | `necessity_implies`: `negate_expr` on both sides |
| `prohibits` | `+>-` | `->-` | `implies(ant, negate_expr(cons))` |

Invariant (asserted by `test_negated_consequent_iff_gating_relation`):

```
consequent = not(ref(·))   ⟺   relation ∈ {necessary, prohibits}
```

Both `necessary` and `prohibits` assert that a state of `X` blocks or
enables `Y` as a *gate*; every other relation emits a positive consequent.
A positive-consequent shape (`+>+`, `->+`) is producible by the generic
`enables` default, i.e. by arbitrary business-logic implications including
downstream consequences (`may_vote → must_be_recorded`), so it carries no
information about gating. A negated-consequent shape is producible only by
the two gating relations.

Since `P → Q ≡ ¬Q → ¬P`, every implication is simultaneously "P suffices
for Q" and "Q is necessary for P"; the shape-level criterion above decides
only whether the *composer* intended a gate, which is the information
§7.2 needs and which the positive-consequent shapes cannot supply.

`_necessity_components` recognizes exactly the both-negated shape:

| compiled shape | producers | recognized | guard returned |
|---|---|---|---|
| `implies(not(ref G), not(ref C))` (`->-`) | `necessary`/`+`, `prohibits`/`−` | yes | `ref G` |
| `implies(ref G, not(ref C))` (`+>-`) | `necessary`/`−`, `prohibits`/`+` | **no** | — |
| positive consequent (`+>+`, `->+`, `-->+`) | `enables`, `obligation`, `None`, `exception`, `alternative` | no (by design, above) | — |

#### 7.2.2 Known limitation: antecedent-positive, consequent-negated

`implies(ref G, not(ref C))` ("`G` present ⟹ `C` blocked", e.g. "a
convicted felon may not vote", or `necessary` with a negative-polarity
condition) is a gating shape by the §7.2.1 criterion but is not matched by
`_necessity_components`, so `collect_necessary_guards_for_conclusion`
returns no guard for it and §7.2 performs no check for that guard.
(`test_known_gap_antecedent_positive_consequent_negated_is_not_recognized`
pins this behavior.)

Extending recognition to this shape would yield the guard `not(ref G)`.
Discharge would then require `Rules' ∧ Scenario ⊨ ¬G`, i.e. the scenario
must establish the *absence* of `G`. Scenario translation asserts only
explicitly stated facts, and absence facts are rarely stated, so the
extension trades missed guards for additional abstentions whenever the
scenario is silent about `G` (an open-world vs closed-world decision on
negative guards). Neither behavior is presently specified; the current
implementation takes the conservative-recognition side (no check).

### 7.3 Compilation vs. composition: where each defect class lives

⟦·⟧ (§2) is defined per `Expr` node and has no access to how the `Rule`
was built. The composer's relation labels (`enables`, `necessary`, …) do
not survive into `Rule`/`Expr` JSON; only the resulting `implies` shape
does (§7.2.1), and that shape distinguishes gating from non-gating
relations only through consequent negation. In particular the number of
atoms a source clause was split into is not recoverable: `implies(ref A,
ref C)` is the same JSON, and compiles to the same Z3 term, whether it came
from a single condition or from one conjunct of a conjunction that should
have been a single compound-condition atom. Hence:

- (a) AND-fragmentation (`(A→C) ∧ (B→C)` ≡ `(A∨B)→C` built where the source
  required `(A∧B)→C`) is not a ⟦·⟧ defect: both encodings are well-typed and
  compiled correctly. It is prevented at extraction (`services.py` guidance,
  §7.4 condition table) and flagged at composition (§7.4); ⟦·⟧ cannot
  distinguish the two intents.
- (b) A resulting over-broad `VALID` is detectable after the fact only when
  a gating rule for the omitted condition also exists — §7.2 re-derives the
  guard independently instead of inspecting the offending rule's shape.

### 7.4 `detect_ambiguous_same_outcome_sufficiency` (`relation_rules.py`)

Composer-agnostic structural check over the final `rules: list[dict]`,
invoked by both `compose_envelope_from_atoms` and
`compose_envelope_from_trees` immediately before returning; its result
populates the envelope's `ambiguities`.

Definitions. For a rule with `assertion = implies(a, c)`:
`out(r) = sid` if `c = ref(sid)`; `cond(r) = sid` if `a` is `ref(sid)` or
`not(ref(sid))`. A rule is *negation-gated* if both `a` and `c` are
`not(ref(·))` (the §7.2 shape); such rules are excluded.

Algorithm. Group rules with defined `out` and `cond` by `out(r)`. For each
outcome `o` whose group has `|{cond(r)}| ≥ 2` (distinct condition symbols),
emit one `Ambiguity{ambiguity_id: "ambiguous-sufficiency-" + o, blocking:
False}` naming the conditions and rule ids.

Semantics of a flag. The group compiles to `(A₁→o) ∧ … ∧ (Aₖ→o)`, which is
model-theoretically `(A₁ ∨ … ∨ Aₖ) → o`. This is correct iff the source
states the conditions as alternatives; if the source requires them jointly,
the encoding is over-broad (any single `Aᵢ` grants `o`). Nothing in the JSON
determines which, so the flag states the ambiguity rather than a verdict.

| source connective | relation | correct encoding | parallel atoms sound? |
|---|---|---|---|
| OR | enables / obligation | one atom per disjunct (or one compound atom) | yes |
| AND | necessary | one atom per conjunct (`(C→A)∧(C→B) ≡ C→(A∧B)`) | yes |
| AND | enables / obligation | one compound-condition atom | **no** (yields OR) |
| OR | necessary | one compound-condition atom | **no** (yields AND) |

Non-triggering cases: a single rule per outcome; a compound condition
(one atom, one opaque condition symbol); necessity-shaped rules; compound or
negated outcomes.

Non-blocking by design: a genuine disjunction produces the identical
group, so blocking would force abstention on every correct OR encoding. The
flag is printed as `[AMBIGUITY:review]` by `main()` and stored in the
envelope; it does not enter `_compute_force_abstain` or
`identify_refine_targets`.

Coverage relative to §7.2. If a `necessary` atom exists for the omitted
condition, §7.2 detects the over-broad `VALID` at verification time. If no
such atom exists, the §7.4 flag is the only signal.

## 8. `module_semantic_hash` (`app.dsl.hashes`)

Canonicalizes before hashing so presentation-only differences (tuple
order, `rule_id`/`name`/`provenance`/`review_status`/`author`,
non-canonical-but-equivalent `Expr` trees via `canonicalize_rule`) hash
identically: declarations sorted by `(kind, id)` with enum members and
group attributes sorted (both are name-addressed, never position-addressed,
per §1.3/§2.1); rules canonicalized (`canonicalize_rule`), stripped of the
excluded fields above, then sorted by each rule's own `semantic_hash`
before the whole structure is hashed. This is the value compared,
end-to-end, as `policy_semantic_hash` across `formalize_car.json` →
`scenario.json`/`question.json` (identity fields each phase must copy
forward) — see `docs/refine_mode.md` §4.1 for why a rule revision forces
scenario/question to be re-derived rather than assumed compatible.
