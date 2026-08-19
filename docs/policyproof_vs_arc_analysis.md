# PolicyProof 0.12 vs. ARc — Deep Comparative Analysis

## Scope

This analysis compares the active PolicyProof 0.12 benchmark/kernel against the
rewritten ARc paper **“A Neurosymbolic Approach to Natural Language Formalization
and Verification” (arXiv:2511.09008v2, July 2026)**.

The comparison is deliberately limited to the retained PolicyProof system and its
canonical terminal driver, `bench/arc_bench.py`. The historical SaaS/web architecture
is irrelevant to this comparison and is intentionally excluded.

---

## 1. Executive conclusion

### Do PolicyProof and ARc serve the same goal?

**At the core technical level, yes. At the system/product level, not quite.**

Both systems are neurosymbolic pipelines whose central trust claim is:

> Translate natural-language policy and natural-language claims into a formal
> representation, then use a symbolic solver to determine whether the claim is
> logically supported by the policy.

ARc states this explicitly as its motivation for validating LLM answers against
formalized policy models, with soundness / false-positive avoidance as the primary
safety objective. The paper describes the Answer Verifier (AV) as translating NL
content into logical claims and checking them against the policy model with an SMT
solver.

PolicyProof computes the analogous relation:

```text
Rules ∧ Scenario ⊨ Answer(Question)
```

and maps only solver-backed `VALID` and `INVALID` findings to affirmative/negative
benchmark verdicts; everything else is conservatively treated as abstention.

So the right statement is:

> **PolicyProof is pursuing the same core neurosymbolic policy-verification objective
> as ARc, but as an autonomous benchmark-oriented implementation rather than as an
> ARc-style production guardrail with a reusable, human-vetted policy-model lifecycle.**

That distinction matters because ARc's paper is not only about the solver check. A
large part of its contribution is the lifecycle around that check: policy creation,
human vetting, reusable policy models, redundant query translation, confidence
aggregation, and feedback-driven revision.

---

## 2. The most important architectural difference

### ARc is explicitly a two-lifecycle system

The paper separates:

```text
                 OFFLINE / REUSABLE
NL policy ──► PMC ──► policy model ──► optional human vetting
                                           │
                                           ▼
                              reused across many validations

                 ONLINE / PER-QUERY
NL answer ──► multiple LLM translations ──► semantic agreement
                                           │
                                           ▼
                                         SMT
```

ARc therefore treats **policy-model quality as a durable asset**. The paper says the
policy model can be vetted independently and then reused across subsequent
verification tasks.

### PolicyProof 0.12 is item-centric

The canonical benchmark path is closer to:

```text
ConditionalQA evidence
        │
        ▼
 Phase 1: formalize this evidence
        │
        ▼
 PolicyModule for this item
        │
        ├── scenario → premise
        └── question → conclusion
                       │
                       ▼
                 Z3 verification
```

The benchmark intentionally uses the evidence spans supporting the item answer.
The policy is therefore **constructed in the context of the individual benchmark
item**, rather than being a reusable, globally-vetted policy model.

This is a major methodological difference that should be explicit in any paper
comparison.

It also explains why PolicyProof can be much more autonomous: it does not require
someone to spend hours producing a canonical policy model before the benchmark item
can run.

---

## 3. The “one-shot” point needs a precise formulation

Calling PolicyProof “one-shot” is directionally correct for the benchmark's default
operating model, but it hides an important internal distinction.

### Current Phase-1 choices

| Mode | LLM pattern | Deterministic structure |
|---|---|---|
| `monolithic` | one LLM call over the evidence, freeform PolicyDSL | downstream validation / compilation |
| `car_monolithic` | one LLM call over the evidence, CAR atoms | **strong** deterministic composition |
| `preprocess` | one LLM call per atomic clause after discourse splitting | **strongest** deterministic composition |
| `--formalize-repair` | optional additional LLM repair pass | still deterministic after repair |

The implementation itself makes this distinction explicit.

Therefore the strongest characterization is:

> **The benchmark is autonomous and normally non-interactive; its autonomy is not
> synonymous with one LLM call. The `car_monolithic` and especially `preprocess`
> modes deliberately move structural reasoning out of the model and into a
> deterministic compiler pipeline.**

That is exactly where the “smart preprocessor” becomes scientifically relevant.

---

