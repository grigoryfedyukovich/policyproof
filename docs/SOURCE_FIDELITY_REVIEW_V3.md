# Scoped retrospective source review v3

`bench/source_fidelity_review_v3.py` separates two review judgments:

| Judgment | Question |
|---|---|
| `scenario_derivation` | Does the derivation support the answer for the supplied scenario and frozen target? |
| `included_commitment_fidelity` | Are the included rules, observations and query bindings faithful within their declared scopes and contexts? |

A partial program need not encode every source clause. Rules are checked across
their declared scopes; observations and query bindings are checked within their
declared cases and contexts. An observed fact is not treated as a universal fact.
A correct answer can coexist with an
overbroad included rule. Conversely, uncertainty about an irrelevant source
sentence does not itself invalidate a derivation. The mathematical support
summary locates an encoded proof; it does not certify either English judgment.

Each judgment reports `supported`, `defective` or `unresolved`, with cited reasons
and links to the findings or interpretation concerns that apply to that axis.
Findings and concerns declare their scopes explicitly. A demonstrated defect in
the current derivation must also identify a defective included commitment; an
included commitment can be defective without affecting the current derivation.
Concerns can apply to either scope independently. Contract checks reject
inconsistent or unbound records. They do not verify English meaning, exhaustively
find exceptions, or turn reviewer agreement into ground truth.

The distinction matters for a program containing a general registration trigger
and an explicit family-friend exemption. Its observed short-duration case can
correctly yield NO while the two rules conflict for another duration satisfying
both the trigger and the exemption. A missing suspected-mistake guard can likewise
make a route rule too broad even when the current scenario supplies that belief.
Both examples require the same review standard. For care-payment rules, a new
application and continuation of an existing award must not be conflated. If the
source and frozen target do not settle that distinction, record the uncertainty
instead of assuming that an unstated prior award or exception is absent.

Citation choices use short handles such as `c001`. Each inventory and comparison
reply binds the complete citation catalog digest once, in addition to its request
digest. The catalog retains exact source spans, context and full span hashes;
catalog identity includes the complete public packet. A handle is meaningful only
within that bound catalog. A foreign catalog, altered span or unknown handle
fails validation. Repeated source text keeps the existing unique-context checks.
No shortened hash or fuzzy match repairs a response.

The module retains v2's public-input, target, candidate, observation-ledger and
certificate bindings. Direct and inventory-assisted requests share their other
inputs. Mathematical support accepts independently sufficient rule subsets;
solver witness or core choices are not treated as unique identities. Revocation
state stays private. Recommendations have no publication authority and cannot
clear a suspended certificate.

Native targeted repair uses the existing typed edit interface. A cited removal
can drop an unnecessary faulty rule while retaining the original observations and
answer. A cited replacement can instead express the source exception as a guard.
Revalidate the complete child, inspect edit ownership and receipts, and replay its
certificate. A rejected edit or preserved-parent fallback is not a successful
repair. A certificate created for a deterministic test is mathematical evidence
for that encoded artifact, not a model-performance result or permission to publish.

New evaluation references must judge both axes consistently and retain unresolved
source interpretations. Version and bind any prospective reference changes before
collecting responses. Previous labels, raw replies and scores retain their
original definitions; side audits do not rewrite them. Report correct-answer
preservation, rule repairs, uncertainty, mechanism consistency and operational
failures separately. Keep generated validation evidence local.
