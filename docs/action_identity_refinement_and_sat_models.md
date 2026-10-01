# Action-Identity Refinement in the Progressive PolicyProof Pipeline

## Purpose

Action-identity refinement is a verifier-guided refinement stage for cases where the policy appears to contain the right semantic constraint, but that constraint is attached to a different proposition because two surface forms of the same governed action were assigned different action identities.

Typical examples are:

```text
may take time off
may get time off
may have time off
```

or:

```text
may complain about an immigration adviser
must_not make a complaint more than 12 months ago
```

A purely syntactic CAR representation can treat each phrase as a distinct action. The solver then reasons correctly over the formal theory it was given, but the theory is weaker than the source text because a permission, prohibition, restriction, or prerequisite is disconnected from the queried action.

The action-identity refinement stage does **not** ask the LLM to rewrite the policy globally. Instead, it decomposes the problem into three responsibilities:

1. **The verifier identifies a local frontier where action identity may matter.**
2. **An LLM decides whether two source-backed actions denote the same underlying governed action, distinct actions, or an uncertain relation.**
3. **Deterministic code temporarily canonicalizes confirmed same-action pairs and reruns the verifier.**

In the current Step-13 implementation, this canonicalization is a **dry run only**. The live CAR, scenario, question, and action IDs are not modified.

---

## 1. Why action identity needs its own refinement stage

The ordinary CAR refinement prompt is good at asking whether a source fragment was formalized faithfully. It is much less well suited to the narrower question:

> Do these two already-formalized propositions refer to the same underlying action despite different wording?

That distinction matters because a CAR can be locally faithful and still be globally disconnected.

For example:

```text
bad_service
    -> may_complain_about_an_immigration_adviser

old_complaint
    -> must_not_make_a_complaint_more_than_12_months_ago
```

If these propositions have different `action_id` values, the deontic relation:

```text
must_not(X) -> not may(X)
```

never links the restriction to the permission. The restriction may be source-supported, but it is semantically detached.

This is a different failure mode from:

- missing policy extraction,
- missing scenario facts,
- wrong question polarity,
- unsupported source text,
- or an incorrectly encoded condition.

It therefore deserves a dedicated refinement operation.

---

## 2. Position in the progressive architecture

The intended architecture is:

```text
initial policy formalization
        |
initial scenario/question translation
        |
      verifier
        |
        +--> ordinary CAR refinement
        +--> scenario refinement
        +--> question refinement
        +--> core audit
        |
        +--> action-identity candidate generation
                  |
                  v
        refine_action_identity
                  |
                  v
        temporary canonicalized theory
                  |
                  v
              verifier again
```

The initial policy pass remains question-blind.

Action-identity refinement occurs only after a concrete query has been translated and verified. This is deliberate: identity ambiguities elsewhere in a large policy document do not need to be resolved unless they lie near the current proof frontier.

No gold answer, benchmark evidence span, or desired verdict is supplied to the action-identity model.

---

# 3. The role of the SAT model

The SAT model is important, but its role must be stated precisely.

## 3.1 What `SATISFIABLE_BUT_NOT_ENTAILED` means

For a claim with premise `P` and conclusion `Q`, the verifier checks both sides.

Conceptually it asks whether the policy theory admits:

```text
P AND Q
```

and whether it also admits:

```text
P AND NOT Q
```

When **both** are satisfiable, the result is:

```text
SATISFIABLE_BUT_NOT_ENTAILED
```

This means the current formal theory does not determine the answer.

There is at least one model in which the conclusion is true and at least one model in which it is false, while both remain consistent with the scenario and policy encoding.

The verifier stores both witnesses:

```text
supports_conclusion = model satisfying P and Q
refutes_conclusion  = model satisfying P and NOT Q
```

Both decoded assignments are independently checked against the AST evaluator before they are trusted.

The false witness is especially useful for refinement because it is a concrete counterexample to entailment:

> Here is a complete world allowed by the current theory in which the scenario holds but the requested conclusion does not.

That does **not** prove the CAR is wrong. It proves only that the current theory is too weak to force the conclusion.

