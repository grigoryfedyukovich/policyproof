# V3.3.3 source-qualified applicability frame

V3.3.3 moves applicability-frame selection upstream of candidate review. The
frame is qualified from the complete frozen policy, literal question, scenario,
and already-bound literal target **before any candidate answer request exists**.
It remains a source-qualification artifact, not semantic certification.

## Source qualification

`bench.answer_specific_applicability_qualification_v333` prepares a sealed
`answer-specific-applicability-qualification-v3.3.3` request. The request
contains no dataset reference, candidate answer, prior review, score, or
selection outcome. The response binds one of four claim layers:

- `conditional_route`: literal YES is itself a route/rule under source
  antecedents;
- `present_eligibility`: literal YES asserts that the current instance satisfies
  substantive eligibility requirements;
- `rule_or_type`: literal YES is a rule/category/document-type proposition and
  does not claim present instance eligibility or a completed outcome;
- `actual_outcome`: literal YES asserts an actual approval, payment, recovery,
  decision, or other completed/current outcome.

The qualifier separately authors source-substantive applicability conditions.
They are **not** copied from `literal_target.explicit_conditions`: contextual
scope, time phrases, or already-assumed antecedents are not automatically
requirements, and a source requirement cannot be omitted merely because doing
so would preserve a candidate polarity. Every condition carries policy
citations; optional question/scenario citations only identify where present
status may be observed.

After validation, code assigns each condition a stable `condition_id` (`c000`,
`c001`, ...) and a separate applicability uncertainty identity (`a000`, `a001`,
...). The model never authors those IDs. The full frame is SHA-256 bound to the
source-only request, target bytes, citation catalog, and source snapshot.
The binding also preserves the exact first reply bytes as `qualification_raw_hex`;
replay uses those bytes without reserializing whitespace, key order or defaults.
Validation reconstructs the entire source request from the frozen target binding,
so public inputs or citation catalogs cannot be substituted under unchanged target
hashes.

## Candidate binding

`prepare_answer_bundle` remains byte-compatible by default. Supplying the
validated applicability request and binding opts into
`answer-specific-literal-answer-v3.2.1`. The resulting candidate request carries
exactly the prequalified frame and frame hash. The answer generator can observe
the frame but cannot replace its layer, requirements, citations, or uncertainty
identities.

This ordering is intentional:

1. freeze the literal target;
2. qualify and bind the source applicability frame;
3. prepare the frame-bound candidate request;
4. capture the candidate response;
5. run V3.3.3 revalidation.

A legacy candidate request cannot be reviewed under V3.3.3 because it did not
have a frame frozen before candidate generation.

## V3.3.3 review

`answer-specific-revalidation-v3.3.3` consumes only the frame embedded in the
frame-bound answer bundle. There is no caller-supplied applicability contract.
The response schema fixes `claim_layer` to the source-qualified value and fixes
the exact condition key set. Reviewers report condition status and evidence but
cannot change condition identities or uncertainty identities.

`claim_support` assesses the exact frozen YES proposition at the prequalified
claim layer. `present_eligibility` remains separate. For a conditional route,
unknown present satisfaction can remain visible without weakening the
conditional proposition. For a present-eligibility target, present eligibility
is the exact claim and must agree with `claim_support`. Rule/type and
actual-outcome layers cannot be relabeled as present eligibility; actual outcomes
cannot be weakened into route existence or eligibility.

A categorical `claim_support` result is rejected if the same review reports an
unresolved uncertainty that changes the exact answer. This prevents a reviewer
from simultaneously saying that the exact proposition is settled and that an
unresolved fact flips it.

Reconsideration and confirmation carry the same source-qualified frame and
stable `aNNN` identities. Unlike V3.3.2's candidate-relative uncertainty links,
they do not need to be rebound when a revised answer has a different uncertainty
inventory.

## Compatibility

V3.3, V3.3.1, V3.3.2, the V3.2 literal-answer request, and their reconsideration
contracts remain opt-in and reconstruct exactly as before. V3.3.3 does not
rewrite historical targets, replies, references, scores, or selection outcomes.
The source-qualified frame improves experiment design and replay binding; it does
not itself establish TP/TN gains, recovery, or natural-language truth.
