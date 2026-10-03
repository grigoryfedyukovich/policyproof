# Proof Trust and Question-Target Fidelity

_Last updated: 2026-10-02 — Step 22 dry-run branch_

## 1. Motivation

Step 21 reviewed unsupported policy fragments that were blocking otherwise
conclusive solver results. It found substantial false lexical overlap: 71 of 89
reviewed fragments were classified `unrelated`, and 24 of 36 conclusive items would
have their policy-overlap gate fully released.

However, a direct materiality commit would not be safe. Among the 12 binary items
whose gate would be released, the projected newly committed results were:

```text
9 TP
1 TN
1 FP  (dev-132)
1 FN  (dev-28)
```

The two wrong previews come from independent defects in the conclusive formal answer,
not from a bad materiality judgment. `dev-132` has a questionable question -> target
mapping; `dev-28` uses a risky generated modal sibling and load-bearing proof path.

Therefore source completeness and proof trust must be checked independently.

## 2. Research question

Step 22 asks:

> If the unsupported source fragments are genuinely unrelated to the query, is the
> definite solver answer itself faithful enough to expose?

The answer is decomposed into two checks:

```text
question target fidelity
AND
load-bearing policy-rule faithfulness
```

## 3. Frontier

Step 22 does not review all 285 items and does not review all 36 Step-21 materiality
items. It activates only when the filled materiality review says:

```text
policy_materiality_preview.gate_released == true
```

The measured Step-21 run produced 24 such items. These form the Step-22 frontier.

## 4. Isolated review artifact

For each frontier item the runner emits:

```text
refine_proof_trust.prompt.txt
refine_proof_trust.json
```

The review input contains:

- natural-language question;
- scenario context for resolving references such as “in this case”;
- selected formal proposition;
- whether the selected symbol is a direct source-backed sink, a modal sibling of a
  source-backed action, or not source-backed;
- lexical target-relevance diagnostics;
- full policy text;
- each load-bearing policy rule from the UNSAT core;
- the corresponding CAR atom when the rule can be mapped back exactly;
- deterministic core-risk reasons.

It does **not** contain benchmark gold, desired verdict, or benchmark evidence labels.

## 5. Target-fidelity review

The target is classified as:

```text
faithful
mismatch
uncertain
```

The reviewer checks whether the question actually asks the selected proposition,
including:

- governed action;
- actor and object;
- modality;
- temporal/amount/eligibility qualifiers;
- alternatives/disjunctions;
- whether a modal sibling still denotes the same underlying action.

Lexical overlap is diagnostic only. A genuine paraphrase must be accepted when the
semantics match. `dev-204` is the motivating positive control: “Can I opt out of
VAT?” can faithfully map to asking HMRC to cancel VAT registration despite weak
surface-token overlap.

A non-uncertain decision must cite an exact substring from the question or scenario.
Invalid evidence is downgraded to `uncertain`.

## 6. Core-rule review

Each load-bearing policy rule is classified as:

```text
faithful
unfaithful
uncertain
```

The reviewer checks the compiled rule against policy source for:

- correct relation direction (`enables` vs `necessary`);
- complete antecedent and polarity;
- correct action, actor, object, and modality;
- guards and exceptions;
- thresholds, dates, durations, and other qualifiers;
- whether a synthetic/detached formal rule is being treated as source support.

A non-uncertain core decision requires an exact policy quotation.

## 7. Core mapping correction

Step 22 also fixes a deterministic audit bug discovered while designing this branch.

`compose_envelope_from_atoms` names rules built from Boolean expression conditions as:

```text
Boolean condition / <action>
```

The previous core mapper required `condition.label` to exist. Boolean-tree conditions
have `condition.expression` instead, so many valid rules were falsely reported as:

```text
core rule cannot be mapped back to its CAR atom
```

The mapper now mirrors the compiler convention and uses `Boolean condition` when the
condition has no atomic label. This makes the Step-22 proof audit inspect the actual
CAR atom whenever the rule numbering is otherwise consistent.

## 8. Acceptance rule

Step 22 remains dry-run only. A materiality-released item may preview a committed
answer only when:

```text
materiality_gate_released == true
AND target_verdict == faithful
AND every load-bearing policy rule verdict == faithful
```

Any `mismatch`, `unfaithful`, or `uncertain` result keeps the answer deferred.

The trust review cannot weaken any other independent answer gate.

## 9. Output and measurement

After a filled trust review, the runner reports:

```text
Proof trust review:
    target=<faithful|mismatch|uncertain>
    core_faithful=N
    core_unfaithful=N
    core_uncertain=N
    downgraded=N
    trusted=<true|false>

Materiality + proof-trust dry-run:
    trusted=<true|false>
    release_allowed=<true|false>
    preview_verdict=<yes|no|abstain>
```

