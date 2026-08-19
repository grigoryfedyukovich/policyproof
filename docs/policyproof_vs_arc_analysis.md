# PolicyProof and ARc: Comparative Scientific Analysis

## Abstract

PolicyProof and Automated Reasoning checks (ARc) occupy the same broad research space: both combine natural-language processing with formal logic and an SMT solver to determine whether a natural-language claim is supported by a policy. The systems differ less in *what logical problem they solve* than in *where they place the burden of reliability, when formalization occurs, and what constitutes a successful operating point*.

ARc is designed as a guardrail lifecycle. A policy document is transformed into a reusable policy model, which can be inspected, tested, repaired, and vetted by domain experts. At query time, several language models translate the same natural-language content, semantic agreement is checked, and the resulting claims are verified against the policy model. ARc therefore treats human policy vetting and redundant translation as primary reliability mechanisms.

PolicyProof is designed as an autonomous, reproducible benchmark and compiler-like pipeline. For each ConditionalQA item, the evidence is formalized into a typed policy model, the scenario and question are separately formalized, and the resulting entailment problem is checked by Z3. Its distinctive mechanism is the smart preprocessor: discourse decomposition and CAR extraction move intermediate structure out of a monolithic LLM call and into an explicit pipeline in which rule construction, relation semantics, canonicalization, and a growing set of soundness guards are deterministic.

The central scientific distinction is consequently not "ARc verifies policies, whereas PolicyProof verifies questions." Both systems perform policy-conditioned logical verification. The more informative distinction is between two reliability strategies:

* **ARc:** reusable policy models, human vetting, redundant query translation, semantic agreement, and iterative feedback.
* **PolicyProof:** autonomous structural decomposition, typed intermediate representation, deterministic rule composition, conservative suppression, abstention, and replayable artifacts.

PolicyProof should therefore be evaluated not as a different task, but as a different point in the design space of neurosymbolic policy verification. Its principal research question is whether deterministic structural compilation can compensate for some of the assurance normally supplied by human policy vetting and redundant LLM translation.

Cost accounting must match that design: ARc's online cost is dominated by *k*-way query translation (amortized policy construction), while PolicyProof's item-centric path pays **O(*N*)** CAR extraction calls over the discourse tree. Terminal findings must also be mapped carefully (`Valid`/`Invalid`/`Satisfiable`/`Impossible` vs `VALID`/`INVALID`/`SATISFIABLE_BUT_NOT_ENTAILED`/`IMPOSSIBLE_PREMISES` → `PASS`/`FAIL`/`DEFERRED`) so soundness is not computed on misaligned buckets. Modal hygiene (explicit `may`/`must`/`must_not`, necessity≠sufficiency, no double-negated prohibitions) is one concrete place where PolicyProof encodes reliability in the compiler rather than in sampling.

---

## 1. Comparison Scope

This analysis compares:

* the July 2026 ARc paper, *A Neurosymbolic Approach to Natural Language Formalization and Verification*;
* the current PolicyProof `bench/arc_bench.py` implementation;
* the current deterministic policy-composition layer in `backend/app/policy_builder/relation_rules.py`;
* the current middle-path architecture described in the external transition audit.

The comparison is intentionally restricted to claims supported by those sources. In particular, no claim is made here that PolicyProof has ARc-level soundness until such a result is established by a directly comparable experiment.

---

## 2. Are ARc and PolicyProof Solving the Same Problem?

### 2.1 The logical task is substantially the same

At the level of the final decision, the systems implement the same general pattern:

```text
Natural-language policy
        +
Natural-language situation / claim
        ↓
formal representation
        ↓
symbolic reasoning
        ↓
logical validity decision
```

ARc's Answer Verifier translates natural-language content into premises and conclusions in the policy model's schema and checks those formulas against the policy model using an SMT solver. Its reported outcomes include Impossible, Invalid, Valid, and Satisfiable. The paper explicitly frames the purpose as guarding against incorrect validity claims in policy-driven LLM applications.

PolicyProof's terminal runner explicitly computes:

```text
Rules ∧ Scenario ⊨ Answer(Question)
```

after separately formalizing the policy, scenario, and question. The benchmark is therefore not merely "inspired by" ARc's task; it is implementing the same essential neurosymbolic verification pattern.

### 2.2 The systems are not operationally equivalent

The difference emerges when asking what counts as the *unit of work*.

ARc treats the policy model as a durable artifact. It is constructed once, potentially improved through human review and testing, and subsequently reused for many answer-verification queries.

PolicyProof's benchmark is item-centric. A ConditionalQA example supplies evidence, a scenario, a question, and a gold answer. The benchmark runner constructs the policy representation needed for that item and then performs the verification.

