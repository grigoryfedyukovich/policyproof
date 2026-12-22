# Rule encoding semantics: JSON `Expr`/`Rule` → SMT (Z3)

Formal specification of the compilation from the closed DSL AST
(`app.dsl.ast`) to Z3 terms and constraints (`app.compiler.z3_compiler`),
the independent evaluator over the same AST (`app.compiler.evaluator`),
and the decision procedure built on both (`app.verifier.verification`).
See [appendix_a_car_schema.md](appendix_a_car_schema.md) for the current CAR extraction
schema and [../bench/BENCH_SPEC.md](../bench/BENCH_SPEC.md) for the benchmark assurance
boundary and optional diagnostics. The legacy heuristic discussion below is historical
motivation, not an additional decision rule.

Scope boundary: this document covers ⟦·⟧ (the Expr → Z3 semantic
function), the independent evaluator, and the decision procedure built on
them. It does **not** cover which `Rule` objects a natural-language atom
becomes — that step (`app.policy_builder.relation_rules`) runs entirely
before compilation and emits ordinary `Rule` objects. Composer provenance
(`source_relation`, `source_condition`, `source_outcome`) may record how a
rule arose, but that metadata is excluded from semantic hashing and from SMT
compilation. The compiler therefore has no notion of "necessity" or
"sufficiency" and applies the identical ⟦·⟧ to every `implies` node.

## 0. Natural-language CAR extraction contract

The active structured formalization schema is defined by `app.llm.schemas`, not by
a hand-maintained prompt sketch. Whole-policy extraction returns one
`AtomListEnvelope` with `atoms: list[AtomEnvelope]`. Each `AtomEnvelope` may carry:

- `condition: AtomCondition | null`, where an atomic condition has
  `label`/`polarity` and optional `group`, while a compound condition uses a typed
  `ConditionExpression` tree;
- `action: AtomAction | null`, with `label`, explicit `modality` (`may`, `must`,
  `must_not`) and optional `group`;
- `relation`, plus optional `guard` and `exceptions`; and
- `unsupported={text,reason}` for retained source content that is not safely
  representable. Unsupported records are diagnostics and are never compiled as rules.

`ConditionExpression` supports `fact`, `bool`, `not`, `and`, `or`, and `implies`.
`and`/`or` must be non-empty; constants use explicit `bool` nodes. `implies` is
reserved for implication *inside a condition stated by the source*. The outer
condition-to-action relationship is represented only by the CAR `relation` field,
so a model must not duplicate it inside `condition.expression`.

`guard` scopes the whole relation; every member of `exceptions` disables that rule
when true. `AtomGroup={role_label,attribute_label}` records an unfixed quantified
role on an atomic condition/action; it does not replace the condition/action label.
The live provider receives this exact Pydantic schema as its structured response
schema. Frontier/offline `formalize_car.prompt.txt` packs embed the exact JSON Schema
generated from the same `AtomListEnvelope`, preventing the prompt and validator from
drifting independently.

### 0.1 Unsupported retention and verdicts

Unsupported policy text has no SMT denotation and therefore cannot alter the primary
model-relative `Finding`. The benchmark answer layer reports the CAR unsupported-atom
rate and retains every policy unsupported fragment in traces. A retained fragment
downgrades an otherwise committed PASS/FAIL to DEFERRED only when it strongly overlaps
the resolved conclusion action. The overlap gate is anchored to conclusion symbols,
not arbitrary question words, and ignores a single generic topical token such as
`child`, `court`, or `hearing`. This reduces document-wide abstention from unrelated
unsupported material while still blocking query-adjacent omissions.

Lexical non-overlap is not a theorem of semantic independence: nonmatching fragments
remain visible diagnostics and metrics. As a deterministic coverage backstop, the
CAR-monolithic path also scans for omitted currency amounts, explicit numeric
durations/deadlines, and percentages; a source unit containing such a quantity is
retained as unsupported if that quantitative signature disappeared from all extracted
CAR records. This adds no logical rule. Scenario/question unsupported fragments and
blocking translation ambiguities remain separate completeness gates. Thus unsupported
retention remains auditable without making every unrelated representational gap a
global veto.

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

### 3.1 Deontic coherence and modal closure

The three modalities of one action X are independent Bool atoms `may_X`, `must_X`,
`must_not_X`. The only theory linking them is the coherence generated by the compiler
(`app.dsl.deontic.build_deontic_axiom_rules`): `must_not_X → ¬may_X` and
`must_not_X → ¬must_X`. `must_X → may_X` ("ought implies may") is deliberately absent.
Consequently **absence of a ban never derives permission**, whereas an unrelated duty
`must_X` *does* derive `¬must_not_X` (by the second axiom): `¬must_not_X` is therefore a
different proposition from `may_X` and is never a stand-in for it.

