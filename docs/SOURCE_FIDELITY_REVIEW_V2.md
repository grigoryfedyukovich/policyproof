# Retrospective source review v2

`bench/source_fidelity_review_v2.py` builds source-only inventory requests and
candidate review requests for a bounded development comparison. It calls no
models and grants no certificate publication, retention or revocation authority.
Historical v1 requests and results keep their original protocol.

Public inputs contain only `id`, `policy_text`, `question` and `scenario`.
Unexpected fields fail before request sealing. The frozen target is checked
against its question/scenario binding. Source text and candidate explanations
are review data; they do not authorize additional actions.

Both stages use a deterministic citation catalog. Each selectable citation ID
binds the complete public packet, source field, exact offsets and quote.
Repeated short quotations receive unique surrounding context through the
existing quote-option generator. Catalog entries include surrounding source
context; the complete public source remains available. Responses select IDs.
Unknown IDs, foreign packet IDs and changed catalogs fail validation. A valid
selection establishes source location, not the truth of an interpretation.

Inventories contain cited hypotheses about clause roles, such as triggers,
exceptions, routes, procedures and observations. These roles and interpretations
remain fallible. A comparison may use a valid bound inventory or use no inventory.
The comparison prompt, response schema, source, target, candidate component
catalog and mathematical support summary are otherwise identical.

Candidate components name actual rules, original observations, query and symbols.
Certificate digest envelopes and candidate/public/target/observation bindings are
checked before building a comparison. The mathematical support summary is derived
from the candidate; it does not establish source completeness. An experiment must
also replay the historical certificate through its original pinned runtime and
bind its provenance before dispatch. This retrospective check must never clear
an existing revocation.

Each source finding identifies a candidate component and explains the encoded
claim, source-supported relation and mismatch using citation IDs. Its claimed
effect on the current answer is a separate field. A committed rule can be too
broad even when the actual scenario satisfies an omitted guard. A sufficient
trigger is not defective merely because a separate exemption decides the query.
Unresolved target, observation-reading and source-scope concerns are recorded
separately from demonstrated source mismatches. Schema validation checks identity,
citations and response consistency; semantic judgments remain hypotheses.

Use `source_request(public, sealed_target)` and `validate_inventory(source, raw)`
for inventories. Use `comparison_bundle(source, inventory_raw=None,
candidate=..., certificate=..., observations=..., current_revocations=...)`
for direct review, or supply a validated inventory for assisted review. Only the
returned `request` goes to a reviewer; `operator_status` stays private.
`assess_recommendation(request, raw)` checks a first reply without granting release
authority. Request and candidate bindings must remain exact.

Register call limits, missing/invalid behavior, references and scoring before
dispatch. Freeze actual request bytes before each phase, and capture all first
raw replies before phase validation or scoring. Invalid inventories may prevent
assisted comparisons; every original artifact must remain in that arm's
denominator. Count false findings as well as artifact-level recommendations.
Report source validity, completion, supported-control preservation, detection
rationale, uncertainty and effort separately. Development cases derived from
known failures cannot establish generalization to new policies.
