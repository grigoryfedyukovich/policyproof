# Source-first primitive necessities

`backend/app/translation/source_primitive_necessity.py` is a separately versioned,
negative-only source protocol. It exists for cases where a source states a direct
primitive necessary bound, but building a complete acquisition graph would add
unrelated eligibility/route obligations.

The protocol does **not** weaken V3.3--V3.6 graph validation. It never constructs
or repairs a native `Inventory`, and its author/reviewer payloads do not contain
the old inventory schema. Code owns the target output, feasibility proposition,
program/stage binding, executable symbol names, and implication antecedent.

## Authoring

The author receives the complete frozen source page, exact target and citation
catalog plus the narrow response schema. It may declare only primitive integer
measurements and unconditional source-backed necessities of the form:

```text
exact_target_feasible => primitive_integer <op> literal_integer
```

Supported comparisons are `<`, `<=`, `>`, and `>=`. Measurements carry explicit
quantity role, unit, physical domain and citations. A total-party quantity has an
explicit physical minimum of one; age and count require minimum zero and never
inherit the party rule. Policy eligibility limits belong in necessities rather
than physical domains. The response can expose possible exceptions or overrides, but cannot
author eligibility, grants, actions, results, feasibility or output identities.
Raw first-response bytes are hashed before parsing and replayed exactly.

## Independent review

A fresh review request contains the complete source, target, frozen author reply,
all primitive/domain meanings and all author uncertainties. It contains no case
facts or expected answer. Review must cover every claim, measurement and author
uncertainty. Approval is invalid while a finding or unresolved uncertainty
remains. Possible overrides, omitted relevant clauses, changed units or ambiguous
quantity meaning therefore block release.

The review certifies only preservation of the nominated necessities. It is not a
full source-policy review and does not create positive authority.

## Weakened proof theory

The proof formula contains only:

1. reviewed physical domains;
2. reviewed primitive necessity implications;
3. exact structured case measurements; and
4. the code-owned equality between the frozen target output and the source-only
   feasibility proposition.

Eligibility, routes, grants, actions, results and every unrelated source rule are
absent. The proof entry point invokes the existing native DSL, Z3 compiler,
evaluator and bounded solver directly; it does not call the ordinary case path
with a nullable or fabricated `Inventory`.

A satisfiable base plus UNSAT positive feasibility yields mathematical `no`.
Under-bound, boundary and missing-measurement cases remain `unknown`. A source
review decline, missing review, invalid input, inconsistent theory or solver
unknown prevents qualification. The proof object itself never has release
authority and positive feasibility is forbidden by construction.

## Structured observation gate

`bench/source_primitive_necessity_observation.py` is the dedicated adapter to the
existing source-observation contract/ledger. Inputs are strict JSON integer
measurements. Omitted measurements remain unknown. Reviewed physical domains are
checked before solving, so an invalid total-party zero is an input-domain error,
while age follows only its own reviewed domain.

Only a replayed mathematical `no`, an approved independent preservation review,
and a qualified observation ledger can release a conditional `no`. Positive
release and candidate dispatch are always disabled.

## Compatibility

This path is additive. No V3.3--V3.6 frontend, wire, preserved-necessity,
case-proof or observation serialization is modified. Existing failed source
inventories remain failed evidence and are not recast under this protocol.

## Preservation review V2

`backend/app/translation/source_primitive_preservation.py` is an additive
successor for fresh reviews of primitive necessities. It retains the original
author IR and weakened proof language, but uses separate request, review and
proof protocols. V1 replies, approvals and proofs cannot be imported as V2
review decisions. The old V1 validator and recorded failures remain unchanged.

V2 reviews assess each measurement, each claim, and every author
uncertainty/claim edge. For each edge the reviewer must independently cite why
the issue `cannot_weaken`, `may_weaken`, or has an `unknown` effect on that
particular implication. There is no global approval Boolean or unresolved-issue
list. Code requires supported measurements, preserved claims, `cannot_weaken`
for every edge, and no blocking finding. Missing coverage, duplicates, unknowns
and possible weakening block the entire proposal; claims are not silently
selected into a passing subset.

The request includes code-owned obligations expressing both the proposed
implication and the target-feasible/bound-false counterexample. A stricter
eligibility condition may leave a weaker necessity intact. Satisfying a bound
without establishing feasibility does not refute a necessary condition. These
distinctions require whole-source review: omitted relevant clauses can still
block preservation, even if the author listed no uncertainty. Remaining policy
ambiguity is retained explicitly and must not be described as resolved merely
because its effect on one bound is assessed as harmless.

`bench/source_primitive_preservation_observation.py` binds the V2 source proof
to the existing structured-observation ledger. Its release still requires a
replayed mathematical `no`, a qualified source hypothesis and a qualified
observation mapping. Every proof remains conditional on fallible source and
measurement interpretations. Positive release and candidate dispatch remain
disabled.

## Quantity targets before authoring

`backend/app/translation/source_quantity_target.py` binds a new question to an
explicit quantity relation: `exact_request` means equality with the requested
quantity; `minimum_coverage` means a selected quantity can cover that demand.
`make_quantity_source` returns a new source request and target binding with new
hashes. The original policy and citation catalog are unchanged; specifying the
question adds no policy permission.

Choose and freeze this relation before source authoring. V2 optionally verifies
the complete quantity lineage during request creation, proof and replay. A
quantity binding cannot be attached retrospectively to an author reply for the
old question. Omitting the binding preserves the original target, including any
quantity ambiguity; it does not default to exact equality. This helper does not
add an action-choice solver or infer that a larger policy slot is available.
