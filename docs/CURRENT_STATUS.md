# Current status — 9 November 2026

PolicyProof 0.12.35 now contains an additive answer-specific research path for
source-cited proposal generation, scoped adversarial challenge, deterministic
retain-or-abstain reduction, optional replay-bound native evidence, and a paired
candidate-versus-ordinary-recheck comparison runner. The implementation is
isolated in `bench/answer_specific_review.py` and
`bench/answer_specific_comparison.py`; existing V3/V4/V5 protocols, historical
result files, admission rules, native proof APIs, and production release policy
are unchanged.

The new runner prepares one common proposal for every enrolled case, captures one
first response per job without retry or overwrite, freezes wave boundaries,
creates both second-stage branches only for the same valid-binary proposal set,
emits two terminal rows per case, and loads evaluator references only during
scoring. Its empirical reducer can retain the original proposal polarity or
abstain; it never promotes a reviewer-suggested opposite polarity. Native replay
remains separately qualified and never turns solver SAT/UNSAT into English-policy
or publication authority.

This is **an implementation delivery, not demonstrated efficacy or completed E1
release qualification**. The supplied repository snapshot omits its recorded
`.venv`, and the compatible Python available in this delivery environment lacks
`z3-solver`; therefore the required solver-backed native replay regressions could
not be executed normally. E1 dispatch should remain blocked until those required
checks pass in the dependency-complete project environment. The planned E1
comparison is a later experiment: 67 exposed development cases, maximum 201 actual
model calls, no source-admission eligibility filter, no retries, no replacement
cases, and complete denominator retention. No E1 model calls are part of this
implementation update.

Offline E0 qualification requires exact frozen public inputs, semantic targets,
and raw direct-response bytes for all 18 recovery cases. The supplied planning
material contains the 18-row aggregate/direct score records but not that exact
artifact set, so a compliant E0 import cannot be reconstructed without inventing
missing fields. That limitation is preserved rather than silently repairing the
historical evidence.

The previous current-status narrative and all of its historical measurements are
preserved unchanged in [Current status — 4 November 2026](CURRENT_STATUS_2026-11-04.md).
For the new protocol, state machine, call accounting, scoring rules, and formal
limits, see [Answer-specific proposal, challenge, and paired comparison](ANSWER_SPECIFIC_REVIEW.md).
