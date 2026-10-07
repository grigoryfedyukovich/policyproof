# What Actually Drove the Sep-15 PolicyProof Decisions

**Run:** `_sep15_car_monolithic.zip`
**Baseline commit candidate:** `20bc2b52bea2f7c3b9c393c9428d74e13ed2360b`
**Binary slice:** 143 items

## Executive finding

The published-looking aggregate

```text
TP=30 TN=3 FP=4 FN=0
```

does **not** mean that the system correctly performed scenario-conditioned policy reasoning 33 times.

The logs show two very different mechanisms.

```text
Scenario-dependent proof/refutation core:   10 / 37 commitments
Policy-only / unconditional proof core:     27 / 37 commitments
```

Breakdown:

```text
TP: 30
    21 policy-only / unconditional
     9 scenario-dependent

TN: 3
     3 policy-only / unconditional
     0 scenario-dependent

FP: 4
     3 policy-only / unconditional
     1 scenario-dependent
```

Thus only **9 of the 30 TPs** demonstrate the intended pattern:

```text
scenario fact
    -> satisfies policy antecedent
    -> solver proves queried outcome
```

The other 21 TPs were obtained from rules whose logical antecedent was literally `TRUE`; the scenario was not needed to prove the answer.

## Scenario translation was mostly not driving the benchmark

Across the 143 binary items:

```text
scenario emitted an unsupported-fragment warning: 142 / 143
premise compiled to literal TRUE:                  89 / 143
```

Among the 37 committed answers:

```text
unsupported-scenario warning present: 36 / 37
premise literally TRUE:                 23 / 37
proof core independent of scenario:     27 / 37
```

The Sep-15 harness intentionally ignored unsupported scenario/question fragments once Z3 returned `VALID` or `INVALID`.

The code rationale was that a conclusive solver result quantifies over unmapped/free facts, so omitted narrative could not affect the proof. The logs expose the flaw in that reasoning: an omitted fact may correspond to a distinction that **does not exist in the formal vocabulary at all** (actor identity, an exception, a deadline, an eligibility condition, etc.). Z3 cannot quantify over a semantic distinction that was never represented.

## Exact pipeline that produced the 37 commitments

The 143 binary items divide as follows:

```text
53  question compiler / deterministic audit produced no usable target
13  LLM semantic-link audit rejected the proposed target
39  question survived, but solver result was non-conclusive and
    unsupported-scenario gate forced abstention
 1  solver returned INVALID but polarity-safety gate forced abstention
37  committed YES/NO
---
143
```

The 37 commitments came from:

```text
34 VALID   -> YES
 4 INVALID -> candidate NO
```

One of the four INVALID results (`dev-156`) was deliberately withheld by a polarity-safety guard, leaving 3 committed NO answers.

So the actual decision gate was essentially:

```text
question target survives both audits
        +
solver produces VALID or INVALID
        +
no special polarity guard
```

and, critically, an unsupported scenario fragment did **not** block a conclusive solver result.

## The four false positives reveal the missing semantics

### `dev-65` — exception semantics lost

Scenario:

```text
passed car driving test in February 2000
owns a 50cc moped
```

Source explicitly says a person who passed the car test before 1 February 2001 does **not** need CBT for a 50cc moped.

But the proof core was:

```text
r-028:
ASSERT TRUE IMPLIES must take CBT
```

The scenario compiled to:

```text
TRUE
```

and the solver therefore proved:

```text
must take CBT
```

This FP was driven by an unconditional positive rule surviving alongside exception/prohibition material rather than by reasoning about the scenario.

### `dev-125` — actor/role erased

Source:

```text
Gambling operators ... have to pay gambling duties ...
Customers do not pay duty on their stake or winnings.
```

CAR extraction produced:

```text
must pay gambling duties
must not pay duty on stake or winnings
```

with no actor argument saying who each rule governs.

Question:

```text
Does she need to pay gambling tax?
```

was mapped to:

```text
must pay gambling duties
```

and the proof core was unconditional:

```text
ASSERT TRUE IMPLIES must pay gambling duties
```

This is a direct **actor-loss** failure.

### `dev-167` — eligibility/list scope detached from the top-level permission

Source says a person may be able to apply for RBF/RSS, followed by age, residence, income, course and distance requirements.

The scenario says the person is 35.

CAR nevertheless contained top-level unconditional application outcomes such as:

```text
ASSERT TRUE IMPLIES may apply to Residential Bursary Fund
```

while the eligibility requirements were represented separately rather than guarding that permission.

The question therefore received YES without proving eligibility.

This is a **hierarchical/list-scope and eligibility-composition** failure.

### `dev-281` — material temporal restriction omitted from the governing rule

Scenario correctly compiled:

```text
dissatisfied with service
AND
event occurred over 12 months ago
```

But the proof rule was only:

```text
dissatisfied with service
    -> may complain about adviser
```

The policy source also says complaints are usually unavailable after 12 months.

The 12-month fact was present in the premise but was not load-bearing in the rule, so the solver still returned VALID.

