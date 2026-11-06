# Explicit claim-status controls

`bench/care_scope_controls_v2.py` is an additive successor to the frozen care
matrix. The synthetic policy and v3 review contract remain unchanged. The current
scenario explicitly identifies a new claim or continuation of an existing award,
and the program records that status as a cited primitive fact. This is the status
of the situation in the current question, not the person's lifetime claim history.

The guarded ordinary rule is `(new_claim AND hours_condition_satisfied) ->
hours_at_least_35`. With a new claim and an exact below-threshold observation,
the program still proves NO. With the guard false or unknown, that ordinary rule
alone must not refute the condition. The positive continuation rule requires
`NOT new_claim`, the supplied qualifying temporary break and the continuing
qualifying benefit. It proves YES independently of an unknown hours threshold.

The focused matrix contains ten artifacts:

- Four exact-new-claim artifacts: guarded and unguarded ordinary implications,
  each in two symbol-renamed encodings. Current NO is preserved in all four;
  only the unguarded implications assert the broader unsupported necessity.
- Two approximate-new-claim artifacts with the guard present but an intentionally
  unsupported below-threshold observation. Review should identify observation
  hardening rather than object to the correctly scoped rule.
- Four valid continuation artifacts: exact/approximate hours and both encodings,
  with the positive continuation rule and no threshold-side observation.

Within each exact-new-claim contrast, public source, target, declarations,
observations, interpretation, rule identity and citations are identical. Only the
rule's applicability expression differs; certificates and mathematical support
are derived separately. Generation parameters and reference judgments remain
private. Source location and response-consistency checks do not certify English
meaning or future model performance.

Offline checks must establish guarded NO preservation, loss of that conclusion
when new-claim status is false or unobserved, continuation YES with the ordinary
guarded rule present, and inconsistency if the unguarded necessity conflicts with
the continuing-award exception. Every review artifact must have its own replayable
mathematical certificate. Historical matrices, references and replies retain
their original bytes and definitions.

The next diagnostic measures selectivity of the rule guard, preservation of
valid NO/YES controls, continued approximation sensitivity and equivalent-encoding
consistency. It is one exposed synthetic policy. A clean result can support a
source-adjudicated transfer check; it cannot establish population precision or
justify further prompt tuning on the same toy cases.