---

## 3.2 Why a SAT countermodel is useful for localization

Suppose the question asks whether the user may take time off.

The policy contains:

```text
A -> may_get_time_off
```

but the question conclusion is:

```text
may_take_time_off
```

If these propositions have different action identities, the theory can easily admit a false witness such as:

```text
A = true
may_get_time_off = true
may_take_time_off = false
```

That witness is logically consistent because nothing in the formal theory says that `get time off` and `take time off` are the same action.

The SAT model therefore exposes an important class of representational gap:

> a semantically nearby policy proposition may be true in the witness while the queried proposition remains false.

The solver is not making a linguistic judgment. It is showing that the current formalization permits the two propositions to vary independently.

That is exactly the situation in which action-identity refinement can be useful.

---

## 3.3 Suspect-rule extraction from the false witness

The verifier also examines the false SAT witness to find rules that could have supported the requested conclusion but did not fire.

A rule is considered a SAT-frontier suspect only when:

1. its consequent shares a symbol with the question conclusion;
2. forcing the consequent to the value asserted by the rule would actually make the query true; and
3. the rule does not fire in the false witness after accounting for its guard, exceptions, and antecedent.

This matters because merely sharing a topic with the query is not enough.

The verifier records:

```text
suspect_rule_ids
suspect_rule_reasons
```

and the reasons explain why the rule does not fire in the false witness.

For example:

```text
r-17:
    antecedent = employee_has_worked_long_enough
    conclusion = may_take_time_off
```

might be reported as non-firing because:

```text
employee_has_worked_long_enough = false
```

in the countermodel.

Earlier versions of the pipeline treated such non-firing rules too aggressively as evidence of a CAR defect. That was wrong: under open-world semantics, a missing prerequisite is often simply an information gap.

The current pipeline therefore uses the SAT witness as **localization evidence**, not as proof that a rule should be rewritten.

---

# 4. SAT blockers versus action identity

Two different analyses now operate around SAT results.

## 4.1 Antecedent-blocker diagnostics

For direct rules leading to the queried sink, the runner classifies unresolved dependencies as:

```text
satisfied
contradicted
open_input
scenario_near_miss
policy_derived
complex
```

This answers:

> Why does the rule for the queried action not fire?

Examples:

```text
open_input
    The scenario simply does not establish a prerequisite.

scenario_near_miss
    The original scenario text appears to mention the fact, but scenario.json
    failed to bind it.

policy_derived
    The missing prerequisite should itself be produced by another policy rule.
```

These diagnostics are not action unification.

They explain missing rule activation.

## 4.2 Action-identity refinement

Action-identity refinement asks a different question:

> Is there a *different formal proposition* that actually denotes the same underlying action as the query?

For SAT/non-entailed queries, this is particularly interesting because a semantically equivalent alternate sink may already be reachable while the queried sink remains false in the countermodel.

So there are two distinct SAT failure patterns:

### Missing condition

```text
A AND B -> may_take_time_off

scenario establishes A
scenario is silent about B
```

This is an information/scenario problem.

### Fragmented action identity

```text
A -> may_get_time_off

query = may_take_time_off
```

Here the condition may be fully satisfied, but the rule produces a different symbol.

This is an identity problem.

The purpose of the new refinement stage is to separate these cases instead of asking generic CAR refinement to solve both.

---

# 5. How SAT currently gates action-identity candidates

The current Step-13 implementation is intentionally conservative about what the SAT model is allowed to decide.

The action-identity candidate generator receives:

- the current policy module;
- the translated conclusion;
- the verifier finding;
- source-backed policy text/provenance.

It does **not** directly use the raw SAT assignment to decide that two actions are equivalent.

For `alternate_sink` candidates, the important gate is:

```text
finding == SATISFIABLE_BUT_NOT_ENTAILED
```

Only on this unresolved SAT frontier does the runner search for a nearby non-restriction action whose surface form has strong predicate/object overlap with the queried action.

This reflects the reasoning:

