# Exception-only mechanism controls

The broader binary-estimate run contained no new case where an affirmative
eligibility/outcome answer depended only on removing one bar.  The proposed risk
feature therefore remains unvalidated on natural examples.  This file records a
smaller provider-free mechanism check; it does not convert the hypothesis into a
production rule.

`bench.answer_specific_exception_controls` uses four authored structured controls:

1. an exception removes one bar while another explicit blocker still holds — flag;
2. the exception applies and all sufficient conditions are established — clear;
3. the exception removes one bar while other material conditions remain unknown — flag;
4. a genuine exemption directly answers a negative-obligation question — clear.

The measurement is intentionally narrow.  It applies only to affirmative
eligibility/likely-outcome/approved-outcome predictions, requires that an
exception remove one bar, and requires a remaining blocker or unknown condition.
Negative obligation answers are excluded so that legitimate exemption reasoning
is not conflated with affirmative eligibility from partial bar removal.
Control modes use the sealed literal target's V3 `AnswerMode` vocabulary,
including `route_exists`; the older proposal-only `available_route` value is
rejected rather than silently treated as a different literal target.

These are synthetic mechanism tests authored after inspecting development
failures.  They are not held-out examples, not source-qualified natural cases,
not calibrated precision evidence, and not a production filter.  Future empirical
work should use separately frozen source-derived controls and report authored
controls separately from natural cases.