This distinction changes the economics and the research question:

| Property | ARc | PolicyProof |
|---|---|---|
| Primary unit | Reusable policy model + many queries | Individual benchmark item |
| Policy lifetime | Persistent and reusable | Reconstructed within benchmark execution |
| Human policy vetting | First-class mechanism | Not part of canonical path |
| Query redundancy | Multiple LLM translations (default 3/3 agreement) | One translator by default |
| Structural decomposition | Divide-and-conquer policy formalization (span → policy unit) | Smart discourse/CAR preprocessing (clause → atom → rule) |
| LLM call structure | Offline: 1 call per span (+ repair); Online: *k* query translations | Online: 1 call per discourse clause for CAR + scenario/question calls |
| Final reasoning | SMT (SMT-LIB) | Z3 (typed PolicyDSL) |
| Main artifact | Vetted policy model + verification evidence | PolicyModule + premise/conclusion + traces/report |
| Main operating objective | Production guardrail | Autonomous research benchmark |

Thus the scientifically correct statement is:

> **The systems serve substantially the same logical purpose but embody different end-to-end assurance architectures.**

### 2.3 Terminal-state taxonomy (aligned mapping)

Without an explicit mapping of terminal states, soundness and recall can be miscomputed across systems. ARc's Answer Verifier and PolicyProof's verifier both implement SMT entailment checks, but they name and bucket outcomes differently, and PolicyProof further maps solver findings onto benchmark verdicts (`PASS` / `FAIL` / `DEFERRED`).

ARc's published finding table (paper §3.2) is:

| ARc finding | Condition |
|---|---|
| Valid | \(M \land P \models C\) |
| Invalid | \(M \land P \models \neg C\) |
| Satisfiable | \(M \land P \not\models C\) and \(M \land P \not\models \neg C\) |
| Impossible | \(M \models \neg P\) (premises contradict the policy model) |
| TranslationAmbiguous | Confidence below threshold (default 3/3) |
| NoTranslations | LLM cannot map text into the policy vocabulary |
| TooComplex | Text or SMT-LIB translation exceeds token limits |

PolicyProof's `Finding` enum (verifier) and bench verdict mapping:

| Solver finding | Condition (PolicyProof) | Bench verdict (typical) |
|---|---|---|
| `VALID` | Rules ∧ Premise ⊨ Conclusion | `PASS` (yes), subject to polarity / sink guards |
| `INVALID` | Rules ∧ Premise ⊨ ¬Conclusion | `FAIL` (no), subject to guards |
| `SATISFIABLE_BUT_NOT_ENTAILED` | Both conclusion and its negation consistent | Usually `DEFERRED` (or optional heuristic tier → `PASS_HEURISTIC`) |
| `IMPOSSIBLE_PREMISES` | Premise inconsistent with rules / itself | `DEFERRED` |
| Schema / formalization failure | Unmatched question, ungrounded sink, type errors, etc. | Early `DEFERRED` (run log only; no policy hash / report) |

**Cross-system alignment for evaluation:**

| Logical situation | ARc | PolicyProof solver | PolicyProof bench |
|---|---|---|---|
| Entailed | Valid | `VALID` | `PASS` |
| Contradicted | Invalid | `INVALID` | `FAIL` |
| Consistent, not entailed | Satisfiable | `SATISFIABLE_BUT_NOT_ENTAILED` | usually `DEFERRED` |
| Premises impossible | Impossible | `IMPOSSIBLE_PREMISES` | `DEFERRED` |
| Translation / confidence failure | TranslationAmbiguous, NoTranslations, TooComplex | (no direct solver analogue; caught earlier) | `DEFERRED` |

Important evaluation nuances:

1. ARc treats **Valid vs not-Valid** as the binary classification used for soundness; non-Valid includes Satisfiable, Impossible, and translation failures. PolicyProof's soundness-relevant false positives are **`PASS` on a gold-no item** (and symmetrically false negatives for incorrect `FAIL` on gold-yes). `DEFERRED` costs recall, not soundness, matching ARc's treatment of non-Valid deferrals.
2. PolicyProof's optional `PASS_HEURISTIC` must be scored separately from plain `PASS` so completeness assumptions do not inflate core soundness.
3. Early `DEFERRED` (before a policy module exists) must not be forced into a Valid/Invalid cell; it aligns with ARc's NoTranslations / TranslationAmbiguous bucket, not with Satisfiable.

---

## 3. A More Precise Model of the Difference

A useful way to compare the systems is by decomposing reliability into three layers.

### Layer A: Semantic acquisition

How is natural language converted into formal structure?

### Layer B: Representation and composition

How are independently generated pieces made into one coherent formal model?

### Layer C: Verification confidence