## 4. The smart preprocessor is not merely a parser

The preprocessor should be positioned as an **autonomy mechanism**.

Its function is to reduce the amount of semantic structure that must be invented in
one unconstrained model step:

```text
NL evidence
   ↓
Sentence / clause segmentation
   ↓
Discourse relation detection
   ↓
Atomic CAR jobs
   ↓
LLM extracts short labels
   ↓
Deterministic vocabulary normalization
   ↓
Deterministic relation semantics
   ↓
Typed PolicyModule
```

This matters because ARc's paper identifies precisely the class of problem that
motivates its divide-and-conquer policy formalization: long documents, distractors,
context-size limitations, and formalization errors that need refinement.

ARc addresses that with span-level autoformalization plus an explicit refinement loop.
PolicyProof addresses much of the structural problem differently: **make the
linguistic structure smaller and more constrained before asking the LLM to produce
formal content, then make rule construction deterministic.**

The distinction is therefore not:

```text
ARc = smart / PolicyProof = one shot
```

but rather:

```text
ARc = decomposition + refinement + optional human vetting
PolicyProof = decomposition + deterministic composition + conservative abstention
```

The PolicyProof claim, if developed further, should be that this architecture is an
attempt to make a significant part of the refinement burden **algorithmic rather than
human-mediated**.

---

## 5. Human-in-the-loop: the largest difference in assurance philosophy

ARc is explicit that human vetting is important because policy-model quality strongly
affects end-to-end soundness.

The paper reports a direct case study:

| Configuration | Soundness | FPR | Recall |
|---|---:|---:|---:|
| ARc without human vetting | 96.8% | 8.7% | 25.0% |
| ARc with human vetting | 100.0% | 0.0% | 45.5% |

The paper describes several policy ambiguities that required human interpretation,
and reports several person-hours of refinement for the case study.

PolicyProof deliberately removes this interactive dependency from the canonical
benchmark path.

Instead, the system tries to control the same risk using:

- discourse-aware decomposition;
- explicit CAR extraction;
- deterministic necessity/sufficiency semantics;
- vocabulary normalization and semantic-difference guards;
- schema/type validation;
- conservative suppression of questionable rules;
- conservative abstention when the evidence is not sufficient;
- optional machine repair rather than mandatory human repair.

### This is a meaningful research hypothesis, but not yet an established result

The correct claim is **not**:

> “PolicyProof replaces human vetting.”

The evidence currently supports only:

> “PolicyProof is designed to reduce dependence on human vetting by moving
> structural decomposition, normalization, rule construction, and some soundness
> checks into deterministic machinery.”

Whether this produces ARc-comparable soundness on real-world policies is an empirical
question and should be tested directly.

---

## 6. Are the systems solving the same verification problem?

Yes, with an important caveat about the **policy context supplied to the formalizer**.

### ARc

ARc formalizes the policy document into a reusable policy model and then translates the
NL answer/question against that model.

### PolicyProof

The benchmark primarily formalizes the **ConditionalQA evidence spans supporting the
item**, not necessarily the full source policy.

This means that PolicyProof may not be given provisions outside the selected evidence
spans that could modify, override, or qualify the relevant rule.

That is not a trivial implementation detail. It changes the task:

```text
ARc:
whole policy model → query verification

PolicyProof benchmark:
answer-supporting evidence → query verification
```

The second task is narrower and is appropriate for a benchmark runner designed around
ConditionalQA evidence, but it should not be presented as identical to a full-document
policy guardrail.

### Consequence for cross-document exceptions

ARc's paper explicitly discusses a case where a broad rule and a later exception appear
in different parts of the policy. The system flags the contradiction during vetting.

A span-local PolicyProof run cannot reliably recover an exception that simply is not
inside the evidence supplied to Phase 1.

This is one of the clearest reasons not to claim that PolicyProof has already solved
ARc's full-document limitation set.

---

## 7. Detailed audit of ARc's explicitly stated limitations

The ARc paper lists five concrete limitations. The following status uses only features
that are actually present in the current PolicyProof implementation.

### Legend

- **YES** — substantially addressed in the current system.
- **PARTIAL** — a relevant capability exists, but the ARc limitation is not solved in
  the general case.
- **NO** — the current implementation does not address the limitation.
- **DIFFERENT** — PolicyProof changes the tradeoff rather than solving the same problem.

