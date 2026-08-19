# PolicyProof vs. ARc Paper — Coverage Analysis

> **Note (0.12 middle path):** PolicyProof’s *live tree* is a research kernel + `bench/arc_bench.py`. Enterprise UI, tenancy, and product APIs described in older drafts of this document are **not** present in HEAD. The scientific correspondence to ARc (PMC-style formalization, AV-style claim check, SMT, conservative findings) still applies to the retained kernel.


## Executive Summary

PolicyProof is a research-grade implementation of the same core idea as the ARc paper
(neurosymbolic policy verification), and the architectural correspondence is deep and
deliberate. The two differ meaningfully in three places: the formal representation
layer (custom typed DSL vs. raw SMT-LIB), the trust model (LLM as schema-constrained
proposer vs. LLM as free-form SMT generator), and the degree of production
engineering (PolicyProof adds tenancy, audit, governance, and deployment scaffolding
the paper does not discuss).

---

## Background: The ARc Approach

### The problem ARc solves

Large Language Models are increasingly used to answer questions about company
policies — refund eligibility, insurance coverage, employee benefits, compliance
rules. The problem is that LLMs can produce answers that *sound* correct but are
logically wrong. An incorrect approval ("yes, you qualify") in a regulated industry
can cause legal exposure, financial harm, or safety risk at scale.

Traditional guardrails either ask a second LLM to check the first (still no formal
guarantee) or require engineers to write hand-coded rules (expensive, brittle).
ARc takes a third path: **translate both the policy and the answer into formal
logic, then use a mathematical solver to check one against the other.**

### The core idea: neurosymbolic verification

ARc combines two things that are individually insufficient:

- **Neural (LLM):** good at reading natural language, extracting meaning, handling
  ambiguity. Bad at guaranteeing correctness.
- **Symbolic (SMT solver):** gives mathematically certain answers. Cannot read
  natural language.

ARc uses LLMs to bridge the gap — translating natural language into formal logic —
then hands off to a solver for the part that requires certainty. The key insight
is that **translation errors are the main risk**, so ARc uses multiple LLMs
independently and checks whether their translations agree before trusting any verdict.

### Two-stage architecture

**Stage 1 — Policy Model Creator (PMC), done offline:**
A natural language policy document is converted into a *policy model*: a typed
schema of variables plus a set of logical rules expressed in formal logic. This
happens once per policy and can be reviewed and corrected by human experts.
The cost is amortized across all future verifications against that policy.

**Stage 2 — Answer Verifier (AV), done online at inference time:**
When an LLM generates an answer to a user question, the AV translates that
answer into formal claims over the policy model's schema, then uses an SMT solver
to check whether those claims are logically entailed by the policy. Multiple LLMs
do this translation independently; if they disagree, the result is flagged as
ambiguous rather than silently accepted.

### The seven finding types

Every verification produces exactly one finding, with a formal guarantee attached:

| Finding | Meaning |
|---|---|
| **Valid** | The answer is mathematically entailed by the policy. |
| **Invalid** | The answer directly contradicts the policy. |
| **Satisfiable** | The answer is consistent with the policy but not fully proven — context is missing. |
| **Impossible** | The premises contradict the policy itself (the question assumes something the policy forbids). |
| **TranslationAmbiguous** | The LLMs disagreed on the translation; the system refuses to issue a verdict. |
| **NoTranslations** | The answer could not be expressed in the policy's vocabulary. |
| **TooComplex** | Token or timeout limits exceeded. |

The design is deliberately conservative: only `Valid` is an approval, and it requires
full logical entailment plus ensemble agreement. Everything else is a deferral or
rejection — not a failure, but a signal to revise or escalate.

### Why this matters

The paper benchmarks ARc against LLM-as-Judge, FACTS Grounding (three
variants: implicit span-level, JSON, and response-level), MiniCheck,
RefChecker, SelfCheckGPT, LINC, Logic-LM, and Proof-of-Thought on a
logic-enriched version of the ConditionalQA dataset. Only ARc and LINC reach
the 99% soundness threshold. ARc achieves 99.4% soundness with a 1.8%
false-positive rate — meaning fewer than 2 in 100 incorrect answers slip
through as `Valid`. The tradeoff is recall: ARc defers many valid answers
that it cannot prove with full confidence. FACTS Grounding (response-level)
illustrates the opposite end of that tradeoff well — it reaches 87.6% recall,
far above ARc's, but only 83.8% soundness, well below the 99% bar. In
high-stakes regulated contexts, ARc's choice is intentional and correct.