```text
the theory admits Q = false
+
there is another close policy outcome R
+
R is represented under another action identity
------------------------------------------------
ask whether Q and R are actually the same action
```

The SAT result tells us **when the identity question is potentially useful**.

It does not answer the identity question itself.

---

## 5.1 Detached restrictions

A second trigger is:

```text
detached_restriction
```

This looks for a close neighboring proposition whose rule is restriction-shaped, for example:

- modality `must_not`;
- relation `necessary`;
- or a rule carrying exceptions.

Unlike `alternate_sink`, restriction candidates can matter even for an already definite result, especially a `VALID` permission proof.

Example:

```text
query:
    may_complain_about_an_immigration_adviser

neighbor:
    must_not_make_a_complaint_more_than_12_months_ago
```

A `VALID` proof for the permission may be unsound if the prohibition actually concerns the same action but was assigned a different `action_id`.

This is why action-identity refinement is not exclusively a SAT mechanism. SAT is central for missing-entailment cases, while detached-restriction checks also protect definite proofs.

---

# 6. Candidate generation

The deterministic candidate generator intentionally does **not** merge actions.

It only proposes pairs for semantic review.

For the queried action it extracts approximate core action tokens and a predicate token. For each neighboring action under a different `action_id`, it measures:

- shared core tokens;
- lexical coverage;
- predicate compatibility;
- modality;
- source relation;
- whether the neighboring rule looks restriction-like;
- source provenance/proximity where available.

Two candidate triggers are currently used.

## `alternate_sink`

Enabled only for:

```text
SATISFIABLE_BUT_NOT_ENTAILED
```

and requires relatively strong shared action content.

Typical intended case:

```text
take time off
get time off
```

## `detached_restriction`

Used when the neighboring rule is restriction-like and has strong predicate/object evidence.

Typical intended case:

```text
complain about an immigration adviser
make a complaint ... more than 12 months ago
```

The generator is intentionally a proposal mechanism. It can still produce false positives such as related but different actions.

That is why the LLM review exists.

---

# 7. The LLM's task

The action-identity model does **not** receive an instruction to make the solver prove or refute the question.

Its task is only to classify semantic identity.

For each candidate pair it returns one of:

```text
same_action
distinct_action
uncertain
```

The output is validated against the exact candidate set generated for the current bundle.

A decision cannot silently refer to a different pair or an older refinement generation.

The conceptual distinction is:

```text
same action:
    take time off
    get time off

same action with a restriction:
    complain about an immigration adviser
    make a complaint about the adviser more than 12 months ago

distinct actions:
    register
    deregister

distinct actions:
    apply for asylum
    apply for travel funding
```

The model is being used for the semantic part that lexical normalization alone cannot safely solve.

---

# 8. Dry-run canonicalization

Only `same_action` decisions affect the temporary theory.

`distinct_action` and `uncertain` are no-ops.

The current Step-13 implementation builds an in-memory canonicalization and then recompiles/re-verifies it.

Nothing is committed to disk.

There are two important cases.

## 8.1 Same modality, alternate sink

Suppose:

```text
may_get_time_off
may_take_time_off
```

are confirmed to be the same underlying action.

The temporary theory rewrites references so that rules producing the alternate sink can contribute to the queried proposition.

Conceptually:

```text
A -> may_get_time_off
```

becomes equivalent for the preview to:

```text
A -> may_take_time_off
```

The verifier is then rerun.

A useful transition would be:

```text
SATISFIABLE_BUT_NOT_ENTAILED -> VALID
```

That would demonstrate that action fragmentation, rather than a missing policy condition, was blocking the proof.

---

## 8.2 Cross-modality identity

Suppose:

```text
may_complain_about_an_immigration_adviser
must_not_make_a_complaint_more_than_12_months_ago
```

are confirmed as the same governed action.

The propositions must **not** collapse into one Boolean symbol because permission and prohibition remain distinct modalities.

Instead, they receive the same conceptual action family for the dry-run so existing deontic coherence can connect them.

For example:

```text
must_not(X) -> not may(X)
```