*Modal closure.* Composition (`relation_rules.close_action_modalities`, applied by both
composers) declares all three modalities for every action it recognizes. It adds
declarations only — never rules, guards or facts — so it is a conservative extension:
every model of the unclosed theory extends by setting each new atom false, hence the
verdict of any claim not mentioning a new atom is unchanged. What it changes is
expressibility. A source that states only a ban used to leave no `may_X` to ask about, so
"can I X?" was compiled as `¬must_not_X` (and a rewrite in the question layer forced that
shape). With closure the permission is always its own atom:

| source states | asked `may_X` under the ban's condition | asked `may_X` otherwise |
|---|---|---|
| ban only (`C → must_not_X`) | INVALID (axiom) | abstain |
| duty only (`C → must_X`) | abstain | abstain |

*Question layer.* A permission- or refusal-framed question is the proposition `may_X`.
A conclusion mentioning a ban literal (`must_not_*`, bare or negated) or a negated
obligation is rejected by `_compile_conclusion_atoms` and by the deterministic audit
(fail closed to abstain); nothing rewrites it. Permission-question detection errs wide
(a modal anywhere, plus the allowed/permitted/entitled family) because an over-match
costs only an abstain while an under-match lets a bare ban be reported as a "yes".
Closure is per recognized action, so one `must_not_X` yields two extra atoms and two
extra generated axioms. Action identity is carried explicitly by `SymbolDecl.action_id`
when available; the compiler pairs modalities by that metadata and falls back to the
deontic symbol-id stem only for legacy declarations. This lets a reviewed vocabulary or
composer explicitly state that differently named symbols denote the same action without
making the solver guess from wording. Absent that metadata, genuinely different wording
(`must_not_apply_directly` vs `may_apply`) stays unlinked: whether "directly" names a
distinct channel is a reading of the source, not a safe string heuristic.

Default action ids normalize orthographic punctuation before slugging: sentence
punctuation, quote style, brackets and hyphen variants do not split modal siblings, while
meaning-bearing characters flattened by ASCII slugging (`>`, `>=`, `%`, currency, `/`,
`&`, non-ASCII letters, etc.) retain a short hash. Thus `file the return.` and `file the
return` pair, but `age > 18` and `age >= 18` remain distinct.

## 4. `Rule` → constraint

(`compile_policy`, one iteration per `rule ∈ module.rules`.) For each
rule, a fresh Z3 Boolean `activation := Bool(JSON(["activation", rule_id]))` is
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

Canonicalization flattens and sorts conjunctions, disjunctions, sums, and
products. Conjunctions and disjunctions also remove duplicate operands. Sums
and products preserve each occurrence, including in exported verification
queries and policy semantic hashes. A policy or verification bundle whose
historical hash collapsed repeated arithmetic operands requires replay under
its pinned source to reproduce that result. Re-verify its original policy and
claim with the current implementation to obtain a current result and hash.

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

### 6.1 Unsat-core replay with the same compiler and solver (`_recheck_unsat_core`)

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

## 7. Extraction diagnostics

The current benchmark does not override the four-way logical finding with necessity
or fragmentation diagnostics. `--necessity-diagnostic` and `--fragmentation-gate warn`
report advisory results. `--fragmentation-gate abstain` is a compatibility alias for
`warn`. The default is `off`. Necessity diagnostics recognize rules only from explicit
`source_relation="necessary"` plus `source_condition`/`source_outcome` provenance;
they do not infer relation identity from the assertion shape or from `rule_id` text.
This is what preserves negative-polarity necessities whose logical assertion may be
shape-identical to an unrelated implication. See the conformance audit for examples.

## 8. Current compiler identity and evidence guarantees

Policy symbols use JSON-encoded solver names `["policy", symbol_id]`; activation
names use `["activation", rule_id]`. These namespaces are disjoint. Group terms use
a third namespace. Semantic hashes include action identity/modality but exclude
source relation/condition/outcome metadata and rule display identities.

Coherence is generated unconditionally from every declared action pair. A rule id
cannot disable it. Coherence is background theory, so a sufficient core lists source
rules relative to that background; it need not list generated axiom ids.

Empty Boolean AND denotes true and empty OR denotes false. The independent witness
evaluator checks source rules plus generated coherence. UNSAT core replay uses the
same compiler and Z3; optional CVC5 replay consumes the same SMT encoding. Result
`validation_scope` makes this distinction explicit. The legacy
`independently_validated` flag means an evidence recheck completed, not that natural
language extraction or the compiler has been independently proved correct.