How does the system determine that the resulting formalization is trustworthy enough to use?

ARc and PolicyProof distribute effort differently across these layers.

### ARc

**Semantic acquisition:** LLM formalization of policy units and query translations.

**Representation/composition:** policy-unit composition, declaration clustering, variable unification, linting, testing.

**Verification confidence:** human vetting of policy models plus redundant query translation and semantic agreement.

### PolicyProof

**Semantic acquisition:** discourse splitting, CAR extraction, scenario compilation, question compilation.

**Representation/composition:** typed PolicyDSL, deterministic relation rules, canonical symbol IDs, explicit modality handling, group/quantifier structures, validation and linting.

**Verification confidence:** conservative suppression, grounding checks, abstention, deterministic composition, Z3 verification, replayable traces, and an eventual option for redundant translation.

This makes the smart preprocessor scientifically important. It is not merely a prompt-engineering convenience. It moves part of **Layer A** into a structured intermediate pipeline and moves part of **Layer B** from the LLM into deterministic software.

---

# 4. The Smart Preprocessor and ARc's Divide-and-Conquer Strategy

The two systems share an important response to the same underlying problem: large and structurally complex policy documents are difficult for LLMs to formalize reliably.

ARc explicitly states that its PMC uses a divide-and-conquer procedure because of LLM limitations relating to context size and distractors. It splits documents into spans, formalizes spans incrementally, and composes policy units.

PolicyProof's `preprocess` path is closely related conceptually but differs in the boundary of decomposition. It first constructs a discourse tree, then invokes the LLM on atomic clauses to extract CAR atoms, and finally lets deterministic code construct rules and declarations.

The important difference is therefore not simply:

> ARc decomposes; PolicyProof decomposes.

Both do.

The difference is:

> **PolicyProof makes the decomposed representation itself an explicit intermediate language for deterministic compilation.**

The pipeline is:

```text
NL clause
   ↓
Condition / Action / Relation
   ↓
canonical IDs
   ↓
typed declarations
   ↓
deterministic rule constructor
   ↓
PolicyModule
```

The current `relation_rules.py` explicitly separates the LLM's role from deterministic semantic construction: leaf answers provide condition/action labels, discourse edges provide relations, and deterministic code produces canonical symbol IDs and rules.

This is particularly significant for necessity versus sufficiency. The implementation explicitly refuses to infer sufficiency from language that only expresses necessity, e.g. "need X before Y" or "Y only if X". That distinction is treated as a semantic invariant of the compiler rather than as an informal LLM preference.

---

# 5. Human-in-the-Loop Is the Principal Architectural Difference

ARc's paper gives unusually strong evidence that human review matters.

The paper reports a controlled case study of the same airline policy with and without human vetting:

| Configuration | Soundness | FPR | Precision | Recall |
|---|---:|---:|---:|---:|
| ARc + human vetting | 100.0% | 0.0% | 100.0% | 45.5% |
| ARc without human vetting | 96.8% | 8.7% | 84.6% | 25.0% |

The paper explains that ambiguities and interactions between broad rules and later exceptions required human clarification and revision. It reports that the revision process took several person-hours.

This means human review is not an incidental interface element in ARc. It is part of the empirical assurance argument.

PolicyProof intentionally removes that dependency from the benchmark path.

The smart preprocessor is therefore best understood as an **autonomy strategy**:

```text
ARc:
automatic formalization
        +
human policy vetting
        +
redundant query translation

PolicyProof:
automatic decomposition
        +
automatic structured extraction
        +
deterministic compilation
        +
conservative abstention
```

However, the correct scientific interpretation is not that PolicyProof has demonstrated that preprocessing *replaces* human vetting. It has demonstrated an architectural route for reducing the amount of unstructured semantic judgment delegated to an LLM. Whether that compensates for the absence of human review is an empirical question.

---

# 6. The Most Important Difference May Be Policy Lifecycle

Human review is part of a larger difference that is easy to miss.

ARc amortizes policy-model construction:

```text
policy document
      ↓
policy model
      ↓
human vetting / repair
      ↓
stable reusable artifact
      ↓
many queries
```

PolicyProof's current benchmark is closer to:

```text
ConditionalQA item
      ↓
evidence formalization
      ↓
scenario/query formalization
      ↓
verification
      ↓
benchmark score
```

Consequently, ARc's human effort is expensive up front but reusable. The paper explicitly argues that policy creation occurs offline and its cost is amortized over subsequent verification tasks.

PolicyProof instead optimizes for **autonomous reproducibility per benchmark item**. That is a legitimate research objective, but it means the systems should not be compared only on per-query latency. ARc can amortize policy construction across many queries; PolicyProof's item-level benchmark repeatedly exercises policy formalization.