| ARc limitation | PolicyProof status | Assessment |
|---|---|---|
| Numerical tables | **PARTIAL** | Typed arithmetic, `Int`/`Real`, comparisons, and exact rational expressions are already available. But there is no table/document-layout extraction pipeline. |
| Cross-references | **NO** | No general cross-reference resolver or document-wide semantic linkage layer is present. |
| Implicit assumptions | **PARTIAL / DIFFERENT** | The system is conservative about unsupported or weakly grounded claims and can abstain, but it does not recover unstated assumptions. |
| Ambiguous pronouns | **PARTIAL** | Subject-difference safeguards and explicit-actor handling exist, but there is no general coreference-resolution subsystem. |
| Implicit temporal scoping | **PARTIAL** | Explicit temporal/discourse markers such as `before`, `when`, `unless`, and `only if` have deterministic semantics. Hidden or implicit temporal scope is not solved generally. |
| Computational cost of redundant translation | **DIFFERENT** | Default query verification is single-translator rather than ARc's 3-way redundancy. This reduces per-query redundancy cost but gives up the paper's agreement signal. Preprocess mode can itself make many LLM calls. |
| Human vetting effort | **DIFFERENT / PARTIAL** | The architecture is specifically designed to reduce human dependence through autonomous preprocessing and deterministic safeguards, but no evidence yet shows equivalence to human-vetted ARc quality. |
| Dataset representativeness | **NO** | PolicyProof also relies on ConditionalQA-derived evaluation. This does not solve ARc's concern that mechanically constructed examples may miss naturally occurring LLM failures. |

### 7.1 Numerical reasoning is already substantially present

This is a real capability that should be credited.

The PolicyProof DSL supports typed integer and real expressions, comparisons, and
arithmetic, and the verifier sends those expressions to Z3. The ARc paper's motivating
example itself contains numerical constraints such as a 75% fee, credit caps, and a
budget.

So PolicyProof already has the **formal arithmetic substrate** needed for this part of
the problem.

What it does not have is the harder upstream task:

```text
data table / layout / rows / headers
             ↓
semantic table interpretation
             ↓
formal numeric facts
```

That distinction should be preserved.

---

### 7.2 Temporal semantics are a genuine partial strength

ARc lists implicit temporal scoping as a limitation.

PolicyProof already treats explicit temporal or conditional discourse as typed
relations. In `relation_rules.py`, for example:

```text
X before Y      → necessity
Y only if X     → necessity
Y if X          → sufficiency
Y provided X    → sufficiency
Y as long as X  → sufficiency
```

This is stronger than treating all conditional language as a generic implication.

It does **not** mean the system has solved temporal reasoning. It means the architecture
has an explicit place where temporal/discourse semantics can be encoded and tested,
which is exactly the right substrate for further work.

---

### 7.3 Ambiguity handling is partly converted into abstention

ARc's human-vetting discussion emphasizes real policy ambiguities, such as ambiguity
about whether a five-hour flight delay creates refund entitlement only when the
passenger did not travel.

PolicyProof's philosophy is different:

```text
unclear condition
      ↓
no safe formalization
      ↓
unsupported / invalid / ambiguous / abstain
```

That is not an ambiguity-resolution mechanism. It is a **risk-control mechanism**.

This distinction is important because conservative abstention can improve soundness
without increasing recall.

---

## 8. ARc's redundant translation vs. PolicyProof's deterministic structure

ARc's most prominent reliability mechanism is redundant query translation.

The paper reports:

| Configuration | Soundness | FPR | Recall |
|---|---:|---:|---:|
| ARc without redundancy | 98.4% | 4.8% | 28.0% |
| ARc 3-way, 3/3 agreement | 99.4% | 1.8% | 14.9% |
| ARc 3-way, 2/3 agreement | 99.2% | 2.5% | 16.9% |

So ARc buys reliability through **translation redundancy**.

PolicyProof buys reliability through a different set of mechanisms:

```text
less semantic freedom for the LLM
        ↓
more deterministic transformation
        ↓
fewer opportunities for unconstrained rule invention
        ↓
conservative verification / abstention
```

This makes the comparison scientifically sharper than “single model vs. three models.”

The deeper hypothesis is:

> **Can deterministic intermediate structure compensate, in part, for reduced LLM
> translation redundancy?**

