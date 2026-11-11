# V3.3.2 applicability review

V3.3.2 is opt-in. V3.3 and V3.3.1 keep their request, response and replay contracts.
The new audit records conditional-route support separately from present
eligibility; neither assessment is semantic certification.

Call `prepare_review_bundle` with `protocol=PROTOCOL_V332` and an explicit
`applicability_contract`. Its `target_layer` is `conditional_route`,
`present_eligibility` or `other`. Its `conditions` contain descriptions, policy
citation IDs and links to existing uncertainty IDs. Conditions describe actual
route antecedents or case requirements; they are not copied automatically from
the target's contextual observations. An analyst/source-qualification workflow
must establish that this frame faithfully describes the unchanged literal target.
The binding freezes that choice; it does not prove it correct.

The request assigns condition IDs and publishes exact condition coverage, claim
layer and uncertainty-link constraints in its response schema. The reviewer
assesses support, current condition status and evidence, but cannot choose a new
layer or reclassify unrelated uncertainty as eligibility-only. Known condition
status requires case evidence; missing facts remain explicit. Present eligibility
cannot be established while a bound condition remains unknown or unsatisfied.

For a conditional route, present satisfaction of antecedents can remain unknown
without defeating source support for the conditional proposition. A source rule
that contradicts that proposition, dropped conditions or unsupported commitments
remain actionable. Present-eligibility questions retain answer-material unknowns.
Rule/type and actual-outcome questions in `other` retain their respective scopes.

The audit's concerns and `source_review_complete` remain qualification metadata.
Empirical prediction selection is separate. Reconsideration requests carry the
same frame; confirmation maps original answer uncertainty IDs to their inherited
`i_` identities so new candidate uncertainty positions cannot change the frame's
meaning. No historical target, reference, raw reply or score is rewritten.
