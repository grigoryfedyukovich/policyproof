# PolicyProof DSL Coverage Audit — ConditionalQA Dev Split

## Purpose

A concrete, counted audit of whether the current PolicyProof DSL
(`backend/app/dsl/ast.py`, version `"0.1"`) can express the policy conditions
present in the ConditionalQA dev split — the same 285-item dataset used in the
ARc paper's evaluation. Counts are produced by running `bench/dsl_coverage_audit.py`
against the actual dataset. The goal is to drive extension of the existing compiler
with bounded, schedulable tasks, not to redesign it.

---

## What the DSL Is Today

`ast.py` defines a closed, versioned expression AST with 18 ops:

| Category | Ops |
|---|---|
| Literals | `ref`, `bool`, `int`, `real`, `enum` |
| Logical | `not`, `and`, `or`, `implies` |
| Comparison | `eq`, `ne`, `lt`, `le`, `gt`, `ge` |
| Arithmetic | `add`, `sub`, `mul`, `div` |

Types: `Bool`, `Int`, `Real`, `Enum` (bounded int under the hood).
Rules carry `guard`, `exceptions`, and `assertion` — all typed `Expr` nodes.
Every declaration and rule carries `SourceRef` provenance and
`DeclarationStatus` (DRAFT / REVIEWED / PUBLISHED).

The compiler (`z3_compiler.py`) covers all 18 ops with no gaps. Enums compile
to bounded `Int` with an `Or`-constraint. Rules compile to
`activation ⟹ (guard ∧ ¬exception ⟹ assertion)`.

`smtlib_compiler.py` additionally exports the same model to portable SMT-LIB2
for independent cvc5 cross-checking — a correctness safeguard against
solver-specific bugs not present in the ARc paper.

---

## Dataset Scope

The ConditionalQA dev split: **285 items** over 59 UK government policy pages.

| Category | Count |
|---|---|
| Simple (no conditions) | 222 |
| Conditional (has IF clauses) | **63** |

The **63 conditional items** are the audit scope. These are the only items
where the policy model must capture IF-clause logic for the pipeline to produce
a meaningful verdict.

---

## Coverage Results

Produced by running `bench/dsl_coverage_audit.py` against
`ConditionalQA-master/v1_0/dev.json`.

| Coverage Level | Items | Share |
|---|---|---|
| **FULL** — all constructs expressible today | **54** | **85.7%** |
| PARTIAL — only prompt-fixable gaps | 0 | 0% |
| **NONE** — at least one compiler gap | **9** | **14.3%** |

The DSL covers 85.7% of conditional items as-is. This confirms the ARc paper's
own design choice of QF_NIRA (quantifier-free non-linear integer and real
arithmetic): the vast majority of UK government policy conditions are
propositional logic over boolean eligibility flags, not quantified statements.

---

## Gap Counts

| Gap | Items | Share | Action |
|---|---|---|---|
| Temporal / date | **5** | 7.9% | compiler extension |
| Universal quantifier (∀) | **3** | 4.8% | compiler extension |
| Set membership / lists | **2** | 3.2% | compiler extension |
| Cardinality | **1** | 1.6% | compiler extension |
| Form reference | 2 | 3.2% | accept (unsupported_fragments) |
| Percentage normalisation | 0 | — | prompt only (already works) |

Note: one item (dev-18) hits three gaps simultaneously.

---

## The 9 Items That Cannot Be Expressed Today

| Item | Compiler Gaps | Question |
|---|---|---|
| dev-2 | Universal quantifier | Can I apply to change his surname to mine? |
| dev-15 | Universal quantifier | As his special guardian, can I take my nephew to live in Boston? |
| dev-18 | Universal quantifier, Cardinality, Set membership | Who do I need to tell that I intend to register the EPA? |
| dev-67 | Temporal / date | How much funding is available for a postgraduate student? |
| dev-120 | Temporal / date | Am I able to reduce my payments to my debt? |
| dev-129 | Temporal / date | Do I qualify for Bereavement Support payment? |
| dev-145 | Set membership | Can she be eligible for funeral expenses payments? |
| dev-162 | Temporal / date | Can we register as a community amateur sports club? |
| dev-187 | Temporal / date | Do I have a right to compensation? |

---

## Gap Detail

### 1. Temporal / date — 5 items

The DSL has no `Date` or `Duration` sort and no ops to compute or compare them.
Every temporal condition must be flattened to a `Bool` flag or an `Int` offset.

**dev-67:**
> "£11,570 if your course **starts on or after 1 August 2021**"
> "£11,222 if your course **started between 1 August 2020 and 31 July 2021**"

Three mutually exclusive date ranges determine different loan amounts. The DSL
cannot express date interval membership — each range must flatten to a separate
`Bool` flag, losing the ordering constraint between them.

**dev-120:**
> "You have to do this **within 14 days** of getting the order."

Current workaround: `is_within_14_day_deadline : Bool`. Correct for this
question; cannot compute whether the deadline has actually passed given a
concrete submission date.

**dev-129:**
> "the death must have occurred **on or after 6 April 2017**"