---

## PolicyProof: Main Features

PolicyProof is a production-oriented implementation of the ARc architecture.
It shares the same scientific core — two-stage neurosymbolic verification, SMT
solver, ensemble redundancy, full finding taxonomy — and adds the engineering
layers a real deployment requires.

### 1. Custom typed PolicyDSL (the key divergence from ARc)

The most significant architectural decision PolicyProof makes relative to the
paper: LLMs are **never allowed to write raw logic**. Instead, they propose
typed objects that conform to a Pydantic schema (`dsl/ast.py`). A deterministic
compiler (`compiler/z3_compiler.py`) then produces the SMT-LIB that the solver
actually reads. This creates a hard trust boundary: the LLM can only introduce
errors within the schema's type constraints; malformed or malicious logic cannot
reach the solver.

### 2. Full policy lifecycle management

PolicyProof treats a policy model as a versioned artifact with a full lifecycle:
intake → build → lint → review → test → publish → verify → audit. Each stage
produces signed, hash-chained events. A policy can be rolled back to any prior
version; diffs between versions are computed semantically (not just textually).

### 3. Structured vetting workspace

The browser-based review UI (`/review`) presents every rule in structured English
alongside its source span in the original document. Reviewers can annotate,
flag, override, or approve individual rules. Decisions are persisted with
rationale and reviewer identity. A policy cannot be published until it passes
a configurable review gate.

### 4. High-assurance dual-solver verification

After Z3 issues a `Valid` verdict, PolicyProof optionally replays the exact
SMT-LIB query through cvc5 as an independent second solver. Agreement between
two independent solvers is substantially stronger evidence than one solver alone.
The secondary result is stored in the verification bundle.

### 5. Immutable, machine-checkable verification bundles

Every accepted verification produces a content-addressed bundle containing
the exact SMT query, solver output, counter-example or satisfying assignment,
and rule references. Bundles are hash-verified at read time and can be checked
by any third-party SMT solver — the auditability is not just human-readable
narrative but independently machine-verifiable.

### 6. Multi-tenancy and governance

Policy models, documents, builds, verifications, and annotations are scoped to
tenants with row-level security. RBAC controls who can build, review, publish,
or verify. OIDC handles authentication. Blind annotation and adjudication
workflows prevent reviewer bias in ground-truth labeling.

### 7. Evaluation harness with release gating

A built-in certification protocol computes soundness, FPR, precision, recall,
accuracy, exact-match rate, and Wilson 95% confidence intervals for each,
against a versioned corpus. A policy
model cannot be promoted to production until it clears configurable soundness
and recall thresholds. The repo explicitly defers any soundness claim until
this gate has been passed with real LLMs on held-out data.

---

## Worked Examples: The Same Policy, Two Systems

The following uses the park admission policy from the paper (§3) as a shared
reference to show concretely how ARc and PolicyProof handle identical inputs.

### The source policy

```
General admission: The regular admission to the park is $50.
The admission fee in the low season is 75% of the regular admission fee.

Discount: Seniors (age greater than 65) qualify for a 40% discount.
Whenever a discount applies, there will be a $10 flat discount processing fee.

Credit: You can use credit for up to 50% of your final admission
(1 credit for 1 dollar). However, if credits are used, then the
discount rate is capped at 25%. You can purchase credit at a rate
of $0.60 per credit. You can only purchase credit in increments of 5 (cost $3).

Tax: A federal tax of 10% applies to the final expense.
```

---

### Example 1: Formalizing the "low season" rule

**What both systems need to do:** translate the sentence
*"The admission fee in the low season is 75% of the regular admission fee"*
into machine-checkable logic.

**ARc (paper):**
The PMC feeds the span to an LLM with the instruction to produce SMT-LIB
datatypes, variable declarations, and rules directly. A correct LLM output
might be:

