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

## Typed measurement and role successor

`source_measurement_binding.py` freezes canonical representation, unit, physical
domain, subject and reference time before authoring. The typed author copies
those fields exactly and retains source wording in its description. Exact raw
reply replay reconstructs the deterministic lowering to the unchanged V1 kernel;
neither unit aliases nor silent conversions decide structured input mapping.

`source_quantity_role_binding.py` separately binds the target quantity role.
Use `make_target_binding_set(source, typed_binding, roles)` before dispatch;
the context-based helper replays that same binding after authoring. Fresh role
review sees the complete source and typed lineage and classifies every claim's
source quantity, including subject and reference time. Unsupported or mixed
meaning stays blocking. Scalar request/reservation transfer requires exactly one
canonical duration measurement so one relationship cannot be applied to unrelated
quantities.

Code permits a reservation bound to constrain requested duration in either
direction under exact equality. Under minimum coverage, only an upper reservation
bound transfers to requested demand. Actual-use bounds do not transfer to
reservation/requested duration. Standalone requests also check source, target,
catalog, typed-freeze, role and claim coverage lineage.

`source_primitive_preservation_v3.py` and the V3 observation adapter compose these
checks with fresh V2 whole-source preservation review and native proof/decision
replay. A mathematical NO alone remains non-authoritative. Missing or blocking
role review prevents conditional release even if the V2 hypothesis qualified.
V1/V2 serializers, references and historical scores retain their own rules.

Quantity-role review V2 is a distinct selectable request/reply contract. It
classifies the quantity governed by the source clause before comparing it to the
target. A known reservation rule remains `reserved_interval_duration` when the
target is requested demand; the code-owned exact/coverage relation decides
transfer. A known use rule remains `actual_use_duration` and cannot transfer to
requested/reserved duration. Source/target role differences alone do not make
the source classification unknown. Full subject, time, unit and domain fidelity
remains a preservation-review obligation. The original role-review V1 contract,
schema and request hashes are retained for replay; no old reply gains V2 meaning.
Select V2 explicitly with
`make_review_request(..., review_protocol=REVIEW_PROTOCOL_V2)`. The existing
factory default remains V1 for compatibility; V3 proof replay selects the
contract from the bound raw reply protocol.

## Combined preservation review and source dependencies

`source_primitive_preservation_v4` is an explicitly selected, additive path. One
independent review supplies preservation assessments, source-side quantity-role
classifications and structured `needs_source` findings. Code projects the reply
through the V2 preservation and role-transfer validators; the reviewer cannot
approve a transfer. V2 and V3 remain independently replayable.

Each frozen dependency includes its complete preservation request: exact target,
original source text and citations, authoring freeze with measurement meanings,
and any code-owned quantity relationship. The adjudicator receives that context
alongside one frozen primary-material snapshot for the named instrument. Hashes
alone do not communicate target meaning or applicability. A response must bind
the exact finding, material and request and cite the supplied primary material.

Only `cannot_weaken_bound` clears that dependency's generated blocker. An unknown
claim assessment, unrelated preservation failure, incompatible quantity role,
unknown adjudication or concrete override still blocks release. Clearing a
dependency does not silently convert an unknown claim assessment to preserved.
The structured observation gate can release only a conditional negative after
native proof and decision replay; it grants no positive or candidate authority.

Cached schema templates are private. Each returned request owns an independent
nested schema copy so caller mutation cannot redefine replay validation.

## V5 dependency-scoped preservation

`source_primitive_preservation_v5.py` and
`bench/source_primitive_preservation_observation_v5.py` add an explicitly selected
successor. They do not reinterpret V2, V3 or V4 replies, proofs or recorded
failures. Select the V5 request and response protocol for a new review; an old
reply cannot acquire pending-source meaning through an adapter.

V5 uses one `findings` collection. Its entries have `kind="ordinary"` or
`kind="needs_source"`, and every entry has one unique finding ID. A dependency
entry contains its named instrument, precedence-trigger citations, affected
claim IDs and missing applicability fact. There is no separate `needs_source`
array in which the same finding must be repeated. Code owns the namespaces used
when projecting these findings into V2 checks, so an ordinary blocker cannot
collide with a generated dependency blocker.

A claim with only identified external-source uncertainty may use
`preservation="pending_source"`. It must explicitly state
`non_dependency_preservation="preserved"`, explain that judgment in
`non_dependency_reason`, and list nonempty, unique `dependency_ids`. Every ID
must resolve to a `needs_source` finding affecting that claim, and the list must
cover every declared dependency affecting it. This state asserts that no other
unresolved source issue weakens the bound. If that assertion cannot be made, use
ordinary `unknown` or `not_preserved`; do not force uncertainty into a dependency
list merely to make it clearable.

Pending claims always project to V2 `unknown`. V5 may
clear the exact pending-claim blocker only when **all** linked dependencies have
an exact, citation-bound `cannot_weaken_bound` adjudication. An absent result,
`unknown`, concrete override, foreign dependency, mismatched material or incomplete
linkage cannot clear it. Ordinary unknown claims and ordinary blocking findings
are never upgraded or removed by source adjudication. Measurement/domain
fidelity, author-uncertainty assessments, role transfer and observation checks
remain independent release requirements.

This contract makes dependency-only resolution expressible; it does not establish
that a source package is complete or an adjudication is true. Material must be
frozen against the exact target and bound, and missing applicability remains
blocking. Proofs remain negative-only, require native proof and decision replay,
and cannot authorize positive release or candidate dispatch. Implementation and
deterministic checks alone establish no coverage or precision gain.
