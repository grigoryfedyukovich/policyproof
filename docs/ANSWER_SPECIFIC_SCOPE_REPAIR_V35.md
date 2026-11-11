# Selective scope repair V3.5

`bench.answer_specific_scope_repair_v35` is an opt-in research protocol. V3.4
requests, response validation and selection behavior remain unchanged.

`assess_repair_authorization` binds an ordinary literal answer and its V3.3.1
audit. Narrowing findings that implicate only supported commitments remain review
concerns; they do not authorize a repair call. An unresolved inference implicated
in narrowing or a genuinely unsupported rationale can still authorize a bounded
correction. Observations, supported grounds, target and uncertainties stay frozen.

`prepare_repair_bundle` publishes a discriminated `oneOf` response schema. A
binary repair carries its authorized edits, decisive IDs, answer, rationale and
explanation. A withdrawal has exactly this shape:

```json
{"disposition":"abstain","explanation":"No supported local binary correction is available."}
```

`validate_repair` records a proposal rather than selecting a prediction. With
`select_prediction`, withdrawal is recommendation-only by default. The explicit
`apply_withdrawal=True` policy requires an unsupported included commitment and
records any actual withdrawal separately.

A binary proposal remains pending until `prepare_candidate_review_bundle` and
`validate_candidate_review` bind a separate V3.3.1 review to its exact raw repair,
projected answer, target and source snapshot. A missing or invalid review cannot
replace the parent. A valid review's concerns do not veto the empirical binary
candidate: source-review completeness and action remain qualification metadata.
Selection grants no semantic certification or publication authority.

`compare_selections` accepts identical case denominators and evaluator-only binary
references. It distinguishes correct recovery, new wrong binaries, correct losses,
withdrawal recommendations, replacements and initial/repair operational failures.
Retaining a parent after a failed repair is not a successful repair.