```smt2
; Variable declarations (schema)
(declare-const isLowSeason Bool)
(declare-const admissionFee Real)
(declare-const baseFee Real)

; Rule
(assert (=> isLowSeason (= admissionFee (* 0.75 baseFee))))
```

The LLM writes the SMT-LIB. If it makes a syntax error, ARc feeds the
failure back in a refinement loop. The LLM is responsible for both the
schema and the logic.

**PolicyProof:**
The LLM proposes typed `SymbolDecl` and `Rule` objects (`dsl/ast.py`), not raw
SMT-LIB. This is the actual, verified schema -- field names, `Sort` shape, and
`Expr` operator semantics all come directly from the Pydantic models, not an
approximation. `Expr` nodes are closed and typed: an `implies` uses
`antecedent`/`consequent`, a binary comparison like `eq` uses `left`/`right`,
and a variadic op like `mul` uses `args`; there is no generic "any op takes
`args`" shape, which is itself part of the trust boundary -- the schema
constrains what an LLM can even express:

```json
{
  "kind": "symbol",
  "symbol_id": "isLowSeason",
  "name": "isLowSeason",
  "sort": { "kind": "Bool" },
  "description": "Whether the admission day falls in the low season",
  "provenance": [{ "span_id": "span_low_season", "start": 0, "end": 78 }]
}
```

```json
{
  "rule_id": "rule_low_season_fee",
  "name": "Low season fee",
  "assertion": {
    "op": "implies",
    "antecedent": { "op": "ref", "symbol_id": "isLowSeason" },
    "consequent": {
      "op": "eq",
      "left": { "op": "ref", "symbol_id": "admissionFee" },
      "right": {
        "op": "mul",
        "args": [
          { "op": "real", "real_value": { "numerator": 3, "denominator": 4 } },
          { "op": "ref", "symbol_id": "baseFee" }
        ]
      }
    }
  },
  "provenance": [{ "span_id": "span_low_season", "start": 0, "end": 78 }],
  "author": "reviewer@example.com"
}
```

(Trimmed for readability -- the real wire format also carries `bounds`,
`aliases`, and `status` on every declaration, and every `Expr` node carries
all of its sibling fields set to `null`/`[]` when unused, since it's one
closed Pydantic model rather than a tagged union. Real numbers are exact
rationals, `{numerator, denominator}`, not floats -- 0.75 is
`{"numerator": 3, "denominator": 4}`, never `0.75` directly, so rounding
error can't enter a rule's logic at the schema level.)

The compiler (`z3_compiler.py`) then produces the SMT-LIB mechanically.
The LLM **never touches SMT syntax**. A schema validation error (wrong type,
unknown operator, missing field) is caught before any logic is evaluated.
The `provenance` field keeps a direct link back to the original sentence.

**Key difference:** In ARc the LLM is the last line of defence for syntactic
correctness. In PolicyProof the type system is. The LLM can still propose the
*wrong* rule, but it cannot produce malformed or ambiguous logic.

---

### Example 2: Composing across spans

**What both systems need to do:** the "Discount" and "Credit" spans each
introduce variables that interact. Both systems must unify `admissionFee`
used in the discount rule with the same variable referenced in the credit
cap rule.

**ARc (paper):**
After all spans are formalized, the PMC generates **textual embeddings** of
every variable's name and description and clusters them by cosine similarity.
Variables in the same cluster are merged under a canonical name. This means
`admissionFee` declared in the "General" span and a hypothetical
`fee_after_season` from the "Discount" span would be unified if their
embedding distance is below the threshold.

**PolicyProof:**
The composition step (`policy_builder/composition.py`) uses **Jaccard token
overlap** of names and descriptions instead of semantic embeddings. Two
variables unify if their name tokens overlap sufficiently.
`admissionFee` and `admission_fee` would merge; `fee_after_season` and
`admissionFee` might not, depending on token overlap. The code comments
acknowledge this gap explicitly: the deterministic hash embedder is "not a
substitute for a production semantic model." Retrieval search in
`policy_builder/retrieval.py` does use real embeddings, but not the core
merge heuristic.

