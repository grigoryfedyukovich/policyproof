# Claim-first compilation and governing-source audits — 0.12.32

This explicit experiment replaces document-wide approval as the prerequisite for
an individual claim. It retains the existing typed rules and decision kernel.
It is an unqualified candidate; no improved model score is claimed.

The paused 0.12.31 run is retained intact. Its latest 598 first replies show a
shared bottleneck: 41 accepted revised document models contain global unknown
gaps blocking 206 pending items. Three returned post-revision audits contain
material findings. These facts motivated a new source-scope contract, not a
relaxation of genuine uncertainty or proof checks.

## Algorithm

1. Read the complete source and interpret the proposition that YES would affirm.
   Return `ClaimProposal`: either a typed `SupportedClaim` with `RouteGoal`, or a
   `RejectedClaim` with a specific rejection kind and unrepresentable feature.
   Actor/action/object/decision level/polarity are explicit. No precompiled
   source vocabulary can veto a new Boolean meaning. Context resolves referents
   through citations; it does not supply observations or an eligibility answer.
2. Every rejected claim receives one independent `ClaimReview`. It can confirm
   the exact candidate, or supply a complete corrected proposal. A corrected
   supported claim proceeds. A valid reviewed rejection abstains. An invalid
   review is ERROR. Supported claims proceed to source compilation, and their
   actual meaning is independently audited together with the resulting program.
3. Freeze the final claim and its origin/hash. Compile one `ClaimProgram` from
   the complete original source and a projection of the frozen typed query.
   Source writers receive no scenario context, reference-binding quotes or
   free-form claim interpretations. Copy frozen symbols and typed identities
   exactly. Include all governing routes, restrictions, exceptions, headings,
   definitions and cross-references; retain positive and explicit negative paths.
4. Potentially confusable excluded passages receive `SourceExclusion` entries
   with exact passage/evidence, an actor/action/object/decision-level/narrative
   basis and a specific reason. An exclusion cannot overlap represented rule,
   gap or diagnostic evidence. It does not remove a submitted rule. The compiler
   never guesses relevance from symbol spelling or a desired verdict. Genuine
   potentially governing uncertainty remains a `DocumentGap`; unknown scope
   blocks the claim. Known target/factual scope needs the existing exact evidence.
5. An independent `ClaimAudit` reads the full source, frozen claim, program and
   exclusions. It checks claim fidelity and omitted governing passages, not only
   cited sentences. Every finding identifies asked target IDs and specific
   relevance. A finding about an unrelated target is invalid; a source/scope
   finding cannot cite scenario facts. A claim-fidelity defect stops unchanged.
   A policy/scope defect permits one complete semantic policy repair, then a
   new independently bound audit. Remaining defects abstain. Identical complete
   audit requests reuse the original reply, including its findings.
6. After a clear audit, request primitive scenario observations once. Empty
   observation vocabularies decide locally. Missing facts stay free; invalid
   facts are ERROR. Preserve necessary/sufficient direction, signed heads,
   shared necessities, exceptions once, no duty-to-permission bridge and no
   closed-world negative. Retain every submitted rule for consistency and use
   the unchanged witness/counterexample and conditional-totality checks.
7. Freeze every item before evaluator access. Errors, abstentions, commitments
   and conditional outputs stay distinct. Score the same unconditional cohort;
   conditional branches are not first-label Boolean matches.

An omitted unrelated right does not need formalization merely to complete a
document inventory. Establishing that it is unrelated remains a source judgment,
audited against the full text. No old theory is sliced after observing a solver
answer, and no disconnected contradiction is silently dropped from a submitted
module. All original source text remains bound to the experiment and audit.

This path deliberately avoids another per-line catalog/disposition/assembly
chain. It does not require a model-written inventory entry for every narrative
paragraph. Full-source independent review remains responsible for checking
unrepresented governing text. Structural coverage statements, citations and
solver proofs do not establish English fidelity or completeness.

## Finite budgets and provenance

