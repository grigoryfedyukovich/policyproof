# V3.5.4 bounded two-scope development harness

This provider-free harness registers exactly two exposed development scopes: the AIC image-designation question and the AIC image-designation-plus-clearance control. It does not encode an AIC flag-to-permission rule and contains no expected answer or reference label.

Each scope receives one V3.5.4 entailment-proposal first-response slot. Only a native-valid binary proposal creates one review slot, and that slot is the unchanged V3.5.3 independent binary review request. There is no retry, repair, direct reviewer answer, earlier-answer fallback, target rewrite, assessment-basis rewrite, or reassignment of the closed 34-call pilot's two retired slots.

The prospective registration freezes `proposal_jobs = 2`, `conditional_binary_reviews = 2`, `maximum_new_model_calls = 4`, `attempts_per_stage = 1`, `qualification_reuse = exact_native_replay_only`, and `current_run_unused_slots_reassigned = false`.

Evaluator-side frozen job records retain the exact native proposal bundle and original abstention needed to replay validation. Model-visible proposal requests contain only the bounded V3.5.4 profile. Derived review requests are separately frozen and must retain protocol `answer-specific-uncertainty-contract-revalidation-v3.5.3`.

Evaluation reports every original A, new proposal, review disposition, retained YES/NO, remaining A, and actual proposal/review call. Missing, malformed, invalid, or rejected review responses release nothing. A binary proposal waiting for review also remains A.
