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
