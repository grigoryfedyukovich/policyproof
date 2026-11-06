# Registered threshold branches

`bench/source_branch_judgment_v2.py` adds source-only branch registration for
quantities other than the care-specific 35-hour threshold. The frozen v1 helper
and v3 program-review contract remain unchanged.

A request binds a `branch_partition` containing `quantity_description`, `unit`,
an exact decimal-string `threshold`, `threshold_evidence_ids`, and exactly two
branch definitions. Each definition has a short `branch_id`, a `relation` and a
`meaning`. The supported relations are complementary `lt` (less than) and `ge`
(greater than or equal). Their canonical order is `lt`, then `ge`. The admitted
subset contains one or both registered identifiers in that order.

For example, a count limit may register `quantity_description: "previous item
renewals"`, `unit: "renewals"`, `threshold: "3"`, and identifiers `under_cap` and
`at_or_over_cap`. The threshold citations must locate real policy text in v3's
catalog. Numeric thresholds use exact decimal strings; floats and non-finite or
scientific notation are rejected. Equivalent decimal spellings are normalized.

Construction uses the canonical v3 public input, sealed target and citation
catalog. Validation reconstructs that complete request and requires exact
equality, including registered branch meanings and the admitted subset. Resealed
invalid targets, fabricated citation spans, extra private fields or noncanonical
orders are rejected. A response must echo both exact hashes and give exactly one
record for every admitted branch, with no duplicates or foreign identities.

Branch judgments retain v1's source-licensed versus unresolved distinction.
Licensed branches with the same answer give `determined`, even if their routes
differ. Licensed branches with different answers give `fact_undetermined`.
Any unresolved policy branch gives `source_unresolved`; common answers cannot
override an unresolved source qualification.

This validates structure and provenance, not English policy truth. The lt/ge
relations structurally partition a numeric quantity, but choosing the correct
quantity, source threshold and admitted cases still requires source audit.
Bound citation handles do not prove that a cited passage supports the registered
interpretation. Operator hypotheses must be frozen before source judgment;
reference labels remain private. The layer constructs no programs, grants no
publication authority and changes no historical results.
