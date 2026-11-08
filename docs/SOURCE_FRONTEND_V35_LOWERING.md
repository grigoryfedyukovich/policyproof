# V3.5 source-contract lowering and quantity semantics

V3.5 is a prospective successor to the V3.4 authoring bridge. It does **not**
change the V3.3 `Inventory` schema or reinterpret a frozen V3.4 response. The
new path freezes a separate authoring/lowering lineage before independent source
review.

## Exact Boolean definition lowering

A route condition may use a named derived Boolean policy constant only when the
same authored inventory contains one unambiguous, cited, unconditional
`definition` equating that symbol directly to `true` or `false`. The definition
must belong to the same program and to eligibility/acquisition scope. It cannot
be exception-modified. Observations, actions, results, conditional definitions,
dependency graphs, conflicting definitions and ambiguous owners are rejected.
An operative route cannot consume a definition excluded from the target's
operative stages; the equivalence proof and case proof must retain the same
definition assumptions.

Only occurrences inside acquisition relation conditions are rewritten. Every
predicate and original source assertion remains in the inventory. The lowering
freeze records the original authoring IR, substituted definition identities,
before/after route expressions and hashes, the lowered authoring IR, derived
native reference metadata and the final native inventory. Z3 must prove each
rewritten route equivalent to its original under the retained exact definition
assertions. Replay reconstructs the entire artifact from the exact raw author
bytes; rehashing a changed definition or route cannot qualify it.

The independent V3.5 review request contains both the resulting native V3.3
review packet and the complete lowering freeze. Its response is additionally
bound to the outer lowering-review request hash, so a native review cannot be
reused for a different lowering lineage.

## Explicit quantity roles

Quantity meaning is author metadata outside the native inventory schema. Each
quantity declaration names an integer observation predicate, the exact frozen
target, cited source evidence and the source requirements that actually use the
count. Roles are explicit; they are never inferred from identifier names.

The compiler derives domain rules from the declared role:

- `total_party_size` has minimum 1 because it includes the requester;
- `accompanying_guests` has minimum 0;
- `ticket_quantity` is nonnegative.

The original predicate domain is not rewritten. Direct V3.5 case proofs append
the derived quantity rule and reject a supplied value below the role minimum as
an input-domain error before policy solving. V1/V2 proof compilation does not
consume this metadata and retains its previous serialization and behavior.

## Grant/gap consistency

A complete `enables` relation cannot simultaneously claim an unresolved
sufficiency gap for that relation, its feasibility consequent, or its linked
acquisition requirements. Such an inventory is rejected before review: a
primitive availability/capacity fact cannot silently supply the missing
permission.

An unresolved grant can remain representable without changing the native
relation schema. The conservative form uses a necessary-only acquisition
relation plus a gap-linked conditional source requirement whose antecedent
contains an explicit derived Boolean policy state and whose consequent is the
feasibility symbol. That state remains unobserved and therefore answer-changing
until separately qualified. Necessary conditions remain available for a
categorical negative when they are independently decisive.

A separate source implication that exactly duplicates a declared complete
enabling relation is recognized only in the V3.5 direct case path when scope,
requirement ownership, antecedent and feasibility consequent all match. It is
omitted as redundant after the native existential action projection. Other
action-dependent requirements remain unsupported and block the case path.

Grant/gap links are followed through relation IDs, feasibility predicates and
linked requirements. Each affected positive grant must contain a mandatory
positive gap-owned policy guard, not just mention one under a tautology or a
bypass. Native checks require both values of that guard to remain consistent
with retained source assertions and quantity domains before case observations.
An unconditional or indirect source definition cannot silently turn an asserted
unresolved permission into a known grant. A particular case can still determine
the guard or make it irrelevant through separately reviewed source conditions.

V3.5 effect-review requests use `source-case-effect-review-v2` and include the
complete lowered source review packet, including original/lowered IR and
quantity domains. The V3.4 effect-review request and its serialized identity
remain unchanged.

No live source/model calls are performed by this mechanism.