This also affects what should count as a fair comparison.

A direct "LLM calls per question" comparison is potentially misleading unless policy-model construction cost is amortized over a specified number of queries.

### 6.1 LLM call fan-out and cost: both systems scale with structure

A common misreading is that ARc's primary cost driver is the *k*-way redundant query translation (three model calls at inference time; the paper reports average 5–15 s latency and increased API cost), while PolicyProof is leaner because it uses a single translator by default.

That understates PolicyProof's online formalization cost. The smart preprocessor issues **one CAR extraction call per discourse clause**. For a dense ConditionalQA evidence document with *N* atomic clauses, policy formalization alone is **O(*N*)** LLM calls before scenario and question translation are even counted. On long multi-section policies this fan-out can equal or exceed ARc's fixed *k*=3 query-side redundancy.

The systems therefore pay for structure in different places:

| Cost center | ARc | PolicyProof |
|---|---|---|
| Policy formalization | Offline; 1+ calls per text span (+ repair), amortized over many queries | Online per benchmark item; 1 call per discourse clause |
| Query / claim formalization | Online; *k* redundant translations (default 3) with SMT semantic agreement | Online; typically 1 scenario + 1 question translator |
| Repair / refinement loops | Optional LLM repair during PMC; iterative answer revision using AV feedback | Guard-triggered repair (e.g. premise-sink strip); no closed-loop answer revision in the canonical bench path |

Consequently:

* For a **stable production policy** served many times, ARc amortizes PMC cost and the marginal cost is dominated by redundant query translation.
* For an **item-centric benchmark** that re-formalizes evidence every run, PolicyProof's per-clause CAR extraction is a first-class cost term and must be reported alongside latency and call counts.
* Fair comparisons must report **total LLM calls per scored decision**, broken down by policy vs query stages, and must state whether policy construction is amortized.

The experimental configurations in §18 should therefore log call counts separately for discourse/CAR, scenario, question, and any ensemble tier.

---

# 7. Redundant Translation Is ARc's Other Major Assurance Mechanism

ARc's strongest reported configuration uses three LLM translations of a query and accepts their semantic agreement at a 3/3 threshold.

The paper reports:

* no redundant translation: 98.4% soundness, 4.8% FPR, 28.0% recall;
* 3-way agreement at 3/3: 99.4% soundness, 1.8% FPR, 14.9% recall;
* 2/3 agreement: 99.2% soundness, 2.5% FPR, 16.9% recall.

The results demonstrate a measurable reliability/recall tradeoff from redundancy.

PolicyProof is deliberately different: the default is one translator. The repository has an architectural path for an ensemble feature, but the canonical benchmark path is not yet equivalent to ARc's three-model semantic agreement.

This distinction creates a clean experimental hypothesis:

> **Can structural preprocessing and deterministic compilation reduce the marginal value of redundant translation?**

That is more interesting than merely asking whether "one model is enough."

A controlled evaluation should compare:

1. monolithic PolicyProof;
2. CAR-monolithic PolicyProof;
3. preprocessed PolicyProof;
4. preprocessed PolicyProof + redundant query translation.

The resulting curves of soundness, recall, abstention, latency, and LLM calls would directly test the architectural tradeoff.

---

# 8. Conservative Abstention Is a Shared Principle

The systems have an important commonality that should not be understated.

ARc explicitly embraces low recall as a consequence of prioritizing soundness. The paper argues that a non-Valid outcome is not necessarily a failure in a safety-critical guardrail; it can be a deferral for revision or human escalation.

PolicyProof likewise treats uncertainty as a reason to abstain rather than to manufacture a proof. The current benchmark contains explicit `DEFERRED` pathways for formalization failures, unmatched questions, schema violations, and other conditions that should not reach verification as if they were valid logical claims.

The systems therefore share an important operating principle:

> **A symbolic proof is only useful if the natural-language-to-logic translation has crossed a sufficient confidence boundary.**

The difference is how that boundary is established:

* ARc: semantic agreement, policy vetting, and feedback;
* PolicyProof: structural guards, deterministic composition, grounding checks, type validation, and abstention.

---

# 9. Numerical Reasoning: Not a Differentiator

This point requires particular care.

ARc's motivating park-admission example contains substantial numerical reasoning:

* 75% low-season fee;
* 40% senior discount;
* a 25% cap on the discount when credits are used;
* a credit-to-dollar relationship;
* credit increments of five;
* a $0.60 credit price;
* a 10% tax;
* a $35.40 budget.

The paper formalizes these relationships in the policy model and uses SMT-derived assignments to establish counterexamples and satisfying cases.

Therefore it would be incorrect to describe numerical constraints as a capability gap between ARc and PolicyProof.