This is a **missing necessary condition / exception** failure.

## Why many TPs were obtained anyway

The policy frontend frequently generated useful-looking high-level outcome atoms:

```text
may claim Gift Aid
may qualify for postgraduate master's loan
may receive Statutory Maternity Pay
may become a community amateur sports club
must pay Corporation Tax
...
```

If one of these appeared as an unconditional rule, question matching could select it and Z3 would prove it immediately.

This often agreed with the benchmark label, yielding a TP, but agreement with the label does not establish that the proof represented the actual scenario-specific policy reasoning.

For example, `dev-66` asks whether a person can obtain another master's loan after leaving a previous course because of illness. The entire scenario was unsupported and compiled to `TRUE`, while the selected rule was:

```text
ASSERT TRUE IMPLIES may qualify for postgraduate masters loan
```

The TP therefore came from the policy outcome atom alone, not from the illness / prior-loan facts.

## The genuinely scenario-dependent successes

Ten committed decisions had a conditional proof core. Nine were correct.

Representative genuine chains include:

```text
dev-8/dev-260:
severely disabled from listed vaccination
    -> may receive Vaccine Damage Payment

dev-120:
NOT can afford payments
    -> may apply to reduce payments

dev-129:
partner died from work accident or disease
    -> may be eligible for Bereavement Support Payment

dev-283:
informal resolution attempted unsuccessfully
    -> may make formal written grievance
```

These are much closer to the intended PolicyProof architecture.

The sole scenario-dependent FP was `dev-281`, where a relevant 12-month restriction had been omitted from the rule.

## The three TNs

All three committed TNs were policy-only rather than scenario-conditioned.

```text
dev-107:
TRUE -> must_not(pay by personal credit card)
question YES proposition = NOT must_not(pay by personal credit card)
=> refuted -> NO

dev-135:
TRUE -> must(file two tax returns)
question YES proposition = NOT(file two tax returns)
=> refuted -> NO

dev-245:
TRUE -> must_not(refuse pay due to hirer dissatisfaction)
question YES proposition = NOT must_not(refuse ...)
=> refuted -> NO
```

The system did not obtain any TN through a scenario-specific eligibility/exclusion chain.

This explains why negative coverage remained only `3/45`.

## Whole-document provenance also weakened auditing

Every one of the 285 policy modules assigns all compiled rules to exactly **one source span per item**: the whole CAR-monolithic source unit.

So the question semantic auditor saw synthesized outcome rules but did not have clause-level provenance that would let it reliably detect:

```text
wrong actor
lost exception
lost heading/list scope
lost eligibility dependency
```

The solver was sound relative to the generated formulas; the weak point was the semantic interface into those formulas.

## What the old result really means

The old `30/3/4/0` result is useful, but it should **not** be treated as 33 sound policy decisions that the current system simply needs to recover.

A more accurate interpretation is:

```text
9 TP
```

are clear scenario-dependent successes under the logged proof cores.

Another:

```text
21 TP + 3 TN
```

were correct benchmark labels produced from policy-only/unconditional cores. Some may correspond to genuinely unconditional policy statements, but each needs source-level auditing before being counted as evidence of scenario-conditioned reasoning.

The:

```text
4 FP
```

already demonstrate that unconditional or incomplete rule construction could make conclusive Z3 results semantically wrong with respect to the original policy/scenario.

## Fundamental missing pieces exposed by the logs

The logs point to representation problems rather than solver problems:

1. **Actor / role arguments** — `operator`, `customer`, `employer`, `worker`, etc. must not disappear into one global proposition.
2. **Hierarchical/list scope** — eligibility bullets must remain attached to the outcome they qualify.
3. **Exceptions and overrides** — a specific exemption must constrain or defeat a broad default rule.
4. **Necessary-condition composition** — qualification requirements must actually guard eligibility/permission outcomes.
5. **Descriptive/status predicates and chains** — factual classifications need representation rather than only normative heads.
6. **Clause-level source provenance** — audit the exact source clause supporting every condition and outcome.
7. **Scenario materiality** — a conclusive solver result cannot justify ignoring an unmapped scenario fact unless that fact is shown source-semantically irrelevant to the proof.

## Main consequence for the regression investigation

This changes the goal.

We should **not** blindly restore the Sep-15 behavior to recover `30 TP`.

Instead:

```text
keep the 9 demonstrated scenario-dependent TP mechanisms
+
recover policy-only answers only after source-faithful actor/scope/exception checks
+
make the missing semantics explicit enough that the solver can prove the
same answers for the right reasons
```

The later safety work likely removed some genuinely useful answers, but it also removed shortcuts that the Sep-15 logs show were semantically unsafe.

The right target is therefore not “get back to 30 TP by loosening gates.” It is:

> **reconstruct the lost coverage with richer, source-faithful semantics so that a conclusive solver result reflects the actual policy and scenario.**


# Appendix: all 37 committed decisions