- One structural claim correction per item.
- One independent rejection review, only if the initial valid claim is rejected.
- One structural policy correction across both policy generations.
- One semantic policy repair from independent claim-governing findings.
- No structural audit/review retry and no scenario correction.

A common supported item needs claim, policy, audit and scenario replies; no-fact
items omit the scenario reply. A confirmed rejected item needs two replies. The
worst permitted path is nine replies per item, including both author corrections,
a corrected rejection, semantic repair and both audits. Nothing calls a model API.
Provider/model/settings remain self-reported provenance unless externally supplied
and verified. There is no automatic self-retry or response overwrite.

Requests hash protocol, phase, prompt, complete payload and schema. Exports
register exact member sets and hashes of every nonresponse byte, including the
guide and manifest. Imports preflight the complete pack before recording any
task mutation; duplicate keys/members, changed bindings, empty provenance and
first-reply overwrites are rejected. Directory entries are harmless. Exact
accepted request reuse has an explicit origin; changed prompts/context/schemas
require new first replies. Old source models and question replies are not
relabelled as this protocol's responses or silently migrated into accepted claims.

## Use

Keep author roles in separate fresh sessions: `claim`, `policy`, `review`, and
`scenario`. Reviewers must be independent of the author chat. Code can separate
packs and preserve metadata; it cannot prove that a human used independent chats.

```bash
python bench/claim_measurement.py --action prepare --input /data/public.json \
  --out /new/claim-run --baseline-freeze /private/september-decision-freeze.json
python bench/claim_measurement.py --action export --out /new/claim-run \
  --role claim --archive /public/claims.zip
```

The first export contains new claim tasks for all input items. It does not ask
for another whole-corpus source/question/scenario rebuild. Dependent policy,
rejection-review, audit and scenario tasks are issued only when the controller
reaches their actual inputs. Mixed roles cannot be exported in one pack.

```bash
python bench/validate_claim_pack.py --archive /returned/claims-filled.zip \
  --report /local/structural-validation.json
python bench/claim_measurement.py --action import --out /new/claim-run \
  --archive /returned/claims-filled.zip
python bench/claim_measurement.py --action advance --out /new/claim-run
python bench/claim_measurement.py --action status --out /new/claim-run
python bench/claim_measurement.py --action export --out /new/claim-run \
  --role policy --archive /public/current-policy-tasks.zip
python bench/claim_measurement.py --action export --out /new/claim-run \
  --role review --archive /public/current-independent-reviews.zip
```

Export only roles actually listed as pending. Read-only public validation does
not authorize replacing an invalid first reply; return it unchanged. The operator
verifies exact outgoing bytes and issues the single allowed correction.

After all outcomes are terminal:

```bash
python bench/claim_measurement.py --action freeze --out /new/claim-run
python bench/claim_score.py --run /new/claim-run \
  --annotations /private/official-annotations.json \
  --baseline-freeze /private/september-decision-freeze.json \
  --report /private/claim-comparison.json
```

The scorer verifies source code, public inputs, attempts, decision artifacts and
original first receipts before opening annotations. Use the exact saved release
for a checkpoint. Historical protocols keep their previous entry points/defaults.

## Qualification

The registered comparison uses all 285 public inputs. The 106 official single
unconditional Boolean items determine TP/TN/FP/FN coverage and correct/wrong ratio.
The 37 conditional items remain separate, as do the 142 other items. Promotion
requires more than 26 commitments AND correct/wrong above 5.5 on the same 106.
This repeatedly inspected data is adaptive development, never held out.

The September frontend supplies the behavior to recover: economical,
question-directed translation. The modern kernel supplies important checks to
retain. The earlier controlled replay retained 21 of 26 September commitments
with ratio 6.0 rather than 5.5, but did not qualify because coverage was lower.
No literal-TRUE veto, dataset-specific rule, automatic relevance oracle or
solver-driven source deletion is introduced here. New accuracy needs new,
hash-bound model replies and a complete freeze.