PolicyProof also has typed `Int` and `Real` symbols, arithmetic operators, inequalities, rational numbers, and Z3 evaluation.

(Modal / deontic structure is a sharper contrast than arithmetic; see §11.1.)

The relevant ARc limitation is narrower:

> **Numerical tables**, along with cross-references and implicit assumptions, may be difficult to formalize without human vetting.

The paper does not say that ARc cannot handle numerical constraints generally.

PolicyProof has not demonstrated a general numerical-table extraction mechanism either. Thus the correct status is:

| Numerical capability | ARc | PolicyProof |
|---|---|---|
| Percentages / arithmetic | Demonstrated | Supported |
| Thresholds / inequalities | Demonstrated | Supported |
| Numeric interaction with conditions | Demonstrated | Supported |
| Solver-generated numeric counterexamples | Demonstrated | Supported by symbolic solver architecture |
| Numerical tables as source representation | Explicitly listed as challenging | Not established as solved |

This is a useful correction because it prevents the comparison from creating a false distinction.

---

# 10. ARc's Explicit Limitations: What PolicyProof Actually Addresses

ARc identifies five limitations in its conclusion:

1. document types involving numerical tables, cross-references, or implicit assumptions;
2. ambiguous pronouns and implicit temporal scoping;
3. computational cost from redundant translation;
4. human effort in policy vetting;
5. limitations of mechanically mutated evaluation data.

These should be examined separately.

## 10.1 Numerical tables

**Status: open.**

PolicyProof has arithmetic and typed numeric reasoning, but the current architecture does not demonstrate general table extraction. Numerical policy *constraints* are supported; numerical *tables as an input representation* remain an open engineering problem.

## 10.2 Cross-references

**Status: open.**

The current benchmark path does not provide a general mechanism for resolving references such as "as described in section 4" across disconnected evidence.

The safe interpretation is therefore abstention or unsupported content, not resolution.

## 10.3 Implicit assumptions

**Status: partially mitigated, not solved.**

PolicyProof has several mechanisms that reduce the tendency to invent assumptions. Its scenario compiler is instructed to encode only facts explicitly established in the scenario, and its rule compiler distinguishes unsupported content from formalized content.

That is a conservative strategy, not an assumption-recovery mechanism.

It may improve soundness precisely by refusing to solve some problems that a human would solve implicitly.

## 10.4 Ambiguous pronouns

**Status: not generally solved.**

Discourse decomposition provides structural context, but it is not a general coreference-resolution system.

There should therefore be no claim that this ARc limitation has been eliminated.

## 10.5 Implicit temporal scoping

**Status: partially addressed.**

PolicyProof's relation layer explicitly recognizes temporal and conditional discourse such as "before", "when", "unless", and "only if". It also makes the necessity/sufficiency distinction explicit.

That is meaningful coverage of **explicit temporal/discourse scope**.

It is not equivalent to general resolution of implicit temporal scope, which remains open.

## 10.6 Human effort

**Status: intentionally changed, not solved.**

PolicyProof removes human review from the benchmark path and attempts to compensate through structural preprocessing and deterministic logic construction.

This should be presented as an architectural tradeoff and research hypothesis.

## 10.7 Dataset representativeness

**Status: the concern applies to PolicyProof too.**

ARc notes that its ConditionalQA-logic evaluation includes mechanically mutated examples and may not fully represent naturally occurring LLM failures.

PolicyProof uses ConditionalQA as its benchmark substrate as well.

Therefore this limitation transfers directly into PolicyProof's evaluation methodology unless a broader naturally occurring failure set is introduced.

This is one of the most important similarities that should be explicit in any comparative paper: neither system's ConditionalQA results alone establish robustness to the full distribution of real-world LLM logical errors.

---

# 11. PolicyProof Has an Additional Structural Advantage, but It Is Not Yet an Empirical Result

PolicyProof's deterministic composition layer contains a growing set of domain-independent semantic safeguards.

Examples include:

* explicit distinction between necessity and sufficiency;
* protection against double-negating `must_not` actions under prohibition relations;
* modality-aware action IDs;
* subject-sensitive vocabulary matching;
* modifier-sensitive matching;
* protection against numerical token collapse;
* suppression of suspicious unconditional action assertions;
* explicit handling of quantified groups;
* validation of group references;
* abstention on unsupported or unsafe formalization.

These mechanisms attack a different failure surface from ARc's redundancy.

ARc asks:

> "Do several LLM translations agree?"

PolicyProof additionally asks:

> "Does this generated structure satisfy deterministic semantic invariants before it is allowed to become a policy rule?"

That difference may ultimately prove important.

But the appropriate scientific claim is:

> PolicyProof contains **stronger compiler-side semantic constraints in the current implementation**.

