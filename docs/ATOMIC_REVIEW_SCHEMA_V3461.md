# Atomic review request schema correction (V3.4.6.1)

This opt-in review API corrects model-visible field constraints from V3.4.6.
Source and interpretation fact rows require `source_fact_id=null` and
`correspondence=null`. A fact's own identity is its dictionary key. Candidate
uncertainties retain their existing optional, independently checked source link.

Truth, materiality, role, citation and source-binding validation is delegated to
the unchanged V3.4.6 engine. Raw response bytes and response field values are
never corrected or ignored. Old rejected source self-links remain invalid. The
API versions request/result metadata explicitly and resolves only reviews joined
to the exact original proposal. Internal canonical engine metadata is not a new
model response or a transport adapter.

The original failed mechanism run remains closed and unmodified. Any fresh
reviews require a separately frozen budget and requests and remain an additional
pass on exposed development parents, not new-family or population evidence.