**Practical consequence:** PolicyProof may produce false non-merges (two
variables that mean the same thing but have different surface forms stay
separate) where ARc's embedding approach would unify them. This is the
single largest correctness gap relative to the paper.

---

### Example 3: Verifying "No, $35.40 is not enough"

This is the paper's own running example (§3, Fig. 3). A user asks whether
a senior visiting in the low season with $35.40 can enter; a chatbot answers
"No, $35.40 is not enough." Both systems must verify this answer.

**ARc (paper):**
Three LLMs independently translate the Q&A into premise-conclusion pairs
over the policy model's schema. All three produce:

```
P: (and (= ageClass SENIOR) isLowSeason (= totalAdmissionFund 35.4))
C: (not isEntryAllowed)
```

Confidence = 3/3 = 1.0. The SMT solver checks
`M ∧ P ⊨ C` and `M ∧ P ⊨ ¬C`. Neither holds: the conclusion is consistent
with the premises but not entailed. Finding: **Satisfiable**.

The solver returns two assignments as feedback:
- Counter-example (C is false): `creditUnit=3` — the senior *can* enter using
  $15 of credit, making the total $35.34 after tax.
- Satisfying assignment (C is true): `creditUnit=0` — without credits, $35.75
  is required; $35.40 is indeed not enough.

The answer "No" is *sometimes* wrong, depending on credit use.

**PolicyProof:**
The AV ensemble (`verifier/ensemble.py`) calls configured translators.
Each returns a typed `Claim` object (`dsl/ast.py`), not raw SMT-LIB. Note
`premise` is a single `Expr` (an `and` of three conjuncts here), not an
array called `premises` -- if a translator needs several conditions, it
nests them inside one `and` node, the same way the paper's own `(and ...)`
S-expression does:

```json
{
  "claim_id": "claim_1",
  "premise": {
    "op": "and",
    "args": [
      {
        "op": "eq",
        "left": { "op": "ref", "symbol_id": "ageClass" },
        "right": { "op": "enum", "enum_id": "AgeClass", "enum_member": "SENIOR" }
      },
      { "op": "ref", "symbol_id": "isLowSeason" },
      {
        "op": "eq",
        "left": { "op": "ref", "symbol_id": "totalAdmissionFund" },
        "right": { "op": "real", "real_value": { "numerator": 177, "denominator": 5 } }
      }
    ]
  },
  "conclusion": {
    "op": "not",
    "arg": { "op": "ref", "symbol_id": "isEntryAllowed" }
  },
  "source_text": "No, $35.40 is not enough"
}
```

(Trimmed the same way as Example 1: real dollar amounts are exact rationals
-- 35.4 is `{"numerator": 177, "denominator": 5}` -- and a bare
`{"var": "isLowSeason"}` shorthand doesn't exist; every reference is an
explicit `{"op": "ref", "symbol_id": ...}` node, whether standing alone as
a Boolean conjunct or nested inside a comparison.)

`verifier/alignment.py` compares the typed objects semantically using the
SMT compiler and Z3 to check logical equivalence (not string equality).
`verifier/verification.py` then runs Z3 with unsat-core shrinking
(`_shrink_core`) to identify the minimum set of rules that explain the
finding. If `VALID`, cvc5 optionally rechecks. The bundle is sealed and
hash-chained.