It is not yet justified to conclude that these constraints produce better empirical soundness than ARc's redundant translation.

### 11.1 Deontic and modality handling (permissions vs obligations)

Section 9 correctly treats arithmetic as a non-differentiator. Modal / deontic structure is a clearer place where the systems ground policy language differently, and where PolicyProof's compiler invariants are explicit.

**ARc.** Policy models are SMT-LIB theories over a schema of typed variables (Bool, Real, …) and unconstrained logical rules. Permissions, obligations, and prohibitions appear as ordinary Boolean variables or implications chosen by the LLM during formalization (e.g. `isEntryAllowed`). There is no first-class modality lattice in the published formalization fragment: deontic force is whatever the autoformalizer wrote into the theory. Redundant translation and human vetting are the main defenses against a wrong modal shape.

**PolicyProof.** Actions are first-class carriers of modality. `default_action_id` and `normalize_action_label_modality` force labels to stay positive and push negation into a closed modality set `{may, must, must_not}`, producing distinct symbol IDs (`may_X`, `must_X`, `must_not_X`). Relation composition then applies deterministic rules:

* **Sufficiency (`enables`)** → antecedent implies consequent.
* **Necessity (`necessary`)** → ¬antecedent implies ¬consequent only; sufficiency is *not* inferred from necessity cues ("need X before Y", "Y only if X").
* **Prohibition** → negates the consequent *unless* the action modality is already `must_not`. Layering `prohibits` on a `must_not` action would double-negate and invert the clause (confirmed live: syllo-64 compiled "no philosopher will live forever" into the opposite claim and produced an unsound PASS until the guard was added).

At the claim boundary, a bare conclusion whose symbol starts with `must_not_` is recognized as a negative-polarity fact: reporting solver `VALID` as a plain "yes" would invert the natural-language answer, so the bench path flips or abstains rather than emitting a false approval.

| Concern | ARc grounding | PolicyProof grounding |
|---|---|---|
| Permission vs obligation | LLM-chosen Booleans / implications in SMT-LIB | Explicit `may` / `must` / `must_not` on action symbols |
| Prohibition | Ordinary ¬C or a dedicated Bool, depending on translation | `must_not_*` ID and/or `prohibits` relation; double-negation guard |
| Necessity vs sufficiency | Left to LLM wording inside rules | Deterministic: necessity never implies sufficiency |
| Answer polarity | Confidence over premise–conclusion pairs | Solver finding + modality-aware polarity check before `PASS` |

This does **not** claim a full deontic logic (no obligation operators inside the SMT theory, no contrary-to-duty reasoning). Both systems still compile deontic English into classical SMT. The contrast is where the mapping is *enforced*: ARc relies on translation agreement and vetting; PolicyProof encodes a partial deontic discipline in the compiler so certain modal collapses are rejected before Z3 runs.

That strengthens the core thesis: PolicyProof moves a slice of reliability from redundant sampling into deterministic software—here, specifically modal ID hygiene and relation-level polarity safety.

---

# 12. Feedback Is Another Important Non-Equivalence

ARc treats formal verification output as a feedback channel.

For a Satisfiable result it can produce assignments showing circumstances under which the answer could be true or false. For translation ambiguity it can expose divergent translations. For Impossible or Invalid results it can return relevant policy rules.

The paper then uses this feedback in an iterative answer-revision loop and reports a large increase in Valid outcomes after repeated revisions.

PolicyProof generates inspectable policy rules, premise/conclusion expressions, solver findings, traces, and reports. This provides strong *research auditability*.

However, the current benchmark is not an equivalent closed-loop answer-revision system.

This matters because the systems have different semantics for "abstain":

* **ARc:** often a state from which another LLM revision or human escalation follows.
* **PolicyProof:** currently an endpoint of the benchmark run and a recorded outcome.

The latter makes the benchmark scientifically cleaner; the former makes the production system operationally more useful.

---

# 13. Artifact Reproducibility Is a PolicyProof Strength

The current middle-path architecture explicitly targets:

* content-addressed policy dumps;
* append-only experiment logs;
* per-call request/response traces;
* replay without a live LLM;
* HTML reports;
* stable trace filenames.

This is unusually valuable for research because it separates **logical determinism of the downstream compiler/solver** from **nondeterminism of the LLM**.

ARc also produces auditable logical artifacts, but its paper is primarily concerned with guardrail behavior and semantic agreement.

PolicyProof's replayable trace architecture enables experiments such as:

```text
same LLM outputs
      ↓
change deterministic compiler
      ↓
recompute policy / verification
      ↓
measure exact effect
```

This is particularly well suited to studying whether compiler-side changes can reduce translation errors without increasing LLM redundancy.

---