can now apply to the same action family.

This can produce transitions such as:

```text
VALID -> SATISFIABLE_BUT_NOT_ENTAILED
```

or:

```text
VALID -> INVALID
```

depending on the policy and scenario.

Such a transition may reveal that the previous proof ignored a detached restriction.

---

# 9. What the SAT model does *not* do

This is a critical safety boundary.

The SAT model does not tell us:

```text
these two phrases mean the same action
```

It is a model of the **formal theory**, not of natural-language semantics.

If the current encoding gives:

```text
may_get_time_off = true
may_take_time_off = false
```

the solver is not asserting that "get" and "take" differ in English.

It is only demonstrating that the current theory permits them to differ.

Likewise, if a rule does not fire in the countermodel, that does not prove the rule is mistranslated.

The missing prerequisite may simply be unknown.

Therefore the division of labor is:

```text
SAT solver:
    exposes an underdetermined formal world
    and identifies non-firing/supporting structure

deterministic candidate generator:
    finds nearby action propositions worth comparing

LLM:
    judges semantic identity from source-backed text

compiler/verifier:
    applies the hypothetical identity relation and measures the logical effect
```

This separation is essential to avoid turning solver counterexamples into arbitrary policy rewrites.

---

# 10. SAT-model guidance versus UNSAT-core guidance

The two verifier products serve different refinement roles.

## SAT countermodel

Used when both the query and its negation remain possible.

It answers:

> How can the current theory satisfy the scenario while the conclusion remains false?

Useful for:

- information-gap diagnosis;
- non-firing rule analysis;
- alternate-sink discovery;
- action-identity refinement;
- scenario near-miss localization.

It is fundamentally a **missing entailment** tool.

## UNSAT core

Used when one side of the query is impossible.

It answers:

> Which activated constraints were actually necessary to rule this world out?

Useful for:

- auditing load-bearing policy rules;
- premise grounding checks;
- detecting fragile definite proofs;
- identifying restrictions that must remain correctly attached.

It is fundamentally a **proof dependency** tool.

For action identity, SAT and UNSAT therefore complement each other:

```text
SAT:
    "the queried sink is not forced; perhaps an equivalent sink is detached"

UNSAT core:
    "this definite result depends on these exact rules; check whether a nearby
     restriction under another action identity should also constrain it"
```

---

# 11. Why the refinement is query-guided but not benchmark leakage

Action-identity refinement is deliberately query-guided.

The initial CAR extraction remains isolated from the question.

Only after verification does the runner ask:

```text
Which nearby action identities could matter to this queried sink?
```

That is legitimate progressive refinement.

The refinement model receives source-backed action/rule information and the local identity problem. It does not receive:

- the gold answer;
- the benchmark evidence annotation;
- a target verdict;
- instructions to "make this YES" or "make this NO";
- benchmark item-specific exceptions.

The SAT witness also comes from the current formal theory, not from benchmark labels.

Evaluation may later compare dry-run transitions against gold to measure whether the method helped, but gold is not part of the refinement input.

---

# 12. What should be measured

The current dry-run architecture makes the action-identity stage directly measurable.

## Candidate quality

```text
items with candidates
candidate pairs
alternate_sink pairs
detached_restriction pairs
```

## LLM classification

```text
same_action
distinct_action
uncertain
```

A high `distinct_action` rate means the deterministic proposal stage is broad but not necessarily wrong architecturally, provided the LLM reliably filters it.

A high `uncertain` rate suggests that source context is insufficient or the candidate generator is too weak.

## Logical effect

For confirmed same-action pairs:

```text
SAT -> VALID
SAT -> INVALID
VALID -> SAT
VALID -> INVALID
INVALID -> SAT
unchanged
```

These transitions are more informative than simply counting how many pairs were unified.

Examples:

### Useful recall repair

```text
SAT -> VALID
```

A previously detached equivalent sink now proves the requested action.

### Useful restriction repair

```text
VALID -> INVALID
```

or:

```text
VALID -> SAT
```

A detached prohibition/restriction now constrains a proof that was previously too permissive.

