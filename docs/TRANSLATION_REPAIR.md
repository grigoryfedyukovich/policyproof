# Translation repair after the 12-item pilot

## 0.12.6: target states and citation diagnostics

The pipeline now records `MATCHED`, `DIAGNOSTIC_ONLY`, `NO_TARGET` or
`UNSUPPORTED_QUESTION_FORM` in logs, the bundle manifest and trace
`target_resolution.json`. These are translation states, not verifier findings.
An unmatched literal Boolean is a protocol placeholder: it stops before Claim
construction and Phase 3. It produces a completed ABSTAIN with no logical
finding. Matched constants retain their logical meaning. Meaningful candidates
rejected by translation audits still reach the verifier for diagnostics, with
the existing release gates.

`summarize_bench_logs.py` records target status independently of solver reach
and findings. Old logs remain readable; unknown target status stays blank.
Experiment records also carry the status. No placeholder INVALID is relabeled
as a denial or counted as TN.

With `--refine-bundle`, a missing binary target can issue a question-only pack
when there is an existing plausible candidate or an unresolved ambiguity.
The prompt explicitly says that the verifier was skipped. Unsupported open
forms stop rather than repeatedly requesting a Boolean translation. Existing
request budgets, source-bound application validation and cycle checks apply.
No gold is used in target classification, routing or stopping.

Citation preflight v2 retains exact missing/nonverbatim citation failures as
errors. Unaccounted normative-cue text remains visible as a warning, classified
as heading, list-evidence or unaccounted normative text, with
`semantic_omission_established=false`. Such a gap can mean an omitted rule or
merely an incomplete quote. `source_review_required` signals outstanding review;
passing strict preflight does not certify completeness or meaning. Raw CAR
schema validation still runs in strict mode. In particular, old `scope_quote`
still requires `scope_conditions`; no arbitrary condition is copied to satisfy it.

These changes do not repair old JSON, loosen runtime release gates, infer
missing scenario facts or establish a TP/TN gain. Use a new run directory to
replay frozen fills; preserve the original logs and fills.

## Validation

Run `python3 -m pytest -ra` from repository root. Focused CLI fixtures cover
unmatched placeholders, open forms, explicit prohibitions and unknown facts;
unit checks preserve explicitly matched constants and rejected meaningful
candidates. Fixture fills are authored translations, not fresh-model accuracy
measurements. Full corpus regeneration remains paused pending source-faithful
evidence on the supported fragment.

## 0.12.7: explicit reuse of source conditions

`AtomListEnvelope` now optionally carries `scope_definitions`. Each definition
has a local `scope_id`, a Boolean `condition`, direction `enables` or `necessary`,
optional `parents`, exact governing `evidence`, and explicit child `members`.
Evidence records contain `start`, `end`, and `quote`, with half-open Unicode
code-point offsets into the exact supplied policy span. Referencing atoms use
`scope_refs` and `source_evidence`; their child quote must equal `source_quote`.
See [example policy](../examples/shared_scope_policy.txt) and its
[authored CAR](../examples/shared_scope_car.json).

All references are validated against original source before composition. Missing
IDs, duplicates, cycles, excessive nesting, incorrect offsets, reversed source
order, unbound children and direction changes reject the generation. Parent
members must explicitly include nested members. A repeated quote is bound to its
specified occurrence. A bad scoped generation cannot fall through partial atom
salvage and silently lose its governing conditions.

The composer expands shared formulas on the condition side, using the existing
closed policy vocabulary and Boolean kernel. For local condition A, shared
condition S and outcome M:

| Declared direction | Compiled assertion |
|---|---|
| enables | `(A AND S) -> M` |
| necessary | `M -> (A AND S)` |

Parent conditions conjoin with child conditions. Alternatives belong explicitly
inside the Boolean formula; referencing two scopes does not make them alternatives.
Existing guards and exceptions retain their separate behavior. The new reference
contract supports direct `enables`/`necessary` action rules; it does not guess an
attachment to alternative/exception records. Legacy `scope_conditions` keep their
old guard behavior and cannot be mixed with references on the same atom.

Reuse introduces no asserted eligibility/applicability fact, synonym equivalence,
scenario fact, factual head, numeric operation, temporal rule or new modal axiom.
Predicate identities come from the declared formula, not a guessed English alias.
Offsets and graph validation do not establish that an English heading actually
governs a clause or that its Boolean translation is correct. Source-faithfulness
review remains necessary; `semantic_fidelity_certified` remains false.

The live service, offline advance/consume paths, composition validator and read-only
audit thread the definitions through composition. New CAR/refinement prompts
describe the contract. Refinement fingerprints include definitions; a change to
only a definition is a real generation change. Application preserves the full
definitions and invalidates dependent scenario/question fills. Core review cannot
confirm a generation while omitting or changing its shared conditions. Controller
budgets and source-bound validation stay in force.

To rebuild, start a fresh isolated CAR pack with the current emitter, fill it from
policy source only, and advance with `--car-preflight strict`. Then fill the newly
emitted scenario and question packs independently. Keep old fills and logs intact.
Existing packs do not gain scope references automatically. Follow
[the pilot runbook](FRONTEND_PILOT.md) for the exact CLI order; do not commission
another full corpus fill until a small supported-fragment experiment demonstrates
source-faithful improvements. The included fixture tests are not that measurement.