# 14. The Evaluation Targets Should Not Be Conflated

ARc evaluates logical accuracy detection as a binary classification problem and explicitly prioritizes false-positive elimination.

PolicyProof evaluates a ConditionalQA item using the dataset's answer as a gold reference.

These are related, but the gold semantics require care.

For PolicyProof, a benchmark success depends on the chain:

```text
evidence
  ↓
policy formalization
  ↓
scenario formalization
  ↓
question formalization
  ↓
logical verification
  ↓
gold comparison
```

Therefore an observed error cannot automatically be attributed to Z3 or the symbolic layer. It could originate in any earlier translation stage.

ARc faces the same broad issue, but its experimental decomposition is different because it explicitly studies the impact of redundant query translation and human policy vetting.

A rigorous comparative experiment should label error source explicitly. The coarse list below is necessary but not sufficient; the PolicyProof pipeline in particular needs **stage-granular** attribution because many failures never reach Z3.

**Coarse attribution (both systems):**

1. policy-model error;
2. scenario/premise error;
3. question/conclusion error;
4. vocabulary alignment error;
5. symbolic composition error;
6. solver/verifier error;
7. abstention / no-translation failure.

**PolicyProof error-cascade pipeline (when a benchmark item is wrong or deferred):**

| Stage | Typical failure mode | Observable signal |
|---|---|---|
| Discourse AST segmentation | Incorrect condition/action clause boundaries; lost quantifier or exception scope | Trace shows wrong CAR leaves; gold rule missing or inverted |
| CAR extraction | Wrong polarity, modality, or relation on an atom | Atom JSON vs source clause mismatch |
| Canonical symbol mapping | Alias / subject / modifier mismatch between policy and query vocabularies | Shared English label → divergent `symbol_id`s; unmatched question |
| Deterministic composition | Necessity treated as sufficiency; `prohibits` double-negating `must_not`; group validation failure | Rule shape in `policy_*.json` contradicts source discourse relation |
| Modality collapsing | Permission encoded as obligation (or vice versa); answer polarity flip on `must_not_*` conclusions | `may_*` vs `must_*` ID; primary polarity flip path in the bench |
| Premise / conclusion guards | Ungrounded outcome sink; self-referential premise; schema violation | Early or late `DEFERRED`; sink-strip confirmatory re-verify |
| Solver timeout / incompleteness | Quantifiers, non-linear arithmetic, or resource bounds | Finding other than VALID/INVALID/SAT/IMPOSSIBLE; internal validation error |
| Gold-comparison mismatch | Correct logic, wrong mapping to yes/no relative to ConditionalQA gold | Solver finding vs `PASS`/`FAIL` vs gold label |

Recording the **first failing stage** (not only the final verdict) is what makes configuration comparisons (P0–P3 in §18) interpretable. A soundness gain that only reduces solver-visible errors while increasing silent composition inversions is not progress.

Without this decomposition, overall soundness can obscure which architectural change actually improves the system.

---

# 15. A Stronger Scientific Framing

The comparison is most informative if expressed as an assurance allocation problem.

Let total system reliability depend on three broad factors:

```text
R ≈ f(P, Q, V)

P = correctness of policy formalization
Q = correctness of query/scenario formalization
V = correctness of symbolic verification
```

Both systems make `V` comparatively strong by using formal reasoning.

The scientific difference is therefore mostly in how they control `P` and `Q`.

### ARc

```text
P → divide-and-conquer + repair + human vetting
Q → redundant multi-model translation + semantic agreement
V → SMT verification
```

### PolicyProof

```text
P → discourse/CAR preprocessing + deterministic composition
Q → structured scenario/question compiler + conservative guards
V → Z3 verification
```

This is the most useful abstraction for a research comparison because it makes clear that the systems share the same symbolic back end while experimenting with different **translation assurance mechanisms**.

---

# 16. The Core Hypothesis for PolicyProof

The strongest version of the research hypothesis is not:

> "PolicyProof is an autonomous version of ARc."

That is too broad.

A better hypothesis is:

> **Deterministic structural decomposition and typed policy compilation can shift a portion of the reliability burden from human policy review and redundant LLM sampling into deterministic software, while retaining a conservative abstention policy when the remaining translation uncertainty cannot be resolved.**

This hypothesis is specific enough to test.

It predicts several observable effects:

* preprocessing should reduce systematic formalization errors caused by complex discourse;
* deterministic composition should reduce rule-shape and relation errors;
* conservative guards should reduce false positives;
* abstention should increase in ambiguous cases;
* LLM call count may increase in per-clause preprocessing;
* redundant query translation may become less valuable after preprocessing;
* performance should vary by document complexity and ambiguity.

---

# 17. What PolicyProof Does Not Yet Establish

