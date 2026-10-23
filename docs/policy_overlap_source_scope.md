# Source-bound policy overlap (0.12.12)

The lexical overlap inventory and the answer gate now have separate jobs.
The inventory retains every strong overlap with the resolved conclusion,
independently of the CAR fragment's free-form `reason`. That explanation is
neither a source citation nor permission to release an answer.

`app.translation.policy_overlap.classify_policy_overlap` recognizes three narrow
constructions: a separate communication payload, advice about a source-bound
document's contents, and communication after the queried event. Sending
information about how to renew a licence is a separate act from renewing it.
Advice to describe renewal in a procedure document, or to write after the renewal
meeting, also governs a different act. The classifier does not infer that all
future, advisory or procedural text is irrelevant.

The ordinary CLI follows this algorithm:

1. Collect lexical candidates using the declared conclusion symbols.
2. Bind each complete fragment uniquely and verbatim to complete source lines.
   Missing source, duplicate occurrences and clipped lines stay unresolved.
3. Inspect the fragment, adjacent open lines and preceding possible restrictive
   heading/intro scopes. Norms, conditions, status cues or ambiguous prerequisites
   keep the candidate blocking. A distant restrictive heading can conservatively
   prevent release; positional distance never certifies irrelevance.
4. Recognize the explicit actor, communication verb and information payload,
   or the explicit queried event preceding the communication. A document-content
   list additionally requires an exact preceding advisory document referent;
   an unbound pronoun is insufficient. Every conclusion action must be deontic,
   occur in the content or preceding event, and
   be separate from the communication event. Receiving/reading/getting the same
   message is also excluded. Actor mismatch alone never certifies release.
   Target mentions must have a simple `how to ACT OBJECT` construction or a
   nominal preceding event. Object words must belong to the declared target;
   unfamiliar predicates or qualifications in the payload remain unresolved.
5. Reject unrecognized constructions, extra clauses and unresolved list
   continuations. Only the three closed separate-act classifications are nonblocking;
   `possible_restriction` and `unresolved` remain blocking.
6. Apply the remaining ordinary gates and the unchanged verifier finding.
   Unknown facts still abstain. A nonblocking fragment creates no rule or fact.

The existing experimental `--policy-overlap-gate defeater` remains an explicitly
requested ablation; it is not the ordinary classifier. Existing materiality and
proof-trust review judgments still do not authorize release.

## Evidence and refinement

The consume bundle's `policy_overlap_audit.json` records the algorithm version,
policy hash, target action vocabulary, source offsets, checked context, actor,
primary act, closed classification, reason code and blocking decision for each
lexical candidate. The terminal reports lexical, classified and unresolved
counts separately. Original unsupported text remains in CAR and diagnostics.
Only unresolved candidates enter ordinary unsupported-policy refinement;
classified separate acts do not trigger unnecessary CAR repair.

This is a conservative recognizer, not a complete natural-language scope parser
or a source-fidelity proof for the entire policy. It deliberately abstains on
many harmless constructions. It does not resolve a missing question target,
recover unstated scenario facts or qualify a new 285-item generation.

The development gate uses six authored typed controls (positive, negative and
unknown for two policies), under both exception modes, followed by unchanged
model replies and prior false-positive safeguards. Typed fixtures measure
deterministic behavior; they are not model-generated accuracy measurements.