That is a direct experiment worth running.

---

## 9. PolicyProof already has several things that map to ARc's “future work” direction

The ARc paper proposes future work on automatic and confidence-aware focused vetting,
faster/stronger translators, and improved logical formalisms.

PolicyProof already has several pieces in those directions:

### Automatic focused structure

The smart discourse preprocessor identifies clause boundaries and relation structure
before LLM extraction. This is conceptually aligned with reducing the amount of
semantic work left to an unconstrained model.

### Deterministic post-LLM repair surface

The `relation_rules` layer centralizes semantic decisions that otherwise could be
left to the LLM. This includes necessity/sufficiency, modality normalization,
group handling, and several conservative suppression rules.

### Closed typed formalism

PolicyProof's DSL is a closed AST with explicit sorts, rules, claims, and validation.
That provides a stronger compiler boundary than passing arbitrary SMT-LIB text straight
through the system.

### Confidence / agreement infrastructure exists, but is not canonical

The repository already contains alignment and ensemble modules that cluster semantic
translations and enforce required agreement thresholds. They are simply not part of
the canonical 0.12 bench path.

Therefore the system is **architecturally capable of studying the ARc redundancy tradeoff**
even though it does not currently make redundancy the default.

---

## 10. A limitation in the current PolicyProof comparison itself

One thing the comparison should avoid is equating:

```text
single-translator PolicyProof
```

with:

```text
single-call ARc
```

ARc's “without redundant translation” row still sits inside the larger ARc architecture,
which includes the policy-model creator and its assumptions about policy formalization.

Similarly, the PolicyProof benchmark uses ConditionalQA evidence spans, which narrows the
formalization context compared with a full reusable policy model.

Therefore an apples-to-apples comparison should define **two axes**:

### Axis A — policy formalization

- full-document policy → reusable model
- evidence-span policy → item-local model

### Axis B — query translation

- 1 LLM translation
- k redundant translations + semantic agreement

PolicyProof and ARc occupy different cells on both axes.

---

## 11. Better conceptual framing for the two systems

A useful way to visualize the design space is:

```text
                         MORE HUMAN / EXPLICIT VETTING
                                      ↑
                                      │
                   ARc PMC + vetting  │
                                      │
                         ARc PMC      │
                                      │
             ─────────────────────────┼─────────────────────→
                                      │       MORE REDUNDANCY
                 PolicyProof          │
                 preprocess           │
                 + deterministic      │
                 composition          │
                                      │
                 PolicyProof          │
                 car_monolithic       │
                                      │
                 PolicyProof          │
                 monolithic           │
                                      │
                                      ↓
                           MORE AUTONOMOUS / ONE-PASS
```

This is intentionally conceptual rather than a quantitative ranking.

PolicyProof's distinctive point is not that it has invented symbolic verification.
ARc demonstrates the value of that already.

The distinctive point is the **attempt to push assurance earlier into the compiler
boundary**, so that fewer semantic decisions remain dependent on interactive human
review or repeated unconstrained LLM samples.

---

## 12. What PolicyProof can legitimately claim today

Strong claims supported by the current implementation:

1. **Autonomous neurosymbolic policy verification.** The canonical benchmark requires
   no human interaction during a run.

2. **Deterministic rule construction after LLM extraction.** CAR/discourse composition,
   vocabulary normalization, relation semantics, schema validation, and Z3 verification
   are not delegated wholesale to the LLM.

3. **Conservative abstention.** The benchmark does not turn every solver or translation
   problem into a yes/no answer.

4. **Explicit necessity/sufficiency semantics.** The rule compiler has a dedicated
   semantics layer rather than relying entirely on free-form LLM inference.

5. **Typed formal representation.** The solver boundary is mediated by a validated DSL.

6. **Reproducible local execution.** Live runs can be traced and replayed; reports and
   content-addressed policy artifacts can be persisted.

### Claims that require a new experiment

1. PolicyProof matches or exceeds ARc's 99%+ soundness.
2. The autonomous preprocessor can replace ARc-style human vetting without a meaningful
   soundness loss.
3. Deterministic preprocessing compensates for the absence of redundant translation.
4. PolicyProof generalizes better than ARc to naturally occurring policy/LLM errors.
5. Evidence-span formalization is equivalent to full-document policy formalization.

None of these should be implied merely from the architecture.