The finding is `SATISFIABLE_BUT_NOT_ENTAILED` (PolicyProof's name for
the paper's *Satisfiable*), with `Evidence.refutes_conclusion` carrying
the counter-example assignment and `Evidence.supports_conclusion` carrying
the satisfying one — exactly as the paper shows in Fig. 3.

**Key difference:** PolicyProof's verification bundle contains the exact
SMT-LIB sent to Z3, the raw solver output, the hash, and the optional
cvc5 recheck result — all immutably stored. The paper describes the
feedback artifact but not a machine-verifiable, content-addressed record of it.

---

### Example 4: Linting the policy model, and a verification finding that plays a similar role

**What both systems need to do:** after autoformalization, check whether the
policy model is internally consistent.

**ARc (paper):**
§3.1 describes a real, standalone linter: "a linter for our policy models
that checks integrity and consistency properties... we detect unused
variables and types, contradictory rules, and disjoint rule sets." This
matches PolicyProof's linter closely (below).

Separately -- and this is worth being precise about, since it's easy to
conflate the two -- the paper's Appendix A.1 airline-refund case study
illustrates a *different* mechanism reaching a similar outcome. That
conflict (*"If your flight operated and you didn't travel, you're not
entitled to a refund"* vs. *"If you were denied boarding, you are eligible
for a refund"*) wasn't caught by the standalone linter scanning the rule set
on its own -- it surfaced when a specific test question ("My flight operated
but I did not travel because I was denied boarding. Am I eligible for a
refund?") was run through the AV during human vetting, and the two rules'
antecedents both held for that claim, producing an `Impossible` finding.
The paper is explicit that this is the general pattern: *"Impossible
findings... consistently indicated subtle rule inconsistencies and
triggered rule revisions."* It's a reactive signal from claim evaluation,
not a proactive standalone scan -- the human still needed a test question
that happened to exercise both rules at once to surface it.

**PolicyProof:**
`policy_builder/linting.py`'s `lint_module` runs the same class of proactive,
standalone checks the paper's §3.1 linter describes: unused symbols,
contradictory rules (satisfiability of the whole rule set, not just one
claim), disjoint branches. Because it operates on the module directly, it
would catch the airline-style conflict *without* needing a test question to
exercise both rules first -- the closer analogue to the paper's Appendix
A.1 case study is PolicyProof's `IMPOSSIBLE_PREMISES` finding (`Finding`
enum, §1.2), produced the same reactive way, from evaluating a specific
claim against the policy model.

Every lint warning carries the `rule_ids` involved and the source spans they
came from, so a reviewer in the `/review` UI can click directly to the
conflicting text in the original document. Warnings are persisted as audit
events; a policy cannot reach `published` status while critical warnings are
unresolved.

The structured English renderer (`dsl/renderer.py`) additionally shows the
human reviewer a non-expert view of each rule using "if … then …" templates,
matching the paper's §3.1 description exactly.

---

## 1. What the Paper Proposes — and PolicyProof Implements

### 1.1 Two-stage architecture (PMC + AV)

The paper's split between an **offline Policy Model Creator** and an **online Answer
Verifier** maps directly to PolicyProof's `policy_builder/` and `verifier/` packages.

| Paper concept | PolicyProof location |
|---|---|
| PMC — divide-and-conquer span splitting | `policy_builder/intake.py`, `builds.py`, `workers.py` |
| PMC — autoformalization per span, decomposed further into a per-clause discourse-structure + relation-classification pass with a deterministic rule-construction step (goes beyond the paper's single freeform call per span) | `llm/services.py` (`PolicyUnitFormalizationService.propose_via_discourse`, the code path both `workers.py` and the `formalize-live` API route call), `policy_builder/discourse.py`, `policy_builder/relation_rules.py`. The single-freeform-call-per-span method (`propose`, matching the paper's approach exactly) still exists on the same class but is no longer called by any production path in this repo. |
| PMC — variable clustering + composition | `policy_builder/composition.py` (Jaccard + optional embedding similarity) — this remains the after-the-fact reconciliation step across a whole build's declarations; `propose_via_discourse` now separately feeds forward known-label hints from already-accepted sibling spans in the same build (`workers.py`'s `_known_labels_from_accepted_jobs`), so a recurring concept is more likely to land on the same symbol_id at generation time and never need composition's fuzzy matching at all. The two aren't merged into one mechanism — composition is still what catches whatever the label hints don't. |
| PMC — linting (unused symbols, contradictory rules, disjoint sets) | `policy_builder/linting.py` |
| PMC — structured-English inspection for non-experts | `dsl/renderer.py` |
| PMC — manual test cases + SMT-generated test cases | `policy_builder/testing.py` |
| PMC — repair from structured diagnostics | `policy_builder/intake.py` (`RepairDiagnostic`) surfaces exactly what failed (schema validation, missing symbols); the build/span-job loop (`policy_builder/builds.py`) lets a corrected proposal be resubmitted for the same span. This is diagnostic-driven resubmission, not an automated LLM repair service that re-prompts on its own -- `llm/services.py` has no repair-specific service; the closest thing to autonomous repair is `AnswerRevisionService`, and that's on the AV/answer side, not the PMC/policy side. |
| AV — redundant translation across k LLMs | `verifier/ensemble.py` (`verify_translation_batch_ensemble`) |
| AV — semantic equivalence check for confidence scoring | `verifier/alignment.py` (`align_translations`); `verifier/agreement.py` (SMT-backed `compare_claims`) |
| AV — SMT verification of premise → conclusion | `verifier/verification.py` (`verify_claim`, Z3) |
| AV — finding taxonomy | `verifier/models.py` (`Finding` enum, see §1.2) |
| AV — counter-example + satisfying assignment feedback | `verifier/models.py` (`Evidence.supports_conclusion`, `.refutes_conclusion`) |
| AV — iterative answer refinement from solver feedback | `verifier/refinement.py` (`AnswerRefinementResult`) |

### 1.2 Finding taxonomy

Every finding name from the paper appears in the codebase, mapped 1-to-1:

| Paper | PolicyProof |
|---|---|
| Valid | `VALID` |
| Invalid | `INVALID` |
| Satisfiable | `SATISFIABLE_BUT_NOT_ENTAILED` |
| Impossible | `IMPOSSIBLE_PREMISES` |
| TranslationAmbiguous | `TRANSLATION_AMBIGUOUS` |
| NoTranslations | `NO_TRANSLATION` |
| TooComplex | `TOO_COMPLEX` |

PolicyProof adds three extra cases not in the paper: `POLICY_MODEL_INVALID`
(the policy model itself failed validation before any claim could be checked
against it), `SOLVER_UNKNOWN` (solver timed out without an answer), and
`INTERNAL_VALIDATION_ERROR` (an internal invariant was violated during
verification -- an unexpected solver response shape, for example -- rather
than any property of the claim or policy itself).

### 1.3 Unsat-core and witness evidence

The paper shows counter-examples and satisfying assignments alongside the relevant
rules from the policy model. PolicyProof implements all three:
- `Evidence.sufficient_rule_ids` — relevant rules extracted from the unsat core
  (with core shrinking via `_shrink_core` in `verification.py`)
- `Evidence.refutes_conclusion` — the counter-example assignment
- `Evidence.supports_conclusion` — the satisfying assignment

### 1.4 Soundness-first metrics

The paper defines soundness as `1 − (#FP / #samples)` and reports it alongside FPR,
precision, recall, and F1. PolicyProof's evaluation harness (`evaluation/harness.py`,
`certification.py`, `corpus_runner.py`) computes exactly these metrics, and adds
Wilson 95% confidence intervals and a release-gate diagnostic.