The implementation is sufficient to make the architectural hypothesis credible, but several claims remain empirical questions.

### It does not yet establish ARc-level soundness

ARc reports 99.4% soundness for its strongest evaluated configuration. PolicyProof has not yet produced a directly comparable number on the same evaluation protocol.

### It does not establish that human review can be removed without cost

ARc's own case study shows a substantial benefit from human vetting.

### It does not establish that preprocessing replaces redundancy

The value of preprocessing versus three-way semantic agreement remains an experimental question.

### It does not establish superiority on real-world policy documents

ConditionalQA is an appropriate benchmark, but both systems inherit the representativeness limitations the ARc paper itself identifies.

### It does not establish general document understanding

Cross-references, implicit assumptions, general coreference, and numerical tables remain outside the demonstrated capability boundary.

---

# 18. Recommended Experimental Design

A convincing comparison should use a common dataset and a common metric suite, with PolicyProof evaluated in multiple configurations.

### Configuration P0: Monolithic

One LLM policy formalization + one scenario translation + one question translation + Z3.

### Configuration P1: CAR-monolithic

One whole-document CAR extraction + deterministic composition + standard query translation + Z3.

### Configuration P2: Smart preprocess

Discourse tree + per-clause CAR extraction + deterministic composition + standard query translation + Z3.

### Configuration P3: Smart preprocess + redundant query translation

Same policy pipeline, but three independent query formalizations with semantic agreement.

### ARc reference points

Where reproducible, compare against:

* ARc without redundant translation;
* ARc 3/3 ensemble;
* ARc 2/3 ensemble;
* ARc with and without policy vetting where the same policy corpus permits the comparison.

### Required metrics

At minimum:

* soundness;
* false-positive rate;
* precision;
* Valid / PASS recall;
* abstention (`DEFERRED`) rate;
* formalization failure rate;
* policy-model error rate;
* query-translation error rate;
* average and tail latency;
* **LLM call count, split by stage** (discourse/CAR, scenario, question, ensemble, repair);
* first failing stage (discourse / CAR / symbol map / composition / modality / guard / solver / gold map);
* terminal-state histogram aligned to the §2.3 taxonomy;
* replay/determinism rate.

The key result should be a **soundness/recall/cost frontier**, not a single accuracy score. Cost must include PolicyProof's O(*N*) per-clause formalization, not only ARc-style query redundancy.

---

# 19. Final Assessment

ARc and PolicyProof should be presented as **closely related neurosymbolic policy-verification systems with different assurance architectures**, not as unrelated approaches.

The strongest shared components are:

* natural-language policy formalization;
* formal policy representation;
* natural-language claim translation;
* SMT/Z3 reasoning;
* conservative treatment of uncertainty;
* auditable symbolic artifacts;
* ConditionalQA-based evaluation.

The strongest architectural differences are:

1. **Policy lifecycle:** ARc builds reusable policy models; PolicyProof formalizes benchmark evidence per item.
2. **Human involvement:** ARc explicitly uses human policy vetting; PolicyProof's canonical path is autonomous.
3. **Translation redundancy:** ARc's main high-soundness configuration uses multi-model semantic agreement; PolicyProof is single-translator by default.
4. **Compiler structure:** PolicyProof places unusually strong emphasis on discourse decomposition, CAR atoms, deterministic relation semantics, and typed compilation.
5. **Feedback:** ARc treats verification as part of an iterative answer-revision workflow; PolicyProof currently treats verification as the benchmark endpoint.
6. **Evaluation emphasis:** ARc is a guardrail evaluated principally through soundness and false-positive control; PolicyProof is currently a reproducible research harness whose end-to-end result is compared with ConditionalQA gold.

The most scientifically interesting distinction is therefore:

> **ARc primarily increases assurance by adding redundancy and human oversight around LLM formalization. PolicyProof primarily increases autonomy by constraining and restructuring the formalization process itself.**

The systems have the same broad goal. The unresolved empirical question is whether the latter strategy can recover enough of the assurance of the former to make human vetting and redundant translation unnecessary—or whether it merely shifts the remaining errors into a different part of the pipeline.

That question is substantially more defensible, and substantially more interesting, than claiming that PolicyProof simply "solves the limitations of ARc."

## References

An, C., et al. *A Neurosymbolic Approach to Natural Language Formalization and Verification*. arXiv:2511.09008v2, July 2026.

PolicyProof, `bench/arc_bench.py`, current benchmark runner.

PolicyProof, `backend/app/policy_builder/relation_rules.py`, current deterministic relation and rule-composition layer.

PolicyProof, *PolicyProof Middle-Path Transition Specification & Action Plan (Updated)*, external transition audit, August 2026.
