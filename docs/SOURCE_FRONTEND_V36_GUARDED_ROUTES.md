# V3.6 guarded-route conditional-requirement lowering

V3.6 is a separately versioned successor to V3.5. It leaves the V3.5 module,
V3.5 review contract, and V1/V2/V3 case/decision replay lineages unchanged. The
new path exists only for source inventories whose acquisition route contains an
explicit derived Boolean policy state that is owned by an unresolved policy gap
and therefore cannot be replaced by a known constant.

## Conditional-requirement normal form

For a guarded enabling relation, the compiler preserves the original relation in
the lowering freeze and moves its executable meaning to a generated native
requirement:

`exists(Boolean action choices, original condition) => feasibility`.

For a guarded necessary relation the generated requirement is:

`feasibility => original condition`.

The existing native Boolean-action projection performs the existential
projection. Necessary relations remain action-free. Derived policy state stays a
symbol; V3.6 never infers its value from its identifier, description, or gap
text. Exact unconditional Boolean constants supported by V3.5 may still be
lowered, but their V3.5 equivalence certificates are retained separately from
the guarded-route equivalence certificates.

Before moving a relation, V3.6 validates original references and Boolean types,
source citations, program/stage ownership, outcome identities, linked
requirements, and the native six-action bound. A gap-owned route guard must be a
mandatory positive conjunct. Reclassifying that guard as an observation/action,
hiding it under a disjunction or negation, forcing it to a Boolean literal, or
supplying a nonconstant/cyclic definition does not authorize guarded lowering.
Guards shared by every disjunction branch are recognized without choosing their
values. Structural preflight preserves numeric comparisons and Boolean types.

## Gap rewiring and acquisition identity

Generated requirement IDs are deterministic and collision checked. Every moved
relation is mapped to its generated requirement and native gap links are updated
through that map. The original source gap and original relation remain in the
freeze. All source predicates and source assertions remain in the native
inventory; only the unsupported relation record moves to requirement form.

Unaffected acquisition relations are retained. If no native relation survives
for the moved relation's program and eligibility/feasibility/result identity, the
compiler creates a code-owned neutral necessary anchor whose condition is
`true`. Its mandatory rule is only `feasibility => true`; it cannot add a grant.
If only necessary relations survive, a dedicated code-owned neutral anchor
carries the normalized gap even when a capacity or availability relation already
has the same identity. A semantic booking-permission gap is never attached to an
unrelated source-authored availability or capacity rule merely to satisfy the
native structural link requirement. The gap's real effect remains attached to
its normalized requirements and explicit policy predicates.
Multiple branch identities receive distinct deterministic anchor IDs.

An original source implication may be omitted from executable case rules only
when it exactly matches a frozen moved enabling relation: same scope, linked
requirement identity, exact antecedent, and exact feasibility consequent. Other
action-dependent source requirements remain blocking.

## Guard/gap safety checks

The new lineage checks the unresolved guard without assuming either the
generated route requirement or an exact original complete-plan implication that
expresses the same enabling consequence. The retained source/domain context must
be satisfiable, each guarded enabling plan must have a witness, and each explicit
policy guard must remain satisfiable at both Boolean values before case
observations. Normalized necessary constraints remain in this consistency
context. Exceptions on this path remain unsupported.

V3.5 grant/gap checks run for every normalized native gap, including gaps with a
moved route: an unrelated unguarded sibling never inherits an exemption. The
generated projected grant retains its already-proved mandatory guards explicitly
at the outer conjunction, allowing the unchanged validator to inspect them;
native equivalence checks certify this redundant conjunction. Literal collapse
of a gap-owned guard is rejected even if another unknown guard remains. Solver
budgets must be integers from 1 through 60000 milliseconds.

The independent V3.6 review request contains the complete authored inventory,
normalized inventory, original moved relations, deterministic gap rewrites,
neutral anchors, quantity rules, V3.5 definition-equivalence checks, guarded
route-equivalence checks, and the resulting native review packet. Case proofs use
a new reviewed-context hash, effect-review protocol, proof protocol, and
structured-decision protocol; older protocol branches are unchanged.

## Replay and validation status

Materialization and review replay rebuild V3.6 from exact raw author bytes and
bind all hashes through the lowering freeze. Changed source expressions,
normalized requirements, gap links, quantity metadata, or raw/request lineage
therefore change the sealed artifact.

The V3.6 implementation includes solver-free structural controls for route
projection, unknown-guard preservation, gap rewiring, neutral anchors,
anti-bypass cases, collision handling, exact complete-plan redundancy, and
unrelated action blocking. Solver-backed controls additionally cover the intended
case behavior: unknown permission with otherwise sufficient facts remains
UNKNOWN, a decisive capacity violation remains NO after review, zero total-party
size is an input-domain error, and V3.6 proof/decision replay is exact.

## Negative-only preserved necessities

Source authors can use the additive `source_authoring_wire.py` request contract.
Its discriminated schema makes observation versus action/result roles and
exception modification links explicit, and requires an acquisition identity
relation for acquisition targets. A necessary-only relation is sufficient for
that structural requirement; it grants no permission. The sealed wire request
binds the unchanged native V3.6 request, generated schema and fixed contract.
Wire validation consumes the original raw JSON without repairing or rewriting
it. Native materialization and independent source review still run afterward.
This interface does not reinterpret frozen replies or certify source meaning.

`source_preserved_necessity.py` and
`bench/source_preserved_necessity_observation.py` provide a separate proof mode
for an independently approved V3.6 source context. This mode does not require
structural gaps to affect only a Boolean value. A new independent review must
instead certify that every completion of every retained gap preserves the
nominated original necessary conditions and the frozen quantity/domain meaning
for the exact target. Unknown preservation or a possible override blocks release.
An earlier source approval or value-only effect review cannot substitute.

Only operative, unconditional original implications from the target feasibility
predicate to primitive observations can be nominated. Linked exceptions and
derived policy conclusions are rejected. The executable theory contains only
these implications, quantity/domain rules, the fixed target binding, and exact
structured observations. All grants, routes and other policy constraints are
omitted and their identities recorded. Such a weakened theory supports a
conditional NO when a preserved necessity is impossible. It cannot establish
YES. Its SAT witnesses describe the weakened theory, not a complete source
policy or a particular completion of a gap.

Proof replay reconstructs the approved source context, preservation envelope,
fresh review, formula, input facts and solver checks. The observation wrapper
independently qualifies exact structured JSON before releasing conditional NO;
the source proof itself has no release authority. Missing or rejected review
blocks even mathematical NO, unknown remains abstain, and invalid quantities
remain input errors. All source gaps stay recorded. Candidate dispatch and
ordinary English extraction remain unauthorized on this path. Historical proof
and value-only effect protocols retain their original gates.