### 1.5 Human vetting workflow

The paper describes an optional vetting phase: inspection, linting, testing, and
LLM-guided repair. PolicyProof implements all four, plus persisted review decisions
with per-rule rationale, a publication-readiness report, and a browser workspace at
`/review` (`web/review.html`).

---

## 2. What the Paper Describes That PolicyProof Does Not Fully Implement

### 2.1 Embedding-based variable clustering

The paper states the PMC generates **textual embeddings of variables** and clusters
them by **cosine similarity** to unify semantically equivalent symbols across spans.
PolicyProof's `compose_policy_units` instead uses Jaccard token overlap of symbol
names and descriptions. Embeddings are available for *retrieval* (hybrid lexical +
embedding search in `policy_builder/retrieval.py`) but the core composition merge
heuristic is lexical, not semantic. The deterministic hash embedder is the default
offline fallback and is explicitly not a substitute for a production semantic model.

### 2.2 Benchmarking against held-out real-world datasets

The paper evaluates on **ConditionalQA-logic** (an enriched version of ConditionalQA)
and compares against LINC, Logic-LM, SelfCheckGPT, MiniCheck, RefChecker, FACTS
Grounding, and Proof-of-Thought. PolicyProof's `evals/` tree contains a deterministic
**synthetic** corpus (6 policy domains, 18,000 translator outputs) and a pilot
benchmark, but explicitly states these are engineering regression fixtures, not evidence
of live-model soundness. There is no integration with ConditionalQA or the paper's
external baselines.

