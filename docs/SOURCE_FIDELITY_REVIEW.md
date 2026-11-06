# Source-first retrospective review

`bench/source_fidelity_review.py` prepares a two-stage development diagnostic.
It calls no models and grants no release authority.

The source stage receives only the public packet and sealed target. It records
cited rule/exception hypotheses and unresolved questions before seeing a
candidate. An inventory can still omit a relevant clause; schema validation and
quote checks do not certify completeness or English meaning.

The comparison stage binds that inventory to its exact source request and the
candidate to its exact comparison request. It distinguishes source-translation
findings from concerns about the original question's interpretation. In
particular, conditions for an approved outcome must not silently replace the
guards of a frozen available-route target. Quoted findings and model
recommendations remain hypotheses requiring evaluation.

These packets deliberately use a different schema from native retain/suspend
jobs. They cannot publish or retain a certificate. Current revocation status is
kept in a private operator record, outside reviewer inputs; a retrospective
recommendation never clears that state. This permits consistency analysis of
historical artifacts, including already suspended ones, without presenting them
as currently authorized releases.

Use `source_request(public, sealed_target)` for phase one, then
`comparison_bundle(source_request, inventory, candidate=...,
certificate_sha256=..., current_revocations=...)` for phase two.
Only the returned `request` goes to a reviewer. Preserve `operator_status`
privately. `assess_recommendation` checks bindings, quotes and internal response
consistency; it explicitly reports that semantic truth was not verified.

Freeze inputs and actual requests before each phase, retain invalid and missing
responses in denominators, and count target-only objections separately from
identified source defects. Any source-inventory failure remains a failure;
replacement inventories and feedback retries need a separately registered
method. Diagnostic templates derived from existing failures are exposed
development work, not fresh-policy performance evidence.