It also writes:

```text
proof_trust_preview.json
```

No live CAR, scenario, question, solver theory, or policy gate is changed.

## 10. Safety controls

Two controls are especially important:

### `dev-132`

Step 21 says the unsupported fragment is unrelated, but the selected conclusion is a
question-target mismatch candidate. Step 22 should classify target fidelity as
`mismatch` or `uncertain`, keeping the item deferred.

### `dev-28`

Step 21 says the unsupported fragment is unrelated, but the selected permission target
is a generated modal sibling and the proof path requires audit. Step 22 should keep the
item deferred if target identity or the load-bearing rule cannot be established as
faithful.

Positive controls include:

```text
dev-204  expected genuine paraphrase / source-faithful proof candidate
dev-245  Step-21 released true-negative candidate
```

## 11. Decision rule after Step 22

If the combined trust layer retains the safe Step-21 gains while blocking the unsafe
controls, the next step is a **controlled persistent query-local exemption** that
stores both reviewed materiality and reviewed proof-trust fingerprints.

If many safe items become `uncertain`, improve the trust prompt/source localization
before adding an application path.

If `dev-132` or `dev-28` still pass as trusted, do not commit. Tighten target/core
acceptance or keep the mechanism diagnostic only.

## 12. Run procedure

With the filled Step-21 materiality reviews already in place, run the normal refinement
loop:

```bash
for i in $(seq 0 284); do
  python bench/arc_bench.py \
    --base ../ConditionalQA/v1_0 \
    --item "dev-$i" \
    --formalize-mode car_monolithic \
    --refine-bundle "work-gpt8/dev-$i"
done
```

Inspect the Step-22 packs:

```bash
ls work-gpt8/dev-*_refine_proof_trust.zip
```

Fill each pack and place the answer at:

```text
work-gpt8/dev-N/refine_proof_trust.json
```

Then rerun the same `--refine-bundle` loop. Do **not** apply anything. The next
measurement is the combined proof-trust dry-run distribution and its projected binary
TP/FP/TN/FN effect.

## 12. Measured Step-22 result

The 24 Step-21 release candidates were reviewed. Step 22 improved safety but did
not justify a persistent release path.

Across the 24 candidates:

```text
target fidelity:
  faithful   17
  mismatch    7

core review:
  faithful    12
  unfaithful  12
  uncertain    0

overall trusted:
  true        10
  false       14

combined preview:
  yes          8
  no           2
  abstain     14
```

For binary items, only five answers would be released:

```text
TP: dev-6, dev-204, dev-244
TN: dev-245
FN: dev-28
```

Step 22 correctly blocks the Step-21 false-positive control `dev-132` by
classifying its question-target mapping as untrusted. However, it still trusts
`dev-28`, which would expose a false negative. It also blocks several otherwise
correct TP opportunities because proof-core provenance was being judged
semantically instead of reconstructed deterministically.

Therefore Step 22 remains dry-run only. No persistent materiality/proof-trust
release is applied.

## 13. Step 23: split provenance from semantic target fidelity

Step 23 replaces the combined proof-trust judgment with two independent checks:

```text
A. deterministic proof provenance
   verifier rule
     -> exact raw CAR atom
     -> compiler source_condition/source_outcome
     -> source provenance

B. semantic question-target fidelity
   question
     <-> target base action
     <-> source-backed modal family
     <-> actor/object/qualifier/scope/modality
```

The proof core is no longer sent to an LLM for a faithfulness verdict. The runner
uses compiler lineage directly. A load-bearing rule is provenance-trusted only
when it maps to the exact CAR atom and compiler metadata agrees on rule identity,
relation, action modality, and source provenance.

Step 23 also fixes a second deterministic mapping bug: the old audit helper
truncated expected rule names to 80 characters, while the compiler stores full
rule names. Long rules could therefore be falsely reported as unmappable. The
mapper now mirrors the compiler exactly.

The only new semantic review is `refine_target_fidelity`. It exposes the target's
base action, source-backed modal family, governing rule context, and scope cues.
The reviewer must explicitly compare actor, action, object/recipient, qualifiers,
restriction/exception scope, and modality. For generated modal siblings, the
base action must match exactly enough that a prohibition or obligation about a
narrower/broader/differently scoped action cannot answer a broader permission
question merely through modal closure.

The Step-23 release rule is:

```text
materiality_gate_released
AND deterministic_provenance_trusted
AND target_fidelity == faithful
```

Step 23 is also dry-run only. The immediate controls remain:

```text
must remain blocked:
  dev-132
  dev-28

should remain releasable if source-faithful:
  dev-6
  dev-204
  dev-244
  dev-245
```

A persistent query-local release command should be implemented only after this
combined dry run yields no new binary FP/FN controls and recovers useful TPs/TNs.