### 2.3 Quantitative soundness claims

The paper reports 99.4% soundness with a 3/3 ensemble on a held-out benchmark with
real LLMs. `docs/spec.md` explicitly defers this claim for PolicyProof:
> "A claim of paper-like reliability is a research target, not an initial product
> promise. The system may not advertise a soundness figure until it has passed a
> versioned, held-out evaluation with confidence intervals and domain-specific
> human adjudication."
README.md makes the same point about the one certification run that does exist
in the repo: "This remains a synthetic regression result, not evidence of
live-model or real-domain soundness." The live certification protocol exists,
but the bundled results use fixture (deterministic) providers rather than real LLMs.

### 2.4 Multi-LLM ensemble with diverse models

The paper uses simultaneous calls to multiple distinct LLMs (e.g., Sonnet 3.7, Opus
4.1) as independent translators. PolicyProof's ensemble machinery supports multiple
translator IDs and can call an external OpenAI-compatible API, but the repository
ships only one live provider adapter (`llm/openai_provider.py`) and the tests run
with a deterministic replay corpus. Running truly diverse models requires external
configuration.

---

## 3. What PolicyProof Has That the Paper Doesn't

### 3.1 Custom typed PolicyDSL instead of raw SMT-LIB as the LLM target

The paper has LLMs write SMT-LIB directly. PolicyProof introduces a fully specified
typed DSL (`dsl/ast.py`) with a Pydantic schema. LLMs are only allowed to **propose**
objects that conform to this schema; raw SMT-LIB is generated deterministically by the
compiler (`compiler/z3_compiler.py`, `compiler/smtlib_compiler.py`), never by the LLM.
This is an explicit trust-boundary decision captured in ADR-001 in `docs/spec.md` §4A.

### 3.2 Optional cvc5 high-assurance replay

After Z3 produces a `VALID` verdict, PolicyProof can replay the exact SMT-LIB query
through cvc5 as an independent second solver (`solvers/cvc5_runner.py`). The paper
never names which SMT solver it uses -- it says only "an SMT solver," five times,
and never Z3, cvc5, or anything else specifically. Whatever it is, the paper
describes a single solver, not an independent second one for cross-checking.
PolicyProof's optional cvc5 replay provides independent solver evidence for
accepted verdicts that the paper's architecture doesn't have an analogue for,
and is tracked in `Evidence.secondary_solver_recheck`.

### 3.3 Immutable hash-chained verification bundles

Each accepted verification produces a content-addressed bundle (`verifier/bundles.py`)
containing the exact SMT query, solver output, and evidence. Bundles are hash-verified
at read time. This is richer than the paper's "auditable artifacts": it produces
independently machine-checkable artifacts, not just human-readable feedback.

### 3.4 Complete audit trail with persisted events

PolicyProof stores every build step, review decision, test run, verification, and
refinement iteration as hash-chained audit events in SQLite or PostgreSQL. The paper
describes auditability as a goal but does not describe a persistence architecture.

### 3.5 Multi-tenancy, RBAC, and OIDC authentication

Policy models, documents, builds, verifications, and annotations are scoped to tenants
with row-level security. Role-based access control gates who can build, review,
publish, or verify. OIDC handles authentication. The paper does not describe a
deployment model.

### 3.6 Source-span traceability

Every variable, rule, and datatype in a PolicyProof policy model carries a
`SourceRef` pointing back to the exact character span in the original document.
This makes it possible to navigate from a lint warning or failing test directly
to the sentence that produced it. The paper describes structured English views
of rules but not source provenance as a first-class data model.

### 3.7 Policy versioning and semantic diffing

PolicyProof maintains full version history for policy models. Diffs between
versions are computed semantically — which rules were added, removed, or changed
in meaning — not just textually. A publication gate requires the diff to be
reviewed before a new version can be used for live verification.

### 3.8 Blind annotation and adjudication governance

The evaluation harness supports a blind annotation workflow: ground-truth labels
are sealed before reviewers see system outputs; reviewers are assigned balanced
workloads; disagreements trigger adjudication. Signed release attestations are
produced when a corpus passes the certification gate. The paper describes
human vetting informally; PolicyProof operationalizes it as a governed process.