| Item | Score | Driver | Premise | Conclusion | Proof core |
|---|---|---|---|---|---|
| `dev-8` | TP | scenario-dependent | severely disabled from listed vaccination | may receive vaccine damage payment | `r-001` |
| `dev-13` | TP | policy-only (unconditional core) | TRUE | must continue existing Housing Benefit claim | `r-006` |
| `dev-37` | TP | policy-only (unconditional core) | TRUE | may request assessment for child | `r-011` |
| `dev-38` | TP | policy-only (unconditional core) | TRUE | may claim Gift Aid | `r-001` |
| `dev-58` | TP | policy-only (unconditional core) | TRUE | may claim Gift Aid | `r-001` |
| `dev-61` | TP | policy-only (unconditional core) | TRUE | may nominate someone for honour | `r-002` |
| `dev-62` | TP | policy-only (unconditional core) | aged 16 or 17 | may receive financial support | `r-007` |
| `dev-65` | FP | policy-only (unconditional core) | TRUE | must take CBT | `r-028` |
| `dev-66` | TP | policy-only (unconditional core) | TRUE | may qualify for postgraduate masters loan | `r-011` |
| `dev-71` | TP | scenario-dependent | ADI registration suspended AND registration suspended and not removed from register AND suspended and won appeal or ended or over 75 days | may receive compensation | `r-007` |
| `dev-76` | TP | policy-only (unconditional core) | TRUE | may claim compensation for income and non-income losses | `r-008` |
| `dev-83` | TP | policy-only (unconditional core) | NOT vessel under 24 metres AND significant ship or activity changes | must review risk assessments OR must review risk assessments annually | `r-005` |
| `dev-103` | TP | policy-only (unconditional core) | TRUE | may bring employment tribunal case | `r-017` |
| `dev-107` | TN | policy-only (unconditional core) | TRUE | NOT must not pay by personal credit card | `r-009` |
| `dev-120` | TP | scenario-dependent | paying debt through wages AND NOT can afford payments | may apply to reduce payments | `r-005` |
| `dev-125` | FP | policy-only (unconditional core) | TRUE | must pay gambling duties | `r-003` |
| `dev-129` | TP | scenario-dependent | partner died from work accident or disease | may be eligible for Bereavement Support Payment | `r-005` |
| `dev-135` | TN | policy-only (unconditional core) | TRUE | NOT (must file two company tax returns OR must file two tax returns) | `r-001` |
| `dev-136` | TP | scenario-dependent | NOT trading for over 12 months AND NOT registered before accounting reference date AND NOT started trading on setup day | must file two tax returns | `r-005` |
| `dev-137` | TP | policy-only (unconditional core) | intangible assets acquired or created after 31 March 2002 | must report gains to HMRC on Company Tax Return | `r-004` |
| `dev-138` | TP | policy-only (unconditional core) | TRUE | must pay Corporation Tax on chargeable gains | `r-001` |
| `dev-141` | TP | scenario-dependent | partner died from work accident or disease AND partner died in last 21 months AND partner paid NI contributions for 25 weeks | may eligible for BSP | `r-003` |
| `dev-147` | TP | policy-only (unconditional core) | TRUE | must pay Corporation Tax on chargeable gain | `r-001` |
| `dev-162` | TP | policy-only (unconditional core) | TRUE | may become a community amateur sports club | `r-001` |
| `dev-167` | FP | policy-only (unconditional core) | TRUE | may apply to Residential Bursary Fund OR may apply to Residential Support Scheme | `r-003` |
| `dev-193` | TP | policy-only (unconditional core) | TRUE | may apply for court order restoration | `r-006` |
| `dev-220` | TP | scenario-dependent | NOT basic highway code knowledge sufficient AND trainer stops training for unpreparedness | may charge fee to retake OR may stop course and charge retake | `r-014` |
| `dev-221` | TP | policy-only (unconditional core) | TRUE | may ride moped | `r-002` |
| `dev-236` | TP | policy-only (unconditional core) | TRUE | may pay State Pension into bank in country of residence or U | `r-005` |
| `dev-244` | TP | policy-only (unconditional core) | worked 12 weeks in job AND worked 12 weeks in role | may receive Statutory Maternity Pay | `r-031` |
| `dev-245` | TN | policy-only (unconditional core) | TRUE | NOT must not refuse pay due to hirer dissatisfaction | `r-010` |
| `dev-253` | TP | policy-only (unconditional core) | TRUE | may request an agreement | `r-003` |
| `dev-257` | TP | policy-only (unconditional core) | TRUE | may apply as unaccompanied child | `r-008` |
| `dev-260` | TP | scenario-dependent | severely disabled from listed vaccination | may receive Vaccine Damage Payment | `r-001` |
| `dev-280` | TP | policy-only (unconditional core) | TRUE | may ride a moped | `r-002` |
| `dev-281` | FP | scenario-dependent | dissatisfied with service AND event occurred over 12 months ago | may complain about adviser | `r-008` |
| `dev-283` | TP | scenario-dependent | informal resolution attempted unsuccessfully | may make formal written grievance | `r-001` |