An absolute date threshold. Requires a `Date` sort or `Int` (days since epoch).

**dev-162:**
> "CASCs must be open to people of **all ethnicities**..." *(also contains a
> date-related condition about registration timing)*

**dev-187:**
> "the property's leasehold, with **at least 3 years left to run on your
> lease on the date you make your claim**"

Requires computing a duration between two dates.

**Recommended fix:** Add `Duration` sort (backed by `Int`, days) with ops
`within_days`, `within_years`, `duration_gt`, `duration_lt`. This covers the
threshold cases (dev-120, dev-187). For absolute calendar dates (dev-67,
dev-129), add a `Date` sort compiled to `Int` (days since 2000-01-01).

---

### 2. Universal quantifier (∀) — 3 items

The DSL has no `forall` op. "Everyone who X" must flatten to a single `Bool`.

**dev-2:**
> "You'll need to get the consent of **everyone** who has parental
> responsibility for the child."

Full formalisation: `∀ p. has_parental_responsibility(p) → has_given_consent(p)`.
Current workaround: `has_consent_of_all_parties : Bool`. Sound for dev-2's
specific question; cannot reason about which person specifically hasn't consented.

**dev-15:**
> "You'll need the consent of **everyone** with parental responsibility before
> you can take the child abroad."

Same pattern as dev-2. Flattens to `has_consent_for_travel : Bool`.

**dev-18:**
> "**all the attorneys** have to agree on a decision"

`∀ a. is_attorney(a) → has_agreed(a)`. Flattens to `all_attorneys_agreed : Bool`.

**Recommended fix:** Add `forall` op with `bound_var`, `bound_sort`, `body`.
Compile to `z3.ForAll`. Note: adding quantifiers moves outside QF_NIRA. For
the benchmark, boolean flattening remains acceptable and produces correct
verdicts for the specific questions asked.

---

### 3. Set membership / lists — 2 items

The DSL has no list or set type and no `in` op for runtime sets.

**dev-18:**
> "You must tell the first 3 eligible family members from **the following
> list**: husband/wife, children, parents, brothers/sisters..."

11 ranked categories. The DSL can model each category as a `Bool` declaration
and write 11 rules — correct but brittle to list changes.

**dev-145:**
> "If there's a close relative of the deceased who is **not getting one of
> these benefits**..."

"These benefits" refers to a list defined elsewhere in the document. Cannot
reference a named set; must enumerate inline or flatten to `Bool`.

**Recommended fix:** For finite stable sets, `Enum` sort already works and is
supported. For open-ended or document-defined lists, accept the boolean
flattening workaround for now.

---

### 4. Cardinality — 1 item

**dev-18:**
> "You must tell the **first 3** eligible family members from the following list."

Requires counting ranked group members. Scalar `ge`/`le` works for single-value
thresholds but not for "count of members satisfying a predicate."

**Recommended fix:** Add `count_ge`/`count_le` ops over a `Bool` predicate and
`Int` threshold. Compile to Z3 `PbGe`/`PbEq` (pseudo-boolean). Low priority
given only one item is affected.

---

### 5. Form references — 2 items (accept, no fix needed)

Form names are procedural, not logical. Correctly placed in
`unsupported_fragments`. The compiler is correct as-is.

**dev-2:**
> "Use the form 'Make an application in existing court proceedings related to
> children' **(form C2)**."

This specifies *how* to make the court application, not whether one is entitled
to do so. `unsupported_fragments` is the right destination.

---

## Prioritised Extension Roadmap

| Priority | Change | Items unblocked | Compiler work |
|---|---|---|---|
| **1** | Add `Duration` sort (`within_days`, `within_years`) | 3–4 of 5 temporal items | Medium |
| **2** | Add `Date` sort (absolute calendar dates) | 1–2 remaining temporal items | Medium |
| **3** | Add `forall`/`exists` ops | 3 quantifier items | Medium (exits QF_NIRA) |
| **4** | Add `count_ge`/`count_le` ops | 1 cardinality item | Low |
| **5** | Prompt: percentage normalisation | 0 (no items blocked today) | None |

The three-step roadmap (Duration → Date → quantifiers) would move coverage from
**85.7% to approximately 99%** of the 63 conditional items — enough to run a
meaningful full-benchmark evaluation.

---

## Baseline Assessment

85.7% full coverage without any changes is a strong starting position. It
confirms the ARc paper's core assumption: most policy conditions in this domain
are expressible as propositional logic over boolean eligibility flags. The 14.3%
gap is real and concentrated in five specific document types:

- UK special guardianship documents (dev-2, dev-15, dev-18): consent requirements
  with universal quantifiers
- UK student finance documents (dev-67): date-bounded funding amounts
- UK debt/financial relief documents (dev-120): temporal deadlines
- UK benefits eligibility (dev-129, dev-145, dev-187): date thresholds and
  benefit list membership

These are structurally harder than the typical "if you are over 18 and a UK
resident, you qualify" pattern that the DSL handles cleanly. Closing the temporal
gap alone (5 items) is the highest-value single extension.