### No-op

```text
SAT -> SAT
```

The actions may truly be identical, but some other missing condition still blocks the proof.

That is still useful information: identity was not the limiting factor.

---

# 13. Interpreting a SAT -> SAT result after unification

A no-change dry run does not automatically mean the identity decision was wrong.

Consider:

```text
A AND B -> may_get_time_off
```

with:

```text
may_get_time_off == may_take_time_off
```

but the scenario establishes only `A`.

After correct unification, the rule still cannot fire because `B` is unknown.

The result remains:

```text
SATISFIABLE_BUT_NOT_ENTAILED
```

The refinement has removed one representation defect, but another blocker remains.

This is why the SAT blocker diagnostics and action-identity dry run should be interpreted together.

A useful per-item explanation is:

```text
identity:
    may_get_time_off == may_take_time_off

dry-run:
    SAT -> SAT

remaining blocker:
    B = open_input
```

That tells us not to recurse into action identity again. The next owner is scenario information or genuine open-world uncertainty.

---

# 14. Why we do not globally unify actions

A global fuzzy merge would be dangerous.

Surface similarity does not imply action identity:

```text
register
deregister

apply
appeal

view account
close account

pay tax
claim reimbursement
```

Even shared verbs may be insufficient:

```text
apply for asylum
apply for travel funding
```

The progressive design therefore requires all of:

1. a verifier-local reason to inspect the pair;
2. deterministic predicate/object evidence;
3. a source-backed LLM identity judgment;
4. a dry-run verifier check before commitment;
5. history/reversibility once commitment is enabled.

This makes action identity a localized refinement rather than a global ontology-normalization pass.

---

# 15. Current implementation status

At the current Step-13 stage:

### Implemented

- verifier-guided candidate generation;
- `alternate_sink` and `detached_restriction` triggers;
- isolated `refine_action_identity.prompt.txt`;
- structured `refine_action_identity.json`;
- exact candidate-set validation;
- `same_action` / `distinct_action` / `uncertain` decisions;
- in-memory canonicalization;
- verifier dry run;
- `action_identity_preview.json`;
- transition logging;
- no mutation of live CAR/scenario/question files.

### Not yet implemented

- permanent application of reviewed identity changes;
- history-backed committed action-family changes;
- automatic prioritization of action identity over generic CAR refinement in every case;
- use of raw SAT assignment values to rank alternate sinks directly.

The last point is important: **the current identity refinement is SAT-frontier guided, but not raw-model-driven at the semantic matching stage**.

The SAT model establishes and explains the unresolved frontier. The semantic identity decision remains a separate source-text problem.

---

# 16. Possible future use of the raw SAT assignment

A later optimization could use the false witness more directly when ranking candidates.

For example, among several close alternate sinks, prefer a neighbor `R` when:

```text
R = true
Q = false
```

in the countermodel.

That would be stronger evidence that action fragmentation is actively responsible for the failed entailment.

Similarly, for detached restrictions, one could inspect whether:

```text
must_not_R = true
may_Q = true
```

in the same witness while `R` and `Q` are candidate identities.

However, this should remain a **ranking/localization signal**, not an identity rule.

Even the strongest model pattern cannot establish linguistic equivalence by itself.

---

# 17. Summary

Action-identity refinement addresses a representation problem that generic CAR repair did not solve:

> the policy may already contain the right rule, but under the wrong action identity.

The SAT model is valuable because it gives a concrete counterexample to entailment and exposes where the formal theory permits the queried proposition to remain false.

The current pipeline uses that information conservatively:

```text
SAT witness
    -> unresolved verifier frontier
    -> non-firing/supporting structure
    -> nearby action candidates
    -> LLM semantic identity review
    -> temporary deterministic canonicalization
    -> verifier dry run
```

The central safety rule is:

> **SAT localizes the problem; it does not define semantic identity.**

That separation lets the solver do what it is good at—logical counterexamples and proof structure—while using the LLM only for the narrow linguistic judgment that the formal representation itself cannot make.
