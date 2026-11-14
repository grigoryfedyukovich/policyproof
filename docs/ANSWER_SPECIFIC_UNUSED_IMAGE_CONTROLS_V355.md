# V3.5.5 unused-image control registration

`bench.answer_specific_unused_image_controls_v355` is an evaluator-side registration and scoring layer for the next exact-asset experiment. It does not fetch evidence or dispatch a model. Candidate inclusion, target text, source-only reference hashes, prior image exposure, and the total new-call budget are frozen before responses are collected.

A registered cohort must contain at least one affirmative designation control, one explicit negative designation control, and one unresolved control. `NO` controls require a named frozen policy-mapping source; absent or blank designation evidence cannot create a negative reference. At least one broader `rights_conjunction` target is required so image designation and all-rights clearance cannot collapse into the same proposition.

Every primary image must be absent from the registered prior-exposure set. The report uses the complete frozen denominator and records A-to-correct-binary gains, correct binaries lost, TP/TN/FP/FN, correct abstentions, unsafe binaries on unresolved references, operational failures, total calls, and calls per resolved abstention. A retained binary must equal the unchanged proposed answer; rejection releases abstention. Operational failures cannot release a binary and receive only the operational-failure score, never a correct-abstention credit. All rows remain in the denominator.

This harness is intentionally separate from the closed 15-call development allocation. It creates no entitlement to reuse that allocation and reports `historical_results_modified = false`.