---

## 13. The most valuable comparative experiment

The strongest study would not simply run “PolicyProof vs. ARc.” It would isolate the
three mechanisms that differ:

### Factor 1 — policy construction

```text
A. autonomous PolicyProof preprocess
B. autonomous PolicyProof car_monolithic
C. human-vetted policy model
```

### Factor 2 — query redundancy

```text
1 translation
3 translations, 2/3 agreement
3 translations, 3/3 agreement
```

### Factor 3 — policy context

```text
relevant evidence spans
full source document
```

Then measure:

- soundness / false positives;
- recall;
- abstention rate;
- translation failures;
- policy-model failures;
- latency and LLM call count;
- rule count / policy complexity;
- human time required;
- sensitivity to naturally occurring ambiguity and cross-reference errors.

This design directly tests the thesis that matters:

> **Can an autonomous structural compiler reduce the human and redundancy burden
> while retaining the conservative soundness that makes neurosymbolic guardrails
> useful?**

---

## 14. Recommended positioning in the PolicyProof documentation

The comparison should use wording close to this:

> PolicyProof and ARc share the same core neurosymbolic objective: formalize
> natural-language policies and claims, then use symbolic reasoning to verify logical
> entailment. ARc emphasizes a reusable policy-model lifecycle with optional human
> vetting and redundant multi-model query translation. PolicyProof instead emphasizes
> autonomous execution: a discourse-aware preprocessor, CAR extraction, deterministic
> relation/vocabulary composition, conservative validation, and a typed DSL reduce the
> amount of semantic structure that must be supplied by either a human reviewer or
> redundant LLM translations. The current benchmark therefore tests whether this more
> autonomous architecture can retain high soundness without interactive policy vetting.

A second sentence should explicitly limit the claim:

> The current ConditionalQA benchmark formalizes answer-supporting evidence spans,
> rather than a reusable full-document policy model, so comparisons with full-document
> policy guardrails such as ARc must distinguish policy-context coverage from verifier
> quality.

---

## 15. Bottom line

The deeper comparison changes the interpretation of PolicyProof in a useful way.

PolicyProof is **not** fundamentally a different goal from ARc. It is a different
answer to the same neurosymbolic policy-verification problem.

ARc's strongest architectural bet is:

```text
high assurance
    ↓
human-vetted reusable policy model
    +
redundant query translations
```

PolicyProof's strongest architectural bet is:

```text
high assurance
    ↓
autonomous structural preprocessing
    +
deterministic rule semantics
    +
typed compiler boundary
    +
conservative abstention
```

The current implementation already contains meaningful pieces corresponding to several
issues ARc identifies as hard — especially explicit numeric reasoning, temporal/discourse
semantics, structured diagnostics, symbolic countermodels, and deterministic handling of
semantic distinctions. It does **not** yet solve ARc's full-document limitations around
tables, cross-references, implicit assumptions, or general pronoun resolution.

Most importantly, the human-in-the-loop gap should be treated as **the central research
question**, not as an embarrassing omission:

> **Does a sufficiently strong autonomous compiler/preprocessor reduce the need for
> human policy vetting and redundant translation while preserving the very high
> soundness that motivates neurosymbolic guardrails?**

That is the comparison that the current PolicyProof architecture is actually positioned
to investigate.

---

## Source anchors

### ARc paper

- Abstract / architecture: pp. 1–2.
- PMC autoformalization and policy vetting: pp. 6–7.
- AV redundant translation and finding taxonomy: pp. 7–8.
- ConditionalQA-logic evaluation and soundness tradeoff: pp. 9–11.
- Human-vetting case study: Appendix A.1 / pp. 21–22 in the supplied PDF.
- Limitations and future work: §5 / p. 12.

### PolicyProof 0.12

- Canonical pipeline: `bench/arc_bench.py`.
- Formalization modes and replay: `bench/BENCH_SPEC.md`.
- Discourse/CAR composition: `backend/app/policy_builder/discourse.py` and
  `backend/app/policy_builder/relation_rules.py`.
- Symbolic verification and witness/core validation: `backend/app/verifier/verification.py`.
- Ensemble/alignment support: `backend/app/verifier/alignment.py` and
  `backend/app/verifier/ensemble.py`.
- Local artifacts: `bench/report.py` and `bench/experiment_store.py`.
