# Literal truth and defeasible review (V3.4.4 / V3.4.5)

Both opt-in versions reuse V3.4.3 proposal bundles and immutable candidate bytes.
Only independent review and resolution are versioned. The original target lane,
capacity accounting and prohibition on replacing a candidate remain unchanged.

V3.4.4 records `literal_target_truth` separately from rule existence, individual
applicability and successful outcome. Only the exact proposition's truth is
compared directly with the candidate. The selected diagnostic is still assessed;
it cannot be `not_required`. Aligned/reversed diagnostic relationships must match
the recorded values. Target-layer fit, scope, source support, fact materiality
and negative alternative-basis checks still constrain retention.

V3.4.5 adds the separate `defeasible-exception-v1` materiality policy. Reviewers
type source facts as ordinary prerequisites, exceptional activations, overrides
or other conditions. Each exception cites the default rule, the exception rule
and the case facts bearing on activation. Both rules must be supported.

An unknown `answer_changes` fact can be nonblocking only when it represents an
exception activation whose status is `unreported_possible`. Every activation
fact must then be unknown. Positive partial evidence requires genuine-ambiguity
assessment; an established false conjunct decides against activation. Ordinary
unknown prerequisites, unresolved materiality and unknown material overrides
retain strict uncertainty semantics. The literal truth assessment still must
support the unchanged answer. This arm does not change strict V3.4.4 semantics.

Candidate-added facts always retain `candidate_uncertainty` provenance. A
reviewer may explicitly link one to an existing source applicability condition
through `source_fact_id` and a policy-and-context-cited `correspondence` check.
Only a supported exact-fact correspondence with matching unknown status and
`answer_changes` effect can share that source exception's permitted treatment.
Links to other candidate facts, nonexistent IDs or interpretation-only gaps fail
validation. An unlinked uncertainty, uncertain correspondence, prerequisite or
override cannot gain this exception relaxation. The candidate's text and all
uncertainty records remain unchanged and visible.

`prepare_review_request`, `validate_review` and `resolve_lanes` operate on the
same proposal API as V3.4.3. Resolution reconstructs each version's exact review
from the actual candidate result; reviews cannot be swapped between candidates,
lanes or protocols. Retained original answers, review rejections, model
abstentions and operational failures remain distinct.

Source citations and consistent structured judgments are not semantic proof.
Exception typing and exact-fact correspondence are fallible independent model
judgments. A useful comparison must include normal/default cases, explicitly
activated exceptions, genuinely ambiguous membership and material prerequisites,
while preserving the full denominator and frozen references. Exposed-parent
review comparisons diagnose behavior; they do not establish performance on
unused policy families or measure generation improvements.
